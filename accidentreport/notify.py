"""
notify.py -- the send machinery: adapters + the reliable background worker.

Lifted from the Bay Tracker (delay notifications) with the delay-specific
enqueue removed -- incidents.py does the enqueueing here. THE reliability
principle is unchanged:

    The web request that reports an incident NEVER sends over the network. It
    only writes 'pending' rows to notification_outbox. This daemon thread does
    the sending and retries failures with exponential backoff, never letting an
    exception kill the loop.

Phase 1 ships email (Postmark). SMS (Twilio) is fully wired but stays dark until
the Twilio values are set; an SMS row enqueued before then simply waits as
'pending' rather than failing.
"""

from __future__ import annotations

import sqlite3
import threading
import time

from . import db
from . import notify_config as cfg


# --- send adapters (one per vendor; each RAISES on any failure) ------------

def send_email_postmark(to: str, subject: str, body: str) -> None:
    import requests
    if not cfg.email_configured():
        raise RuntimeError("Postmark is not configured (POSTMARK_TOKEN / POSTMARK_FROM).")
    resp = requests.post(
        "https://api.postmarkapp.com/email",
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "X-Postmark-Server-Token": cfg.POSTMARK_TOKEN,
        },
        json={
            "From": cfg.POSTMARK_FROM,
            "To": to,
            "Subject": subject,
            "TextBody": body,
            "MessageStream": "outbound",
        },
        timeout=10,
    )
    resp.raise_for_status()


def send_sms_twilio(to: str, body: str) -> None:
    import requests
    if not cfg.sms_configured():
        raise RuntimeError("Twilio is not configured (TWILIO_SID / TWILIO_AUTH_TOKEN / TWILIO_FROM).")
    resp = requests.post(
        f"https://api.twilio.com/2010-04-01/Accounts/{cfg.TWILIO_SID}/Messages.json",
        auth=(cfg.TWILIO_SID, cfg.TWILIO_AUTH_TOKEN),
        data={"From": cfg.TWILIO_FROM, "To": to, "Body": body},
        timeout=10,
    )
    resp.raise_for_status()


# --- the background worker -------------------------------------------------

BACKOFF_SECONDS = [30, 120, 300, 900, 3600]
MAX_ATTEMPTS = len(BACKOFF_SECONDS)


def process_outbox_once(conn: sqlite3.Connection) -> None:
    """Send one batch of due 'pending' rows. Called repeatedly by the worker."""
    rows = conn.execute("""
        SELECT * FROM notification_outbox
        WHERE status = 'pending' AND next_attempt_at <= datetime('now','localtime')
        ORDER BY id LIMIT 20
    """).fetchall()

    for row in rows:
        # Leave rows for an unconfigured channel PENDING (don't burn attempts on a
        # guaranteed failure); they flow the moment credentials are added.
        if row["channel"] == "email" and not cfg.email_configured():
            continue
        if row["channel"] == "sms" and not cfg.sms_configured():
            continue

        claimed = conn.execute(
            "UPDATE notification_outbox SET status='sending' WHERE id=? AND status='pending'",
            (row["id"],)).rowcount
        conn.commit()
        if not claimed:
            continue

        try:
            if row["channel"] == "email":
                send_email_postmark(row["destination"], row["subject"], row["body"])
            else:
                send_sms_twilio(row["destination"], row["body"])
            conn.execute(
                "UPDATE notification_outbox SET status='sent', "
                "sent_at=datetime('now','localtime') WHERE id=?", (row["id"],))
        except Exception as e:
            attempts = row["attempts"] + 1
            if attempts >= MAX_ATTEMPTS:
                conn.execute(
                    "UPDATE notification_outbox SET status='failed', attempts=?, "
                    "last_error=? WHERE id=?", (attempts, str(e)[:500], row["id"]))
            else:
                wait = BACKOFF_SECONDS[min(attempts, len(BACKOFF_SECONDS) - 1)]
                conn.execute(
                    "UPDATE notification_outbox SET status='pending', attempts=?, "
                    "last_error=?, next_attempt_at=datetime('now','localtime', ?) WHERE id=?",
                    (attempts, str(e)[:500], f"+{wait} seconds", row["id"]))
        conn.commit()


_worker_started = False
_worker_lock = threading.Lock()


def start_outbox_worker(interval: int = 20) -> None:
    """Start the single outbox daemon thread (idempotent: starts at most once)."""
    global _worker_started
    with _worker_lock:
        if _worker_started:
            return
        _worker_started = True

    def loop():
        while True:
            try:
                conn = db.connect()
                try:
                    process_outbox_once(conn)
                finally:
                    conn.close()
            except Exception:
                pass
            time.sleep(interval)

    threading.Thread(target=loop, name="ar-outbox", daemon=True).start()


def recent_failures(conn: sqlite3.Connection, limit: int = 50) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM notification_outbox WHERE status = 'failed' "
        "ORDER BY created_at DESC LIMIT ?;", (limit,)).fetchall()
    return [dict(r) for r in rows]
