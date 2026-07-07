# Accident Report — standalone EHS incident + leadership-alert app

A self-contained web app for reporting workplace **accidents** and **near
misses** and instantly notifying leadership by **email and/or text**. It is
lifted out of the Bay Tracking system so it can run **completely independently**:
if the bay tracker is ever down, incident reporting and alerts still work.

It is intentionally the accident-notification feature *and nothing else* — its
own database, its own config, its own port. Drop this folder into a repo, run it,
and it works.

> **Why this exists:** a totally separate copy of the accident-report function,
> for A/B testing / proposing to leadership, and for resilience (a second,
> independent path that survives if the main system goes down).

---

## What it does

- **Choose what happened** — Accident or Near miss. The choice *locks* once
  picked, so an accident can't be double-reported.
- **Accident in progress?** Fire an immediate **preliminary alert** to leadership
  *before* filling the form ("an accident occurred at Bay 3, details to follow").
- **Submit the full report** — files it to the EHS log and sends the **detailed**
  alert to everyone on the leadership list.
- **Reliable by design** — reporting an incident never touches the network. It
  writes to a local SQLite log and an **outbox**; a background worker sends the
  alerts and retries with backoff. A wifi drop the moment of an accident never
  loses an alert.

## The pieces

```
app.py                     the Flask app (app:app)
init_db.py                 create the DB + schema, sync the recipients list
requirements.txt           exact-pinned dependencies
recipients.sample.json     template for your leadership list (see below)
accidentreport/            the application package
  config.py                where the data lives (ACCIDENTREPORT_DATA)
  db.py                    SQLite connection + schema (incidents, recipients, outbox)
  incidents.py            the report + leadership-alert enqueue + message text
  notify.py               send adapters (Postmark / Twilio) + retrying worker
  notify_config.py        secrets/settings (env or DATA_DIR/notify.env)
templates/                 base.html + incident.html
static/                    app.css, common.js, incident.js
CLAUDE_CODE_PROMPT.md      prompt to add the Windows deployment layer (see below)
```

The data (the SQLite database) lives **outside this folder**, in
`ACCIDENTREPORT_DATA` (default `C:\AccidentReportData`), so updating the code can
never touch the incident log. **Do not** point it at a OneDrive/Dropbox-synced
folder — cloud sync corrupts live SQLite files.

---

## Run it now (any OS with Python 3)

```bash
python -m venv venv
venv/Scripts/pip install -r requirements.txt      # Windows
# source venv/bin/activate && pip install -r requirements.txt   # macOS/Linux
python init_db.py
python -m waitress --listen=0.0.0.0:5000 app:app  # production server
# or, for a quick dev run:  python app.py
```

Open **http://localhost:5000/incident**.

## Configure the leadership list

Alerts go to everyone in the `recipients` table. The easy way to manage it: put
a `recipients.json` in your **data folder** (`ACCIDENTREPORT_DATA`) and it is
synced into the database on every startup / `init_db.py`. Start from the sample:

```bash
copy recipients.sample.json %ACCIDENTREPORT_DATA%\recipients.json   # Windows
# then edit it, and re-run init_db.py (or restart the app)
```

Each entry: `name`, `email`, `phone` (E.164, e.g. `+14145551234`),
`notify_email` (true/false), `notify_sms` (true/false).

## Configure sending (secrets)

Set these as environment variables (best: in the Windows service definition), or
put them in `ACCIDENTREPORT_DATA\notify.env` (loaded automatically):

```
POSTMARK_TOKEN=xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
POSTMARK_FROM=ehs@yourcompany.com          # a Postmark-verified sender
APP_URL=http://10.0.0.9:5000/incident      # link included in every alert
# SMS (fill in once your A2P 10DLC registration is live):
# TWILIO_SID=ACxxxxxxxx
# TWILIO_AUTH_TOKEN=xxxxxxxx
# TWILIO_FROM=+1XXXXXXXXXX
```

Until a channel is configured, its queued alerts wait as `pending` (they are
**not** dropped) and flow the moment you add the credentials. Email has no
carrier-registration dependency, so start there; add SMS when Twilio is ready.

---

## Windows deployment (service + desktop shortcut + offline / no-admin install)

A one-click installer that drops a **desktop shortcut** (white first-aid tile
with a red cross), supports an **offline, no-admin install**, and can optionally
register an **auto-start service**. Default service port is **5055** (not 5000,
so it can coexist with the Bay Tracker on the same PC).

The scripts:

```
setup.ps1          one-time installer (venv, deps, ACCIDENTREPORT_DATA, DB, shortcut)
boot.ps1           what the desktop shortcut runs: start the app, open the form
start.ps1          foreground launch by hand (port check, data-dir resolve)
make_shortcut.ps1  creates the "Start Accident Report" desktop shortcut
assets/            accident-report.ico (+ make_icon.py to regenerate it)
wheelhouse/        vendored wheels for the offline install (see its README.txt)
tools/             where to drop nssm.exe for the service (see its README.txt)
```

### Install

```powershell
# No-admin foreground install (sets ACCIDENTREPORT_DATA at USER scope):
powershell -ExecutionPolicy Bypass -File .\setup.ps1

# Air-gapped / offline install (installs from .\wheelhouse, no internet):
powershell -ExecutionPolicy Bypass -File .\setup.ps1 -Offline

# Full install with auto-start service + firewall (run elevated; needs tools\nssm.exe):
powershell -ExecutionPolicy Bypass -File .\setup.ps1 -InstallService -OpenFirewall
```

Every path ends by creating the **"Start Accident Report"** desktop shortcut, so
the shortcut is always added automatically. Double-click it to launch the app; it
opens the incident form in a **normal browser window** (default browser, ordinary
size — deliberately not full-screen or kiosk mode, since the form is small).

- **Offline:** on a connected PC whose Python minor version matches the target,
  run `py -3 -m pip download -r requirements.txt -d wheelhouse` first, then copy
  the folder over. `setup.ps1` also falls back to offline automatically if PyPI is
  unreachable, and fails fast with an actionable message if the wheelhouse's
  compiled wheels don't match the target's Python (cp3XX ABI check).
- **Service:** vendor `tools\nssm.exe` (see `tools\README.txt`) and run elevated.
  Without it, the no-admin foreground install still works fully via the shortcut.

> The original design brief for this layer is in
> **[CLAUDE_CODE_PROMPT.md](CLAUDE_CODE_PROMPT.md)**.
