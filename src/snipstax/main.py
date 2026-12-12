#! pythonw
"""
SnipStax - Background Windows System Tray Screenshot, Virtual Stack & OCR Tool
Designed to be launched via `pythonw.exe` from a Windows desktop shortcut.

Core dependencies:
    pip install pillow mss pystray pynput

Optional OCR dependencies:
    CPU-fast ONNX OCR:  pip install rapidocr onnxruntime numpy
    Local VLM OCR:      pip install torch torchvision "transformers>=5.0.0" accelerate
"""

from __future__ import annotations

# 1) Import-order side effects: paths creates the app data directories,
#    deps runs the dependency guard (message box + sys.exit(1) if missing).
from snipstax import paths
from snipstax import logutil
from snipstax import deps

# 2) Core modules
from snipstax import win32
from snipstax import shortcut
from snipstax import config
from snipstax import hotkeys
from snipstax import capture
from snipstax import stack
from snipstax import ocr
from snipstax import toast
from snipstax import overlay
from snipstax import dialogs
from snipstax import settings_ui
from snipstax import tray_icon
from snipstax import app

# 3) Re-export every name the old monolith defined at module level so that
#    tests, tooling and PyInstaller keep finding them at snipstax.main.
from snipstax.paths import APP_DATA_DIR, APP_NAME, CONFIG_PATH, LOG_PATH
from snipstax.logutil import (
    _enable_dpi_awareness,
    _setup_pythonw_stdio,
    log,
    show_windows_messagebox,
)
from snipstax.deps import (
    _MISSING_DEPS,
    Image,
    ImageDraw,
    ImageEnhance,
    ImageFont,
    ImageTk,
    mss,
    pynput_kb,
    pystray,
)
from snipstax.win32 import (
    _acquire_single_instance_mutex,
    CF_DIB,
    CF_UNICODETEXT,
    DWMWA_CLOAKED,
    DWMWA_EXTENDED_FRAME_BOUNDS,
    GMEM_MOVEABLE,
    GWL_EXSTYLE,
    SM_CXVIRTUALSCREEN,
    SM_CYVIRTUALSCREEN,
    SM_XVIRTUALSCREEN,
    SM_YVIRTUALSCREEN,
    WS_EX_NOACTIVATE,
    WS_EX_TOOLWINDOW,
    _CLIPBOARD_LOCK,
    _GetWindowLong,
    _IGNORED_SHELL_CLASSES,
    _SetWindowLong,
    _get_window_bounds,
    _get_window_class,
    _get_window_pid,
    _get_window_title,
    _is_window_cloaked,
    _open_clipboard_with_retry,
    clear_clipboard,
    dwmapi,
    get_active_window_info,
    get_clipboard_seq,
    get_cursor_pos,
    get_virtual_screen_rect,
    is_vk_down,
    kernel32,
    make_tk_window_noactivate,
    set_clipboard_image,
    set_clipboard_text,
    user32,
)
from snipstax.shortcut import create_desktop_shortcut
from snipstax.config import (
    DEFAULT_SETTINGS,
    HOTKEY_DEFINITIONS,
    OCR_MODELS_BY_KEY,
    OCR_MODEL_REGISTRY,
    SettingsManager,
    deep_merge,
)
from snipstax.hotkeys import (
    GlobalInputManager,
    _MOD_ALIASES,
    _MODIFIER_VKS,
    _VK_SPECIAL,
    _VK_TO_NAME,
    _c,
    _i,
    _name,
    _vk,
    extract_vk_from_pynput_key,
    format_hotkey,
    get_current_modifiers,
    parse_hotkey_string,
)
from snipstax.capture import (
    _grab_mss_region,
    capture_active_window,
    capture_fullscreen,
    capture_virtual_screen,
    make_timestamped_filename,
    save_image_to_path,
)
from snipstax.stack import StackItem, VirtualStackManager
from snipstax.ocr import (
    OCREngine,
    _doctags_to_clean_text,
    _prepare_ocr_image,
)
from snipstax.toast import ToastManager
from snipstax.overlay import SnipOverlay
from snipstax.dialogs import OCRResultWindow, StackViewerWindow
from snipstax.settings_ui import SettingsWindow
from snipstax.tray_icon import build_tray_icon_image
from snipstax.app import SnipStaxApp

# 4) Stdlib / typing / tkinter names the old monolith exposed at module level
#    (kept importable from snipstax.main for parity; _c/_i/_name/_vk above are
#    the original module-level loop-variable artifacts).
import base64
import copy
import ctypes
import ctypes.wintypes as wintypes
import io
import json
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk


# ==============================================================================
# 1. ENTRY POINT: main() — Called by pip gui-scripts and desktop shortcuts
# ==============================================================================

def main() -> None:
    global _SINGLE_INSTANCE_MUTEX
    if "--llama-ocr-worker" in sys.argv:
        from snipstax.llama_worker import main as worker_main, serve as worker_serve
        idx = sys.argv.index("--llama-ocr-worker")
        if idx + 1 < len(sys.argv) and sys.argv[idx + 1] == "--serve":
            sys.exit(worker_serve())
        sys.exit(worker_main(sys.argv[idx + 1], sys.argv[idx + 2]))
    if "--smoke-test" in sys.argv:
        # Import bundled backends without starting a tray, downloading models, or touching
        # the clipboard. Each step is logged to app.log so a CI smoke-test failure or
        # timeout pinpoints the exact import that hung or crashed inside the frozen bundle.
        log("smoke test: starting backend imports")
        try:
            if "--smoke-rapidocr" in sys.argv:
                import rapidocr
                import onnxruntime
                log("smoke test: rapidocr + onnxruntime OK")
            if "--smoke-vlm" in sys.argv:
                import torch
                log(f"smoke test: torch {torch.__version__} OK")
                import torchvision
                log(f"smoke test: torchvision {torchvision.__version__} OK")
                import transformers
                from transformers import AutoProcessor
                log(f"smoke test: transformers {transformers.__version__} OK (AutoProcessor importable)")
        except BaseException:
            log(f"smoke test: backend import failed:\n{traceback.format_exc()}")
            os._exit(1)
        # A bare import of torch/transformers can leave non-daemon background threads
        # running, which keeps the interpreter alive forever after main() returns.
        # The smoke test only verifies imports, so terminate the process unconditionally.
        log("smoke test: all backend imports OK, exiting")
        os._exit(0)
    _setup_pythonw_stdio()
    _enable_dpi_awareness()

    _SINGLE_INSTANCE_MUTEX = _acquire_single_instance_mutex()
    if _SINGLE_INSTANCE_MUTEX is None:
        show_windows_messagebox(
            APP_NAME,
            f"{APP_NAME} is already running in the system tray.",
            0x40,
        )
        return

    try:
        app = SnipStaxApp()
        app.run()
    except Exception:
        tb = traceback.format_exc()
        log(f"Fatal startup error:\n{tb}")
        show_windows_messagebox(f"{APP_NAME} - Fatal Error", tb, 0x10)
        sys.exit(1)


_SINGLE_INSTANCE_MUTEX: Optional[int] = None
# _SINGLE_INSTANCE_MUTEX is initialized inside main() only,
# not at module import time. It starts as None and is set when main() runs.


# ==============================================================================
# 14. ENTRY POINT
# ==============================================================================

if __name__ == "__main__":
    main()
