"""
app.py -- the standalone Accident Report Flask app, exposed as ``app:app``.

Thin glue, same shape as the Bay Tracker it came from:
  * serves the "Report an incident" page,
  * exposes the two JSON endpoints it posts to (preliminary + submit),
  * answers /healthz so a deploy/health-check can confirm it's up,
  * starts the background outbox worker that actually sends the alerts.

Startup is self-sufficient: it creates the data folder + database + schema if
missing (all idempotent, non-destructive), then syncs the recipients list from
DATA_DIR/recipients.json if that file exists.
"""

from flask import Flask, jsonify, redirect, render_template, request, url_for

from accidentreport import (__version__, config, db, incidents, notify)


def create_app() -> Flask:
    config.ensure_data_dirs()
    _conn = db.connect()
    try:
        db.create_schema(_conn)
        synced = db.sync_recipients_from_json(_conn)
    finally:
        _conn.close()
    print(f"[accidentreport] v{__version__}  data folder: {config.DATA_DIR}  "
          f"database: {config.DB_PATH}"
          + (f"  recipients synced: {synced}" if synced >= 0 else ""), flush=True)

    app = Flask(__name__)
    app.secret_key = config.get_secret_key()
    app.config["JSON_SORT_KEYS"] = False

    # ---- pages ----
    @app.route("/")
    def index():
        return redirect(url_for("incident"))

    @app.route("/incident")
    def incident():
        return render_template(
            "incident.html",
            version=__version__,
            locations=incidents.LOCATIONS,
            roster=[],  # standalone has no roster; the initials field is free-text
            severities=incidents.SEVERITIES,
            medicals=incidents.MEDICALS,
            potentials=incidents.POTENTIALS)

    @app.route("/healthz")
    def healthz():
        try:
            db.connect().execute("SELECT 1;").fetchone()
        except Exception as exc:  # pragma: no cover - defensive
            return jsonify({"status": "error", "error": str(exc)}), 500
        return jsonify({"status": "ok", "version": __version__})

    # ---- incident API (public; network-free -- the worker sends) ----
    @app.route("/api/incident/prelim", methods=["POST"])
    def api_incident_prelim():
        conn = _get_conn()
        p = request.get_json(force=True, silent=True) or {}
        try:
            inc = incidents.start_preliminary(
                conn, type=p.get("type"),
                location=p.get("location"), reported_by=p.get("by"))
            echo = incidents.enqueue_incident(conn, inc, "PRELIMINARY")
        except ValueError as e:
            return jsonify({"ok": False, "error": str(e)}), 400
        finally:
            conn.close()
        return jsonify({"ok": True, "incident_id": inc["id"], "sent": echo})

    @app.route("/api/incident/submit", methods=["POST"])
    def api_incident_submit():
        conn = _get_conn()
        p = request.get_json(force=True, silent=True) or {}
        fields = dict(
            occurred_at=p.get("when"), location=p.get("loc"),
            reported_by=p.get("by"), severity=p.get("severity"),
            potential=p.get("potential"), person=p.get("person"),
            injury=p.get("injury"), medical=p.get("medical"),
            what_happened=p.get("what"), immediate_action=p.get("action"),
            equipment=p.get("equip"))
        try:
            inc_id = p.get("incident_id")
            if inc_id:
                inc = incidents.finalize(conn, int(inc_id), **fields)
            else:
                inc = incidents.record_full(conn, type=p.get("type"), **fields)
            echo = incidents.enqueue_incident(conn, inc, "DETAILED")
        except (ValueError, TypeError) as e:
            return jsonify({"ok": False, "error": str(e)}), 400
        finally:
            conn.close()
        return jsonify({"ok": True, "incident_id": inc["id"], "sent": echo})

    # Background worker: send queued alerts + retry with backoff.
    notify.start_outbox_worker()
    return app


def _get_conn():
    """A fresh short-lived connection per request (SQLite connections can't cross
    threads and waitress is multi-threaded)."""
    return db.connect()


app = create_app()


if __name__ == "__main__":
    # Local development only. Production uses waitress (see README / setup.ps1).
    app.run(host="0.0.0.0", port=5000, threaded=True, debug=False)
