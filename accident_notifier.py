"""
Shop-Floor Accident Notifier
=============================

A small, standalone Windows desktop application for a manufacturing shop floor.

Its only job: let anyone on the floor report an accident with one button press,
which immediately sends an email alert to a short list of managers, then
optionally collects and sends a second message with details.

This tool is intentionally STANDALONE:
  * It has ZERO coupling to any other application, database, or network service.
  * It runs entirely locally and only reaches out to Brevo's SMTP relay to send
    email.
  * It has ZERO third-party dependencies. Everything is the Python standard
    library (tkinter, smtplib, email, ssl, csv, json, configparser, threading,
    queue, logging, datetime).

Why email (and not SMS)?
  Free SMS to US phones is effectively impossible now: A2P 10DLC registration is
  mandatory and the old free email-to-SMS carrier gateways have been shut down.
  Email, by contrast, has a genuinely generous free tier - Brevo gives 300
  emails/day forever over a standard SMTP relay. So email is the active channel.
  The code is CHANNEL-AWARE (each recipient may carry an email and a phone, and
  sending iterates over enabled channels) so a future free SMS path can be added
  by implementing SmsChannel - see [sms] in config and the class below.

Design priorities, in order:
  1. The first alert goes out instantly and reliably.
  2. The user always sees clearly whether it succeeded or failed.
  3. As few moving parts and external dependencies as possible.

Visual design:
  The interface follows an Apple-style aesthetic - a calm light canvas, white
  cards, San-Francisco-style typography, generous whitespace and flat, rounded
  controls. The one exception to the restraint is the emergency button, kept in
  Apple's system red so it stays instantly unmistakable under stress.

Configuration (Brevo SMTP credentials, sender identity, location identifier,
self-test settings and the message templates) lives in `config.ini`, which is
gitignored. See `config.example`. The manager roster lives in `recipients.csv`
and is edited from inside the app (the "Manage recipients" button).

Run for development (errors visible in a console):
    python accident_notifier.py

Run in production from a desktop shortcut (no console window):
    pythonw accident_notifier.pyw     # the .pyw launcher imports main() from here
"""

import os
import csv
import ssl
import json
import queue
import smtplib
import logging
import threading
import configparser
from datetime import datetime
from email.message import EmailMessage
from email.utils import formataddr

import tkinter as tk
from tkinter import font as tkfont


# ---------------------------------------------------------------------------
# Paths. Everything lives next to this script so the tool is fully portable
# and never reaches into another application's directory.
# ---------------------------------------------------------------------------
APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(APP_DIR, "config.ini")
ROSTER_PATH = os.path.join(APP_DIR, "recipients.csv")
STATE_PATH = os.path.join(APP_DIR, "selftest_state.json")
LOG_PATH = os.path.join(APP_DIR, "accident_notifier.log")

# Network timeout (seconds) for the SMTP conversation, so a hung network can
# never freeze the UI thread. Sends run on a background thread regardless.
EMAIL_TIMEOUT = 20

# ---------------------------------------------------------------------------
# Apple-inspired palette.
# Light, low-contrast "system" colours with one loud accent (system red) that
# is reserved exclusively for the emergency action.
# ---------------------------------------------------------------------------
COLOR_BG = "#f5f5f7"            # window canvas (Apple light grey)
COLOR_CARD = "#ffffff"          # cards / panels
COLOR_FORM_BG = "#ffffff"       # details card background
COLOR_TEXT = "#1d1d1f"          # primary near-black text
COLOR_TEXT_SECONDARY = "#6e6e73"  # secondary / muted text
COLOR_BORDER = "#d2d2d7"        # hairline borders
COLOR_TRACK = "#e9e9eb"         # segmented-control track / secondary fills
COLOR_DISABLED = "#c7c7cc"      # disabled control fill

COLOR_RED = "#ff3b30"           # system red - emergency action only
COLOR_RED_DARK = "#d70015"      # red, pressed/hover
COLOR_GREEN = "#248a3d"         # success text
COLOR_GREEN_FILL = "#34c759"    # success fill
COLOR_AMBER = "#ff9500"         # system orange - "sending" / caution / self-test
COLOR_AMBER_FILL = "#fff4e5"    # soft amber card fill for the self-test banner
COLOR_BLUE = "#0071e3"          # system blue - primary "send" action
COLOR_BLUE_DARK = "#0064c8"     # blue, pressed/hover


# ===========================================================================
# Configuration
# ===========================================================================
class Config:
    """Loads and validates config.ini. Raises ConfigError with a clear,
    user-facing message if anything required is missing."""

    class ConfigError(Exception):
        pass

    # Template keys we require, each a (subject, body) pair under [templates].
    _TEMPLATE_KEYS = (
        "preliminary_subject", "preliminary",
        "details_subject", "details",
        "false_alarm_subject", "false_alarm",
        "selftest_subject", "selftest",
    )

    def __init__(self):
        # Email (Brevo SMTP).
        self.smtp_host = ""
        self.smtp_port = 587
        self.smtp_login = ""
        self.smtp_key = ""
        self.from_email = ""
        self.from_name = "Accident Notifier"
        # Location identifier for this PC.
        self.location = ""
        # Self-test.
        self.selftest_interval_days = 182
        self.selftest_recipient = "all"
        # Message templates (subjects + bodies), keyed as in _TEMPLATE_KEYS.
        self.templates = {}

    @classmethod
    def load(cls, path=CONFIG_PATH):
        cfg = cls()

        if not os.path.exists(path):
            raise cls.ConfigError(
                "Configuration file not found:\n\n"
                f"{path}\n\n"
                "Copy 'config.example' to 'config.ini' and fill in your Brevo "
                "SMTP settings, sender identity, and message wording."
            )

        # interpolation=None so that '%' or '{...}' in templates is taken
        # literally (we format templates ourselves with str.format).
        parser = configparser.ConfigParser(interpolation=None)
        parser.optionxform = str  # preserve case of option names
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

        # --- Email (Brevo SMTP) ---
        cfg.smtp_host = require("email", "smtp_host")
        port_raw = require("email", "smtp_port")
        try:
            cfg.smtp_port = int(port_raw)
        except ValueError:
            raise cls.ConfigError(
                f"[email] smtp_port must be a number (got '{port_raw}')."
            )
        cfg.smtp_login = require("email", "smtp_login")
        cfg.smtp_key = require("email", "smtp_key")
        cfg.from_email = require("email", "from_email")
        # from_name is optional; fall back to a sensible default.
        if parser.has_option("email", "from_name"):
            name = parser.get("email", "from_name").strip()
            if name:
                cfg.from_name = name

        # --- SMS channel (reserved; not active in this build) ---
        sms_enabled = False
        if parser.has_section("sms"):
            sms_enabled = parser.getboolean("sms", "enabled", fallback=False)
        if sms_enabled:
            raise cls.ConfigError(
                "[sms] enabled = true, but this build sends EMAIL ONLY.\n\n"
                "The SMS channel is a reserved extension point (see SmsChannel "
                "in accident_notifier.py). Implement it for your gateway first, "
                "then remove this guard. For now set [sms] enabled = false."
            )

        # --- Location identifier for this PC ---
        cfg.location = require("location", "identifier")

        # --- Self-test ---
        if parser.has_section("selftest"):
            cfg.selftest_interval_days = parser.getint(
                "selftest", "interval_days", fallback=182
            )
            rcpt = parser.get("selftest", "test_recipient", fallback="all").strip()
            cfg.selftest_recipient = rcpt or "all"
        if cfg.selftest_interval_days < 1:
            cfg.selftest_interval_days = 182

        # --- Message templates ---
        for key in cls._TEMPLATE_KEYS:
            cfg.templates[key] = require("templates", key)

        return cfg


