# Claude Code Prompt — Standalone Shop-Floor Accident Notifier (Email-first)

## What I'm building
A small, standalone Windows desktop application for a manufacturing shop floor. Its only job: let anyone on the floor report an accident with one button press, which immediately sends an alert to a short list of managers, then optionally collects and sends a second message with details.

This is a safety-critical tool. Design priorities, in order:
1. The first alert goes out instantly and reliably.
2. The user always sees clearly whether it succeeded or failed — never a silent failure.
3. The app has as few moving parts and external dependencies as possible.

## Why email (and why not SMS, for now)
Research (June 2026) into a **100%-free** notification channel concluded:
- **Free SMS to US phones is effectively impossible.** A2P 10DLC registration is mandatory (no grace period) and the old "free" email-to-SMS carrier gateways (`@vtext.com`, `@txt.att.net`, `@tmomail.net`) have been shut down. Twilio is not free either (per-message + carrier fees + ~$1.15/mo number rental + registration).
- **Email has a genuinely generous free tier.** **Brevo** gives **300 emails/day, forever**, over a standard SMTP relay — enough for a lifetime of accident alerts plus routine self-tests.

So the active channel is **email via Brevo SMTP**. Because Brevo SMTP speaks plain SMTP, the app uses Python's built-in `smtplib` and has **ZERO third-party dependencies** (pure standard library).

The architecture is **channel-aware**: each recipient can carry an email and a phone, and sending iterates over enabled channels. A disabled **SMS channel** placeholder exists as a documented extension point so a future free SMS path (e.g. an Android-phone HTTP gateway such as sms-gate.app — real P2P texts, no 10DLC, $0/msg) can be toggled on later without re-architecting.

## Critical constraints
- **Completely standalone.** Must NOT depend on, import from, connect to, or share a database / config / network service with any other application. (A separate Flask + SQLite bay-tracking system exists — ZERO coupling to it.) Runs entirely locally and only reaches out to Brevo's SMTP relay to send email.
- **Minimal dependencies.** Built-in `tkinter` GUI. No third-party packages at all (`smtplib`, `email`, `ssl`, `csv`, `json`, `configparser`, `threading`, `queue`, `logging`, `datetime` are all stdlib). `requirements.txt` documents that there is nothing to install.
- **No secrets in the repo.** Brevo SMTP key and sender identity live in a gitignored `config.ini`; ship a `config.example`. The recipient roster lives in a gitignored `recipients.csv`, edited through the app.
- Target OS: Windows. Launched from a desktop shortcut via a `.pyw` entry point (no console window).

## Tech
Python 3.x, `tkinter`, standard library only. Email through Brevo SMTP relay (`smtp-relay.brevo.com:587`, STARTTLS, login = SMTP login, password = SMTP key).

## Visual design — Apple aesthetic
Keep the existing Apple-style look and the hand-drawn `tkinter` toolkit (rounded buttons, segmented control, hairline cards, SF/Segoe typography). Light canvas `#f5f5f7`, white cards, hairline borders `#d2d2d7`, near-black text `#1d1d1f`, muted secondary `#6e6e73`. One loud accent — system red `#ff3b30` — reserved exclusively for the **Report Accident** button. System blue `#0071e3` for "Send details", a quiet tinted button for "False alarm", green `#248a3d` for success, orange `#ff9500` for the in-flight "Sending…" state and for self-test reminders. The facelift never changes behaviour or reduces clarity under stress.

## User flow
1. Double-click desktop shortcut → app window opens. **Opening the app is NOT the trigger — pressing the button is.**
2. The window is dominated by one large system-red **"Report Accident"** button.
3. On press, IMMEDIATELY email every recipient the preliminary alert — no typing required. The message auto-includes the station identifier and a timestamp, with a clear subject line.
4. While sending, show "Sending…". Then:
   - **Success:** "Accident alert sent to N of TOTAL managers ✓" (green).
   - **Failure** (some/all fail, SMTP/auth error, or offline): a large red **"Send failed"** message AND every manager's name, email and phone on screen so the user can contact them manually. Never fail silently.
5. After the first alert, the SAME window reveals a short details form (location/bay, nature of injury, person responsive? yes/no/unknown, EMS/911 called? yes/no, reported by). Submitting sends a second email to the same list with the same success/failure feedback.
6. A **"FALSE ALARM / DISREGARD"** button sends a short disregard follow-up, so an accidental press is cheap to undo.

## Manage recipients (easy add/remove)
- A **"Manage recipients"** button opens an in-app editor (a `tkinter` Toplevel).
- Lists every recipient with a **Remove** button, plus an **Add** row (name, email, optional phone).
- Persists to a gitignored **`recipients.csv`** (`name,email,phone` header) with an atomic write (temp file + replace). Changes take effect immediately for the next send.
- The big Report button is disabled with a clear hint whenever the roster has no emailable recipients.

## Biannual self-test (prove it still works before a real emergency)
- Configurable interval (default 182 days ≈ twice a year) in `[selftest]`.
- The app tracks the last successful test in a gitignored `selftest_state.json`.
- On startup, if a test is due (or never run), show a non-blocking amber **"Self-test due"** banner with a **Run self-test now** button.
- A **Run self-test** action is always available from the footer; it shows the last-test date.
- A self-test sends a clearly-marked `[TEST]` email (its own template) to either the whole roster or a single configured test address, logs it, and on success updates the last-test date and clears the banner.
- (A true desktop app can't run a background cron; document an optional Windows Task Scheduler recipe in the README for those who want fully automatic testing.)

## Reliability requirements
- Send to each recipient INDEPENDENTLY so one bad address can't block the others; track and report per-recipient results (aggregate "N of total" plus a list of any failures).
- Open one SMTP connection per send batch with a sensible timeout; run sends on a background thread and hand results back to the tkinter main loop via a queue (tkinter is not thread-safe). A hung network must never freeze the UI.
- Keep bodies short, plain text, UPPERCASE where it adds urgency; clear subject lines.
- Log every action — button press, each send attempt, success/failure, false alarm, self-test — to a local timestamped log file. Local file only; NO database.
- Handle being launched offline: the press still attempts to send, and on failure the fallback contact list is shown on screen.

## Config file (gitignored)
- `[email]` — Brevo SMTP host/port, SMTP login, SMTP key, from-email (a verified sender), from-name.
- `[sms]` — `enabled = false` plus commented gateway settings (documented future channel).
- `[location]` — station identifier string for this PC.
- `[selftest]` — `interval_days` and `test_recipient` (`all` or a single address).
- `[templates]` — subject + body for preliminary, details, false_alarm, and selftest, so wording is editable without touching code.

## Deliverables
- The Python app, well-commented, standard library only.
- `requirements.txt` documenting that there is nothing to `pip install`.
- `config.example` showing every key with dummy values.
- `.gitignore` excluding `config.ini`, `recipients.csv`, `selftest_state.json`, and the log.
- A `README` covering: Brevo signup + sender verification + SMTP key, filling in config, adding managers in-app, sending a first self-test, **email deliverability** (whitelist the sender, enable phone push, set up SPF/DKIM to avoid the spam folder — the modern equivalent of a "silent failure"), the desktop shortcut, and an optional Task Scheduler recipe for the biannual test.
- A short production-readiness checklist ("what's needed to get to 100% functional").

## Placeholders for me to fill
Leave clearly-marked placeholders for: Brevo SMTP login/key, the sender email/name, the manager roster, the location identifier, and exact message wording. Do NOT invent real values.
