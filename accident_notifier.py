"""
Shop-Floor Accident Notifier
=============================

A small, standalone Windows desktop application for a manufacturing shop floor.

Its only job: let anyone on the floor report an accident with one button press,
which immediately sends SMS alerts via Twilio to a short list of managers, then
optionally collects and sends a second message with details.

This tool is intentionally STANDALONE:
  * It has ZERO coupling to any other application, database, or network service.
  * It runs entirely locally and only reaches out to Twilio's API to send SMS.
  * The only third-party dependency is the `twilio` SDK. Everything else is the
    Python standard library (tkinter, configparser, threading, logging, ...).

Design priorities, in order:
  1. The first alert goes out instantly and reliably.
  2. The user always sees clearly whether it succeeded or failed.
  3. As few moving parts and external dependencies as possible.

Configuration (Twilio credentials, recipient list, location identifier and the
message templates) lives in `config.ini`, which is gitignored. See `config.example`.

Run for development (errors visible in a console):
    python accident_notifier.py

Run in production from a desktop shortcut (no console window):
    pythonw accident_notifier.pyw     # the .pyw launcher imports main() from here
"""

import os
import sys
import csv
import queue
import logging
import threading
import configparser
from datetime import datetime

import tkinter as tk
from tkinter import font as tkfont

# ---------------------------------------------------------------------------
# Twilio import is wrapped so a missing dependency produces a clear message
# instead of a bare traceback (which would be invisible under pythonw.exe).
# ---------------------------------------------------------------------------
try:
    from twilio.rest import Client
    from twilio.http.http_client import TwilioHttpClient
    TWILIO_IMPORT_ERROR = None
except Exception as exc:  # pragma: no cover - environment dependent
    Client = None
    TwilioHttpClient = None
    TWILIO_IMPORT_ERROR = exc


# ---------------------------------------------------------------------------
# Paths. Everything lives next to this script so the tool is fully portable
# and never reaches into another application's directory.
# ---------------------------------------------------------------------------
APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(APP_DIR, "config.ini")
LOG_PATH = os.path.join(APP_DIR, "accident_notifier.log")

# Network timeout (seconds) for each Twilio request, so a hung network can
# never freeze the UI thread. Sends run on a background thread regardless.
TWILIO_TIMEOUT = 15

# Colors / fonts for the high-visibility UI.
COLOR_BG = "#1c1c1c"
COLOR_RED = "#c0392b"
COLOR_RED_DARK = "#7d1f15"
COLOR_GREEN = "#1e8449"
COLOR_AMBER = "#b9770e"
COLOR_TEXT = "#f5f5f5"
COLOR_FORM_BG = "#2b2b2b"


# ===========================================================================
# Configuration
# ===========================================================================
class Config:
    """Loads and validates config.ini. Raises ConfigError with a clear,
    user-facing message if anything required is missing."""

    class ConfigError(Exception):
        pass

    def __init__(self):
        self.account_sid = ""
        self.auth_token = ""
        self.from_number = ""
        self.location = ""
        self.recipients = []  # list of (name, phone)
        self.tpl_preliminary = ""
        self.tpl_details = ""
        self.tpl_false_alarm = ""

    @classmethod
    def load(cls, path=CONFIG_PATH):
        cfg = cls()

        if not os.path.exists(path):
            raise cls.ConfigError(
                "Configuration file not found:\n\n"
                f"{path}\n\n"
                "Copy 'config.example' to 'config.ini' and fill in your "
                "Twilio credentials and the manager recipient list."
            )

        # interpolation=None so that '%' or '{...}' in templates is taken
        # literally (we format templates ourselves with str.format).
        parser = configparser.ConfigParser(interpolation=None)
        # Preserve the original case of option names (recipient labels).
        parser.optionxform = str
        try:
            parser.read(path, encoding="utf-8")
        except configparser.Error as exc:
            raise cls.ConfigError(f"Could not parse config.ini:\n\n{exc}")

        def require(section, option):
            try:
                value = parser.get(section, option).strip()
            except (configparser.NoSectionError, configparser.NoOptionError):
                raise cls.ConfigError(
                    f"Missing required setting [{section}] {option} in config.ini."
                )
            if not value:
                raise cls.ConfigError(
                    f"Setting [{section}] {option} in config.ini is empty."
                )
            return value

        # --- Twilio ---
        cfg.account_sid = require("twilio", "account_sid")
        cfg.auth_token = require("twilio", "auth_token")
        cfg.from_number = require("twilio", "from_number")

        # --- Location identifier for this PC ---
        cfg.location = require("location", "identifier")

        # --- Recipients ---
        # Each value is "Name, +1XXXXXXXXXX". The option key is just a label
        # (e.g. 1, 2, 3) and is not used for anything else.
        if not parser.has_section("recipients"):
            raise cls.ConfigError("Missing [recipients] section in config.ini.")
        for _key, raw in parser.items("recipients"):
            raw = raw.strip()
            if not raw:
                continue
            if "," not in raw:
                raise cls.ConfigError(
                    "Each recipient must be 'Name, +phone'. Offending line:\n\n"
                    f"  {raw}"
                )
            name, phone = raw.split(",", 1)
            name, phone = name.strip(), phone.strip()
            if not name or not phone:
                raise cls.ConfigError(
                    "Each recipient must be 'Name, +phone'. Offending line:\n\n"
                    f"  {raw}"
                )
            cfg.recipients.append((name, phone))

        if not cfg.recipients:
            raise cls.ConfigError(
                "No recipients configured. Add at least one manager under "
                "[recipients] in config.ini."
            )

        # --- Message templates ---
        cfg.tpl_preliminary = require("templates", "preliminary")
        cfg.tpl_details = require("templates", "details")
        cfg.tpl_false_alarm = require("templates", "false_alarm")

        return cfg