# ===========================================================================
# Recipient roster (recipients.csv)
# ---------------------------------------------------------------------------
# Stored as a plain CSV (name,email,phone) so it is trivially human-editable
# AND edited from inside the app. Kept separate from config.ini so the
# frequently-changed roster never risks corrupting the secret settings.
# ===========================================================================
class Recipient:
    def __init__(self, name, email, phone=""):
        self.name = name.strip()
        self.email = email.strip()
        self.phone = phone.strip()


class Roster:
    """Load/save the manager list. Missing file is not an error - the app opens
    with an empty roster so managers can be added from the UI."""

    HEADER = ("name", "email", "phone")

    @staticmethod
    def load(path=ROSTER_PATH):
        recipients = []
        if not os.path.exists(path):
            return recipients
        with open(path, "r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                if row is None:
                    continue
                name = (row.get("name") or "").strip()
                email = (row.get("email") or "").strip()
                phone = (row.get("phone") or "").strip()
                if not name and not email and not phone:
                    continue
                recipients.append(Recipient(name, email, phone))
        return recipients

    @staticmethod
    def save(recipients, path=ROSTER_PATH):
        """Atomic write: write a temp file then replace, so a crash mid-write
        can never leave a half-written roster."""
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(Roster.HEADER)
            for r in recipients:
                writer.writerow([r.name, r.email, r.phone])
        os.replace(tmp, path)


# ===========================================================================
# Self-test state (selftest_state.json)
# ===========================================================================
class SelfTestState:
    """Tracks the timestamp of the last successful self-test so the app can
    remind the user when the next biannual test is due."""

    def __init__(self, path=STATE_PATH):
        self.path = path
        self.last_test = self._read()

    def _read(self):
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                raw = json.load(fh).get("last_test")
            return datetime.fromisoformat(raw) if raw else None
        except (OSError, ValueError, json.JSONDecodeError):
            return None

    def mark_done(self, when=None):
        when = when or datetime.now()
        self.last_test = when
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"last_test": when.isoformat()}, fh)
        os.replace(tmp, self.path)

    def days_since(self):
        if self.last_test is None:
            return None
        return (datetime.now() - self.last_test).days

    def is_due(self, interval_days):
        d = self.days_since()
        return d is None or d >= interval_days

    def status_text(self):
        if self.last_test is None:
            return "Self-test: never run"
        d = self.days_since()
        when = self.last_test.strftime("%Y-%m-%d")
        if d == 0:
            return f"Self-test: last run today ({when})"
        return f"Self-test: last run {when} ({d} day{'s' if d != 1 else ''} ago)"


# ===========================================================================
# Logging
# ===========================================================================
def setup_logging():
    """Append-only, timestamped plain-text log of every action for incident
    records. Local file only - no database, no network."""
    logger = logging.getLogger("accident_notifier")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        handler = logging.FileHandler(LOG_PATH, encoding="utf-8")
        handler.setFormatter(
            logging.Formatter("%(asctime)s  %(levelname)-7s  %(message)s")
        )
        logger.addHandler(handler)
    return logger


# ===========================================================================
# Notification channels
# ---------------------------------------------------------------------------
# A channel knows how to reach a recipient over one medium. Each channel exposes
# the same small API so send_all() can treat them uniformly, and so a new
# channel (e.g. SMS) can be dropped in without touching the send loop.
# ===========================================================================
class Result:
    """Per-recipient, per-channel send result."""

    def __init__(self, name, target, channel, ok, error=None):
        self.name = name
        self.target = target      # the address actually used (email or phone)
        self.channel = channel
        self.ok = ok
        self.error = error


class EmailChannel:
    """Sends email through Brevo's SMTP relay using only the standard library."""

    name = "email"

    def __init__(self, cfg):
        self.host = cfg.smtp_host
        self.port = cfg.smtp_port
        self.login = cfg.smtp_login
        self.key = cfg.smtp_key
        self.from_email = cfg.from_email
        self.from_name = cfg.from_name

    def address_of(self, recipient):
        return recipient.email

    def open(self):
        """Open and authenticate one SMTP connection. Does the network work, so
        this runs on the worker thread. Raises on failure (offline/auth/etc.)."""
        ctx = ssl.create_default_context()
        if self.port == 465:
            conn = smtplib.SMTP_SSL(self.host, self.port, timeout=EMAIL_TIMEOUT,
                                    context=ctx)
        else:
            conn = smtplib.SMTP(self.host, self.port, timeout=EMAIL_TIMEOUT)
        try:
            conn.ehlo()
            if self.port != 465 and conn.has_extn("starttls"):
                conn.starttls(context=ctx)
                conn.ehlo()
            conn.login(self.login, self.key)
        except Exception:
            try:
                conn.close()
            except Exception:
                pass
            raise
        return conn

    def send_one(self, conn, recipient, subject, body):
        msg = EmailMessage()
        msg["From"] = formataddr((self.from_name, self.from_email))
        msg["To"] = formataddr((recipient.name, recipient.email))
        msg["Subject"] = subject
        msg.set_content(body)
        conn.send_message(msg)

    @staticmethod
    def close(conn):
        try:
            conn.quit()
        except Exception:
            try:
                conn.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# SmsChannel - RESERVED EXTENSION POINT, intentionally not wired up.
