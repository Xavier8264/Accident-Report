"""
notify_config.py -- secrets/settings for leadership alerts (Postmark + Twilio).

Same model as the Bay Tracker: secrets live OUTSIDE the repo. Read them from
environment variables (set them in the Windows service definition), or from an
optional DATA_DIR/notify.env loaded with python-dotenv if that package + file
are both present. Everything uses os.environ.get so an unconfigured machine
still boots -- the app just shows "no channel configured" instead of crashing.
"""

import os

from . import config

try:
    from dotenv import load_dotenv

    _envfile = config.DATA_DIR / "notify.env"
    if _envfile.exists():
        load_dotenv(_envfile)
except ImportError:
    pass


# --- Email (Postmark) ------------------------------------------------------
POSTMARK_TOKEN = os.environ.get("POSTMARK_TOKEN")
POSTMARK_FROM = os.environ.get("POSTMARK_FROM")       # a verified sender, e.g. ehs@yourco.com

# Link included in every alert (e.g. this app's LAN address, or an EHS log page).
APP_URL = os.environ.get("APP_URL", "http://localhost:5000/incident")

# --- SMS (Twilio) ----------------------------------------------------------
TWILIO_SID = os.environ.get("TWILIO_SID")
TWILIO_AUTH_TOKEN = os.environ.get("TWILIO_AUTH_TOKEN")
TWILIO_FROM = os.environ.get("TWILIO_FROM")           # +1XXXXXXXXXX


def email_configured() -> bool:
    return bool(POSTMARK_TOKEN and POSTMARK_FROM)


def sms_configured() -> bool:
    return bool(TWILIO_SID and TWILIO_AUTH_TOKEN and TWILIO_FROM)