# ===========================================================================
# Logging
# ===========================================================================
def setup_logging():
    """Append-only, timestamped plain-text log of every action for incident
    records. Local file only - no database, no network."""
    logger = logging.getLogger("accident_notifier")
    logger.setLevel(logging.INFO)
    # Avoid duplicate handlers if this is called more than once.
    if not logger.handlers:
        handler = logging.FileHandler(LOG_PATH, encoding="utf-8")
        handler.setFormatter(
            logging.Formatter("%(asctime)s  %(levelname)-7s  %(message)s")
        )
        logger.addHandler(handler)
    return logger


# ===========================================================================
# SMS sending
# ===========================================================================
class Result:
    """Per-recipient send result."""

    def __init__(self, name, phone, ok, error=None):
        self.name = name
        self.phone = phone
        self.ok = ok
        self.error = error


def build_client(cfg):
    """Create the Twilio client. Construction does NOT make a network call;
    it only stores credentials, so this is safe to do even while offline."""
    if Client is None:
        raise RuntimeError(
            "The 'twilio' package is not installed.\n\n"
            "Run:  pip install -r requirements.txt"
        )
    http_client = TwilioHttpClient(timeout=TWILIO_TIMEOUT)
    return Client(cfg.account_sid, cfg.auth_token, http_client=http_client)


def send_to_all(client, cfg, body, logger, kind):
    """Send `body` to every recipient INDEPENDENTLY so one bad/unreachable
    number cannot block the others. Returns a list of Result objects.

    This runs on a background thread - it must never touch the tkinter UI.
    """
    results = []
    for name, phone in cfg.recipients:
        try:
            client.messages.create(to=phone, from_=cfg.from_number, body=body)
            results.append(Result(name, phone, True))
            logger.info("SEND OK    kind=%s  to=%s (%s)", kind, name, phone)
        except Exception as exc:  # noqa: BLE001 - report any failure per number
            results.append(Result(name, phone, False, str(exc)))
            logger.error(
                "SEND FAIL  kind=%s  to=%s (%s)  error=%s",
                kind, name, phone, exc,
            )
    ok = sum(1 for r in results if r.ok)
    logger.info("SEND SUMMARY kind=%s  ok=%d total=%d", kind, ok, len(results))
    return results


