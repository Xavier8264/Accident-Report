"""
db.py -- SQLite connection + schema for the standalone Accident Report app.

Only the three tables the accident-notification feature needs, lifted verbatim
from the Bay Tracker so the reliability behaviour is identical:

  * incidents           -- the EHS accident / near-miss log
  * recipients          -- who gets a leadership alert (the "address book")
  * notification_outbox -- the reliability core: every intended send is a row
                           here; a background worker delivers + retries it.

The connection settings (WAL, busy_timeout, foreign_keys off) match the Bay
Tracker exactly.
"""

import json
import sqlite3
from pathlib import Path
from typing import Optional

from . import config

SCHEMA_VERSION = 1

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS incidents (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    ts                TEXT    NOT NULL,               -- when the record was filed (server-side)
    type              TEXT    NOT NULL,               -- 'ACCIDENT' | 'NEAR_MISS'
    occurred_at       TEXT,                           -- when it happened (from the form)
    location          TEXT,
    reported_by       TEXT,                           -- initials
    severity          TEXT,                           -- accident: First aid only | Recordable | ...
    potential         TEXT,                           -- near miss: Low | Medium | High
    person            TEXT,
    injury            TEXT,
    medical           TEXT,
    what_happened     TEXT,                           -- required at submit
    immediate_action  TEXT,
    equipment         TEXT,
    prelim_sent_at    TEXT,                           -- set when a preliminary alert was fired
    finalized_at      TEXT,                           -- set when the full report was submitted
    created_at        TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_incidents_ts ON incidents(ts);

CREATE TABLE IF NOT EXISTS recipients (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT    NOT NULL,
    email         TEXT,
    phone         TEXT,                          -- E.164 only, e.g. +14145551234
    notify_email  INTEGER NOT NULL DEFAULT 0,    -- 0/1
    notify_sms    INTEGER NOT NULL DEFAULT 0,    -- 0/1
    active        INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS notification_outbox (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_id     INTEGER NOT NULL,                       -- incidents.id
    kind            TEXT    NOT NULL,                       -- 'PRELIMINARY' | 'DETAILED'
    recipient_id    INTEGER,
    channel         TEXT    NOT NULL,                       -- 'email' | 'sms'
    destination     TEXT    NOT NULL,                       -- snapshot of email/phone at enqueue time
    subject         TEXT,
    body            TEXT    NOT NULL,
    status          TEXT    NOT NULL DEFAULT 'pending',     -- pending|sending|sent|failed
    attempts        INTEGER NOT NULL DEFAULT 0,
    last_error      TEXT,
    next_attempt_at TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
    created_at      TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
    sent_at         TEXT
);
CREATE INDEX IF NOT EXISTS idx_outbox_pending
    ON notification_outbox(status, next_attempt_at);
"""


def connect(db_path: Optional[Path] = None) -> sqlite3.Connection:
    """Open a resilience-tuned SQLite connection (WAL + busy_timeout; FK off)."""
    path = Path(db_path) if db_path else config.DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=30000;")
    return conn


def create_schema(conn: sqlite3.Connection) -> None:
    """Create every table/index if absent. Non-destructive; safe to re-run."""
    conn.executescript(SCHEMA_SQL)
    conn.commit()


def sync_recipients_from_json(conn: sqlite3.Connection) -> int:
    """Sync the leadership list from DATA_DIR/recipients.json, if it exists.

    The file is a JSON array of objects like:
        {"name": "...", "email": "...", "phone": "+1...",
         "notify_email": true, "notify_sms": false}

    Rows are replaced wholesale on each call (simple + idempotent) -- the file is
    the source of truth for who gets alerts, easy to hand-edit for a demo. If the
    file is absent, existing recipient rows are left untouched (so you can also
    manage recipients directly in the DB if you prefer). Returns the count synced.
    """
    if not config.RECIPIENTS_JSON.exists():
        return -1
    try:
        data = json.loads(config.RECIPIENTS_JSON.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return -1
    if not isinstance(data, list):
        return -1
    conn.execute("DELETE FROM recipients;")
    n = 0
    for r in data:
        if not isinstance(r, dict) or not (r.get("name") or "").strip():
            continue
        conn.execute(
            "INSERT INTO recipients (name, email, phone, notify_email, notify_sms, active) "
            "VALUES (?, ?, ?, ?, ?, 1);",
            ((r.get("name") or "").strip(),
             (r.get("email") or "").strip() or None,
             (r.get("phone") or "").strip() or None,
             1 if r.get("notify_email") else 0,
             1 if r.get("notify_sms") else 0))
        n += 1
    conn.commit()
    return n
