"""Core dependency check (friendly Windows popup under pythonw if missing).

Extracted verbatim from src/snipstax/main.py section 3 (original lines
157-159 and 161-187). Importing this module runs the guard: if any
required package is missing it logs, shows a Windows message box and
exits with status 1. On success it re-exports the imported names for
the rest of the package: mss, Image, ImageDraw, ImageEnhance, ImageFont,
ImageTk, pystray and pynput_kb."""

from __future__ import annotations

import sys
from typing import List

from snipstax.logutil import log, show_windows_messagebox
from snipstax.paths import APP_NAME
# ==============================================================================
# 3. CORE DEPENDENCY CHECK (friendly Windows popup under pythonw if missing)
# ==============================================================================

_MISSING_DEPS: List[str] = []
try:
    import mss
except ImportError:
    _MISSING_DEPS.append("mss")
try:
    from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageTk
except ImportError:
    _MISSING_DEPS.append("pillow")
try:
    import pystray
except ImportError:
    _MISSING_DEPS.append("pystray")
try:
    from pynput import keyboard as pynput_kb
except ImportError:
    _MISSING_DEPS.append("pynput")

if _MISSING_DEPS:
    pkg_str = " ".join(_MISSING_DEPS)
    msg = (
        f"{APP_NAME} is missing required Python package(s): {', '.join(_MISSING_DEPS)}\n\n"
        f"Install them with:\n    pip install {pkg_str}"
    )
    log(msg)
    # The message box is modal: in a headless smoke test (CI) it would block the
    # process forever before sys.exit() is reached. Only show it for interactive
    # launches; smoke mode relies on the log + non-zero exit code instead.
    if "--smoke-test" not in sys.argv:
        show_windows_messagebox(f"{APP_NAME} - Missing Dependencies", msg, 0x10)
    sys.exit(1)