# ===========================================================================
# GUI
# ===========================================================================
class AccidentNotifierApp:
    def __init__(self, root, cfg, client, logger):
        self.root = root
        self.cfg = cfg
        self.client = client
        self.logger = logger

        # Queue used to hand send results back from worker threads to the
        # tkinter main loop (tkinter is not thread-safe).
        self.result_queue = queue.Queue()

        self._busy = False  # guards against double-fire while a send is in flight

        self._build_ui()
        self._poll_results()

    # ---- UI construction ---------------------------------------------------
    def _build_ui(self):
        self.root.title("Shop-Floor Accident Notifier")
        self.root.configure(bg=COLOR_BG)
        self.root.geometry("760x720")
        self.root.minsize(620, 560)

        self.f_big = tkfont.Font(family="Segoe UI", size=34, weight="bold")
        self.f_status = tkfont.Font(family="Segoe UI", size=20, weight="bold")
        self.f_label = tkfont.Font(family="Segoe UI", size=13)
        self.f_field = tkfont.Font(family="Segoe UI", size=13)
        self.f_small = tkfont.Font(family="Segoe UI", size=11)

        # --- Header: location + clock ---
        header = tk.Label(
            self.root,
            text=f"Location: {self.cfg.location}",
            font=self.f_label, fg=COLOR_TEXT, bg=COLOR_BG,
        )
        header.pack(pady=(14, 0))

        # --- Status line (always visible feedback) ---
        self.status_var = tk.StringVar(value="Press the button to report an accident.")
        self.status_label = tk.Label(
            self.root, textvariable=self.status_var,
            font=self.f_status, fg=COLOR_TEXT, bg=COLOR_BG,
            wraplength=700, justify="center",
        )
        self.status_label.pack(pady=(8, 10))

        # --- The one big REPORT ACCIDENT button ---
        self.report_btn = tk.Button(
            self.root, text="✚  REPORT ACCIDENT",  # ✚ heavy cross
            font=self.f_big, fg="white", bg=COLOR_RED,
            activebackground=COLOR_RED_DARK, activeforeground="white",
            relief="raised", bd=6, height=2, wraplength=640,
            command=self.on_report_accident,
        )
        self.report_btn.pack(fill="x", padx=24, pady=(4, 12))

        # --- Fallback area: shown (in red) only when a send fails ---
        self.fallback_frame = tk.Frame(self.root, bg=COLOR_BG)
        # Packed/unpacked dynamically in _show_failure().

        # --- Details form (revealed after the first alert) ---
        self.form_frame = tk.Frame(self.root, bg=COLOR_FORM_BG, bd=2, relief="groove")
        self._build_form(self.form_frame)

        # --- False alarm button (revealed after the first alert) ---
        self.false_alarm_btn = tk.Button(
            self.root, text="FALSE ALARM / DISREGARD",
            font=self.f_label, fg="white", bg=COLOR_AMBER,
            activebackground="#8a5908", activeforeground="white",
            relief="raised", bd=3, height=2,
            command=self.on_false_alarm,
        )
        # Packed in _reveal_followups().

    def _build_form(self, parent):
        """Minimal details form - every field is friction in an emergency."""
        title = tk.Label(
            parent, text="Send details (optional)", font=self.f_status,
            fg=COLOR_TEXT, bg=COLOR_FORM_BG,
        )
        title.grid(row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(10, 6))

        def add_label(row, text):
            tk.Label(
                parent, text=text, font=self.f_label, fg=COLOR_TEXT,
                bg=COLOR_FORM_BG, anchor="w",
            ).grid(row=row, column=0, sticky="w", padx=12, pady=6)

        # Location / bay (pre-filled from config; editable).
        add_label(1, "Location / bay")
        self.var_location = tk.StringVar(value=self.cfg.location)
        tk.Entry(
            parent, textvariable=self.var_location, font=self.f_field, width=34,
        ).grid(row=1, column=1, sticky="w", padx=12, pady=6)

        # Nature of injury.
        add_label(2, "Nature of injury")
        self.var_injury = tk.StringVar()
        tk.Entry(
            parent, textvariable=self.var_injury, font=self.f_field, width=34,
        ).grid(row=2, column=1, sticky="w", padx=12, pady=6)

        # Responsive? yes / no / unknown.
        add_label(3, "Person responsive?")
        self.var_responsive = tk.StringVar(value="UNKNOWN")
        resp_frame = tk.Frame(parent, bg=COLOR_FORM_BG)
        resp_frame.grid(row=3, column=1, sticky="w", padx=8, pady=4)
        for val in ("YES", "NO", "UNKNOWN"):
            tk.Radiobutton(
                resp_frame, text=val, value=val, variable=self.var_responsive,
                font=self.f_small, fg=COLOR_TEXT, bg=COLOR_FORM_BG,
                selectcolor=COLOR_BG, activebackground=COLOR_FORM_BG,
                activeforeground=COLOR_TEXT,
            ).pack(side="left", padx=4)

        # EMS / 911 called? yes / no.
        add_label(4, "EMS / 911 called?")
        self.var_ems = tk.StringVar(value="NO")
        ems_frame = tk.Frame(parent, bg=COLOR_FORM_BG)
        ems_frame.grid(row=4, column=1, sticky="w", padx=8, pady=4)
        for val in ("YES", "NO"):
            tk.Radiobutton(
                ems_frame, text=val, value=val, variable=self.var_ems,
                font=self.f_small, fg=COLOR_TEXT, bg=COLOR_FORM_BG,
                selectcolor=COLOR_BG, activebackground=COLOR_FORM_BG,
                activeforeground=COLOR_TEXT,
            ).pack(side="left", padx=4)

        # Reported by.
        add_label(5, "Reported by")
        self.var_reporter = tk.StringVar()
        tk.Entry(
            parent, textvariable=self.var_reporter, font=self.f_field, width=34,
        ).grid(row=5, column=1, sticky="w", padx=12, pady=6)

        # Submit details.
        self.details_btn = tk.Button(
            parent, text="SEND DETAILS", font=self.f_label, fg="white",
            bg=COLOR_RED, activebackground=COLOR_RED_DARK,
            activeforeground="white", relief="raised", bd=4, height=2,
            command=self.on_send_details,
        )
        self.details_btn.grid(
            row=6, column=0, columnspan=2, sticky="ew", padx=12, pady=(8, 12)
        )
        parent.grid_columnconfigure(1, weight=1)

    # ---- Helpers ------------------------------------------------------------
    def _now_str(self):
        # Plain, unambiguous local timestamp for SMS bodies and the UI.
        return datetime.now().strftime("%H:%M on %Y-%m-%d")

    def _set_status(self, text, color=COLOR_TEXT):
        self.status_var.set(text)
        self.status_label.configure(fg=color)

    def _set_buttons_enabled(self, enabled):
        state = "normal" if enabled else "disabled"
        self.report_btn.configure(state=state)
        self.false_alarm_btn.configure(state=state)
        self.details_btn.configure(state=state)

    def _reveal_followups(self):
        """Show the details form and the false-alarm button after the first
        alert has been attempted."""
        if not self.form_frame.winfo_ismapped():
            self.form_frame.pack(fill="x", padx=24, pady=(6, 8))
        if not self.false_alarm_btn.winfo_ismapped():
            self.false_alarm_btn.pack(fill="x", padx=24, pady=(0, 16))

    # ---- Button handlers ----------------------------------------------------
    def on_report_accident(self):
        if self._busy:
            return
        location = self.cfg.location
        body = self.cfg.tpl_preliminary.format(
            location=location, time=self._now_str()
        )
        self.logger.info("BUTTON PRESS: REPORT ACCIDENT at %s", location)
        self._start_send(body, kind="preliminary")

    def on_send_details(self):
        if self._busy:
            return
        body = self.cfg.tpl_details.format(
            location=self.var_location.get().strip() or self.cfg.location,
            time=self._now_str(),
            injury=self.var_injury.get().strip() or "not stated",
            responsive=self.var_responsive.get(),
            ems=self.var_ems.get(),
            reporter=self.var_reporter.get().strip() or "not stated",
        )
        self.logger.info("BUTTON PRESS: SEND DETAILS")
        self._start_send(body, kind="details")

    def on_false_alarm(self):
        if self._busy:
            return
        body = self.cfg.tpl_false_alarm.format(
            location=self.cfg.location, time=self._now_str()
        )
        self.logger.info("BUTTON PRESS: FALSE ALARM / DISREGARD")
        self._start_send(body, kind="false_alarm")

    # ---- Send orchestration -------------------------------------------------
    def _start_send(self, body, kind):
        """Kick off a send on a background thread and show a 'Sending...'
        state. Results are delivered back via self.result_queue."""
        self._busy = True
        self._set_buttons_enabled(False)
        self._set_status("Sending…", COLOR_AMBER)
        # Hide any previous fallback display.
        if self.fallback_frame.winfo_ismapped():
            self.fallback_frame.pack_forget()

        def worker():
            try:
                results = send_to_all(
                    self.client, self.cfg, body, self.logger, kind
                )
            except Exception as exc:  # noqa: BLE001 - surface client errors too
                self.logger.error("SEND ERROR kind=%s  error=%s", kind, exc)
                # Represent as an all-failed result so the fallback list shows.
                results = [
                    Result(n, p, False, str(exc)) for n, p in self.cfg.recipients
                ]
            self.result_queue.put((kind, results))

        threading.Thread(target=worker, daemon=True).start()

    def _poll_results(self):
        """Runs on the tkinter main loop; drains results posted by workers."""
        try:
            while True:
                kind, results = self.result_queue.get_nowait()
                self._on_send_complete(kind, results)
        except queue.Empty:
            pass
        # Poll again shortly.
        self.root.after(150, self._poll_results)

    def _on_send_complete(self, kind, results):
        self._busy = False
        self._set_buttons_enabled(True)

        total = len(results)
        ok = sum(1 for r in results if r.ok)
        failures = [r for r in results if not r.ok]

        # The first alert always reveals the follow-up tools.
        if kind in ("preliminary", "details", "false_alarm"):
            self._reveal_followups()

        if not failures:
            label = {
                "preliminary": "Accident alert",
                "details": "Details",
                "false_alarm": "Disregard notice",
            }.get(kind, "Message")
            self._set_status(f"{label} sent to {ok} of {total} managers ✓",
                             COLOR_GREEN)
        else:
            # Loud, unmistakable failure + a fallback call list.
            self._set_status(
                f"TEXT FAILED  -  only {ok} of {total} sent. CALL THE MANAGERS BELOW.",
                COLOR_RED,
            )
            self._show_failure(results)

    def _show_failure(self, results):
        """Display every manager's name and phone so the user can call
        manually. Failed numbers are flagged; never fail silently."""
        for child in self.fallback_frame.winfo_children():
            child.destroy()

        tk.Label(
            self.fallback_frame, text="TEXT FAILED - CALL THESE MANAGERS",
            font=self.f_status, fg="white", bg=COLOR_RED,
        ).pack(fill="x", pady=(0, 6))

        for r in results:
            mark = "OK  " if r.ok else "CALL"
            row_color = COLOR_GREEN if r.ok else COLOR_RED_DARK
            tk.Label(
                self.fallback_frame,
                text=f"[{mark}]  {r.name}   {r.phone}",
                font=self.f_status, fg="white", bg=row_color,
                anchor="w", padx=12,
            ).pack(fill="x", pady=1)

        # Show the fallback list prominently, just under the status line.
        self.fallback_frame.pack(fill="x", padx=24, pady=(0, 10),
                                 after=self.report_btn)


