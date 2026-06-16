"""
Windows desktop entry point for the Shop-Floor Accident Notifier.

Double-clicking a .pyw file launches it with pythonw.exe, which runs WITHOUT
opening a console window. This is the file the desktop shortcut should target.

All application logic lives in accident_notifier.py (same folder); this is just
a thin launcher so the production shortcut shows no console while developers can
still run `python accident_notifier.py` to see errors in a terminal.
"""

import os
import sys

# Ensure imports resolve regardless of the shortcut's "Start in" directory.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from accident_notifier import main

if __name__ == "__main__":
    main()
