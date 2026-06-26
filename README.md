# Shop-Floor Accident Notifier

A small, **standalone** Windows desktop app for a manufacturing shop floor.
One big button sends an **email** accident alert to a short list of managers via
**Brevo** (free SMTP relay), then optionally lets the user send a second message
with details.

It is deliberately self-contained:

- **Zero coupling** to any other application, database, or network service. It
  runs entirely on this PC and only reaches out to Brevo's SMTP relay to send
  email.
- **Zero third-party dependencies.** The whole tool is the Python standard
  library — `tkinter` for the GUI, `smtplib` for email. **Nothing to
  `pip install`.**
- **No secrets in the repo.** The Brevo SMTP key and sender identity live in
  `config.ini` (gitignored). The manager roster lives in `recipients.csv`
  (gitignored) and is edited inside the app.

> **Why email, not text?** Free SMS to US phones is no longer realistic: A2P
> 10DLC registration is mandatory and the old free email-to-SMS carrier gateways
> have been shut down (AT&T, T-Mobile, and Verizon). Email has a genuinely
> generous free tier — Brevo gives **300 emails/day, forever** — so it is the
> active channel. The app is built channel-aware: a free SMS path (e.g. an
> Android-phone gateway) can be added later by implementing `SmsChannel` and
> flipping `[sms] enabled` to `true`.

---

## What it does

1. Double-click the desktop shortcut → the app window opens. **Opening the app
   does NOT send anything** — only pressing the button does.
2. The window is dominated by one large red **REPORT ACCIDENT** button.
3. On press it **immediately** emails every manager a preliminary alert that
   includes this station's location and the current time. No typing required.
4. While sending it shows `Sending…`, then:
   - **Success:** `Accident alert sent to N of TOTAL managers ✓` (green).
   - **Failure:** a large red **Send failed** message **and every manager's
     name, email and phone on screen** so the user can reach them manually. It
     never fails silently.
5. After the first alert, a short **details form** appears (location, nature of
   injury, person responsive?, EMS/911 called?, reported by). Submitting sends
   a second email to the same list with the same success/failure feedback.
6. A **FALSE ALARM / DISREGARD** button sends a short "disregard" follow-up, so
   an accidental press is cheap to undo.

Every action — button presses, each per-recipient send attempt, success/
failure, false alarms, and self-tests — is written to a local timestamped log
file (`accident_notifier.log`). **Local file only; no database.**

---

## 1. Install Python (no packages needed)

Install [Python 3](https://www.python.org/downloads/) for Windows (during
install, tick **"Add Python to PATH"**). That's it — there are **no third-party
dependencies to install**. (`requirements.txt` is intentionally empty.)

---

## 2. Create a free Brevo account and get SMTP details

1. Sign up at **[brevo.com](https://www.brevo.com)** (the free plan gives
   **300 emails/day, forever** — no credit card).
2. **Verify a sender:** profile → *Senders, Domains & Dedicated IPs* →
   *Senders* → **Add a sender**. Use the address alerts should come **from**
   (e.g. `alerts@your-shop.com`) and click the confirmation email Brevo sends.
3. **Get SMTP credentials:** *Transactional* → *Settings* → *SMTP & API* →
   **SMTP**. Note your **SMTP login** (an email shown there) and click
   **Generate a new SMTP key**. Copy the key now — you can't see it again.

---

## 3. Fill in the configuration

1. Copy `config.example` to `config.ini` (same folder).
2. Open `config.ini` and replace every placeholder:
   - **[email]** — `smtp_login`, `smtp_key`, and `from_email` (the verified
     sender). Leave `smtp_host`/`smtp_port` as `smtp-relay.brevo.com` / `587`.
   - **[location]** — a clear identifier for **this** PC/station, e.g.
     `Welding Bay 3`. It is included in every alert.
   - **[selftest]** — how often to test (`interval_days`, default 182 ≈ twice a
     year) and who the test goes to (`all`, or a single address).
   - **[templates]** — the subject + body of each message. Edit freely.

`config.ini` is gitignored and holds secrets — **never commit it.**