# ===========================================================================
# Fatal-error window (used when config/twilio can't load)
# ===========================================================================
def show_fatal(message):
    """Show a clear error window. Used for startup failures so the tool never
    dies silently under pythonw.exe."""
    root = tk.Tk()
    root.title("Accident Notifier - Configuration Problem")
    root.configure(bg=COLOR_BG)
    root.geometry("640x420")
    tk.Label(
        root, text="CANNOT START", font=("Segoe UI", 26, "bold"),
        fg="white", bg=COLOR_RED,
    ).pack(fill="x")
    tk.Label(
        root, text=message, font=("Segoe UI", 12), fg=COLOR_TEXT, bg=COLOR_BG,
        wraplength=600, justify="left",
    ).pack(padx=20, pady=20, fill="both", expand=True)
    tk.Button(
        root, text="Close", font=("Segoe UI", 12), command=root.destroy,
    ).pack(pady=10)
    root.mainloop()


# ===========================================================================
# Entry point
# ===========================================================================
def main():
    logger = setup_logging()
    logger.info("==== Accident Notifier starting ====")

    if TWILIO_IMPORT_ERROR is not None:
        msg = (
            "The 'twilio' package could not be imported:\n\n"
            f"{TWILIO_IMPORT_ERROR}\n\n"
            "Install dependencies with:\n    pip install -r requirements.txt"
        )
        logger.error("Twilio import failed: %s", TWILIO_IMPORT_ERROR)
        show_fatal(msg)
        return

    # Load config; show a clear window (not a traceback) on any problem.
    try:
        cfg = Config.load()
    except Config.ConfigError as exc:
        logger.error("Config error: %s", exc)
        show_fatal(str(exc))
        return

    try:
        client = build_client(cfg)
    except Exception as exc:  # noqa: BLE001
        logger.error("Twilio client error: %s", exc)
        show_fatal(f"Could not initialise Twilio client:\n\n{exc}")
        return

    logger.info(
        "Loaded config: location=%s recipients=%d",
        cfg.location, len(cfg.recipients),
    )

    root = tk.Tk()
    AccidentNotifierApp(root, cfg, client, logger)
    root.mainloop()
    logger.info("==== Accident Notifier closed ====")


if __name__ == "__main__":
    main()
