# Shop-Floor Accident Notifier

A small, **standalone** Windows desktop app for a manufacturing shop floor.
One big button sends an SMS accident alert to a short list of managers via
Twilio, then optionally lets the user send a second message with details.

It is deliberately self-contained:

- **Zero coupling** to any other application, database, or network service. It
  runs entirely on this PC and only reaches out to Twilio's API to send SMS.
- **Minimal dependencies.** The GUI is Python's built-in `tkinter`. The only
  third-party package is `twilio`.
- **No secrets in the repo.** Credentials and the manager list live in
  `config.ini`, which is gitignored. A `config.example` template is provided.

---

## What it does

1. Double-click the desktop shortcut → the app window opens. **Opening the app
   does NOT send anything** — only pressing the button does.
2. The window is dominated by one large red **REPORT ACCIDENT** button.
3. On press it **immediately** texts every manager a preliminary alert that
   includes this station's location and the current time. No typing required.
4. While sending it shows `Sending…`, then:
   - **Success:** `Accident alert sent to N of TOTAL managers ✓` (green).
   - **Failure:** a large red **TEXT FAILED** message **and every manager's
     name and phone number on screen** so the user can call manually. It never
     fails silently.
5. After the first alert, a short **details form** appears (location, nature of
   injury, person responsive?, EMS/911 called?, reported by). Submitting sends
   a second SMS to the same list with the same success/failure feedback.
6. A **FALSE ALARM / DISREGARD** button sends a short "disregard" follow-up, so
   an accidental press is cheap to undo.

Every action — button presses, each per-recipient send attempt, success/
failure, and false alarms — is written to a local timestamped log file
(`accident_notifier.log`). **Local file only; no database.**

---

## 1. Install dependencies

Install [Python 3](https://www.python.org/downloads/) for Windows (during
install, tick **"Add Python to PATH"**). Then, in this folder:

```powershell
pip install -r requirements.txt
```

> If `pip install twilio==<pinned>` reports that the version is unavailable,
> install the latest with `pip install twilio` and update the pin in
> `requirements.txt` to match the version you installed (`pip show twilio`).

---

## 2. Fill in the configuration

1. Copy `config.example` to `config.ini` (same folder).
2. Open `config.ini` and replace every placeholder:
   - **[twilio]** — your Account SID, Auth Token, and the Twilio "from" number
     (E.164 format, e.g. `+15550000000`). Find these in the
     [Twilio Console](https://console.twilio.com).
   - **[location]** — a clear identifier for **this** PC/station, e.g.
     `Welding Bay 3`. It is included in every alert.
   - **[recipients]** — one line per manager: `<label> = <Name>, <+phone>`.
     Phone numbers must be in E.164 format (`+1...`).
   - **[templates]** — the exact wording of the three messages. Edit freely.

`config.ini` is gitignored and holds secrets — **never commit it.**

### Test it first

Before relying on it, do a test press with **your own number** in the
recipient list to confirm a real text arrives. Twilio trial accounts can only
send to **verified** numbers and prepend a trial banner — verify each manager's
number in the Twilio Console, or upgrade the account, before going live.

---

## 3. Run it

For development / to see errors in a console:

```powershell
python accident_notifier.py
```

For normal use, launch `accident_notifier.pyw` — it runs with `pythonw.exe`,
so **no console window appears**.

---

## 4. Create the Windows desktop shortcut

1. In File Explorer, right-click **`accident_notifier.pyw`** →
   **Show more options** → **Send to** → **Desktop (create shortcut)**.
2. (Recommended) Right-click the new desktop shortcut → **Properties** and
   confirm **Target** points at `accident_notifier.pyw` and **Start in** is
   this folder. You can also set a recognizable **Change Icon…** here.
3. (Optional) If `.pyw` files don't already open with `pythonw.exe`, set the
   Target explicitly, e.g.:
   `"C:\Path\to\pythonw.exe" "C:\Users\you\Accident Report\accident_notifier.pyw"`

Double-clicking the shortcut now opens the app with no console window. Remember:
opening it sends nothing — an alert is sent only when the button is pressed.

---

## Reliability notes

- Each recipient is texted **independently**, so one bad or unreachable number
  cannot block the others; results are reported per recipient.
- Twilio calls have a **timeout** and run on a **background thread**, so a hung
  network can never freeze the UI.
- If a send fails (including when the PC is **offline**), the alert is still
  attempted and the manager phone numbers are shown on screen as a fallback.
- **Keep this PC on wired Ethernet if possible.** SMS delivery depends on the
  internet connection, and wired is more reliable than Wi-Fi for a safety tool.

## Files

| File | Purpose |
|------|---------|
| `accident_notifier.py` | The application (all logic, well-commented). |
| `accident_notifier.pyw` | No-console launcher for the desktop shortcut. |
| `requirements.txt` | Pinned dependency (`twilio`). |
| `config.example` | Template config with dummy values. |
| `config.ini` | **Your real config (gitignored). You create this.** |
| `accident_notifier.log` | Local incident log (gitignored, auto-created). |
| `.gitignore` | Excludes the real config and the log. |
