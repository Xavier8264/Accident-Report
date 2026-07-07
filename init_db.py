"""
init_db.py -- create the database + schema and sync the recipients list.

Idempotent and non-destructive: safe to run against an existing, populated
database. setup.ps1 runs this; you can also run it by hand:

    python init_db.py
"""

from accidentreport import config, db


def main() -> None:
    config.ensure_data_dirs()
    conn = db.connect()
    try:
        db.create_schema(conn)
        synced = db.sync_recipients_from_json(conn)
    finally:
        conn.close()
    print(f"[accidentreport] database ready at {config.DB_PATH}")
    if synced >= 0:
        print(f"[accidentreport] recipients synced from {config.RECIPIENTS_JSON}: {synced}")
    else:
        print(f"[accidentreport] no recipients.json at {config.RECIPIENTS_JSON} "
              "(add one, or insert rows into the recipients table, to receive alerts)")


if __name__ == "__main__":
    main()