---

## 4. Add your managers (in the app)

Run the app (step 6), click **Manage recipients**, and add each manager's
**name** and **email** (phone is optional, reserved for future SMS). Use
**Remove** to take someone off the list. Changes save instantly to
`recipients.csv` and apply to the next alert. The big red button stays disabled
until at least one emailable recipient exists.

---

## 5. Email deliverability — read this (it's the new "silent failure")

An alert that lands in a **spam folder** is as bad as one that never sends. To
keep alerts in the inbox:

- **Send a self-test first** (footer → *Run self-test*, or the **Self-test due**
  banner). Confirm it arrives; the first time, **check spam** and mark it
  *Not spam* / add the sender to contacts on each manager's phone.
- Ask managers to **enable notifications** for that mailbox so an email pings
  their phone like a text.
- **Best deliverability:** if your `from_email` uses your own domain,
  authenticate it in Brevo (*Domains* → add domain → add the **SPF/DKIM** DNS
  records). This is the single biggest factor in not getting filtered.

---

## 6. Run it

For development / to see errors in a console:

```powershell
python accident_notifier.py
```

For normal use, launch `accident_notifier.pyw` — it runs with `pythonw.exe`, so
**no console window appears**.

---

## 7. Create the Windows desktop shortcut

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

## Biannual self-test

The app proves it still works **before** a real emergency:

- It tracks the last successful test in `selftest_state.json`.
- When a test is **due** (default every 182 days) or has **never run**, an amber
  **Self-test due** banner appears with a **Run now** button.
- You can always run one from the footer — it sends a clearly-marked `[TEST]`
  email and, on success, resets the clock and clears the banner.

**Optional — fully automatic reminder.** The app can only test while it's open.
If you want Windows to *open it* on a schedule (so the banner is waiting), add a
Task Scheduler task: *Create Basic Task* → trigger **Monthly** → action **Start
a program** → `pythonw.exe` with argument `"C:\...\accident_notifier.pyw"`.
A human still presses **Run now**, which keeps a person in the loop for a
safety tool.

---

## What's needed to get to 100% functional — checklist

- [ ] Python 3 installed (PATH ticked). No packages to install.
- [ ] Brevo account created (free).
- [ ] A **sender verified** in Brevo (`from_email`).
- [ ] **SMTP key** generated and pasted into `config.ini`.
- [ ] `[location]` set to this station's name.
- [ ] Managers added via **Manage recipients** (each has an email).
- [ ] **Self-test passes** and the email lands in the **inbox** (not spam) on a
      real manager's phone.
- [ ] Managers told to whitelist the sender + enable phone notifications.
- [ ] (Recommended) Domain **SPF/DKIM** authenticated in Brevo for deliverability.
- [ ] Desktop shortcut created; PC on **wired Ethernet** if possible.
- [ ] (Optional) Task Scheduler set up for the biannual reminder.

---

## Reliability notes

- Each recipient is emailed **independently**, so one bad address cannot block
  the others; results are reported per recipient.
- The SMTP send has a **timeout** and runs on a **background thread**, so a hung
  network can never freeze the UI.
- If a send fails (including when the PC is **offline**), the alert is still
  attempted and the manager contacts are shown on screen as a fallback.
- **Keep this PC on wired Ethernet if possible.** Delivery depends on the
  internet connection, and wired is more reliable than Wi-Fi for a safety tool.

## Files

| File | Purpose |
|------|---------|
| `accident_notifier.py` | The application (all logic, well-commented). |
| `accident_notifier.pyw` | No-console launcher for the desktop shortcut. |
| `requirements.txt` | Documents that there is nothing to install. |
| `config.example` | Template config with dummy values. |
| `config.ini` | **Your real config (gitignored). You create this.** |
| `recipients.csv` | **Manager roster (gitignored). Edited in-app.** |
| `selftest_state.json` | Last self-test timestamp (gitignored, auto-created). |
| `accident_notifier.log` | Local incident log (gitignored, auto-created). |
| `.gitignore` | Excludes the config, roster, state, and log. |
