"""Early pythonw safety: logging, DPI awareness & Windows message box.

Extracted verbatim from src/snipstax/main.py section 2 (original lines
71-73 and 83-154). Named logutil to avoid clashing with the stdlib
logging module. _enable_dpi_awareness lives here because the original
section 2 banner covers LOGGING, DPI AWARENESS & WINDOWS MESSAGEBOX."""

from __future__ import annotations

import ctypes
import os
import sys
from datetime import datetime

from snipstax.paths import LOG_PATH
# ==============================================================================
# 2. EARLY PYTHONW SAFETY: LOGGING, DPI AWARENESS & WINDOWS MESSAGEBOX
# ==============================================================================

def _setup_pythonw_stdio() -> None:
    """Redirect stdout/stderr when launched with pythonw.exe (where stdio is None)."""
    try:
        if LOG_PATH.exists() and LOG_PATH.stat().st_size > 2 * 1024 * 1024:
            backup = LOG_PATH.with_suffix(".log.old")
            if backup.exists():
                backup.unlink(missing_ok=True)
            LOG_PATH.replace(backup)
    except Exception:
        pass

    if sys.stdout is None or sys.stderr is None:
        try:
            log_file = open(LOG_PATH, "a", encoding="utf-8", buffering=1)
            if sys.stdout is None:
                sys.stdout = log_file
            if sys.stderr is None:
                sys.stderr = log_file
        except Exception:
            devnull = open(os.devnull, "w", encoding="utf-8")
            if sys.stdout is None:
                sys.stdout = devnull
            if sys.stderr is None:
                sys.stderr = devnull


def log(msg: str) -> None:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}"
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    try:
        print(line, flush=True)
    except Exception:
        pass


def show_windows_messagebox(title: str, text: str, flags: int = 0x10) -> None:
    try:
        ctypes.windll.user32.MessageBoxW(None, text, title, flags)
    except Exception:
        pass


def _enable_dpi_awareness() -> None:
    """Enable Per-Monitor V2 DPI awareness before any GUI or screen capture calls."""
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        res = ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        if res:
            return
    except Exception:
        pass
    try:
        # PROCESS_PER_MONITOR_DPI_AWARE = 2
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


# _enable_dpi_awareness() is called inside main() only, not at module import time.
