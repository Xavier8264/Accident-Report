# Claude Code Prompt — Standalone Shop-Floor Accident Notifier

## What I'm building
A small, standalone Windows desktop application for a manufacturing shop floor. Its only job: let anyone on the floor report an accident with one button press, which immediately sends SMS alerts via Twilio to a short list of managers, then optionally collects and sends a second message with details.

This is a safety-critical tool. Design priorities, in order:
1. The first alert goes out instantly and reliably.
2. The user always sees clearly whether it succeeded or failed — never a silent failure.
3. The app has as few moving parts and external dependencies as possible.

## Critical constraints
- **Completely standalone.** This must NOT depend on, import from, connect to, or share a database / config / network service with any other application. (I run a separate Flask + SQLite bay-tracking system — this tool must have ZERO coupling to it.) It runs entirely locally and only reaches out to Twilio's API.
- **Minimal dependencies.** Use Python's built-in `tkinter` for the GUI. The only third-party dependency should be `twilio`. Pin versions in `requirements.txt`.
- **No secrets in the repo.** Twilio credentials and the recipient list live in a separate config file (e.g. `config.ini`) that is gitignored. Ship a `config.example` template instead.
- Target OS: Windows. Launched from a desktop shortcut.

## Tech
Python 3.x, `tkinter`, the `twilio` SDK.

## User flow
1. User double-clicks a desktop shortcut → app window opens.
2. The window is dominated by one large, unmistakable red-cross **"REPORT ACCIDENT"** button. **Opening the app is NOT the trigger — pressing this button is.** (Prevents an accidental double-click on the desktop icon from firing a real alert.)
3. On press, IMMEDIATELY send the preliminary SMS to every recipient — no typing required first. The message auto-includes a location/station identifier and a timestamp. Example template:
   `ACCIDENT REPORTED at {location} at {time}. Respond immediately. Details may follow - do not wait.`
4. While sending, show "Sending…". Then:
   - **Success:** clear confirmation, e.g. "Sent to {n} of {total} managers ✓".
   - **Failure** (some/all recipients fail, or no connectivity): show a large red **"TEXT FAILED"** message AND display every manager's name and phone number on screen so the user can call manually. Never fail silently.
5. After the preliminary send, the SAME window reveals a short details form. Keep it minimal — every field is friction in an emergency. Suggested fields:
   - Location / bay
   - Nature of injury
   - Is the person responsive? (yes / no / unknown)
   - Has EMS / 911 been called? (yes / no)
   - Reported by
6. User submits → compose a second SMS from a template with the fields filled in → send to the same list → show the same success/failure confirmation.
7. Provide a **"FALSE ALARM / DISREGARD"** button that sends a short follow-up to the list, e.g. `DISREGARD - false alarm from {location} at {time}.`, with confirmation shown. Makes an accidental press cheap to undo.

## Reliability requirements
- Send to each recipient independently so one bad/unreachable number can't block the others; track and report per-recipient results (at minimum an aggregate "n of total" with a list of any failures).
- Put a sensible timeout on Twilio calls so a hung network can't freeze the UI. Run sends on a background thread and update the UI with the result.
- Keep SMS bodies short and plain text. Avoid emoji or special characters that may not render on all phones — use plain uppercase like "ACCIDENT REPORTED".
- Log every action — button press, each send attempt, success/failure, false-alarm — to a local timestamped log file (plain text or CSV) for incident records. Local file only; NO database.
- Handle being launched while offline: the press still attempts to send, and on failure the fallback phone numbers are shown on screen.

## Config file (gitignored)
- Twilio Account SID, Auth Token, from-number.
- Recipient list: name + phone for each manager. (This list is intentionally separate from any other notification list.)
- Location/station identifier string for this PC.
- The three message templates (preliminary, details, false-alarm), so wording can be edited without touching code.

## Deliverables
- The Python app, well-commented.
- `requirements.txt` with pinned versions.
- `config.example` showing every needed key with dummy values.
- `.gitignore` excluding the real config and the log file.
- A short `README` covering: installing dependencies, filling in config, and creating the Windows desktop shortcut (launch via a `.pyw` entry point so no console window appears). Include a note that this PC should ideally be on wired ethernet, since SMS delivery depends on the internet connection.

## Placeholders for me to fill
Leave clearly-marked placeholders for: Twilio credentials, the manager recipient list, the location identifier, and the exact message wording. Do NOT invent real values.
