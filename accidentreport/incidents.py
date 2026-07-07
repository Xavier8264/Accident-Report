"""
incidents.py -- the EHS accident / near-miss report + its leadership alerts.

Standalone version of the Bay Tracker's incidents module. Same reliability
principle (see notify.py): reporting an incident never touches the network -- it
writes the incident to the local log and 'pending' rows to notification_outbox;
the background worker delivers them and retries with backoff.

The hybrid flow:
  1. Accident in progress -> OPTIONAL immediate PRELIMINARY alert (start_preliminary
     + enqueue_incident("PRELIMINARY")), which also files the incident row so an
     alert fired then abandoned still leaves a record.
  2. Full form submitted -> the DETAILED report is filed and sent
     (finalize / record_full + enqueue_incident("DETAILED")).

Incident alerts go to every ACTIVE recipient with a usable channel -- an accident
is plant-wide.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime

from . import config
from . import notify_config as cfg

INCIDENT_TYPES = {"ACCIDENT", "NEAR_MISS"}
_TYPE_LABEL = {"ACCIDENT": "Accident", "NEAR_MISS": "Near miss"}
_TYPE_TAG = {"ACCIDENT": "⚠ ACCIDENT", "NEAR_MISS": "◇ NEAR MISS"}

# EHS-standard vocabularies the form offers (domain constants, not config).
SEVERITIES = ["First aid only", "Recordable", "Lost-time", "Serious — emergency"]
MEDICALS = ["None needed", "First aid on site", "Sent to clinic", "911 called"]
POTENTIALS = ["Low", "Medium", "High"]
# The location dropdown. Standalone has no bay list, so edit this to your plant
# (or wire it to a locations.json if you prefer -- see README).
LOCATIONS = [
    "Bay 1", "Bay 2", "Bay 3", "Bay 4", "Bay 5", "Bay 6",
    "Bay 7", "Bay 8", "Bay 9", "Bay 10", "Bay 11", "Bay 12",
    "Weld cell", "Paint line", "Receiving dock", "Yard", "Other",
]

_DETAIL_FIELDS = [
    "occurred_at", "location", "reported_by", "severity", "potential",
    "person", "injury", "medical", "what_happened", "immediate_action", "equipment",
]


def _now() -> str:
    return datetime.now().strftime(config.TS_FORMAT)


def _clean_type(raw) -> str:
    t = (raw or "").strip().upper()
    if t not in INCIDENT_TYPES:
        raise ValueError(f"Unknown incident type: {raw!r}")
    return t


# ---------------------------------------------------------------------------
# Writing the incident record
# ---------------------------------------------------------------------------

def start_preliminary(conn: sqlite3.Connection, *, type: str, location,
                      reported_by) -> sqlite3.Row:
    """File a minimal incident row the instant a preliminary alert is fired."""
    t = _clean_type(type)
    now = _now()
    cur = conn.execute(
        "INSERT INTO incidents (ts, type, location, reported_by, prelim_sent_at) "
        "VALUES (?, ?, ?, ?, ?);",
        (now, t, (location or None), (reported_by or None), now))
    conn.commit()
    return conn.execute("SELECT * FROM incidents WHERE id = ?;", (cur.lastrowid,)).fetchone()


def finalize(conn: sqlite3.Connection, incident_id: int, **fields) -> sqlite3.Row:
    """Fill in the full details on a row started by a preliminary alert."""
    row = conn.execute("SELECT * FROM incidents WHERE id = ?;", (incident_id,)).fetchone()
    if row is None:
        raise ValueError(f"No incident #{incident_id} to finalize.")
    vals = _validated_details(fields)
    sets = ", ".join(f"{k} = ?" for k in _DETAIL_FIELDS) + ", finalized_at = ?"
    conn.execute(
        f"UPDATE incidents SET {sets} WHERE id = ?;",
        [vals[k] for k in _DETAIL_FIELDS] + [_now(), incident_id])
    conn.commit()
    return conn.execute("SELECT * FROM incidents WHERE id = ?;", (incident_id,)).fetchone()


def record_full(conn: sqlite3.Connection, *, type: str, **fields) -> sqlite3.Row:
    """Insert a complete incident in one go (the no-preliminary-alert path)."""
    t = _clean_type(type)
    vals = _validated_details(fields)
    now = _now()
    cols = ["ts", "type"] + _DETAIL_FIELDS + ["finalized_at"]
    placeholders = ", ".join("?" for _ in cols)
    cur = conn.execute(
        f"INSERT INTO incidents ({', '.join(cols)}) VALUES ({placeholders});",
        [now, t] + [vals[k] for k in _DETAIL_FIELDS] + [now])
    conn.commit()
    return conn.execute("SELECT * FROM incidents WHERE id = ?;", (cur.lastrowid,)).fetchone()


def _validated_details(fields: dict) -> dict:
    vals = {k: (str(fields.get(k)).strip() if fields.get(k) not in (None, "") else None)
            for k in _DETAIL_FIELDS}
    if not vals["reported_by"]:
        raise ValueError("Reported-by (initials) is required.")
    if not vals["what_happened"]:
        raise ValueError("A 'what happened' description is required.")
    return vals


# ---------------------------------------------------------------------------
# Message construction
# ---------------------------------------------------------------------------

def _short_time(ts: str) -> str:
    try:
        return datetime.strptime(ts, config.TS_FORMAT).strftime("%I:%M %p").lstrip("0")
    except (ValueError, TypeError):
        return ts or "—"


def _preliminary_body(incident: sqlite3.Row) -> str:
    tag = "⚠ ACCIDENT" if incident["type"] == "ACCIDENT" else "◇ NEAR MISS"
    loc = incident["location"] or "—"
    by = incident["reported_by"] or "—"
    return (f"{tag} reported — {loc}. Reported by {by} at "
            f"{_short_time(incident['prelim_sent_at'] or incident['ts'])}. "
            f"Details to follow. {cfg.APP_URL}")


def _detailed_body(incident: sqlite3.Row) -> str:
    is_accident = incident["type"] == "ACCIDENT"
    lines = [f"{_TYPE_TAG[incident['type']]} — incident report"]
    lines.append("Location: " + (incident["location"] or "—"))
    when = (incident["occurred_at"] or "").replace("T", " ") or "—"
    lines.append("When: " + when)
    lines.append("Reported by: " + (incident["reported_by"] or "—"))
    if is_accident:
        lines.append("Severity: " + (incident["severity"] or "—"))
        if incident["person"]:
            lines.append("Person: " + incident["person"])
        if incident["injury"]:
            lines.append("Injury: " + incident["injury"])
        lines.append("Medical: " + (incident["medical"] or "—"))
    else:
        lines.append("Potential severity: " + (incident["potential"] or "—"))
    lines.append("What happened: " + (incident["what_happened"] or "—"))
    if incident["immediate_action"]:
        lines.append("Immediate action: " + incident["immediate_action"])
    if incident["equipment"]:
        lines.append("Equipment/product: " + incident["equipment"])
    lines.append("")
    lines.append(cfg.APP_URL)
    return "\n".join(lines)


def _subject(incident: sqlite3.Row, kind: str) -> str:
    label = _TYPE_LABEL[incident["type"]]
    loc = incident["location"] or "—"
    if kind == "PRELIMINARY":
        return f"⚠ {label} reported — {loc} (preliminary)"
    return f"{label} incident report — {loc}"


# ---------------------------------------------------------------------------
# Enqueue -- write outbox rows only (network-free; the worker sends)
# ---------------------------------------------------------------------------

def _leadership_recipients(conn: sqlite3.Connection):
    return conn.execute(
        "SELECT * FROM recipients WHERE active = 1 "
        "AND ((notify_email = 1 AND email IS NOT NULL AND email <> '') "
        "  OR (notify_sms = 1 AND phone IS NOT NULL AND phone <> ''));").fetchall()


def enqueue_incident(conn: sqlite3.Connection, incident: sqlite3.Row, kind: str) -> dict:
    """Write outbox rows for one incident notification. Network-free; instant."""
    kind = kind.upper()
    if kind not in ("PRELIMINARY", "DETAILED"):
        raise ValueError(f"Unknown incident alert kind: {kind!r}")

    body = _preliminary_body(incident) if kind == "PRELIMINARY" else _detailed_body(incident)
    subject = _subject(incident, kind)

    email_count = sms_count = 0
    for r in _leadership_recipients(conn):
        if r["notify_email"] and r["email"]:
            conn.execute(
                """INSERT INTO notification_outbox
                   (incident_id, kind, recipient_id, channel, destination, subject, body)
                   VALUES (?, ?, ?, 'email', ?, ?, ?)""",
                (incident["id"], kind, r["id"], r["email"], subject, body))
            email_count += 1
        if r["notify_sms"] and r["phone"]:
            conn.execute(
                """INSERT INTO notification_outbox
                   (incident_id, kind, recipient_id, channel, destination, body)
                   VALUES (?, ?, ?, 'sms', ?, ?)""",
                (incident["id"], kind, r["id"], r["phone"], body))
            sms_count += 1
    conn.commit()

    return {
        "kind": kind,
        "time": _short_time(_now()),
        "body": body,
        "recipients": {"email": email_count, "sms": sms_count},
    }