#
# Free SMS to US phones is not currently possible (see module docstring), so
# email is the only active channel and [sms] enabled must be false. When a free
# SMS path is available (e.g. an Android-phone HTTP gateway such as sms-gate.app
# that sends real P2P texts at $0/msg with no 10DLC), implement open()/send_one()
# here to POST to that gateway, then remove the guard in Config.load(). Keeping
# this stub documents exactly where SMS plugs in without shipping unverified
# send code into a safety-critical tool.
# ---------------------------------------------------------------------------
class SmsChannel:
    name = "sms"

    def address_of(self, recipient):
        return recipient.phone

    def open(self):  # pragma: no cover - not active in this build
        raise NotImplementedError(
            "SMS channel is not implemented in this build (email only)."
        )

    def send_one(self, conn, recipient, subject, body):  # pragma: no cover
        raise NotImplementedError

    @staticmethod
    def close(conn):  # pragma: no cover
        pass


def send_all(channels, recipients, subject, body, logger, kind):
    """Send to every recipient over every enabled channel INDEPENDENTLY, so one
    bad address or one dead channel cannot block the rest. Returns a list of
    Result objects.

    This runs on a background thread - it must never touch the tkinter UI.
    """
    results = []
    for channel in channels:
        targets = [r for r in recipients if channel.address_of(r)]
        if not targets:
            continue
        try:
            conn = channel.open()
        except Exception as exc:  # noqa: BLE001 - whole channel unreachable
            logger.error("CHANNEL OPEN FAIL  channel=%s  kind=%s  error=%s",
                         channel.name, kind, exc)
            for r in targets:
                results.append(Result(r.name, channel.address_of(r),
                                      channel.name, False, str(exc)))
            continue
        try:
            for r in targets:
                target = channel.address_of(r)
                try:
                    channel.send_one(conn, r, subject, body)
                    results.append(Result(r.name, target, channel.name, True))
                    logger.info("SEND OK    kind=%s  channel=%s  to=%s (%s)",
                                kind, channel.name, r.name, target)
                except Exception as exc:  # noqa: BLE001 - report per recipient
                    results.append(Result(r.name, target, channel.name, False,
                                          str(exc)))
                    logger.error(
                        "SEND FAIL  kind=%s  channel=%s  to=%s (%s)  error=%s",
                        kind, channel.name, r.name, target, exc,
                    )
        finally:
            channel.close(conn)

    ok = sum(1 for r in results if r.ok)
    logger.info("SEND SUMMARY kind=%s  ok=%d total=%d", kind, ok, len(results))
    return results


# ===========================================================================
# Apple-style UI toolkit
# ---------------------------------------------------------------------------
# Classic tkinter widgets can't do rounded corners or true flat styling, so the
# buttons and the segmented control are drawn by hand on canvases. They expose
# small, focused APIs and behave like ordinary widgets for pack()/grid().
# ===========================================================================
def pick_font(size, weight="normal"):
    """Return a Font in the most Apple-like family available on this machine,
    degrading gracefully to Segoe UI on a stock Windows install."""
    preferred = (
        "SF Pro Display", "SF Pro Text", "SF Pro", "Helvetica Neue",
        "Segoe UI Variable Display", "Segoe UI Variable", "Segoe UI",
    )
    try:
        available = set(tkfont.families())
    except Exception:  # no default root yet - fall back to a safe family
        available = set()
    family = next((f for f in preferred if f in available), "Segoe UI")
    return tkfont.Font(family=family, size=size, weight=weight)


def _rounded_polygon(x1, y1, x2, y2, r):
    """Coordinate list for a rounded rectangle, to be drawn with
    create_polygon(..., smooth=True). Duplicated corner points make the smooth
    spline hug the corners tightly."""
    return [
        x1 + r, y1,  x2 - r, y1,  x2, y1,
        x2, y1 + r,  x2, y2 - r,  x2, y2,
        x2 - r, y2,  x1 + r, y2,  x1, y2,
        x1, y2 - r,  x1, y1 + r,  x1, y1,
    ]


