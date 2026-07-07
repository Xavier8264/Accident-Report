# Prompt for Claude Code — add the Windows deployment layer to the standalone Accident Report app

Copy everything in the `====` block below and give it to **Claude Code**, run
**from inside the `accident-report-standalone/` folder**. The goal: turn this
working app into something a non-technical person installs with one double-click
— including on a locked-down PC where they have **no admin rights** and **no
internet** — with a **desktop shortcut created automatically when the service is
installed**.

The proven originals to copy from live in the parent Bay Tracking repo
(`setup.ps1`, `boot.ps1`, `start.ps1`, `make_shortcut.ps1`, `update.ps1`,
`tools/`, `wheelhouse/`, `assets/`). If this folder was moved into a different
repo and those aren't reachable, tell me and I'll paste them in.

---

```
You are working in the `accident-report-standalone/` folder — a self-contained
Flask app (`app:app`, served with waitress) that reports EHS accidents / near
misses and alerts leadership by email/SMS. Its data lives OUTSIDE the repo in the
ACCIDENTREPORT_DATA environment variable (default C:\AccidentReportData); the DB
file must never be inside the repo or a OneDrive/Dropbox-synced folder.

This app was extracted from the Bay Tracking system, which already has a proven,
battle-tested Windows install story. Your job is to port that install story to
this app — DO NOT reinvent it. Read these files in the parent Bay Tracking repo
and mirror them exactly, changing only what must change for this app:

  setup.ps1          -> the one-time installer (venv, deps, env var, DB init,
                        optional firewall/service/backup, desktop shortcuts)
  boot.ps1           -> the "Start" desktop button (start service if installed,
                        else foreground)
  start.ps1          -> foreground launch by hand (port check, data-dir resolve)
  make_shortcut.ps1  -> creates the desktop shortcuts
  tools/README.txt   -> how nssm.exe is vendored
  wheelhouse/        -> vendored wheels for offline install

WHAT TO CHANGE when porting (this app vs. the Bay Tracker):
  - Environment variable: ACCIDENTREPORT_DATA  (not BAYTRACKER_DATA)
  - Default data dir:      C:\AccidentReportData
  - Default service name:  AccidentReport       (not BayTracker)
  - Default port:          5055  (deliberately NOT 5000 — this may run on the
                           same PC as the Bay Tracker as an independent path)
  - WSGI target:           app:app  (unchanged — this app also exposes app:app)
  - Import check:          `import waitress, flask, requests`  (this app has no
                           openpyxl)
  - Health check URL:      http://localhost:<port>/healthz  (this app has it)
  - The "point devices at" URLs at the end: just the one page,
                           http://<ip>:<port>/incident
  - Drop anything Bay-Tracker-specific that doesn't apply here (the GitHub
    `update_latest.ps1` release flow, the demo-data mode, the divisions/PIN
    copy). Keep a simple `update.ps1`/`start.ps1` if useful, but the shortcut
    set can be just "Start Accident Report" (+ optional "Open Report" .url).

DELIVERABLES (create these in this folder):

1) setup.ps1 — idempotent one-time installer. Same structure and flags as the
   Bay Tracker's, adapted per above. It MUST:
     - Find Python 3, create a repo-local venv, install pinned deps from
       requirements.txt.
     - Prove the install (`& $venvPy -c "import waitress, flask, requests"`),
       aborting with an actionable message if imports fail — never let a partial
       install reach "Setup complete".
     - Set ACCIDENTREPORT_DATA at **Machine** scope if elevated, else fall back
       to **User** scope (this is the no-admin path — copy the try/catch the Bay
       Tracker uses). Create the data folder. Warn if it looks cloud-synced.
     - Run `python init_db.py` (non-destructive; also syncs recipients.json).
     - Optional `-OpenFirewall` / `-InstallService` (both need admin; degrade
       gracefully with a clear message if not elevated or nssm.exe is missing).
     - **Always create the desktop shortcut(s) at the end by calling
       make_shortcut.ps1** — this is the "shortcut is added automatically when
       the service is installed" requirement. Creating shortcuts needs NO admin.
     - Support **-Offline** exactly like the Bay Tracker: install from the
       vendored .\wheelhouse with `pip install --no-index --find-links wheelhouse`,
       auto-enable -Offline when PyPI is unreachable over HTTPS (a HEAD to
       https://pypi.org/simple/, NOT an ICMP ping — corporate networks block
       ping but allow HTTPS), and keep the Python-version/ABI guard that fails
       fast with an actionable message if the wheelhouse's compiled wheels don't
       match the venv's Python (cp3XX tag check).

2) make_shortcut.ps1 — creates a "Start Accident Report" desktop shortcut
   pointing at boot.ps1 (via powershell.exe -ExecutionPolicy Bypass -File …),
   with WorkingDirectory = this repo folder, and NO admin required (so clicking
   it never triggers UAC). Add an optional `-OpenReport` switch that also drops
   an "Accident Report.url" internet shortcut to http://localhost:<port>/incident.
   Use assets\*.ico if present, else fall back to powershell.exe's icon (mirror
   the Bay Tracker's Resolve-Icon fallback).

3) boot.ps1 — the "Start Accident Report" button: if the AccidentReport service
   exists, start it (nssm if vendored, else Start-Service) and health-check
   http://localhost:<port>/healthz; otherwise hand off to start.ps1 (foreground).
   No admin needed to start an already-installed service. Mirror the Bay
   Tracker's boot.ps1.

4) start.ps1 — foreground launch by hand: run from THIS repo with THIS venv,
   resolve the data dir (param > ACCIDENTREPORT_DATA (Process/User/Machine) >
   default), refuse cloud-synced folders, check the port is free (name the
   holding process; `-Force` to take it over), then
   `& $venvPy -m waitress --listen=0.0.0.0:<port> --threads=<n> app:app`.

5) tools\README.txt — where to drop nssm.exe (https://nssm.cc) for -InstallService.

6) Update this folder's README.md "Windows deployment" section to document the
   real commands once the scripts exist:
     - Basic no-admin foreground install:
         powershell -ExecutionPolicy Bypass -File .\setup.ps1
         (then double-click the "Start Accident Report" desktop icon)
     - Air-gapped (offline) install:
         powershell -ExecutionPolicy Bypass -File .\setup.ps1 -Offline
     - Full install with auto-start service (elevated):
         powershell -ExecutionPolicy Bypass -File .\setup.ps1 -InstallService -OpenFirewall

GOTCHAS to carry over verbatim from the Bay Tracker (they are load-bearing):
  - NSSM prints progress AND errors on stderr; under ErrorActionPreference=Stop a
    redirected native-stderr line becomes a terminating NativeCommandError. Relax
    to 'Continue' around the nssm calls and only pre-clean an existing service
    (see setup.ps1's $eap dance).
  - Set the service env with `nssm set <svc> AppEnvironmentExtra
    "ACCIDENTREPORT_DATA=<dir>"` so it finds the data folder as a service.
  - Run exactly ONE process / ONE outbox worker. waitress is a single process
    here — keep it that way (the outbox's status='sending' claim is the only
    double-send guard).
  - Don't set a hop-by-hop `Connection` header anywhere (PEP 3333 / waitress).
  - `python-dotenv` is optional at runtime (DATA_DIR/notify.env); don't make the
    scripts depend on it beyond `pip install -r requirements.txt`.

VERIFY before you finish (actually run these; don't just assert):
  a) No-admin path: in a NON-elevated PowerShell, run `.\setup.ps1`. Confirm it
     sets ACCIDENTREPORT_DATA at USER scope, creates the DB, creates the "Start
     Accident Report" desktop shortcut, and prints the /incident URL. Click-start
     via boot.ps1 (foreground) and curl http://localhost:5055/healthz -> 200.
  b) Offline path: temporarily rename/hide the wheelhouse-vs-real check by running
     `.\setup.ps1 -Offline` with wheels present and confirm it installs with
     `--no-index`; with a Python-version mismatch it must fail fast with the
     actionable cp3XX message rather than installing nothing.
  c) Service path (elevated, only if nssm.exe is vendored): `.\setup.ps1
     -InstallService` installs + starts the AccidentReport service, the desktop
     shortcut exists, healthz is 200, and the service survives a simulated
     restart (nssm restart).
  d) End-to-end: POST /api/incident/prelim then /api/incident/submit and confirm
     rows land in the incidents table + notification_outbox (status pending until
     Postmark/Twilio creds are set). Do NOT require real sending to pass.

Keep the scripts heavily commented in the same voice as the Bay Tracker's, so a
maintainer who knows that repo feels at home. When done, print a short summary of
each file you created and the exact install commands for the three scenarios
(no-admin foreground, offline, full service).
```

---

## Notes for whoever runs this prompt

- **Vendor the wheels first** (on a connected machine, matching the target PC's
  Python version) so the offline install has something to install from:
  `py -3 -m pip download -r requirements.txt -d wheelhouse`
- **Vendor `tools\nssm.exe`** from <https://nssm.cc> if you want the auto-start
  service option. Without it, the no-admin **foreground** install still works
  fully (desktop shortcut + `boot.ps1`), it just won't auto-start on reboot.
- The desktop-shortcut-on-install requirement is satisfied because `setup.ps1`
  calls `make_shortcut.ps1` at the end of **every** install (service or not),
  and creating a shortcut needs no admin rights.
