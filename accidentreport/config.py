"""
config.py -- where the standalone Accident Report app keeps its data.

Same iron rule as the Bay Tracker it was extracted from: the SQLite database
lives OUTSIDE the repository folder, so pulling/updating the code can never
touch the accumulated incident log.

The data folder comes from the ACCIDENTREPORT_DATA environment variable; if it
is unset we fall back to C:\\AccidentReportData on Windows (or ~/AccidentReportData
elsewhere) so a fresh machine runs with zero configuration.

NOTE: do NOT point ACCIDENTREPORT_DATA at a OneDrive / Dropbox / synced folder --
cloud sync clients corrupt live SQLite files. Use a plain local path.
"""

import os
from pathlib import Path


def _default_data_dir() -> Path:
    if os.name == "nt":
        system_drive = os.environ.get("SystemDrive", "C:")
        return Path(f"{system_drive}\\AccidentReportData")
    return Path.home() / "AccidentReportData"


def _resolve_data_dir() -> Path:
    raw = os.environ.get("ACCIDENTREPORT_DATA", "").strip().strip('"').strip("'").strip()
    return Path(raw) if raw else _default_data_dir()


DATA_DIR: Path = _resolve_data_dir()

DB_PATH: Path = DATA_DIR / "accidentreport.db"
SECRET_KEY_PATH: Path = DATA_DIR / "secret_key"
RECIPIENTS_JSON: Path = DATA_DIR / "recipients.json"   # optional leadership list (see db.sync_recipients)

# Every timestamp is generated server-side and stored as local plant wall-clock,
# ISO 8601 to the second: "YYYY-MM-DD HH:MM:SS".
TS_FORMAT = "%Y-%m-%d %H:%M:%S"


def ensure_data_dirs() -> None:
    """Create the data folder if it doesn't exist yet. Safe to call repeatedly."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def get_secret_key() -> bytes:
    """A stable key to sign Flask session cookies, persisted in the data folder
    (never committed). Generated once on first use."""
    ensure_data_dirs()
    if SECRET_KEY_PATH.exists():
        return SECRET_KEY_PATH.read_bytes()
    key = os.urandom(32)
    SECRET_KEY_PATH.write_bytes(key)
    return key
