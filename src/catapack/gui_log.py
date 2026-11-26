"""Per-user GUI log and visible reporting of unexpected Tk callback errors.

The desktop entry point runs without a console (pythonw), so tracebacks that
Tkinter would print to stderr are written to a rotating log file instead and
summarized in a dialog. Library code and tests keep a silent NullHandler.
"""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sys

log = logging.getLogger("catapack.gui")
log.addHandler(logging.NullHandler())
_log_file: Path | None = None


def _log_directory():
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home()/"AppData"/"Local")
        return base/"CataPack"/"Logs"
    if sys.platform == "darwin":
        return Path.home()/"Library"/"Logs"/"CataPack"
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home()/".local"/"state")/"catapack"


def log_location():
    """Return the log file path for messages, or a note when file logging is off."""
    return str(_log_file) if _log_file else "the terminal (file log unavailable)"


def enable_file_log(directory=None):
    """Attach a 1 MB × 3 rotating file handler once; failures leave logging to stderr."""
    global _log_file
    if _log_file is not None:
        return _log_file
    try:
        folder = Path(directory) if directory else _log_directory()
        folder.mkdir(parents=True, exist_ok=True)
        path = folder/"catapack-gui.log"
        handler = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    except OSError:
        log.addHandler(logging.StreamHandler())
        return None
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    _log_file = path
    return path


def install_error_reporting(root, app, *, directory=None, dialog=True):
    """Log and display exceptions raised inside Tk callbacks of the desktop app."""
    enable_file_log(directory)
    from . import __version__
    log.info("CataPack %s GUI started (Python %s, %s)", __version__, sys.version.split()[0], sys.platform)

    def report(kind, value, traceback):
        log.error("Unexpected error in a GUI action", exc_info=(kind, value, traceback))
        message = f"{kind.__name__}: {value}" if str(value) else kind.__name__
        try:
            app.last_error = message
            app.status.set(f"Unexpected error: {message} · details: {log_location()}")
            if dialog:
                from tkinter import messagebox
                messagebox.showerror("CataPack — unexpected error",
                                     f"{message}\n\nThe full traceback was written to:\n{log_location()}",
                                     parent=root)
        except Exception:  # the window may already be closing
            pass

    root.report_callback_exception = report
    return report