class RoundedButton(tk.Canvas):
    """A flat, rounded, Apple-style push button with hover/press feedback."""

    def __init__(self, parent, text, command, *, fill, fill_active,
                 fg="#ffffff", font=None, height=58, radius=14, bg=COLOR_BG):
        super().__init__(parent, height=height, bg=bg,
                         highlightthickness=0, bd=0, takefocus=0)
        self._text = text
        self._command = command
        self._fill = fill
        self._fill_active = fill_active
        self._fg = fg
        self._font = font
        self._radius = radius
        self._height = height
        self._enabled = True
        self._hover = False
        self._pressed = False
        self.configure(cursor="hand2")
        self.bind("<Configure>", lambda e: self._redraw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)

    def _fill_now(self):
        if not self._enabled:
            return COLOR_DISABLED
        if self._hover or self._pressed:
            return self._fill_active
        return self._fill

    def _redraw(self):
        self.delete("all")
        w = max(self.winfo_width(), 1)
        h = self._height
        r = min(self._radius, h // 2)
        color = self._fill_now()
        self.create_polygon(_rounded_polygon(1, 1, w - 1, h - 1, r),
                            fill=color, outline=color, smooth=True)
        fg = self._fg if self._enabled else "#ffffff"
        self.create_text(w // 2, h // 2, text=self._text, fill=fg,
                         font=self._font, justify="center", width=w - 36)

    def _on_enter(self, _):
        if self._enabled:
            self._hover = True
            self._redraw()

    def _on_leave(self, _):
        self._hover = False
        self._pressed = False
        self._redraw()

    def _on_press(self, _):
        if self._enabled:
            self._pressed = True
            self._redraw()

    def _on_release(self, _):
        fire = self._enabled and self._pressed and self._hover
        self._pressed = False
        self._redraw()
        if fire and self._command:
            self._command()

    def set_text(self, text):
        self._text = text
        self._redraw()

    def set_enabled(self, enabled):
        self._enabled = bool(enabled)
        if not self._enabled:
            self._hover = self._pressed = False
        self.configure(cursor="hand2" if self._enabled else "arrow")
        self._redraw()


class SegmentedControl(tk.Canvas):
    """An iOS/macOS-style segmented control: a rounded grey track with a white
    'pill' marking the current selection. Reads and writes a tk.StringVar so the
    rest of the app can treat it exactly like a group of radio buttons."""

    def __init__(self, parent, values, variable, *, font, bg=COLOR_FORM_BG,
                 height=36):
        width = max(64 * len(values), 150)
        super().__init__(parent, height=height, width=width, bg=bg,
                         highlightthickness=0, bd=0, takefocus=0)
        self._values = list(values)
        self._var = variable
        self._font = font
        self._height = height
        self.configure(cursor="hand2")
        self.bind("<Configure>", lambda e: self._redraw())
        self.bind("<Button-1>", self._on_click)
        self._var.trace_add("write", lambda *a: self._redraw())

    def _index_at(self, x):
        seg = max(self.winfo_width() / len(self._values), 1)
        return max(0, min(len(self._values) - 1, int(x // seg)))

    def _on_click(self, event):
        self._var.set(self._values[self._index_at(event.x)])

    def _redraw(self):
        self.delete("all")
        w = max(self.winfo_width(), 1)
        h = self._height
        n = len(self._values)
        seg = w / n
        # Track.
        self.create_polygon(_rounded_polygon(1, 1, w - 1, h - 1, h // 2 - 1),
                            fill=COLOR_TRACK, outline=COLOR_TRACK, smooth=True)
        current = self._var.get()
        for i, val in enumerate(self._values):
            x1, x2 = i * seg, (i + 1) * seg
            selected = (val == current)
            if selected:
                pad = 3
                self.create_polygon(
                    _rounded_polygon(x1 + pad, pad, x2 - pad, h - pad,
                                     (h - 2 * pad) // 2),
                    fill=COLOR_CARD, outline=COLOR_BORDER, smooth=True)
            self.create_text(
                (x1 + x2) / 2, h // 2, text=val, font=self._font,
                fill=COLOR_TEXT if selected else COLOR_TEXT_SECONDARY)


def make_field(parent, textvariable, font):
    """A flat white text field wrapped in a hairline border, returned as the
    container widget so the caller can grid/pack it directly."""
    border = tk.Frame(parent, bg=COLOR_BORDER)
    entry = tk.Entry(
        border, textvariable=textvariable, font=font, relief="flat", bd=0,
        bg=COLOR_CARD, fg=COLOR_TEXT, insertbackground=COLOR_TEXT,
        highlightthickness=0,
    )
    entry.pack(fill="x", padx=1, pady=1, ipady=7, ipadx=10)
    return border


def text_link(parent, text, command, font, *, bg=COLOR_BG, fg=COLOR_BLUE):
    """A quiet, clickable text label - used for low-key footer actions so they
    don't compete with the drawn buttons."""
    lbl = tk.Label(parent, text=text, font=font, fg=fg, bg=bg, cursor="hand2")
    lbl.bind("<Button-1>", lambda e: command())
    return lbl


# ===========================================================================
# GUI
# ===========================================================================
class AccidentNotifierApp:
    def __init__(self, root, cfg, channels, roster, selftest, logger):
        self.root = root
        self.cfg = cfg
        self.channels = channels
        self.roster = roster
        self.selftest = selftest
        self.logger = logger

        # Queue used to hand send results back from worker threads to the
        # tkinter main loop (tkinter is not thread-safe).
        self.result_queue = queue.Queue()

        self._busy = False  # guards against double-fire while a send is in flight
        self._roster_window = None

        self._build_ui()
        self._update_clock()
        self._refresh_selftest_banner()
        self._refresh_send_availability()
        self._poll_results()

    # ---- UI construction ---------------------------------------------------
    def _build_ui(self):
        self.root.title("Accident Notifier")
        self.root.configure(bg=COLOR_BG)
        self.root.geometry("720x860")
        self.root.minsize(620, 720)

        self.f_title = pick_font(30, "bold")
        self.f_big = pick_font(31, "bold")
        self.f_status = pick_font(18, "bold")
        self.f_section = pick_font(17, "bold")
        self.f_label = pick_font(13)
        self.f_field = pick_font(13)
        self.f_button = pick_font(15, "bold")
        self.f_small = pick_font(12)

        # --- Footer (built first so it stays pinned to the bottom) ---
        self._build_footer()

        # --- Header: title, then location + live clock ---
        header = tk.Frame(self.root, bg=COLOR_BG)
        header.pack(fill="x", padx=32, pady=(26, 4))
        tk.Label(
            header, text="Accident Notifier", font=self.f_title,
            fg=COLOR_TEXT, bg=COLOR_BG, anchor="w",
        ).pack(anchor="w")
        self.clock_var = tk.StringVar()
        tk.Label(
            header, textvariable=self.clock_var, font=self.f_label,
            fg=COLOR_TEXT_SECONDARY, bg=COLOR_BG, anchor="w",
        ).pack(anchor="w", pady=(2, 0))

        # --- Self-test reminder banner (shown only when a test is due) ---
        self.banner_frame = tk.Frame(self.root, bg=COLOR_BG)
        # Packed/unpacked dynamically in _refresh_selftest_banner().

        # --- Status line (always-visible feedback) ---
        self.status_var = tk.StringVar(
            value="Press the button below to alert all managers."
        )
        self.status_label = tk.Label(
            self.root, textvariable=self.status_var, font=self.f_status,
            fg=COLOR_TEXT_SECONDARY, bg=COLOR_BG, wraplength=640,
            justify="center",
        )
        self.status_label.pack(pady=(16, 12), padx=32)

        # --- The one big REPORT ACCIDENT button (system red) ---
        self.report_btn = RoundedButton(
            self.root, text="Report Accident", command=self.on_report_accident,
            fill=COLOR_RED, fill_active=COLOR_RED_DARK, fg="#ffffff",
            font=self.f_big, height=132, radius=22, bg=COLOR_BG,
        )
        self.report_btn.pack(fill="x", padx=32, pady=(0, 10))

        # --- Fallback area: shown only when a send fails ---
        self.fallback_frame = tk.Frame(self.root, bg=COLOR_BG)
        # Packed/unpacked dynamically in _show_failure().

        # --- Details card (revealed after the first alert) ---
        self.form_card = tk.Frame(self.root, bg=COLOR_BORDER)
        self.form_frame = tk.Frame(self.form_card, bg=COLOR_FORM_BG)
        self.form_frame.pack(fill="both", expand=True, padx=1, pady=1)
        self._build_form(self.form_frame)

        # --- False alarm button (revealed after the first alert) ---
        self.false_alarm_btn = RoundedButton(
            self.root, text="False alarm  ·  disregard",
            command=self.on_false_alarm, fill=COLOR_TRACK,
            fill_active="#dcdce0", fg=COLOR_AMBER, font=self.f_button,
            height=52, radius=14, bg=COLOR_BG,
        )
        # Packed in _reveal_followups().

    def _build_footer(self):
        """A quiet bottom bar: manage the roster and run a self-test. Pinned to
        the bottom so it's always reachable, but visually subordinate to the
        emergency button."""
        footer = tk.Frame(self.root, bg=COLOR_BG)
        footer.pack(side="bottom", fill="x", padx=32, pady=(6, 16))

        # Hairline divider above the footer.
        tk.Frame(footer, bg=COLOR_BORDER, height=1).pack(fill="x", pady=(0, 10))

        row = tk.Frame(footer, bg=COLOR_BG)
        row.pack(fill="x")

        text_link(row, "Manage recipients", self.open_roster_editor,
                  self.f_label).pack(side="left")
        text_link(row, "Run self-test", self.on_run_selftest,
                  self.f_label).pack(side="right")

        self.selftest_status_var = tk.StringVar(value=self.selftest.status_text())
        tk.Label(
            footer, textvariable=self.selftest_status_var, font=self.f_small,
            fg=COLOR_TEXT_SECONDARY, bg=COLOR_BG, anchor="w",
        ).pack(anchor="w", pady=(6, 0))

    def _build_form(self, parent):
        """Minimal details form - every field is friction in an emergency."""
        pad_x = 22
        tk.Label(
            parent, text="Send details", font=self.f_section,
            fg=COLOR_TEXT, bg=COLOR_FORM_BG, anchor="w",
        ).grid(row=0, column=0, columnspan=2, sticky="w", padx=pad_x,
               pady=(18, 2))
        tk.Label(
            parent, text="Optional - send what you know, when you know it.",
            font=self.f_small, fg=COLOR_TEXT_SECONDARY, bg=COLOR_FORM_BG,
            anchor="w",
        ).grid(row=1, column=0, columnspan=2, sticky="w", padx=pad_x,
               pady=(0, 12))

        def add_label(row, text):
            tk.Label(
                parent, text=text, font=self.f_label, fg=COLOR_TEXT_SECONDARY,
                bg=COLOR_FORM_BG, anchor="w",
            ).grid(row=row, column=0, sticky="w", padx=pad_x, pady=10)

        add_label(2, "Location / bay")
        self.var_location = tk.StringVar(value=self.cfg.location)
        make_field(parent, self.var_location, self.f_field).grid(
            row=2, column=1, sticky="ew", padx=pad_x, pady=10)

        add_label(3, "Nature of injury")
        self.var_injury = tk.StringVar()
        make_field(parent, self.var_injury, self.f_field).grid(
            row=3, column=1, sticky="ew", padx=pad_x, pady=10)

        add_label(4, "Person responsive?")
        self.var_responsive = tk.StringVar(value="UNKNOWN")
        SegmentedControl(
            parent, ("YES", "NO", "UNKNOWN"), self.var_responsive,
            font=self.f_small, bg=COLOR_FORM_BG,
        ).grid(row=4, column=1, sticky="w", padx=pad_x, pady=8)

        add_label(5, "EMS / 911 called?")
        self.var_ems = tk.StringVar(value="NO")
        SegmentedControl(
            parent, ("YES", "NO"), self.var_ems,
            font=self.f_small, bg=COLOR_FORM_BG,
        ).grid(row=5, column=1, sticky="w", padx=pad_x, pady=8)

        add_label(6, "Reported by")
        self.var_reporter = tk.StringVar()
        make_field(parent, self.var_reporter, self.f_field).grid(
            row=6, column=1, sticky="ew", padx=pad_x, pady=10)

        self.details_btn = RoundedButton(
            parent, text="Send details", command=self.on_send_details,
            fill=COLOR_BLUE, fill_active=COLOR_BLUE_DARK, fg="#ffffff",
            font=self.f_button, height=52, radius=14, bg=COLOR_FORM_BG,
        )
        self.details_btn.grid(row=7, column=0, columnspan=2, sticky="ew",
                              padx=pad_x, pady=(14, 18))
        parent.grid_columnconfigure(1, weight=1)

    # ---- Helpers ------------------------------------------------------------
    def _update_clock(self):
        now = datetime.now().strftime("%a %d %b  ·  %H:%M:%S")
        self.clock_var.set(f"{self.cfg.location}      {now}")
        self.root.after(1000, self._update_clock)

    def _now_str(self):
        return datetime.now().strftime("%H:%M on %Y-%m-%d")

    def _set_status(self, text, color=COLOR_TEXT_SECONDARY):
        self.status_var.set(text)
        self.status_label.configure(fg=color)

    def _emailable(self):
        return [r for r in self.roster if r.email]

    def _set_buttons_enabled(self, enabled):
        self.report_btn.set_enabled(enabled)
        self.false_alarm_btn.set_enabled(enabled)
        self.details_btn.set_enabled(enabled)

    def _refresh_send_availability(self):
        """The big button is only armed when there is at least one emailable
        recipient and no send is in flight."""
        if self._busy:
            return
        if self._emailable():
            self.report_btn.set_enabled(True)
            if self.status_var.get().startswith("No recipients"):
                self._set_status("Press the button below to alert all managers.")
        else:
            self.report_btn.set_enabled(False)
            self._set_status(
                "No recipients yet — click “Manage recipients” to add managers.",
                COLOR_AMBER,
            )

    def _refresh_selftest_banner(self):
        """Show an amber reminder when a biannual self-test is due (or never
        run). Non-blocking - the emergency button is unaffected."""
        for child in self.banner_frame.winfo_children():
            child.destroy()

        self.selftest_status_var.set(self.selftest.status_text())

        if not self.selftest.is_due(self.cfg.selftest_interval_days):
            if self.banner_frame.winfo_ismapped():
                self.banner_frame.pack_forget()
            return

        border = tk.Frame(self.banner_frame, bg=COLOR_AMBER)
        border.pack(fill="x")
        card = tk.Frame(border, bg=COLOR_AMBER_FILL)
        card.pack(fill="x", padx=1, pady=1)

        text = tk.Frame(card, bg=COLOR_AMBER_FILL)
        text.pack(side="left", fill="x", expand=True, padx=14, pady=10)
        tk.Label(
            text, text="Self-test due", font=self.f_button,
            fg=COLOR_TEXT, bg=COLOR_AMBER_FILL, anchor="w",
        ).pack(anchor="w")
        tk.Label(
            text, text="Confirm alerts still reach managers before you need them.",
            font=self.f_small, fg=COLOR_TEXT_SECONDARY, bg=COLOR_AMBER_FILL,
            anchor="w",
        ).pack(anchor="w")

        RoundedButton(
            card, text="Run now", command=self.on_run_selftest,
            fill=COLOR_AMBER, fill_active="#e08600", fg="#ffffff",
            font=self.f_small, height=40, radius=12, bg=COLOR_AMBER_FILL,
        ).pack(side="right", padx=(0, 12), pady=10)

        # Place the banner just under the header, above the status line.
        self.banner_frame.pack_forget()
        self.banner_frame.pack(fill="x", padx=32, pady=(8, 0),
                               before=self.status_label)

    def _reveal_followups(self):
        """Show the details form and the false-alarm button after the first
        alert has been attempted."""
        if not self.form_card.winfo_ismapped():
            self.form_card.pack(fill="x", padx=32, pady=(8, 10))
        if not self.false_alarm_btn.winfo_ismapped():
            self.false_alarm_btn.pack(fill="x", padx=32, pady=(0, 12))

    # ---- Button handlers ----------------------------------------------------
    def on_report_accident(self):
        if self._busy or not self._emailable():
            return
        location = self.cfg.location
        subject = self.cfg.templates["preliminary_subject"].format(
            location=location, time=self._now_str())
        body = self.cfg.templates["preliminary"].format(
            location=location, time=self._now_str())
        self.logger.info("BUTTON PRESS: REPORT ACCIDENT at %s", location)
        self._start_send(subject, body, kind="preliminary")

    def on_send_details(self):
        if self._busy:
            return
        fields = dict(
            location=self.var_location.get().strip() or self.cfg.location,
            time=self._now_str(),
            injury=self.var_injury.get().strip() or "not stated",
            responsive=self.var_responsive.get(),
            ems=self.var_ems.get(),
            reporter=self.var_reporter.get().strip() or "not stated",
        )
        subject = self.cfg.templates["details_subject"].format(**fields)
        body = self.cfg.templates["details"].format(**fields)
        self.logger.info("BUTTON PRESS: SEND DETAILS")
        self._start_send(subject, body, kind="details")

    def on_false_alarm(self):
        if self._busy:
            return
        subject = self.cfg.templates["false_alarm_subject"].format(
            location=self.cfg.location, time=self._now_str())
        body = self.cfg.templates["false_alarm"].format(
            location=self.cfg.location, time=self._now_str())
        self.logger.info("BUTTON PRESS: FALSE ALARM / DISREGARD")
        self._start_send(subject, body, kind="false_alarm")

    def on_run_selftest(self):
        if self._busy:
            return
        # Decide who receives the test.
        if self.cfg.selftest_recipient.lower() == "all":
            targets = self._emailable()
            if not targets:
                self._set_status(
                    "Self-test: no recipients yet — add managers first.",
                    COLOR_AMBER)
                return
        else:
            targets = [Recipient("Self-test", self.cfg.selftest_recipient, "")]
        subject = self.cfg.templates["selftest_subject"].format(
            location=self.cfg.location, time=self._now_str())
        body = self.cfg.templates["selftest"].format(
            location=self.cfg.location, time=self._now_str())
        self.logger.info("BUTTON PRESS: RUN SELF-TEST (%d target(s))", len(targets))
        self._start_send(subject, body, kind="selftest", recipients=targets)

    # ---- Send orchestration -------------------------------------------------
    def _start_send(self, subject, body, kind, recipients=None):
        """Kick off a send on a background thread and show a 'Sending...' state.
        Results are delivered back via self.result_queue."""
        recipients = self.roster if recipients is None else recipients
        self._busy = True
        self._set_buttons_enabled(False)
        self._set_status("Sending…", COLOR_AMBER)
        if self.fallback_frame.winfo_ismapped():
            self.fallback_frame.pack_forget()

        def worker():
            try:
                results = send_all(self.channels, recipients, subject, body,
                                   self.logger, kind)
            except Exception as exc:  # noqa: BLE001 - surface unexpected errors
                self.logger.error("SEND ERROR kind=%s  error=%s", kind, exc)
                results = [
                    Result(r.name, r.email, "email", False, str(exc))
                    for r in recipients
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
        self.root.after(150, self._poll_results)

    def _on_send_complete(self, kind, results):
        self._busy = False
        self._set_buttons_enabled(True)

        total = len(results)
        ok = sum(1 for r in results if r.ok)
        failures = [r for r in results if not r.ok]

        if kind == "selftest":
            if not failures:
                self.selftest.mark_done()
                self._set_status(
                    f"Self-test passed — reached {ok} of {total} ✓", COLOR_GREEN)
            else:
                self._set_status(
                    f"Self-test FAILED — only {ok} of {total} reached. "
                    "Fix this before relying on alerts.", COLOR_RED)
                self._show_failure(results)
            self._refresh_selftest_banner()
            self._refresh_send_availability()
            return

        # A real alert always reveals the follow-up tools.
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
            self._set_status(
                f"Send failed — only {ok} of {total} delivered. "
                "Contact the managers below.", COLOR_RED)
            self._show_failure(results)

    def _show_failure(self, results):
        """Display every manager's name, email and phone so the user can reach
        them manually. Failed targets are flagged; never fail silently."""
        for child in self.fallback_frame.winfo_children():
            child.destroy()

        card_border = tk.Frame(self.fallback_frame, bg=COLOR_BORDER)
        card_border.pack(fill="x")
        card = tk.Frame(card_border, bg=COLOR_CARD)
        card.pack(fill="x", padx=1, pady=1)

        tk.Label(
            card, text="Send failed — contact these managers",
            font=self.f_status, fg=COLOR_RED, bg=COLOR_CARD, anchor="w",
        ).pack(fill="x", padx=16, pady=(14, 8))

        for r in results:
            row = tk.Frame(card, bg=COLOR_CARD)
            row.pack(fill="x", padx=16, pady=2)
            mark = "✓" if r.ok else "✕"
            mark_color = COLOR_GREEN if r.ok else COLOR_RED
            tk.Label(
                row, text=mark, font=self.f_button, fg=mark_color,
                bg=COLOR_CARD, width=2, anchor="w",
            ).pack(side="left")
            tk.Label(
                row, text=r.name, font=self.f_button, fg=COLOR_TEXT,
                bg=COLOR_CARD, anchor="w",
            ).pack(side="left")
            tk.Label(
                row, text=r.target, font=self.f_button,
                fg=COLOR_TEXT_SECONDARY, bg=COLOR_CARD, anchor="e",
            ).pack(side="right")

        tk.Frame(card, bg=COLOR_CARD, height=10).pack()

        self.fallback_frame.pack(fill="x", padx=32, pady=(0, 12),
                                 after=self.report_btn)

    # ---- Roster editor ------------------------------------------------------
    def open_roster_editor(self):
        """Open the add/remove recipients window. Changes persist immediately to
        recipients.csv and take effect on the next send."""
        if self._roster_window is not None and self._roster_window.winfo_exists():
            self._roster_window.lift()
            self._roster_window.focus_force()
            return

        win = tk.Toplevel(self.root)
        self._roster_window = win
        win.title("Manage recipients")
        win.configure(bg=COLOR_BG)
        win.geometry("560x620")
        win.minsize(480, 480)
        win.transient(self.root)

        tk.Label(
            win, text="Manage recipients", font=self.f_title,
            fg=COLOR_TEXT, bg=COLOR_BG, anchor="w",
        ).pack(fill="x", padx=24, pady=(22, 2))
        tk.Label(
            win, text="Everyone here gets every alert. Email is required; "
                      "phone is optional (reserved for future SMS).",
            font=self.f_small, fg=COLOR_TEXT_SECONDARY, bg=COLOR_BG,
            anchor="w", justify="left", wraplength=500,
        ).pack(fill="x", padx=24, pady=(0, 12))

        # Scrollable list of current recipients.
        list_wrap = tk.Frame(win, bg=COLOR_BG)
        list_wrap.pack(fill="both", expand=True, padx=24)
        canvas = tk.Canvas(list_wrap, bg=COLOR_BG, highlightthickness=0, bd=0)
        scroll = tk.Scrollbar(list_wrap, orient="vertical", command=canvas.yview)
        self._roster_list = tk.Frame(canvas, bg=COLOR_BG)
        self._roster_list.bind(
            "<Configure>",
            lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=self._roster_list, anchor="nw",
                             width=494)
        canvas.configure(yscrollcommand=scroll.set)
        canvas.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        # Add-recipient card.
        add_border = tk.Frame(win, bg=COLOR_BORDER)
        add_border.pack(fill="x", padx=24, pady=(12, 8))
        add = tk.Frame(add_border, bg=COLOR_FORM_BG)
        add.pack(fill="x", padx=1, pady=1)
        tk.Label(add, text="Add a recipient", font=self.f_section,
                 fg=COLOR_TEXT, bg=COLOR_FORM_BG, anchor="w").grid(
            row=0, column=0, columnspan=2, sticky="w", padx=16, pady=(12, 6))

        self._add_name = tk.StringVar()
        self._add_email = tk.StringVar()
        self._add_phone = tk.StringVar()

        def add_row(row, label, var):
            tk.Label(add, text=label, font=self.f_label, fg=COLOR_TEXT_SECONDARY,
                     bg=COLOR_FORM_BG, anchor="w").grid(
                row=row, column=0, sticky="w", padx=16, pady=6)
            make_field(add, var, self.f_field).grid(
                row=row, column=1, sticky="ew", padx=16, pady=6)

        add_row(1, "Name", self._add_name)
        add_row(2, "Email", self._add_email)
        add_row(3, "Phone (optional)", self._add_phone)
        add.grid_columnconfigure(1, weight=1)

        self._add_error = tk.StringVar()
        tk.Label(add, textvariable=self._add_error, font=self.f_small,
                 fg=COLOR_RED, bg=COLOR_FORM_BG, anchor="w").grid(
            row=4, column=0, columnspan=2, sticky="w", padx=16)

        RoundedButton(
            add, text="Add recipient", command=self._on_add_recipient,
            fill=COLOR_BLUE, fill_active=COLOR_BLUE_DARK, fg="#ffffff",
            font=self.f_button, height=46, radius=12, bg=COLOR_FORM_BG,
        ).grid(row=5, column=0, columnspan=2, sticky="ew", padx=16,
               pady=(8, 14))

        RoundedButton(
            win, text="Done", command=win.destroy, fill=COLOR_TRACK,
            fill_active="#dcdce0", fg=COLOR_TEXT, font=self.f_button,
            height=46, radius=12, bg=COLOR_BG,
        ).pack(fill="x", padx=24, pady=(0, 18))

        win.protocol("WM_DELETE_WINDOW", self._close_roster_editor)
        self._rebuild_roster_list()

    def _close_roster_editor(self):
        if self._roster_window is not None:
            self._roster_window.destroy()
            self._roster_window = None

    def _rebuild_roster_list(self):
        for child in self._roster_list.winfo_children():
            child.destroy()

        if not self.roster:
            tk.Label(
                self._roster_list, text="No recipients yet. Add one below.",
                font=self.f_label, fg=COLOR_TEXT_SECONDARY, bg=COLOR_BG,
                anchor="w",
            ).pack(fill="x", pady=8)
            return

        for idx, r in enumerate(self.roster):
            border = tk.Frame(self._roster_list, bg=COLOR_BORDER)
            border.pack(fill="x", pady=4)
            card = tk.Frame(border, bg=COLOR_CARD)
            card.pack(fill="x", padx=1, pady=1)

            info = tk.Frame(card, bg=COLOR_CARD)
            info.pack(side="left", fill="x", expand=True, padx=12, pady=8)
            tk.Label(info, text=r.name or "(no name)", font=self.f_button,
                     fg=COLOR_TEXT, bg=COLOR_CARD, anchor="w").pack(anchor="w")
            sub = r.email + (f"   ·   {r.phone}" if r.phone else "")
            tk.Label(info, text=sub or "(no email)", font=self.f_small,
                     fg=COLOR_TEXT_SECONDARY, bg=COLOR_CARD,
                     anchor="w").pack(anchor="w")

            RoundedButton(
                card, text="Remove",
                command=lambda i=idx: self._on_remove_recipient(i),
                fill=COLOR_TRACK, fill_active="#dcdce0", fg=COLOR_RED,
                font=self.f_small, height=36, radius=10, bg=COLOR_CARD,
            ).pack(side="right", padx=12, pady=8)

    def _on_add_recipient(self):
        name = self._add_name.get().strip()
        email = self._add_email.get().strip()
        phone = self._add_phone.get().strip()
        # Minimal validation: a name and a plausible email are required.
        if not name:
            self._add_error.set("Please enter a name.")
            return
        if "@" not in email or "." not in email.split("@")[-1] or " " in email:
            self._add_error.set("Please enter a valid email address.")
            return
        self._add_error.set("")
        self.roster.append(Recipient(name, email, phone))
        self._persist_roster()
        self._add_name.set("")
        self._add_email.set("")
        self._add_phone.set("")
        self._rebuild_roster_list()
        self._refresh_send_availability()
        self.logger.info("ROSTER ADD  name=%s email=%s", name, email)

    def _on_remove_recipient(self, index):
        if 0 <= index < len(self.roster):
            removed = self.roster.pop(index)
            self._persist_roster()
            self._rebuild_roster_list()
            self._refresh_send_availability()
            self.logger.info("ROSTER REMOVE  name=%s email=%s",
                             removed.name, removed.email)

    def _persist_roster(self):
        try:
            Roster.save(self.roster)
        except OSError as exc:
            self.logger.error("ROSTER SAVE FAILED: %s", exc)
            if hasattr(self, "_add_error"):
                self._add_error.set(f"Could not save recipients.csv: {exc}")


# ===========================================================================
# Fatal-error window (used when config can't load)
# ===========================================================================
def show_fatal(message):
    """Show a clear error window. Used for startup failures so the tool never
    dies silently under pythonw.exe."""
    root = tk.Tk()
    root.title("Accident Notifier — Configuration Problem")
    root.configure(bg=COLOR_BG)
    root.geometry("640x460")

    container = tk.Frame(root, bg=COLOR_BG)
    container.pack(fill="both", expand=True, padx=32, pady=28)

    tk.Label(
        container, text="Cannot start", font=pick_font(26, "bold"),
        fg=COLOR_RED, bg=COLOR_BG, anchor="w",
    ).pack(fill="x")

    card_border = tk.Frame(container, bg=COLOR_BORDER)
    card_border.pack(fill="both", expand=True, pady=(16, 18))
    card = tk.Frame(card_border, bg=COLOR_CARD)
    card.pack(fill="both", expand=True, padx=1, pady=1)
    tk.Label(
        card, text=message, font=pick_font(12), fg=COLOR_TEXT, bg=COLOR_CARD,
        wraplength=540, justify="left",
    ).pack(padx=18, pady=18, fill="both", expand=True)

    RoundedButton(
        container, text="Close", command=root.destroy, fill=COLOR_TRACK,
        fill_active="#dcdce0", fg=COLOR_TEXT, font=pick_font(14, "bold"),
        height=48, radius=12, bg=COLOR_BG,
    ).pack(fill="x")
    root.mainloop()


# ===========================================================================
# Entry point
# ===========================================================================
def main():
    logger = setup_logging()
    logger.info("==== Accident Notifier starting ====")

    try:
        cfg = Config.load()
    except Config.ConfigError as exc:
        logger.error("Config error: %s", exc)
        show_fatal(str(exc))
        return

    roster = Roster.load()
    selftest = SelfTestState()
    channels = [EmailChannel(cfg)]  # email-only; SMS is a reserved extension

    logger.info(
        "Loaded config: location=%s recipients=%d selftest_due=%s",
        cfg.location, len(roster),
        selftest.is_due(cfg.selftest_interval_days),
    )

    root = tk.Tk()
    AccidentNotifierApp(root, cfg, channels, roster, selftest, logger)
    root.mainloop()
    logger.info("==== Accident Notifier closed ====")


if __name__ == "__main__":
    main()
