"""
Accident Report -- a standalone EHS accident / near-miss reporting app.

Extracted from the Bay Tracking system so it can run completely independently:
if the bay tracker is ever down, incident reporting + leadership notifications
still work. Same reliability design (append-only log + outbox + retrying worker),
just the accident-notification feature and nothing else.

    config.py        -- where the data folder / database live (ACCIDENTREPORT_DATA)
    db.py            -- SQLite connection + schema (incidents, recipients, outbox)
    incidents.py     -- the report itself + leadership-alert enqueue
    notify.py        -- send adapters (Postmark / Twilio) + the retrying worker
    notify_config.py -- secrets/settings (env or DATA_DIR/notify.env)

The Flask app object is created in the top-level app.py as `app:app`.
"""

__version__ = "2.1.0"
