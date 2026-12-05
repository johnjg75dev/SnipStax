#! pythonw
"""
SnipStack OCR - Background Windows System Tray Screenshot, Virtual Stack & OCR Tool
Designed to be launched via `pythonw.exe` from a Windows desktop shortcut.

Core dependencies:
    pip install pillow mss pystray pynput

Optional OCR dependencies:
    CPU-fast ONNX OCR:  pip install rapidocr onnxruntime numpy
    Local VLM OCR:      pip install torch torchvision "transformers>=5.0.0" accelerate
"""

from __future__ import annotations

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


# ==============================================================================
# 1. ENTRY POINT: main() — Called by pip gui-scripts and desktop shortcuts
# ==============================================================================

def main() -> None:
    global _SINGLE_INSTANCE_MUTEX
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
        app = SnipStackApp()
        app.run()
    except Exception:
        tb = traceback.format_exc()
        log(f"Fatal startup error:\n{tb}")
        show_windows_messagebox(f"{APP_NAME} - Fatal Error", tb, 0x10)
        sys.exit(1)


# _SINGLE_INSTANCE_MUTEX is now initialized inside main() only,
# not at module import time. It starts as None and is set when main() runs.


# ==============================================================================
# 2. EARLY PYTHONW SAFETY: LOGGING, DPI AWARENESS & WINDOWS MESSAGEBOX
# ==============================================================================

APP_NAME = "SnipStack OCR"
APP_DATA_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "SnipStackOCR"
APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
LOG_PATH = APP_DATA_DIR / "app.log"
CONFIG_PATH = Path(os.environ.get("APPDATA") or APP_DATA_DIR) / "SnipStackOCR" / "settings.json"
CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)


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


log = None  # Will be set after _setup_pythonw_stdio; log calls use the module-level logger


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
    show_windows_messagebox(f"{APP_NAME} - Missing Dependencies", msg, 0x10)
    sys.exit(1)


import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, tt


# ==============================================================================
# 4. WIN32 CTYPES WRAPPERS (64-BIT SAFE)
# ==============================================================================

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
try:
    dwmapi = ctypes.windll.dwmapi
except Exception:
    dwmapi = None

# Explicit 64-bit safe argtypes/restypes
kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalUnlock.restype = ctypes.c_bool
kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalFree.restype = wintypes.HGLOBAL

user32.OpenClipboard.argtypes = [wintypes.HWND]
user32.OpenClipboard.restype = wintypes.BOOL
user32.CloseClipboard.argtypes = []
user32.CloseClipboard.restype = wintypes.BOOL
user32.EmptyClipboard.argtypes = []
user32.EmptyClipboard.restype = wintypes.BOOL
user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
user32.SetClipboardData.restype = wintypes.HANDLE
user32.GetClipboardSequenceNumber.argtypes = []
user32.GetClipboardSequenceNumber.restype = wintypes.DWORD

user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetWindowRect.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsIconic.restype = wintypes.BOOL
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.GetCursorPos.restype = wintypes.BOOL
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL

if hasattr(user32, "GetWindowLongPtrW"):
    user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    _GetWindowLong = user32.GetWindowLongPtrW
    _SetWindowLong = user32.SetWindowLongPtrW
else:
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongW.restype = ctypes.c_long
    user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
    user32.SetWindowLongW.restype = ctypes.c_long
    _GetWindowLong = user32.GetWindowLongW
    _SetWindowLong = user32.SetWindowLongW

if dwmapi is not None:
    dwmapi.DwmGetWindowAttribute.argtypes = [
        wintypes.HWND,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long

CF_DIB = 8
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_CLOAKED = 14
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000

_CLIPBOARD_LOCK = threading.Lock()


def get_virtual_screen_rect() -> Tuple[int, int, int, int]:
    vx = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    vy = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    vw = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
    vh = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
    return vx, vy, vw, vh


def get_cursor_pos() -> Tuple[int, int]:
    pt = wintypes.POINT()
    if user32.GetCursorPos(ctypes.byref(pt)):
        return int(pt.x), int(pt.y)
    return 0, 0


def is_vk_down(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def get_clipboard_seq() -> int:
    return int(user32.GetClipboardSequenceNumber())


def _open_clipboard_with_retry(retries: int = 12, delay_s: float = 0.02) -> bool:
    for _ in range(retries):
        if user32.OpenClipboard(None):
            return True
        time.sleep(delay_s)
    return False


def set_clipboard_image(img: Image.Image) -> int:
    """Write PIL Image directly to Windows Clipboard as CF_DIB (no temp file)."""
    buf = io.BytesIO()
    rgb = img.convert("RGB")
    rgb.save(buf, format="BMP")
    dib_data = buf.getvalue()[14:]  # Strip 14-byte BITMAPFILEHEADER

    with _CLIPBOARD_LOCK:
        h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(dib_data))
        if not h_mem:
            raise MemoryError("GlobalAlloc failed for clipboard image.")
        ptr = kernel32.GlobalLock(h_mem)
        if not ptr:
            kernel32.GlobalFree(h_mem)
            raise MemoryError("GlobalLock failed for clipboard image.")
        try:
            ctypes.memmove(ptr, dib_data, len(dib_data))
        finally:
            kernel32.GlobalUnlock(h_mem)

        if not _open_clipboard_with_retry():
            kernel32.GlobalFree(h_mem)
            raise RuntimeError("Could not open Windows clipboard (locked by another app).")

        try:
            user32.EmptyClipboard()
            res = user32.SetClipboardData(CF_DIB, h_mem)
            if not res:
                kernel32.GlobalFree(h_mem)
                raise RuntimeError("SetClipboardData(CF_DIB) failed.")
        finally:
            user32.CloseClipboard()

    return get_clipboard_seq()


def set_clipboard_text(text: str) -> int:
    """Write Unicode text directly to Windows Clipboard as CF_UNICODETEXT."""
    encoded = (text + "\0").encode("utf-16-le")
    with _CLIPBOARD_LOCK:
        h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(encoded))
        if not h_mem:
            raise MemoryError("GlobalAlloc failed for clipboard text.")
        ptr = kernel32.GlobalLock(h_mem)
        if not ptr:
            kernel32.GlobalFree(h_mem)
            raise MemoryError("GlobalLock failed for clipboard text.")
        try:
            ctypes.memmove(ptr, encoded, len(encoded))
        finally:
            kernel32.GlobalUnlock(h_mem)

        if not _open_clipboard_with_retry():
            kernel32.GlobalFree(h_mem)
            raise RuntimeError("Could not open Windows clipboard.")

        try:
            user32.EmptyClipboard()
            res = user32.SetClipboardData(CF_UNICODETEXT, h_mem)
            if not res:
                kernel32.GlobalFree(h_mem)
                raise RuntimeError("SetClipboardData(CF_UNICODETEXT) failed.")
        finally:
            user32.CloseClipboard()

    return get_clipboard_seq()


def clear_clipboard() -> None:
    with _CLIPBOARD_LOCK:
        if _open_clipboard_with_retry():
            try:
                user32.EmptyClipboard()
            finally:
                user32.CloseClipboard()


def make_tk_window_noactivate(win: tk.Misc) -> None:
    """Apply WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW so toast never steals focus."""
    try:
        win.update_idletasks()
        hwnd = win.winfo_id()
        # For Tkinter Toplevel, parent frame HWND is GetParent(winfo_id()) if overridden
        parent = user32.GetParent(hwnd)
        target_hwnd = parent if parent else hwnd
        style = _GetWindowLong(target_hwnd, GWL_EXSTYLE)
        _SetWindowLong(target_hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
    except Exception:
        pass


def _get_window_title(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value.strip()


def _get_window_class(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def _get_window_pid(hwnd: int) -> int:
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def _is_window_cloaked(hwnd: int) -> bool:
    if dwmapi is None:
        return False
    cloaked = wintypes.DWORD(0)
    hr = dwmapi.DwmGetWindowAttribute(
        hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
    )
    return hr == 0 and cloaked.value != 0


def _get_window_bounds(hwnd: int) -> Optional[Tuple[int, int, int, int]]:
    rect = wintypes.RECT()
    if dwmapi is not None:
        hr = dwmapi.DwmGetWindowAttribute(
            hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(rect), ctypes.sizeof(rect)
        )
        if hr == 0:
            w = rect.right - rect.left
            h = rect.bottom - rect.top
            if w > 0 and h > 0:
                return int(rect.left), int(rect.top), int(w), int(h)
    if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        w = rect.right - rect.left
        h = rect.bottom - rect.top
        if w > 0 and h > 0:
            return int(rect.left), int(rect.top), int(w), int(h)
    return None


_IGNORED_SHELL_CLASSES = {
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "NotifyIconOverflowWindow",
    "TopLevelWindowForOverflowXamlIsland",
    "Windows.UI.Core.CoreWindow",
    "Progman",
    "WorkerW",
    "#32768",  # popup menus
}


def get_active_window_info(skip_shell_and_self: bool = False) -> Optional[Tuple[int, int, int, int, str]]:
    """
    Return (left, top, width, height, title) of the active foreground window.
    When triggered from the system tray menu, Windows focuses the taskbar/tray,
    so `skip_shell_and_self=True` finds the top real Z-order application window.
    """
    own_pid = os.getpid()
    hwnd = user32.GetForegroundWindow()

    def _is_valid_app_window(h: int) -> bool:
        if not h or not user32.IsWindowVisible(h) or user32.IsIconic(h):
            return False
        if _is_window_cloaked(h):
            return False
        if _get_window_pid(h) == own_pid:
            return False
        cls = _get_window_class(h)
        if cls in _IGNORED_SHELL_CLASSES:
            return False
        bounds = _get_window_bounds(h)
        if not bounds or bounds[2] < 20 or bounds[3] < 20:
            return False
        return True

    if hwnd and (not skip_shell_and_self or _is_valid_app_window(hwnd)):
        if not skip_shell_and_self and _get_window_pid(hwnd) == own_pid:
            skip_shell_and_self = True
        else:
            bounds = _get_window_bounds(hwnd)
            if bounds and bounds[2] >= 10 and bounds[3] >= 10:
                return (*bounds, _get_window_title(hwnd) or "Active Window")

    if skip_shell_and_self:
        found: List[int] = []
        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def _enum_cb(h: int, _lp: int) -> bool:
            if _is_valid_app_window(h):
                title = _get_window_title(h)
                if title:
                    found.append(h)
                    return False
            return True

        user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
        user32.EnumWindows.restype = wintypes.BOOL
        user32.EnumWindows(WNDENUMPROC(_enum_cb), 0)
        if found:
            h = found[0]
            bounds = _get_window_bounds(h)
            if bounds:
                return (*bounds, _get_window_title(h) or "Active Window")

    return None


# ==============================================================================
# 5. DESKTOP SHORTCUT CREATION (updated for pip installs)
# ==============================================================================

def create_desktop_shortcut() -> Path:
    """Create a Windows desktop .lnk shortcut pointing to EXE, pip gui-script, or pythonw."""
    pip_exe = Path(sys.executable).with_name("snipstax.exe")
    if getattr(sys, "frozen", False):
        target_exe = sys.executable
        args_str = ""
        work_dir = str(Path(sys.executable).parent)
    elif pip_exe.exists() and "site-packages" in str(Path(__file__).resolve()):
        target_exe = str(pip_exe)
        args_str = ""
        work_dir = str(Path.home())
    else:
        py_exe = Path(sys.executable)
        pythonw_exe = py_exe.with_name("pythonw.exe")
        target_exe = str(pythonw_exe if pythonw_exe.exists() else py_exe)
        if __package__:
            args_str = f"-m {__package__}"
            work_dir = str(Path.home())
        else:
            script_path = Path(os.path.abspath(__file__))
            args_str = f'"{script_path}"'
            work_dir = str(script_path.parent)

    desktop_dir = Path(os.environ.get("USERPROFILE") or Path.home()) / "Desktop"
    # Check OneDrive Desktop if standard Desktop doesn't exist
    if not desktop_dir.exists():
        onedrive_desktop = Path(os.environ.get("USERPROFILE") or Path.home()) / "OneDrive" / "Desktop"
        if onedrive_desktop.exists():
            desktop_dir = onedrive_desktop

    shortcut_path = desktop_dir / f"{APP_NAME}.lnk"
    # Escape single quotes for PowerShell
    sp = str(shortcut_path).replace("'", "''")
    te = target_exe.replace("'", "''")
    ar = args_str.replace("'", "''")
    wd = work_dir.replace("'", "''")

    ps_cmd = (
        "$WshShell = New-Object -comObject WScript.Shell; "
        f"$Shortcut = $WshShell.CreateShortcut('{sp}'); "
        f"$Shortcut.TargetPath = '{te}'; "
        f"$Shortcut.Arguments = '{ar}'; "
        f"$Shortcut.WorkingDirectory = '{wd}'; "
        f"$Shortcut.Description = '{APP_NAME} - Background Screenshot, Stack & OCR'; "
        "$Shortcut.Save()"
    )

    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    res = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_cmd],
        capture_output=True,
        text=True,
        startupinfo=startupinfo,
        timeout=15,
    )
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or "PowerShell failed to create shortcut.")
    return shortcut_path


# ==============================================================================
# 6. SETTINGS, HOTKEY DEFINITIONS & OPEN-WEIGHT OCR MODEL REGISTRY
# ==============================================================================

OCR_MODEL_REGISTRY: List[Dict[str, str]] = [
    {
        "key": "rapidocr",
        "name": "RapidOCR (PP-OCR ONNX)",
        "size": "~18 MB",
        "hardware": "CPU (Instant <0.3s, Zero VRAM)",
        "license": "Apache-2.0",
        "backend": "rapidocr",
        "repo_id": "rapidocr",
        "prompt": "",
        "install_hint": "pip install rapidocr onnxruntime numpy",
        "notes": "Ultra-lightweight CPU OCR engine. Best for clean screenshots, UI, code, and quick snippets.",
    },
    {
        "key": "granite-docling-258m",
        "name": "IBM Granite-Docling (258M)",
        "size": "~0.55 GB",
        "hardware": "CPU or 2 GB VRAM",
        "license": "Apache-2.0",
        "backend": "transformers_granite_docling",
        "repo_id": "ibm-granite/granite-docling-258M",
        "prompt": "Convert this page to docling.",
        "install_hint": "pip install torch transformers accelerate (optional: docling-core)",
        "notes": "Compact document VLM. Handles formatted pages, equations, tables, and code blocks cleanly.",
    },
    {
        "key": "got-ocr-2",
        "name": "GOT-OCR 2.0 (580M)",
        "size": "~1.2 GB",
        "hardware": "2–4 GB VRAM (or CPU)",
        "license": "Apache-2.0",
        "backend": "transformers_got_ocr",
        "repo_id": "stepfun-ai/GOT-OCR-2.0-hf",
        "prompt": "",
        "install_hint": "pip install torch transformers accelerate",
        "notes": "Unified OCR specialist great at dense multi-line text, math formulas, and plain documents.",
    },
    {
        "key": "glm-ocr",
        "name": "GLM-OCR (0.9B)",
        "size": "~1.8 GB",
        "hardware": "4 GB VRAM",
        "license": "MIT",
        "backend": "transformers_glm_ocr",
        "repo_id": "zai-org/GLM-OCR",
        "prompt": "Text Recognition:",
        "install_hint": 'pip install torch "transformers>=5.0.0" accelerate',
        "notes": "SOTA compact 0.9B OCR VLM. Top-tier accuracy on tables, complex layouts, and formulas.",
    },
    {
        "key": "lighton-ocr-2",
        "name": "LightOnOCR-2 (1B)",
        "size": "~2.0 GB",
        "hardware": "4–6 GB VRAM",
        "license": "Apache-2.0",
        "backend": "transformers_lighton_ocr",
        "repo_id": "lightonai/LightOnOCR-2-1B",
        "prompt": "",
        "install_hint": 'pip install torch "transformers>=5.0.0" accelerate',
        "notes": "High-speed end-to-end OCR VLM. Clean Markdown & LaTeX transcription from complex pages.",
    },
    {
        "key": "qwen3-vl-2b",
        "name": "Qwen3-VL-2B-Instruct (2B)",
        "size": "~4.5 GB",
        "hardware": "6–8 GB VRAM",
        "license": "Apache-2.0",
        "backend": "transformers_vlm_chat",
        "repo_id": "Qwen/Qwen3-VL-2B-Instruct",
        "prompt": "Extract all visible text from this image accurately, preserving line breaks and structure. Output only the extracted text.",
        "install_hint": 'pip install torch "transformers>=5.0.0" accelerate',
        "notes": "Generalist multilingual VLM (32+ languages). Excels on blurry, low-contrast, tilted, or stylized text.",
    },
    {
        "key": "custom_hf",
        "name": "Custom Hugging Face Model ID",
        "size": "Varies",
        "hardware": "Depends on model",
        "license": "Custom",
        "backend": "transformers_vlm_chat",
        "repo_id": "",
        "prompt": "Extract all visible text from this image accurately. Output only the extracted text.",
        "install_hint": 'pip install torch "transformers>=5.0.0" accelerate',
        "notes": "Run any HF VLM/OCR repo (e.g. PaddlePaddle/PaddleOCR-VL-1.6, Qwen/Qwen2.5-VL-3B-Instruct, lightonai/LightOnOCR-3-4B).",
    },
]

OCR_MODELS_BY_KEY = {m["key"]: m for m in OCR_MODEL_REGISTRY}

HOTKEY_DEFINITIONS: List[Tuple[str, str, str]] = [
    ("fullscreen_clipboard", "Fullscreen -> Clipboard (Direct)", "ctrl+alt+1"),
    ("fullscreen_stack", "Fullscreen -> Virtual Stack", "ctrl+alt+shift+1"),
    ("fullscreen_folder", "Fullscreen -> Save Folder", ""),
    ("window_clipboard", "Active App Window -> Clipboard (Direct)", "ctrl+alt+2"),
    ("window_stack", "Active App Window -> Virtual Stack", "ctrl+alt+shift+2"),
    ("window_folder", "Active App Window -> Save Folder", ""),
    ("region_clipboard", "Drag Region -> Clipboard (Direct)", "ctrl+alt+3"),
    ("region_stack", "Drag Region -> Virtual Stack", "ctrl+alt+shift+3"),
    ("region_folder", "Drag Region -> Save Folder", "ctrl+alt+4"),
    ("region_menu", "Drag Region -> Choose Action (Snip Menu)", "ctrl+alt+s"),
    ("region_ocr", "Drag Region -> OCR", "ctrl+alt+o"),
    ("stack_rewind", "Rewind Stack (Configured Spots)", "ctrl+alt+z"),
    ("stack_advance", "Pop / Advance Stack Manually", "ctrl+alt+x"),
]

DEFAULT_SETTINGS: Dict[str, Any] = {
    "save_folder": str(Path.home() / "Pictures" / "SnipStack"),
    "save_stack_session_to_folder": True,
    "save_direct_clipboard_captures": False,
    "image_format": "PNG",
    "jpeg_quality": 95,
    "fullscreen_scope": "current_monitor",  # current_monitor | primary_monitor | all_monitors
    "notification_style": "toast",  # toast | tray | none
    "region_always_show_action_bar": False,
    "stack_order": "LIFO",  # LIFO | FIFO
    "auto_pop_on_paste": True,
    "paste_pop_delay_ms": 250,
    "clear_clipboard_when_empty": True,
    "rewind_steps": 1,
    "hotkeys": {k: default for k, _, default in HOTKEY_DEFINITIONS},
    "ocr": {
        "backend": "local",  # local | remote
        "local_model_key": "rapidocr",
        "custom_hf_model_id": "PaddlePaddle/PaddleOCR-VL-1.6",
        "custom_hf_prompt": "OCR:",
        "trust_remote_code": False,
        "device": "auto",  # auto | cuda | cpu
        "dtype": "auto",  # auto | bfloat16 | float16 | float32
        "keep_loaded": True,
        "prompt": "Extract all visible text accurately, preserving layout and line breaks. Output only the extracted text.",
        "max_new_tokens": 2048,
        "copy_to_clipboard": True,
        "show_result_popup": True,
        "remote_preset": "openai_compat",  # openai_compat | ollama | custom_json
        "remote_url": "http://localhost:11434/v1/chat/completions",
        "remote_api_key": "",
        "remote_model": "glm-ocr",
        "remote_timeout_s": 60,
    },
}


def deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


class SettingsManager:
    def __init__(self, path: Path = CONFIG_PATH):
        self.path = path
        self._lock = threading.RLock()
        self.data: Dict[str, Any] = self.load()

    def load(self) -> Dict[str, Any]:
        with self._lock:
            if self.path.exists():
                try:
                    raw = json.loads(self.path.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        return deep_merge(DEFAULT_SETTINGS, raw)
                except Exception as exc:
                    log(f"Failed to load settings.json: {exc}")
            return copy.deepcopy(DEFAULT_SETTINGS)

    def save(self, new_data: Optional[Dict[str, Any]] = None) -> None:
        with self._lock:
            if new_data is not None:
                self.data = deep_merge(DEFAULT_SETTINGS, new_data)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.data, indent=2), encoding="utf-8")

    def get(self) -> Dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self.data)


# ==============================================================================
# 7. HOTKEY PARSING & GLOBAL INPUT LISTENER (PYNPUT + WIN32 VK)
# ==============================================================================

_VK_SPECIAL: Dict[str, int] = {
    "print_screen": 0x2C,
    "prtsc": 0x2C,
    "printscreen": 0x2C,
    "snapshot": 0x2C,
    "pause": 0x13,
    "insert": 0x2D,
    "ins": 0x2D,
    "delete": 0x2E,
    "del": 0x2E,
    "home": 0x24,
    "end": 0x23,
    "page_up": 0x21,
    "pgup": 0x21,
    "page_down": 0x22,
    "pgdn": 0x22,
    "space": 0x20,
    "tab": 0x09,
    "enter": 0x0D,
    "return": 0x0D,
    "backspace": 0x08,
    "esc": 0x1B,
    "escape": 0x1B,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "-": 0xBD,
    "=": 0xBB,
    "[": 0xDB,
    "]": 0xDD,
    "\\": 0xDC,
    ";": 0xBA,
    "'": 0xDE,
    ",": 0xBC,
    ".": 0xBE,
    "/": 0xBF,
    "`": 0xC0,
}
for _i in range(1, 25):
    _VK_SPECIAL[f"f{_i}"] = 0x6F + _i
for _i in range(10):
    _VK_SPECIAL[f"num{_i}"] = 0x60 + _i

_VK_TO_NAME: Dict[int, str] = {}
for _name, _vk in _VK_SPECIAL.items():
    if _vk not in _VK_TO_NAME:
        _VK_TO_NAME[_vk] = _name
for _c in "abcdefghijklmnopqrstuvwxyz0123456789":
    _VK_TO_NAME[ord(_c.upper())] = _c

_MODIFIER_VKS = {
    0x10, 0xA0, 0xA1,  # Shift, LShift, RShift
    0x11, 0xA2, 0xA3,  # Ctrl, LCtrl, RCtrl
    0x12, 0xA4, 0xA5,  # Alt, LAlt, RAlt
    0x5B, 0x5C,        # LWin, RWin
}

_MOD_ALIASES = {
    "ctrl": "ctrl",
    "control": "ctrl",
    "alt": "alt",
    "menu": "alt",
    "shift": "shift",
    "win": "win",
    "super": "win",
    "cmd": "win",
}


def parse_hotkey_string(hotkey_str: str) -> Optional[Tuple[frozenset, int]]:
    """Parse 'ctrl+alt+shift+1' into (frozenset({'ctrl','alt','shift'}), vk_code)."""
    if not hotkey_str or not hotkey_str.strip():
        return None
    parts = [p.strip().lower() for p in hotkey_str.replace(" ", "").split("+") if p.strip()]
    if not parts:
        return None
    mods = set()
    trigger_vk: Optional[int] = None
    for p in parts:
        if p in _MOD_ALIASES:
            mods.add(_MOD_ALIASES[p])
        elif len(p) == 1 and p.isalnum():
            trigger_vk = ord(p.upper())
        elif p in _VK_SPECIAL:
            trigger_vk = _VK_SPECIAL[p]
        else:
            return None
    if trigger_vk is None:
        return None
    return frozenset(mods), trigger_vk


def format_hotkey(mods: set, vk: int) -> str:
    order = ["ctrl", "alt", "shift", "win"]
    tokens = [m for m in order if m in mods]
    key_name = _VK_TO_NAME.get(vk)
    if not key_name:
        return ""
    tokens.append(key_name)
    return "+".join(tokens)


def extract_vk_from_pynput_key(key) -> Optional[int]:
    if hasattr(key, "vk") and key.vk is not None:
        return int(key.vk)
    if hasattr(key, "value") and hasattr(key.value, "vk") and key.value.vk is not None:
        return int(key.value.vk)
    return None


def get_current_modifiers() -> frozenset:
    mods = set()
    if is_vk_down(0x11):  # VK_CONTROL
        mods.add("ctrl")
    if is_vk_down(0x12):  # VK_MENU
        mods.add("alt")
    if is_vk_down(0x10):  # VK_SHIFT
        mods.add("shift")
    if is_vk_down(0x5B) or is_vk_down(0x5C):  # VK_LWIN / VK_RWin
        mods.add("win")
    return frozenset(mods)


class GlobalInputManager:
    """
    Runs a single non-suppressing pynput keyboard listener for:
    1) All configurable capture/OCR/rewind hotkeys (using Windows VK + GetAsyncKeyState)
    2) Safe paste detection (Ctrl+V / Shift+Insert) for the virtual stack
    3) Interactive hotkey recording inside Settings
    """

    def __init__(
        self,
        on_action: Callable[[str], None],
        on_paste_detected: Callable[[], None],
    ):
        self._on_action = on_action
        self._on_paste_detected = on_paste_detected
        self._lock = threading.RLock()
        self._bindings: Dict[Tuple[frozenset, int], str] = {}
        self._paused_for_recording = False
        self._recorder_cb: Optional[Callable[[str], None]] = None
        self._listener: Optional[pynput_kb.Listener] = None
        self._last_hotkey_ts: Dict[str, float] = {}
        self._held_vks: set[int] = set()
        self._paste_key_held = False
        self._last_paste_ts = 0.0

    def update_bindings(self, hotkeys_cfg: Dict[str, str]) -> None:
        new_map: Dict[Tuple[frozenset, int], str] = {}
        for action_id, hotkey_str in hotkeys_cfg.items():
            parsed = parse_hotkey_string(hotkey_str)
            if parsed is not None:
                new_map[parsed] = action_id
        with self._lock:
            self._bindings = new_map

    def start_recording_hotkey(self, callback: Callable[[str], None]) -> None:
        with self._lock:
            self._paused_for_recording = True
            self._recorder_cb = callback

    def stop_recording_hotkey(self) -> None:
        with self._lock:
            self._paused_for_recording = False
            self._recorder_cb = None

    def start(self) -> None:
        if self._listener is not None:
            return
        self._listener = pynput_kb.Listener(
            on_press=self._handle_press,
            on_release=self._handle_release,
            suppress=False,
        )
        self._listener.daemon = True
        self._listener.start()

    def stop(self) -> None:
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:
                pass
            self._listener = None

    def _handle_release(self, key) -> None:
        vk = extract_vk_from_pynput_key(key)
        if vk is None:
            return
        self._held_vks.discard(vk)
        if vk in (ord("V"), 0x2D):  # V or Insert
            self._paste_key_held = False

    def _handle_press(self, key) -> None:
        vk = extract_vk_from_pynput_key(key)
        if vk is None or vk in _MODIFIER_VKS:
            return

        mods = get_current_modifiers()

        # Hotkey recorder mode in Settings
        with self._lock:
            if self._paused_for_recording and self._recorder_cb is not None:
                if vk == 0x1B and not mods:  # Esc cancels recording
                    cb = self._recorder_cb
                    self._paused_for_recording = False
                    self._recorder_cb = None
                    threading.Thread(target=cb, args=("__CANCEL__",), daemon=True).start()
                    return
                formatted = format_hotkey(set(mods), vk)
                if formatted:
                    cb = self._recorder_cb
                    self._paused_for_recording = False
                    self._recorder_cb = None
                    threading.Thread(target=cb, args=(formatted,), daemon=True).start()
                return

            action_id = self._bindings.get((mods, vk))

        now = time.monotonic()

        if action_id is not None:
            # Debounce held auto-repeat
            if vk in self._held_vks and (now - self._last_hotkey_ts.get(action_id, 0.0)) < 0.45:
                return
            self._held_vks.add(vk)
            if (now - self._last_hotkey_ts.get(action_id, 0.0)) < 0.20:
                return
            self._last_hotkey_ts[action_id] = now
            # Dispatch immediately off the hook thread so WH_KEYBOARD_LL never blocks
            threading.Thread(target=self._on_action, args=(action_id,), daemon=True).start()
            return

        # Paste detection: Ctrl+V (without Alt/Win/Shift) or Shift+Insert
        is_ctrl_v = (vk == ord("V") and mods == frozenset({"ctrl"}))
        is_shift_ins = (vk == 0x2D and mods == frozenset({"shift"}))
        if is_ctrl_v or is_shift_ins:
            if self._paste_key_held and (now - self._last_paste_ts) < 0.8:
                return
            self._paste_key_held = True
            if (now - self._last_paste_ts) < 0.12:
                return
            self._last_paste_ts = now
            threading.Thread(target=self._on_paste_detected, daemon=True).start()


# ==============================================================================
# 8. SCREEN CAPTURE ENGINE (MSS)
# ==============================================================================

def _grab_mss_region(left: int, top: int, width: int, height: int) -> Image.Image:
    vx, vy, vw, vh = get_virtual_screen_rect()
    x1 = max(vx, left)
    y1 = max(vy, top)
    x2 = min(vx + vw, left + width)
    y2 = min(vy + vh, top + height)
    cw = max(1, x2 - x1)
    ch = max(1, y2 - y1)
    with mss.mss() as sct:
        shot = sct.grab({"left": x1, "top": y1, "width": cw, "height": ch})
        return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")


def capture_virtual_screen() -> Tuple[Image.Image, Tuple[int, int, int, int]]:
    with mss.mss() as sct:
        mon = sct.monitors[0]
        shot = sct.grab(mon)
        img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
        return img, (mon["left"], mon["top"], mon["width"], mon["height"])


def capture_fullscreen(scope: str = "current_monitor") -> Image.Image:
    with mss.mss() as sct:
        monitors = sct.monitors
        target = monitors[0]
        if scope == "primary_monitor" and len(monitors) > 1:
            target = monitors[1]
        elif scope == "current_monitor" and len(monitors) > 1:
            cx, cy = get_cursor_pos()
            target = monitors[1]
            for m in monitors[1:]:
                if (
                    m["left"] <= cx < m["left"] + m["width"]
                    and m["top"] <= cy < m["top"] + m["height"]
                ):
                    target = m
                    break
        shot = sct.grab(target)
        return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")


def capture_active_window(from_tray: bool = False) -> Tuple[Image.Image, str]:
    info = get_active_window_info(skip_shell_and_self=from_tray)
    if not info:
        raise RuntimeError("No active application window found to capture.")
    left, top, width, height, title = info
    img = _grab_mss_region(left, top, width, height)
    return img, title


def save_image_to_path(img: Image.Image, target_path: Path, fmt: str = "PNG", jpeg_quality: int = 95) -> Path:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    fmt_up = fmt.upper()
    if fmt_up in ("JPG", "JPEG"):
        img.convert("RGB").save(target_path, format="JPEG", quality=max(50, min(100, int(jpeg_quality))))
    else:
        img.save(target_path, format="PNG")
    return target_path


def make_timestamped_filename(prefix: str, fmt: str = "PNG", seq: Optional[int] = None) -> str:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
    ext = "jpg" if fmt.upper() in ("JPG", "JPEG") else "png"
    safe_prefix = re.sub(r"[^A-Za-z0-9_-]+", "_", prefix).strip("_") or "capture"
    if seq is not None:
        return f"{seq:03d}_{safe_prefix}_{ts}.{ext}"
    return f"{safe_prefix}_{ts}.{ext}"


# ==============================================================================
# 9. VIRTUAL STACK ENGINE (LIFO / FIFO, SESSION FOLDERS, REWIND, CLIPBOARD SYNC)
# ==============================================================================

@dataclass
class StackItem:
    item_id: int
    image: Image.Image
    captured_at: str
    source_mode: str
    title: str
    saved_path: Optional[Path] = None
    status: str = "active"  # active | popped


class VirtualStackManager:
    def __init__(
        self,
        settings_mgr: SettingsManager,
        on_state_change: Callable[[], None],
        on_notify: Callable[[str, str], None],
    ):
        self.settings_mgr = settings_mgr
        self._on_state_change = on_state_change
        self._on_notify = on_notify
        self._lock = threading.RLock()

        self.items: List[StackItem] = []
        self.active_indices: List[int] = []
        self.popped_history: List[int] = []
        self.session_dir: Optional[Path] = None
        self.expected_clip_seq: Optional[int] = None
        self._next_id = 1
        self._paste_pending = False

    def _current_top_index(self, cfg: Dict[str, Any]) -> Optional[int]:
        if not self.active_indices:
            return None
        order = cfg.get("stack_order", "LIFO")
        return self.active_indices[-1] if order == "LIFO" else self.active_indices[0]

    def _pop_top_index(self, cfg: Dict[str, Any]) -> Optional[int]:
        if not self.active_indices:
            return None
        order = cfg.get("stack_order", "LIFO")
        return self.active_indices.pop() if order == "LIFO" else self.active_indices.pop(0)

    def _restore_index(self, idx: int, cfg: Dict[str, Any]) -> None:
        order = cfg.get("stack_order", "LIFO")
        if order == "LIFO":
            self.active_indices.append(idx)
        else:
            self.active_indices.insert(0, idx)

    def push_capture(self, image: Image.Image, source_mode: str, title: str = "") -> StackItem:
        cfg = self.settings_mgr.get()
        with self._lock:
            # Start a fresh session when pushing onto a depleted/empty stack
            if len(self.active_indices) == 0:
                self.items.clear()
                self.popped_history.clear()
                self.session_dir = None
                self._next_id = 1
                if cfg.get("save_stack_session_to_folder", True):
                    base_dir = Path(cfg["save_folder"]).expanduser()
                    folder_name = f"Session_{datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}"
                    self.session_dir = base_dir / folder_name
                    self.session_dir.mkdir(parents=True, exist_ok=True)

            item_id = self._next_id
            self._next_id += 1
            saved_path: Optional[Path] = None

            if cfg.get("save_stack_session_to_folder", True):
                if self.session_dir is None:
                    base_dir = Path(cfg["save_folder"]).expanduser()
                    folder_name = f"Session_{datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}"
                    self.session_dir = base_dir / folder_name
                fmt = cfg.get("image_format", "PNG")
                fname = make_timestamped_filename(source_mode, fmt=fmt, seq=item_id)
                saved_path = save_image_to_path(
                    image,
                    self.session_dir / fname,
                    fmt=fmt,
                    jpeg_quality=cfg.get("jpeg_quality", 95),
                )

            item = StackItem(
                item_id=item_id,
                image=image,
                captured_at=datetime.now().strftime("%H:%M:%S"),
                source_mode=source_mode,
                title=title or source_mode,
                saved_path=saved_path,
                status="active",
            )
            idx = len(self.items)
            self.items.append(item)
            self.active_indices.append(idx)

            # Put current top/front onto clipboard
            top_idx = self._current_top_index(cfg)
            if top_idx is not None:
                self.expected_clip_seq = set_clipboard_image(self.items[top_idx].image)

            active_count = len(self.active_indices)
            order = cfg.get("stack_order", "LIFO")

        self._on_state_change()
        top_hint = "now on clipboard" if order == "LIFO" or active_count == 1 else "queued in stack"
        folder_note = f"\nSaved to {self.session_dir.name}" if saved_path else ""
        self._on_notify(
            f"Added to Stack (#{active_count})",
            f"{source_mode} captured ({top_hint}).\nActive stack: {active_count}{folder_note}",
        )
        return item

    def handle_paste_trigger(self) -> None:
        """Called asynchronously when user presses Ctrl+V or Shift+Insert."""
        cfg = self.settings_mgr.get()
        if not cfg.get("auto_pop_on_paste", True):
            return

        with self._lock:
            if not self.active_indices or self._paste_pending:
                return
            current_seq = get_clipboard_seq()
            # Only pop if our stack screenshot is STILL the current clipboard item
            if self.expected_clip_seq is not None and current_seq != self.expected_clip_seq:
                return
            self._paste_pending = True

        delay_s = max(0.08, min(2.0, float(cfg.get("paste_pop_delay_ms", 250)) / 1000.0))
        threading.Timer(delay_s, self._finalize_paste_pop).start()

    def _finalize_paste_pop(self) -> None:
        cfg = self.settings_mgr.get()
        msg_title = ""
        msg_body = ""
        try:
            with self._lock:
                self._paste_pending = False
                if not self.active_indices:
                    return
                current_seq = get_clipboard_seq()
                if self.expected_clip_seq is not None and current_seq != self.expected_clip_seq:
                    return
                popped_idx = self._pop_top_index(cfg)
                if popped_idx is None:
                    return
                self.items[popped_idx].status = "popped"
                self.popped_history.append(popped_idx)

                remaining = len(self.active_indices)
                if remaining > 0:
                    next_idx = self._current_top_index(cfg)
                    assert next_idx is not None
                    self.expected_clip_seq = set_clipboard_image(self.items[next_idx].image)
                    next_item = self.items[next_idx]
                    msg_title = f"Stack Popped -> {remaining} Remaining"
                    msg_body = f"Next loaded: #{next_item.item_id} ({next_item.source_mode})"
                else:
                    if cfg.get("clear_clipboard_when_empty", True):
                        clear_clipboard()
                    self.expected_clip_seq = None
                    msg_title = "Stack Empty (0 Remaining)"
                    msg_body = "All stack screenshots pasted! Use Rewind to restore if needed."
        except Exception as exc:
            log(f"Error finalizing stack pop: {exc}")
            with self._lock:
                self._paste_pending = False
            return

        self._on_state_change()
        if msg_title:
            self._on_notify(msg_title, msg_body)

    def manual_advance(self) -> None:
        """Manually pop the current top item without requiring Ctrl+V."""
        with self._lock:
            if not self.active_indices:
                self._on_notify("Stack Empty", "No active screenshots in the stack.")
                return
            # Allow manual advance even if user overwrote clipboard temporarily
            cfg = self.settings_mgr.get()
            popped_idx = self._pop_top_index(cfg)
            if popped_idx is None:
                return
            self.items[popped_idx].status = "popped"
            self.popped_history.append(popped_idx)
            remaining = len(self.active_indices)
            if remaining > 0:
                next_idx = self._current_top_index(cfg)
                assert next_idx is not None
                self.expected_clip_seq = set_clipboard_image(self.items[next_idx].image)
            else:
                if cfg.get("clear_clipboard_when_empty", True):
                    clear_clipboard()
                self.expected_clip_seq = None

        self._on_state_change()
        self._on_notify(
            "Stack Advanced",
            f"Remaining in stack: {remaining}" if remaining > 0 else "Stack reached 0.",
        )

    def rewind(self, steps: Optional[int] = None) -> int:
        """Rewind up to `steps` popped screenshots back onto the active stack and clipboard."""
        cfg = self.settings_mgr.get()
        if steps is None:
            steps = int(cfg.get("rewind_steps", 1))
        steps = max(1, steps)

        restored = 0
        with self._lock:
            while restored < steps and self.popped_history:
                idx = self.popped_history.pop()
                self.items[idx].status = "active"
                self._restore_index(idx, cfg)
                restored += 1

            if restored > 0:
                top_idx = self._current_top_index(cfg)
                if top_idx is not None:
                    self.expected_clip_seq = set_clipboard_image(self.items[top_idx].image)
            active_count = len(self.active_indices)

        self._on_state_change()
        if restored > 0:
            self._on_notify(
                f"Rewound Stack (+{restored})",
                f"Restored {restored} screenshot(s). Active stack: {active_count}",
            )
        else:
            self._on_notify("Nothing to Rewind", "No popped screenshots in current session history.")
        return restored

    def restore_top_to_clipboard(self) -> bool:
        cfg = self.settings_mgr.get()
        with self._lock:
            top_idx = self._current_top_index(cfg)
            if top_idx is None:
                return False
            self.expected_clip_seq = set_clipboard_image(self.items[top_idx].image)
            item = self.items[top_idx]
        self._on_notify("Clipboard Synced", f"Loaded #{item.item_id} ({item.source_mode}) back to clipboard.")
        return True

    def save_session_now(self) -> Optional[Path]:
        cfg = self.settings_mgr.get()
        with self._lock:
            if not self.items:
                return None
            if self.session_dir is None:
                base_dir = Path(cfg["save_folder"]).expanduser()
                self.session_dir = base_dir / f"Session_{datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}"
            self.session_dir.mkdir(parents=True, exist_ok=True)
            fmt = cfg.get("image_format", "PNG")
            q = cfg.get("jpeg_quality", 95)
            for item in self.items:
                if item.saved_path is None or not item.saved_path.exists():
                    fname = make_timestamped_filename(item.source_mode, fmt=fmt, seq=item.item_id)
                    item.saved_path = save_image_to_path(item.image, self.session_dir / fname, fmt=fmt, jpeg_quality=q)
            out_dir = self.session_dir
        self._on_state_change()
        return out_dir

    def clear_stack(self) -> None:
        cfg = self.settings_mgr.get()
        with self._lock:
            self.items.clear()
            self.active_indices.clear()
            self.popped_history.clear()
            self.session_dir = None
            self.expected_clip_seq = None
            self._paste_pending = False
        if cfg.get("clear_clipboard_when_empty", True):
            clear_clipboard()
        self._on_state_change()
        self._on_notify("Stack Cleared", "Virtual stack reset to 0.")

    def snapshot_state(self) -> Dict[str, Any]:
        cfg = self.settings_mgr.get()
        with self._lock:
            top_idx = self._current_top_index(cfg)
            return {
                "active_count": len(self.active_indices),
                "popped_count": len(self.popped_history),
                "total_count": len(self.items),
                "session_dir": self.session_dir,
                "order": cfg.get("stack_order", "LIFO"),
                "top_item_id": self.items[top_idx].item_id if top_idx is not None else None,
                "active_items": [self.items[i] for i in self.active_indices],
                "popped_items": [self.items[i] for i in self.popped_history],
            }


# ==============================================================================
# 10. OCR ENGINE (6 OPEN-WEIGHT LOCAL MODELS + CUSTOM HF + REMOTE ENDPOINTS)
# ==============================================================================

def _prepare_ocr_image(img: Image.Image, min_side: int = 48, max_side: int = 2048) -> Image.Image:
    """Keep tiny selections above patch thresholds and cap giant crops to prevent OOM."""
    rgb = img.convert("RGB")
    w, h = rgb.size
    if max(w, h) > max_side:
        scale = max_side / float(max(w, h))
        rgb = rgb.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)
        w, h = rgb.size
    if min(w, h) < min_side:
        scale = min_side / float(max(1, min(w, h)))
        if scale <= 3.0:
            rgb = rgb.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)
        else:
            # Pad small sliver cleanly onto white canvas so text isn't distorted
            cw, ch = max(w + 16, min_side), max(h + 16, min_side)
            canvas = Image.new("RGB", (cw, ch), (255, 255, 255))
            canvas.paste(rgb, ((cw - w) // 2, (ch - h) // 2))
            rgb = canvas
    return rgb


def _doctags_to_clean_text(raw: str) -> str:
    """Convert Granite-Docling DocTags markup cleanly (uses docling_core if installed, else regex)."""
    if "<doctag>" not in raw and "<loc_" not in raw:
        return raw.strip()
    try:
        from docling_core.types.doc import DoclingDocument
        from docling_core.types.doc.document import DocTagsDocument

        doctags_doc = DocTagsDocument.from_doctags_and_image_pairs([raw], [])
        doc = DoclingDocument.load_from_doctags(doctags_doc)
        md = doc.export_to_markdown()
        if md and md.strip():
            return md.strip()
    except Exception:
        pass

    text = re.sub(r"<loc_\d+>", "", raw)
    text = re.sub(r"</?(?:doctag|document|page_header|page_footer|text|caption|footnote)>", "\n", text)
    text = re.sub(r"<section_header_level_(\d+)>", lambda m: "\n" + "#" * int(m.group(1)) + " ", text)
    text = re.sub(r"</section_header_level_\d+>", "\n", text)
    text = re.sub(r"<list_item>", "\n- ", text)
    text = re.sub(r"</list_item>", "", text)
    text = re.sub(r"<code[^>]*>", "\n```\n", text)
    text = re.sub(r"</code>", "\n```\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    cleaned = "\n".join(ln for ln in lines if ln)
    return cleaned.strip() or raw.strip()


class OCREngine:
    def __init__(self, settings_mgr: SettingsManager):
        self.settings_mgr = settings_mgr
        self._lock = threading.RLock()
        self._loaded_signature: Optional[Tuple[str, str, str, bool]] = None
        self._loaded_bundle: Any = None  # ("rapidocr", engine) or ("hf", backend, model, processor, device, dtype)

    def is_model_loaded(self) -> bool:
        with self._lock:
            return self._loaded_bundle is not None

    def loaded_label(self) -> str:
        with self._lock:
            if not self._loaded_signature:
                return "None"
            return self._loaded_signature[0]

    def unload(self) -> None:
        with self._lock:
            if self._loaded_bundle is not None:
                self._loaded_bundle = None
                self._loaded_signature = None
                try:
                    import gc
                    gc.collect()
                    import torch
                    if torch.cuda.is_available():
                        torch.cuda.empty_cache()
                except Exception:
                    pass

    def run_ocr(
        self,
        image: Image.Image,
        override_backend: Optional[str] = None,
        override_local_key: Optional[str] = None,
    ) -> Tuple[str, str, float]:
        """Returns (extracted_text, model_display_name, elapsed_seconds)."""
        cfg = self.settings_mgr.get()
        ocr_cfg = cfg["ocr"]
        backend = override_backend or ocr_cfg.get("backend", "local")
        t0 = time.perf_counter()

        if backend == "remote":
            text, label = self._run_remote(image, ocr_cfg)
            return text, label, time.perf_counter() - t0

        model_key = override_local_key or ocr_cfg.get("local_model_key", "rapidocr")
        meta = OCR_MODELS_BY_KEY.get(model_key, OCR_MODELS_BY_KEY["rapidocr"])

        if meta["backend"] == "rapidocr":
            text = self._run_rapidocr(image, ocr_cfg.get("keep_loaded", True))
            return text, meta["name"], time.perf_counter() - t0

        text, label = self._run_transformers_local(image, meta, ocr_cfg)
        return text, label, time.perf_counter() - t0

    # --- RapidOCR (ONNX, Tiny CPU) ---
    def _run_rapidocr(self, image: Image.Image, keep_loaded: bool) -> str:
        try:
            import numpy as np
        except ImportError as exc:
            raise RuntimeError(
                "Missing dependency 'numpy' for RapidOCR.\nRun: pip install rapidocr onnxruntime numpy"
            ) from exc

        with self._lock:
            sig = ("rapidocr", "cpu", "fp32", False)
            if self._loaded_signature == sig and self._loaded_bundle is not None:
                engine_kind, engine = self._loaded_bundle
            else:
                self.unload()
                engine = None
                engine_kind = "rapidocr"
                try:
                    from rapidocr import RapidOCR
                    engine = RapidOCR()
                except ImportError:
                    try:
                        from rapidocr_onnxruntime import RapidOCR as RapidOCRLegacy
                        engine = RapidOCRLegacy()
                        engine_kind = "rapidocr_legacy"
                    except ImportError as exc:
                        raise RuntimeError(
                            "RapidOCR is not installed.\nInstall it with:\n    pip install rapidocr onnxruntime numpy"
                        ) from exc
                if keep_loaded:
                    self._loaded_signature = sig
                    self._loaded_bundle = (engine_kind, engine)

            prep = _prepare_ocr_image(image, min_side=24, max_side=3200)
            arr = np.array(prep)
            # rapidocr_onnxruntime expects BGR or RGB, PIL RGB works well (convert RGB->BGR for legacy)
            if engine_kind == "rapidocr_legacy":
                arr = arr[:, :, ::-1]
                result, _ = engine(arr)
                if not result:
                    return ""
                lines = [str(item[1]) for item in result if len(item) >= 2 and item[1]]
            else:
                result = engine(arr)
                txts = getattr(result, "txts", None)
                if not txts:
                    return ""
                lines = [str(t) for t in txts if t]

            if not keep_loaded:
                self.unload()
            return "\n".join(lines).strip()

    # --- Hugging Face Transformers Open-Weight OCR Models ---
    def _resolve_device_and_dtype(self, torch_mod: Any, req_device: str, req_dtype: str):
        if req_device == "auto":
            device = "cuda" if torch_mod.cuda.is_available() else "cpu"
        elif req_device == "cuda" and not torch_mod.cuda.is_available():
            device = "cpu"
        else:
            device = req_device

        if req_dtype == "bfloat16":
            dtype = torch_mod.bfloat16
        elif req_dtype == "float16":
            dtype = torch_mod.float16
        elif req_dtype == "float32":
            dtype = torch_mod.float32
        else:
            if device == "cuda":
                dtype = torch_mod.bfloat16 if torch_mod.cuda.is_bf16_supported() else torch_mod.float16
            else:
                dtype = torch_mod.float32
        return device, dtype

    def _load_transformers_bundle(self, repo_id: str, backend_kind: str, ocr_cfg: Dict[str, Any]):
        try:
            import torch
            import transformers
        except ImportError as exc:
            raise RuntimeError(
                f"Local VLM '{repo_id}' requires PyTorch and Transformers.\n"
                f"Install with:\n    pip install torch torchvision \"transformers>=5.0.0\" accelerate"
            ) from exc

        req_dev = ocr_cfg.get("device", "auto")
        req_dt = ocr_cfg.get("dtype", "auto")
        trust_rc = bool(ocr_cfg.get("trust_remote_code", False))
        device, dtype = self._resolve_device_and_dtype(torch, req_dev, req_dt)
        sig = (repo_id, device, str(dtype), trust_rc)

        if self._loaded_signature == sig and self._loaded_bundle is not None:
            return self._loaded_bundle, torch

        self.unload()
        log(f"Loading OCR model '{repo_id}' on {device} ({dtype})...")

        from transformers import AutoProcessor

        proc_kwargs: Dict[str, Any] = {}
        if trust_rc:
            proc_kwargs["trust_remote_code"] = True
        processor = AutoProcessor.from_pretrained(repo_id, **proc_kwargs)

        # Pick appropriate model class across Transformers 4.x and 5.x
        model_cls = None
        if backend_kind == "transformers_glm_ocr":
            model_cls = getattr(transformers, "GlmOcrForConditionalGeneration", None)
        elif backend_kind == "transformers_lighton_ocr":
            model_cls = getattr(transformers, "LightOnOcrForConditionalGeneration", None)

        if model_cls is None:
            model_cls = getattr(transformers, "AutoModelForImageTextToText", None)
        if model_cls is None:
            model_cls = getattr(transformers, "AutoModelForVision2Seq", None)
        if model_cls is None:
            raise RuntimeError(
                f"Your installed transformers ({transformers.__version__}) lacks AutoModelForImageTextToText. "
                "Please upgrade: pip install -U \"transformers>=5.0.0\""
            )

        load_kwargs: Dict[str, Any] = {}
        # Transformers 5.x prefers dtype=..., 4.x uses torch_dtype=...
        tf_major = int(str(transformers.__version__).split(".")[0]) if transformers.__version__ else 4
        if tf_major >= 5:
            load_kwargs["dtype"] = dtype
        else:
            load_kwargs["torch_dtype"] = dtype

        if device == "cuda":
            load_kwargs["device_map"] = "auto"
        if trust_rc:
            load_kwargs["trust_remote_code"] = True

        try:
            model = model_cls.from_pretrained(repo_id, **load_kwargs)
        except KeyError as exc:
            raise RuntimeError(
                f"Model '{repo_id}' is not supported by transformers {transformers.__version__} ({exc}).\n"
                "Try upgrading: pip install -U \"transformers>=5.0.0\" accelerate"
            ) from exc
        except ValueError as exc:
            if not trust_rc and "trust_remote_code" in str(exc).lower():
                load_kwargs["trust_remote_code"] = True
                model = model_cls.from_pretrained(repo_id, **load_kwargs)
            else:
                raise

        if device != "cuda":
            model = model.to(device)
        model.eval()

        bundle = ("hf", backend_kind, model, processor, device, dtype)
        if ocr_cfg.get("keep_loaded", True):
            self._loaded_signature = sig
            self._loaded_bundle = bundle
        return bundle, torch

    def _run_transformers_local(
        self, image: Image.Image, meta: Dict[str, str], ocr_cfg: Dict[str, Any]
    ) -> Tuple[str, str]:
        is_custom = meta["key"] == "custom_hf"
        repo_id = (ocr_cfg.get("custom_hf_model_id", "") if is_custom else meta["repo_id"]).strip()
        if not repo_id:
            raise ValueError("Custom Hugging Face Model ID is empty in OCR Settings.")

        backend_kind = meta["backend"]
        max_tokens = max(64, int(ocr_cfg.get("max_new_tokens", 2048)))
        prep = _prepare_ocr_image(image, min_side=48, max_side=2048)

        with self._lock:
            bundle, torch = self._load_transformers_bundle(repo_id, backend_kind, ocr_cfg)
            _, _, model, processor, device, dtype = bundle
            model_device = getattr(model, "device", device)
            model_dtype = getattr(model, "dtype", dtype)

            with torch.inference_mode():
                if backend_kind == "transformers_got_ocr":
                    inputs = processor(prep, return_tensors="pt")
                    inputs = self._move_inputs(inputs, model_device, model_dtype)
                    gen_ids = model.generate(
                        **inputs,
                        do_sample=False,
                        tokenizer=processor.tokenizer,
                        stop_strings="",
                        max_new_tokens=max_tokens,
                    )
                    prompt_len = inputs["input_ids"].shape[1]
                    text = processor.decode(gen_ids[0, prompt_len:], skip_special_tokens=True)

                elif backend_kind == "transformers_lighton_ocr":
                    messages = [{"role": "user", "content": [{"type": "image", "image": prep}]}]
                    inputs = self._apply_chat_inputs(processor, messages, prep)
                    inputs = self._move_inputs(inputs, model_device, model_dtype)
                    gen_ids = model.generate(**inputs, max_new_tokens=max_tokens, do_sample=False)
                    prompt_len = inputs["input_ids"].shape[1]
                    text = processor.decode(gen_ids[0, prompt_len:], skip_special_tokens=True)

                elif backend_kind == "transformers_glm_ocr":
                    prompt_text = meta.get("prompt") or "Text Recognition:"
                    messages = [
                        {
                            "role": "user",
                            "content": [
                                {"type": "image", "image": prep},
                                {"type": "text", "text": prompt_text},
                            ],
                        }
                    ]
                    inputs = self._apply_chat_inputs(processor, messages, prep)
                    inputs.pop("token_type_ids", None)
                    inputs = self._move_inputs(inputs, model_device, model_dtype)
                    gen_ids = model.generate(**inputs, max_new_tokens=max_tokens, do_sample=False)
                    prompt_len = inputs["input_ids"].shape[1]
                    text = processor.decode(gen_ids[0, prompt_len:], skip_special_tokens=True)

                elif backend_kind == "transformers_granite_docling":
                    prompt_text = meta.get("prompt") or "Convert this page to docling."
                    messages = [
                        {
                            "role": "user",
                            "content": [
                                {"type": "image"},
                                {"type": "text", "text": prompt_text},
                            ],
                        }
                    ]
                    prompt = processor.apply_chat_template(messages, add_generation_prompt=True)
                    inputs = processor(text=prompt, images=[prep], return_tensors="pt")
                    inputs = self._move_inputs(inputs, model_device, model_dtype)
                    gen_ids = model.generate(**inputs, max_new_tokens=max_tokens, do_sample=False)
                    prompt_len = inputs["input_ids"].shape[1]
                    raw_doc = processor.batch_decode(gen_ids[:, prompt_len:], skip_special_tokens=False)[0]
                    raw_doc = raw_doc.replace("<end_of_utterance>", "").replace("<|end_of_text|>", "").strip()
                    text = _doctags_to_clean_text(raw_doc)

                else:
                    # Generalist VLM (Qwen3-VL-2B-Instruct or Custom HF VLM)
                    if is_custom:
                        prompt_text = (ocr_cfg.get("custom_hf_prompt") or ocr_cfg.get("prompt") or "").strip()
                    else:
                        prompt_text = (ocr_cfg.get("prompt") or meta.get("prompt") or "").strip()
                    if not prompt_text:
                        prompt_text = "Extract all visible text from this image accurately. Output only the extracted text."

                    messages = [
                        {
                            "role": "user",
                            "content": [
                                {"type": "image", "image": prep},
                                {"type": "text", "text": prompt_text},
                            ],
                        }
                    ]
                    inputs = self._apply_chat_inputs(processor, messages, prep)
                    inputs.pop("token_type_ids", None)
                    inputs = self._move_inputs(inputs, model_device, model_dtype)
                    gen_ids = model.generate(**inputs, max_new_tokens=max_tokens, do_sample=False)
                    prompt_len = inputs["input_ids"].shape[1]
                    text = processor.batch_decode(
                        gen_ids[:, prompt_len:],
                        skip_special_tokens=True,
                        clean_up_tokenization_spaces=False,
                    )[0]

        if not ocr_cfg.get("keep_loaded", True):
            self.unload()

        label = repo_id if is_custom else meta["name"]
        return text.strip(), label

    @staticmethod
    def _apply_chat_inputs(processor: Any, messages: List[Dict[str, Any]], pil_img: Image.Image):
        try:
            return processor.apply_chat_template(
                messages,
                tokenize=True,
                add_generation_prompt=True,
                return_dict=True,
                return_tensors="pt",
            )
        except Exception:
            # Fallback for processors expecting tokenize=False + explicit images=
            clean_msgs = []
            for m in messages:
                new_content = []
                for item in m.get("content", []):
                    if item.get("type") == "image":
                        new_content.append({"type": "image"})
                    else:
                        new_content.append(item)
                clean_msgs.append({"role": m["role"], "content": new_content})
            prompt_str = processor.apply_chat_template(clean_msgs, tokenize=False, add_generation_prompt=True)
            return processor(text=[prompt_str], images=[pil_img], padding=True, return_tensors="pt")

    @staticmethod
    def _move_inputs(inputs: Any, device: Any, dtype: Any) -> Dict[str, Any]:
        moved: Dict[str, Any] = {}
        for k, v in dict(inputs).items():
            if hasattr(v, "is_floating_point") and v.is_floating_point():
                moved[k] = v.to(device=device, dtype=dtype)
            elif hasattr(v, "to"):
                moved[k] = v.to(device=device)
            else:
                moved[k] = v
        return moved

    # --- Remote Endpoint (Zero Extra Dependencies via stdlib urllib) ---
    def _run_remote(self, image: Image.Image, ocr_cfg: Dict[str, Any]) -> Tuple[str, str]:
        url = (ocr_cfg.get("remote_url") or "").strip()
        if not url:
            raise ValueError("Remote OCR Endpoint URL is empty in OCR Settings.")

        preset = ocr_cfg.get("remote_preset", "openai_compat")
        api_key = (ocr_cfg.get("remote_api_key") or "").strip()
        model_name = (ocr_cfg.get("remote_model") or "glm-ocr").strip()
        prompt = (ocr_cfg.get("prompt") or "Extract all visible text accurately.").strip()
        timeout_s = max(5, int(ocr_cfg.get("remote_timeout_s", 60)))
        max_tokens = max(64, int(ocr_cfg.get("max_new_tokens", 2048)))

        prep = _prepare_ocr_image(image, min_side=24, max_side=2400)
        buf = io.BytesIO()
        prep.save(buf, format="PNG")
        b64_png = base64.b64encode(buf.getvalue()).decode("ascii")

        if preset == "ollama":
            payload: Dict[str, Any] = {
                "model": model_name,
                "stream": False,
                "messages": [
                    {
                        "role": "user",
                        "content": prompt,
                        "images": [b64_png],
                    }
                ],
            }
        elif preset == "custom_json":
            payload = {
                "model": model_name,
                "prompt": prompt,
                "image_base64": b64_png,
                "mime_type": "image/png",
            }
        else:
            # Standard OpenAI-Compatible /v1/chat/completions (vLLM, Ollama, LM Studio, OpenRouter, llama-server)
            payload = {
                "model": model_name,
                "max_tokens": max_tokens,
                "temperature": 0.0,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:image/png;base64,{b64_png}"},
                            },
                        ],
                    }
                ],
            }

        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                raw_body = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")[:500]
            except Exception:
                pass
            raise RuntimeError(f"Remote OCR HTTP {exc.code}: {err_body or exc.reason}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Remote OCR connection failed: {exc.reason}") from exc

        try:
            data = json.loads(raw_body)
        except Exception:
            return raw_body.strip(), f"Remote ({model_name})"

        text = self._extract_text_from_remote_json(data)
        return text.strip(), f"Remote ({model_name})"

    @staticmethod
    def _extract_text_from_remote_json(data: Any) -> str:
        if isinstance(data, str):
            return data
        if isinstance(data, dict):
            # OpenAI chat completions
            if "choices" in data and isinstance(data["choices"], list) and data["choices"]:
                msg = data["choices"][0].get("message", {})
                content = msg.get("content", "")
                if isinstance(content, list):
                    return "\n".join(
                        p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text"
                    )
                if isinstance(content, str):
                    return content
                if "text" in data["choices"][0]:
                    return str(data["choices"][0]["text"])
            # Ollama /api/chat
            if "message" in data and isinstance(data["message"], dict) and "content" in data["message"]:
                return str(data["message"]["content"])
            # Generic JSON keys
            for key in ("text", "ocr_text", "result", "output", "response"):
                if key in data and data[key] is not None:
                    return str(data[key])
        return json.dumps(data, indent=2)


# ==============================================================================
# 11. UI COMPONENTS (NON-ACTIVATING TOAST, SNIP OVERLAY, OCR VIEWER, STACK VIEWER, SETTINGS)
# ==============================================================================

class ToastManager:
    """Subtle bottom-right corner notification that NEVER steals focus from active apps."""

    def __init__(self, root: tk.Tk):
        self.root = root
        self._win: Optional[tk.Toplevel] = None
        self._hide_after_id: Optional[str] = None

    def show(self, title: str, body: str, duration_ms: int = 2100) -> None:
        try:
            if self._hide_after_id:
                self.root.after_cancel(self._hide_after_id)
                self._hide_after_id = None
            if self._win and self._win.winfo_exists():
                self._win.destroy()

            win = tk.Toplevel(self.root)
            win.withdraw()
            win.overrideredirect(True)
            win.attributes("-topmost", True)
            win.configure(bg="#181A20")

            frame = tk.Frame(win, bg="#181A20", highlightbackground="#00B4D8", highlightthickness=1, padx=14, pady=10)
            frame.pack(fill="both", expand=True)

            tk.Label(
                frame, text=title, bg="#181A20", fg="#38BDF8", font=("Segoe UI", 10, "bold"), anchor="w"
            ).pack(fill="x")
            if body:
                tk.Label(
                    frame,
                    text=body,
                    bg="#181A20",
                    fg="#E5E7EB",
                    font=("Segoe UI", 9),
                    justify="left",
                    anchor="w",
                    wraplength=320,
                ).pack(fill="x", pady=(3, 0))

            win.update_idletasks()
            w = max(230, win.winfo_reqwidth())
            h = win.winfo_reqheight()
            sw = self.root.winfo_screenwidth()
            sh = self.root.winfo_screenheight()
            x = sw - w - 20
            y = sh - h - 62
            win.geometry(f"{w}x{h}+{x}+{y}")
            win.deiconify()
            make_tk_window_noactivate(win)

            self._win = win
            self._hide_after_id = self.root.after(duration_ms, self.hide)
        except Exception as exc:
            log(f"Toast error: {exc}")

    def hide(self) -> None:
        self._hide_after_id = None
        if self._win and self._win.winfo_exists():
            try:
                self._win.destroy()
            except Exception:
                pass
        self._win = None


class SnipOverlay:
    """
    Windows 11-style multi-monitor drag-to-snip overlay.
    Freezes the desktop across all monitors, tracks exact physical cursor position,
    provides a quick mode HUD, and supports immediate completion or post-drag action bar.
    """

    MODES = [
        ("clipboard", "1: Clipboard"),
        ("stack", "2: +Stack"),
        ("folder", "3: Save Folder"),
        ("ocr", "4: OCR"),
    ]

    def __init__(
        self,
        root: tk.Tk,
        initial_mode: str,  # clipboard | stack | folder | ocr | menu
        show_action_bar: bool,
        stack_count: int,
        on_complete: Callable[[Image.Image, str], None],
    ):
        self.root = root
        self.show_action_bar = show_action_bar or (initial_mode == "menu")
        self.mode = "clipboard" if initial_mode == "menu" else initial_mode
        self.stack_count = stack_count
        self.on_complete = on_complete

        # Capture full virtual desktop BEFORE showing any overlay window
        self.full_img, (self.vx, self.vy, self.vw, self.vh) = capture_virtual_screen()
        self.dim_img = ImageEnhance.Brightness(self.full_img).enhance(0.40)

        self.win = tk.Toplevel(root)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.configure(bg="black", cursor="crosshair")
        self.win.geometry(f"{self.vw}x{self.vh}{self.vx:+d}{self.vy:+d}")

        self.canvas = tk.Canvas(
            self.win,
            width=self.vw,
            height=self.vh,
            highlightthickness=0,
            bd=0,
            bg="black",
            cursor="crosshair",
        )
        self.canvas.pack(fill="both", expand=True)

        self._tk_dim = ImageTk.PhotoImage(self.dim_img, master=self.win)
        self.canvas.create_image(0, 0, anchor="nw", image=self._tk_dim, tags="bg")

        self._tk_crop: Optional[ImageTk.PhotoImage] = None
        self._dragging = False
        self._has_selection = False
        self._start_xy = (0, 0)
        self._cur_xy = (0, 0)
        self._sel_box: Optional[Tuple[int, int, int, int]] = None
        self._last_draw_ts = 0.0
        self._action_bar: Optional[tk.Frame] = None
        self._mode_buttons: Dict[str, tk.Button] = {}

        self._build_hud()
        self._bind_events()

        self.win.deiconify()
        self.win.lift()
        self.win.focus_force()

    def _current_monitor_center_top(self) -> Tuple[int, int]:
        """Find top-center in canvas coords of whichever monitor contains the cursor."""
        cx, cy = get_cursor_pos()
        try:
            with mss.mss() as sct:
                for m in sct.monitors[1:]:
                    if m["left"] <= cx < m["left"] + m["width"] and m["top"] <= cy < m["top"] + m["height"]:
                        rel_x = (m["left"] - self.vx) + m["width"] // 2
                        rel_y = (m["top"] - self.vy) + 18
                        return rel_x, rel_y
        except Exception:
            pass
        return self.vw // 2, 18

    def _build_hud(self) -> None:
        hud = tk.Frame(
            self.win,
            bg="#1F2430",
            highlightbackground="#3B4252",
            highlightthickness=1,
            padx=8,
            pady=5,
            cursor="arrow",
        )
        for mode_id, label in self.MODES:
            text = label
            if mode_id == "stack":
                text = f"2: +Stack ({self.stack_count})"
            btn = tk.Button(
                hud,
                text=text,
                font=("Segoe UI", 9, "bold"),
                bd=0,
                padx=10,
                pady=4,
                cursor="hand2",
                command=lambda m=mode_id: self._set_mode(m),
            )
            btn.pack(side="left", padx=3)
            self._mode_buttons[mode_id] = btn

        tk.Frame(hud, width=1, height=20, bg="#4B5563").pack(side="left", padx=6, fill="y")
        tk.Button(
            hud,
            text="Esc: Cancel",
            font=("Segoe UI", 9),
            bg="#2E3440",
            fg="#D1D5DB",
            activebackground="#EF4444",
            activeforeground="white",
            bd=0,
            padx=8,
            pady=4,
            cursor="hand2",
            command=self.cancel,
        ).pack(side="left", padx=2)

        self.hud = hud
        self._refresh_hud_styles()
        hx, hy = self._current_monitor_center_top()
        self.canvas.create_window(hx, hy, anchor="n", window=hud, tags="hud")

    def _refresh_hud_styles(self) -> None:
        for mode_id, btn in self._mode_buttons.items():
            if mode_id == self.mode:
                btn.configure(bg="#0284C7", fg="white", activebackground="#0369A1", activeforeground="white")
            else:
                btn.configure(bg="#2E3440", fg="#E5E7EB", activebackground="#3B4252", activeforeground="white")

    def _set_mode(self, mode_id: str) -> None:
        self.mode = mode_id
        self._refresh_hud_styles()
        if self._sel_box is not None and not self._dragging:
            self._draw_selection(*self._sel_box)

    def _bind_events(self) -> None:
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_motion)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.canvas.bind("<ButtonPress-3>", lambda _e: self.cancel())
        self.win.bind("<Escape>", lambda _e: self.cancel())
        self.win.bind("<Return>", lambda _e: self._confirm_if_selected())
        self.win.bind("1", lambda _e: self._set_mode("clipboard"))
        self.win.bind("2", lambda _e: self._set_mode("stack"))
        self.win.bind("3", lambda _e: self._set_mode("folder"))
        self.win.bind("4", lambda _e: self._set_mode("ocr"))

    def _canvas_cursor_xy(self) -> Tuple[int, int]:
        px, py = get_cursor_pos()
        cx = max(0, min(self.vw, px - self.vx))
        cy = max(0, min(self.vh, py - self.vy))
        return cx, cy

    def _destroy_action_bar(self) -> None:
        self.canvas.delete("action_bar")
        if self._action_bar is not None and self._action_bar.winfo_exists():
            self._action_bar.destroy()
        self._action_bar = None

    def _on_press(self, _event) -> None:
        self._destroy_action_bar()
        self._dragging = True
        self._has_selection = False
        self._start_xy = self._canvas_cursor_xy()
        self._cur_xy = self._start_xy
        self.canvas.delete("sel")

    def _on_motion(self, _event) -> None:
        if not self._dragging:
            return
        self._cur_xy = self._canvas_cursor_xy()
        now = time.perf_counter()
        if now - self._last_draw_ts < 0.015:
            return
        self._last_draw_ts = now
        x1, y1 = min(self._start_xy[0], self._cur_xy[0]), min(self._start_xy[1], self._cur_xy[1])
        x2, y2 = max(self._start_xy[0], self._cur_xy[0]), max(self._start_xy[1], self._cur_xy[1])
        if x2 - x1 >= 2 and y2 - y1 >= 2:
            self._draw_selection(x1, y1, x2, y2)

    def _on_release(self, _event) -> None:
        if not self._dragging:
            return
        self._dragging = False
        self._cur_xy = self._canvas_cursor_xy()
        x1, y1 = min(self._start_xy[0], self._cur_xy[0]), min(self._start_xy[1], self._cur_xy[1])
        x2, y2 = max(self._start_xy[0], self._cur_xy[0]), max(self._start_xy[1], self._cur_xy[1])

        if (x2 - x1) < 6 or (y2 - y1) < 6:
            self.canvas.delete("sel")
            self._sel_box = None
            return

        self._sel_box = (x1, y1, x2, y2)
        self._has_selection = True
        self._draw_selection(x1, y1, x2, y2)

        if self.show_action_bar:
            self._show_post_drag_bar(x1, y1, x2, y2)
        else:
            self._finish_with_mode(self.mode)

    def _draw_selection(self, x1: int, y1: int, x2: int, y2: int) -> None:
        self.canvas.delete("sel")
        crop = self.full_img.crop((x1, y1, x2, y2))
        self._tk_crop = ImageTk.PhotoImage(crop, master=self.win)
        self.canvas.create_image(x1, y1, anchor="nw", image=self._tk_crop, tags="sel")

        # Crisp border + corner handles
        self.canvas.create_rectangle(x1, y1, x2, y2, outline="#38BDF8", width=2, tags="sel")
        for hx, hy in ((x1, y1), (x2, y1), (x1, y2), (x2, y2)):
            self.canvas.create_oval(hx - 4, hy - 4, hx + 4, hy + 4, fill="#38BDF8", outline="#0F172A", tags="sel")

        # Dimension & active mode pill
        mode_label = dict(self.MODES).get(self.mode, self.mode).split(": ", 1)[-1]
        info_txt = f" {x2 - x1} × {y2 - y1} px  •  {mode_label} "
        ty = y1 - 24 if y1 >= 28 else y2 + 8
        tx = max(6, min(self.vw - 210, x1))
        tid = self.canvas.create_text(
            tx + 6, ty + 2, anchor="nw", text=info_txt, fill="white", font=("Segoe UI", 9, "bold"), tags="sel"
        )
        bbox = self.canvas.bbox(tid)
        if bbox:
            rid = self.canvas.create_rectangle(
                bbox[0] - 4, bbox[1] - 2, bbox[2] + 4, bbox[3] + 2, fill="#0F172A", outline="#38BDF8", tags="sel"
            )
            self.canvas.tag_lower(rid, tid)
        self.canvas.tag_raise("hud")

    def _show_post_drag_bar(self, x1: int, y1: int, x2: int, y2: int) -> None:
        self._destroy_action_bar()
        bar = tk.Frame(
            self.win,
            bg="#1F2430",
            highlightbackground="#38BDF8",
            highlightthickness=1,
            padx=6,
            pady=4,
            cursor="arrow",
        )
        actions = [
            ("Copy", "clipboard", "#0284C7"),
            ("+Stack", "stack", "#0D9488"),
            ("Save", "folder", "#2563EB"),
            ("OCR", "ocr", "#7C3AED"),
        ]
        for lbl, m, bg in actions:
            tk.Button(
                bar,
                text=lbl,
                font=("Segoe UI", 9, "bold"),
                bg=bg,
                fg="white",
                bd=0,
                padx=10,
                pady=4,
                cursor="hand2",
                command=lambda mode_name=m: self._finish_with_mode(mode_name),
            ).pack(side="left", padx=3)

        tk.Button(
            bar,
            text="Redo",
            font=("Segoe UI", 9),
            bg="#374151",
            fg="#E5E7EB",
            bd=0,
            padx=8,
            pady=4,
            cursor="hand2",
            command=self._redo_selection,
        ).pack(side="left", padx=3)

        tk.Button(
            bar,
            text="Cancel",
            font=("Segoe UI", 9),
            bg="#374151",
            fg="#FCA5A5",
            bd=0,
            padx=8,
            pady=4,
            cursor="hand2",
            command=self.cancel,
        ).pack(side="left", padx=3)

        self._action_bar = bar
        by = y2 + 10 if (y2 + 58) < self.vh else max(60, y1 - 48)
        bx = max(12, min(self.vw - 380, x1))
        self.canvas.create_window(bx, by, anchor="nw", window=bar, tags="action_bar")

    def _redo_selection(self) -> None:
        self._destroy_action_bar()
        self.canvas.delete("sel")
        self._sel_box = None
        self._has_selection = False

    def _confirm_if_selected(self) -> None:
        if self._has_selection and self._sel_box is not None:
            self._finish_with_mode(self.mode)

    def _finish_with_mode(self, mode_name: str) -> None:
        if self._sel_box is None:
            self.cancel()
            return
        x1, y1, x2, y2 = self._sel_box
        cropped = self.full_img.crop((x1, y1, x2, y2))
        self._cleanup()
        self.on_complete(cropped, mode_name)

    def cancel(self) -> None:
        self._cleanup()

    def _cleanup(self) -> None:
        try:
            self.win.destroy()
        except Exception:
            pass


class OCRResultWindow:
    """Interactive OCR viewer with copy, .txt save, preview thumbnail, and live model switcher."""

    def __init__(
        self,
        root: tk.Tk,
        image: Image.Image,
        initial_text: str,
        model_label: str,
        elapsed_s: float,
        copied_initially: bool,
        rerun_fn: Callable[[Image.Image, str, Optional[str], Callable[[str, str, float, Optional[str]], None]], None],
    ):
        self.root = root
        self.image = image
        self.rerun_fn = rerun_fn

        self.win = tk.Toplevel(root)
        self.win.title(f"{APP_NAME} - OCR Result")
        self.win.geometry("760x560")
        self.win.minsize(560, 400)
        self.win.attributes("-topmost", False)

        # Header metadata
        top = ttk.Frame(self.win, padding=(12, 10, 12, 6))
        top.pack(fill="x")

        self.meta_var = tk.StringVar(
            value=self._format_meta(model_label, elapsed_s, initial_text, copied_initially)
        )
        ttk.Label(top, textvariable=self.meta_var, font=("Segoe UI", 9, "bold")).pack(side="left")

        # Preview thumbnail + text area split
        body = ttk.Frame(self.win, padding=(12, 4, 12, 8))
        body.pack(fill="both", expand=True)

        left = ttk.LabelFrame(body, text="Captured Crop", padding=6)
        left.pack(side="left", fill="y", padx=(0, 8))

        thumb = image.copy()
        thumb.thumbnail((200, 260), Image.Resampling.LANCZOS)
        self._tk_thumb = ImageTk.PhotoImage(thumb, master=self.win)
        ttk.Label(left, image=self._tk_thumb).pack(pady=4)
        ttk.Label(left, text=f"{image.width} × {image.height} px", font=("Segoe UI", 8)).pack()

        # Re-run switcher inside left panel
        ttk.Separator(left, orient="horizontal").pack(fill="x", pady=8)
        ttk.Label(left, text="Re-run with Model:", font=("Segoe UI", 8, "bold")).pack(anchor="w")

        self._choices = [(m["name"], "local", m["key"]) for m in OCR_MODEL_REGISTRY if m["key"] != "custom_hf"]
        self._choices.append(("Custom HF Model", "local", "custom_hf"))
        self._choices.append(("Remote Endpoint", "remote", None))
        choice_labels = [c[0] for c in self._choices]

        self.rerun_var = tk.StringVar(value=choice_labels[0])
        self.rerun_combo = ttk.Combobox(left, textvariable=self.rerun_var, values=choice_labels, state="readonly", width=24)
        self.rerun_combo.pack(fill="x", pady=(4, 6))

        self.rerun_btn = ttk.Button(left, text="Re-run OCR", command=self._on_rerun)
        self.rerun_btn.pack(fill="x")

        right = ttk.LabelFrame(body, text="Extracted Text (Editable)", padding=6)
        right.pack(side="left", fill="both", expand=True)

        self.text_box = scrolledtext.ScrolledText(right, wrap="word", font=("Consolas", 10), undo=True)
        self.text_box.pack(fill="both", expand=True)
        self.text_box.insert("1.0", initial_text)

        # Bottom action buttons
        bottom = ttk.Frame(self.win, padding=(12, 4, 12, 12))
        bottom.pack(fill="x")

        ttk.Button(bottom, text="Copy Text to Clipboard", command=self._copy_text).pack(side="left", padx=(0, 6))
        ttk.Button(bottom, text="Save as .txt...", command=self._save_txt).pack(side="left", padx=(0, 6))
        ttk.Button(bottom, text="Close", command=self.win.destroy).pack(side="right")

        self.win.lift()
        self.win.focus_force()

    @staticmethod
    def _format_meta(model_label: str, elapsed_s: float, text: str, copied: bool) -> str:
        chars = len(text)
        lines = len(text.splitlines()) if text else 0
        clip_note = "Copied to clipboard" if copied else "Not copied"
        return f"Model: {model_label}   |   Time: {elapsed_s:.2f}s   |   {lines} lines, {chars} chars   |   {clip_note}"

    def _copy_text(self) -> None:
        txt = self.text_box.get("1.0", "end-1c")
        try:
            set_clipboard_text(txt)
            self.meta_var.set("Copied current text to clipboard!")
        except Exception as exc:
            messagebox.showerror(APP_NAME, f"Clipboard copy failed:\n{exc}", parent=self.win)

    def _save_txt(self) -> None:
        txt = self.text_box.get("1.0", "end-1c")
        path = filedialog.asksaveasfilename(
            parent=self.win,
            defaultextension=".txt",
            filetypes=[("Text Files", "*.txt"), ("Markdown Files", "*.md"), ("All Files", "*.*")],
            initialfile=f"ocr_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt",
        )
        if path:
            Path(path).write_text(txt, encoding="utf-8")

    def _on_rerun(self) -> None:
        sel_name = self.rerun_var.get()
        match = next((c for c in self._choices if c[0] == sel_name), None)
        if not match:
            return
        _, backend, local_key = match
        self.rerun_btn.configure(state="disabled", text="Running...")
        self.meta_var.set(f"Running {sel_name}...")

        def _done(new_text: str, new_label: str, dt: float, err: Optional[str]) -> None:
            if not self.win.winfo_exists():
                return
            self.rerun_btn.configure(state="normal", text="Re-run OCR")
            if err:
                self.meta_var.set("OCR error occurred.")
                messagebox.showerror(f"{APP_NAME} - OCR Error", err, parent=self.win)
            else:
                self.text_box.delete("1.0", "end")
                self.text_box.insert("1.0", new_text)
                copied = False
                try:
                    set_clipboard_text(new_text)
                    copied = True
                except Exception:
                    pass
                self.meta_var.set(self._format_meta(new_label, dt, new_text, copied))

        self.rerun_fn(self.image, backend, local_key, _done)


class StackViewerWindow:
    """Visual inspection & control panel for the Virtual Stack and Rewind history."""

    def __init__(self, root: tk.Tk, stack_mgr: VirtualStackManager):
        self.root = root
        self.stack_mgr = stack_mgr
        self._thumbs: List[ImageTk.PhotoImage] = []

        self.win = tk.Toplevel(root)
        self.win.title(f"{APP_NAME} - Virtual Stack & Session Viewer")
        self.win.geometry("680x500")
        self.win.minsize(540, 380)

        top = ttk.Frame(self.win, padding=10)
        top.pack(fill="x")
        self.status_var = tk.StringVar()
        ttk.Label(top, textvariable=self.status_var, font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self.folder_var = tk.StringVar()
        ttk.Label(top, textvariable=self.folder_var, font=("Segoe UI", 8)).pack(anchor="w", pady=(2, 0))

        # Scrollable list of items
        list_wrap = ttk.Frame(self.win, padding=(10, 0, 10, 6))
        list_wrap.pack(fill="both", expand=True)

        self.canvas = tk.Canvas(list_wrap, highlightthickness=0)
        sb = ttk.Scrollbar(list_wrap, orient="vertical", command=self.canvas.yview)
        self.inner = ttk.Frame(self.canvas)
        self.inner.bind("<Configure>", lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=sb.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        # Controls bar
        ctrl = ttk.Frame(self.win, padding=10)
        ctrl.pack(fill="x")
        ttk.Button(ctrl, text="Rewind 1", command=lambda: self._act(lambda: self.stack_mgr.rewind(1))).pack(side="left", padx=3)
        ttk.Button(ctrl, text="Rewind 3", command=lambda: self._act(lambda: self.stack_mgr.rewind(3))).pack(side="left", padx=3)
        ttk.Button(ctrl, text="Rewind All", command=lambda: self._act(lambda: self.stack_mgr.rewind(999))).pack(side="left", padx=3)
        ttk.Button(ctrl, text="Pop Next", command=lambda: self._act(self.stack_mgr.manual_advance)).pack(side="left", padx=3)
        ttk.Button(ctrl, text="Save Session Now", command=self._save_now).pack(side="left", padx=3)
        ttk.Button(ctrl, text="Clear Stack", command=lambda: self._act(self.stack_mgr.clear_stack)).pack(side="left", padx=3)
        ttk.Button(ctrl, text="Refresh", command=self.refresh).pack(side="right", padx=3)

        self.refresh()

    def _act(self, fn: Callable[[], Any]) -> None:
        fn()
        self.refresh()

    def _save_now(self) -> None:
        out = self.stack_mgr.save_session_now()
        if out:
            messagebox.showinfo(APP_NAME, f"Session saved to:\n{out}", parent=self.win)
        self.refresh()

    def refresh(self) -> None:
        if not self.win.winfo_exists():
            return
        for w in self.inner.winfo_children():
            w.destroy()
        self._thumbs.clear()

        snap = self.stack_mgr.snapshot_state()
        self.status_var.set(
            f"Active in Stack: {snap['active_count']}   |   Pasted (Rewindable): {snap['popped_count']}   |   Mode: {snap['order']}"
        )
        sdir = snap["session_dir"]
        self.folder_var.set(f"Session Folder: {sdir}" if sdir else "Session Folder: None (RAM-only or empty)")

        # Display active items in paste order (next-to-paste first)
        active_list: List[StackItem] = list(snap["active_items"])
        if snap["order"] == "LIFO":
            active_list.reverse()

        if active_list:
            ttk.Label(self.inner, text="ACTIVE STACK (Next to Paste at Top)", font=("Segoe UI", 9, "bold")).pack(
                anchor="w", pady=(6, 4)
            )
            for pos, item in enumerate(active_list):
                self._add_row(item, badge="NEXT ON CLIPBOARD" if pos == 0 else f"Queued #{pos + 1}", active=True)

        popped_list: List[StackItem] = list(reversed(snap["popped_items"]))
        if popped_list:
            ttk.Label(self.inner, text="PASTED HISTORY (Most Recent Rewind First)", font=("Segoe UI", 9, "bold")).pack(
                anchor="w", pady=(12, 4)
            )
            for pos, item in enumerate(popped_list):
                self._add_row(item, badge=f"Pasted (Rewind {pos + 1})", active=False)

        if not active_list and not popped_list:
            ttk.Label(
                self.inner,
                text="Stack is currently empty. Use a '... -> Stack' hotkey to begin a session.",
                padding=20,
            ).pack(anchor="center")

    def _add_row(self, item: StackItem, badge: str, active: bool) -> None:
        row = ttk.Frame(self.inner, padding=6, relief="groove", borderwidth=1)
        row.pack(fill="x", pady=3, padx=2)

        thumb = item.image.copy()
        thumb.thumbnail((110, 70), Image.Resampling.LANCZOS)
        tk_img = ImageTk.PhotoImage(thumb, master=self.win)
        self._thumbs.append(tk_img)
        ttk.Label(row, image=tk_img).pack(side="left", padx=(0, 10))

        info = ttk.Frame(row)
        info.pack(side="left", fill="both", expand=True)
        ttk.Label(
            info,
            text=f"#{item.item_id}  •  {badge}  •  {item.captured_at}",
            font=("Segoe UI", 9, "bold"),
            foreground="#0284C7" if active else "#6B7280",
        ).pack(anchor="w")
        ttk.Label(
            info,
            text=f"{item.source_mode} ({item.image.width}×{item.image.height})  —  {item.title}",
            font=("Segoe UI", 8),
        ).pack(anchor="w")
        if item.saved_path:
            ttk.Label(info, text=f"File: {item.saved_path.name}", font=("Segoe UI", 8)).pack(anchor="w")


class SettingsWindow:
    """Tabbed Settings GUI with interactive hotkey recorder and OCR model configuration."""

    def __init__(
        self,
        root: tk.Tk,
        settings_mgr: SettingsManager,
        input_mgr: GlobalInputManager,
        ocr_engine: OCREngine,
        on_applied: Callable[[], None],
        on_open_stack_viewer: Callable[[], None],
    ):
        self.root = root
        self.settings_mgr = settings_mgr
        self.input_mgr = input_mgr
        self.ocr_engine = ocr_engine
        self.on_applied = on_applied
        self.on_open_stack_viewer = on_open_stack_viewer

        self.cfg = settings_mgr.get()
        self.hotkey_vars: Dict[str, tk.StringVar] = {}
        self.hotkey_buttons: Dict[str, ttk.Button] = {}
        self._recording_action: Optional[str] = None

        self.win = tk.Toplevel(root)
        self.win.title(f"{APP_NAME} - Settings")
        self.win.geometry("800x640")
        self.win.minsize(700, 540)
        self.win.protocol("WM_DELETE_WINDOW", self._close)

        nb = ttk.Notebook(self.win)
        nb.pack(fill="both", expand=True, padx=10, pady=(10, 6))

        self._build_general_tab(nb)
        self._build_hotkeys_tab(nb)
        self._build_stack_tab(nb)
        self._build_ocr_tab(nb)

        # Bottom Save / Cancel Bar
        bottom = ttk.Frame(self.win, padding=(12, 4, 12, 12))
        bottom.pack(fill="x")
        ttk.Label(bottom, text=f"Config: {CONFIG_PATH}", font=("Segoe UI", 8)).pack(side="left")
        ttk.Button(bottom, text="Cancel", command=self._close).pack(side="right", padx=(6, 0))
        ttk.Button(bottom, text="Save & Apply", command=self._save_and_apply).pack(side="right")

        self.win.lift()
        self.win.focus_force()

    def _close(self) -> None:
        self.input_mgr.stop_recording_hotkey()
        self.win.destroy()

    # --- TAB 1: General & Folders ---

    def _build_general_tab(self, nb: ttk.Notebook) -> None:
        tab = ttk.Frame(nb, padding=14)
        nb.add(tab, text="General & Folders")

        f_grp = ttk.LabelFrame(tab, text="Save Locations & File Behavior", padding=10)
        f_grp.pack(fill="x", pady=(0, 10))

        row1 = ttk.Frame(f_grp)
        row1.pack(fill="x", pady=4)
        ttk.Label(row1, text="Base Save Folder:", width=20).pack(side="left")
        self.save_folder_var = tk.StringVar(value=self.cfg["save_folder"])
        ttk.Entry(row1, textvariable=self.save_folder_var).pack(side="left", fill="x", expand=True, padx=4)
        ttk.Button(row1, text="Browse...", command=self._browse_folder).pack(side="left", padx=2)
        ttk.Button(row1, text="Open", command=self._open_save_folder).pack(side="left")

        self.save_stack_var = tk.BooleanVar(value=self.cfg["save_stack_session_to_folder"])
        ttk.Checkbutton(
            f_grp,
            text="Save all stack screenshots into a timestamped Session folder (until stack reaches 0)",
            variable=self.save_stack_var,
        ).pack(anchor="w", pady=3)

        self.save_direct_var = tk.BooleanVar(value=self.cfg["save_direct_clipboard_captures"])
        ttk.Checkbutton(
            f_grp,
            text="Also save direct '... -> Clipboard' captures to disk (off = RAM/clipboard only)",
            variable=self.save_direct_var,
        ).pack(anchor="w", pady=3)

        row2 = ttk.Frame(f_grp)
        row2.pack(fill="x", pady=(6, 2))
        ttk.Label(row2, text="Image Format:", width=20).pack(side="left")
        self.img_fmt_var = tk.StringVar(value=self.cfg["image_format"])
        ttk.Combobox(row2, textvariable=self.img_fmt_var, values=["PNG", "JPEG"], state="readonly", width=10).pack(side="left", padx=4)
        ttk.Label(row2, text="JPEG Quality:").pack(side="left", padx=(16, 4))
        self.jpeg_q_var = tk.IntVar(value=int(self.cfg["jpeg_quality"]))
        ttk.Spinbox(row2, from_=50, to=100, textvariable=self.jpeg_q_var, width=6).pack(side="left")

        c_grp = ttk.LabelFrame(tab, text="Capture & UI Behavior", padding=10)
        c_grp.pack(fill="x", pady=(0, 10))

        row3 = ttk.Frame(c_grp)
        row3.pack(fill="x", pady=4)
        ttk.Label(row3, text="Fullscreen Scope:", width=20).pack(side="left")
        self.fs_scope_var = tk.StringVar(value=self.cfg["fullscreen_scope"])
        ttk.Combobox(
            row3,
            textvariable=self.fs_scope_var,
            values=["current_monitor", "primary_monitor", "all_monitors"],
            state="readonly",
            width=22,
        ).pack(side="left", padx=4)
        ttk.Label(row3, text="(current_monitor = monitor with mouse cursor)", font=("Segoe UI", 8)).pack(side="left", padx=6)

        row4 = ttk.Frame(c_grp)
        row4.pack(fill="x", pady=4)
        ttk.Label(row4, text="Notification Style:", width=20).pack(side="left")
        self.notif_var = tk.StringVar(value=self.cfg["notification_style"])
        ttk.Combobox(
            row4,
            textvariable=self.notif_var,
            values=["toast", "tray", "none"],
            state="readonly",
            width=16,
        ).pack(side="left", padx=4)
        ttk.Label(row4, text="(toast = focus-safe corner popup)", font=("Segoe UI", 8)).pack(side="left", padx=6)

        self.always_bar_var = tk.BooleanVar(value=self.cfg["region_always_show_action_bar"])
        ttk.Checkbutton(
            c_grp,
            text="Show Copy / +Stack / Save / OCR action bar after every drag-region snip",
            variable=self.always_bar_var,
        ).pack(anchor="w", pady=4)

        w_grp = ttk.LabelFrame(tab, text="Windows Desktop Shortcut (pythonw)", padding=10)
        w_grp.pack(fill="x")
        ttk.Label(
            w_grp,
            text="Creates a console-free Desktop shortcut launching this script with pythonw.exe.",
            font=("Segoe UI", 9),
        ).pack(anchor="w", pady=(0, 6))
        btn_row = ttk.Frame(w_grp)
        btn_row.pack(fill="x")
        ttk.Button(btn_row, text="Create Desktop Shortcut (pythonw)", command=self._make_shortcut).pack(side="left")
        ttk.Button(btn_row, text="Open Log File", command=lambda: os.startfile(str(LOG_PATH))).pack(side="left", padx=8)

    def _browse_folder(self) -> None:
        chosen = filedialog.askdirectory(parent=self.win, initialdir=self.save_folder_var.get())
        if chosen:
            self.save_folder_var.set(chosen)

    def _open_save_folder(self) -> None:
        p = Path(self.save_folder_var.get()).expanduser()
        p.mkdir(parents=True, exist_ok=True)
        os.startfile(str(p))

    def _make_shortcut(self) -> None:
        try:
            lnk = create_desktop_shortcut()
            messagebox.showinfo(APP_NAME, f"Desktop shortcut created:\n{lnk}", parent=self.win)
        except Exception as exc:
            messagebox.showerror(APP_NAME, f"Could not create shortcut:\n{exc}", parent=self.win)

    # --- TAB 2: Hotkeys ---
    def _build_hotkeys_tab(self, nb: ttk.Notebook) -> None:
        tab = ttk.Frame(nb, padding=10)
        nb.add(tab, text="Hotkeys")

        hdr = ttk.Frame(tab)
        hdr.pack(fill="x", pady=(0, 6))
        ttk.Label(
            hdr,
            text="Click 'Record', then press your key combination (Esc cancels). Or edit text like 'ctrl+alt+1'.",
            font=("Segoe UI", 9),
        ).pack(side="left")
        ttk.Button(hdr, text="Reset Defaults", command=self._reset_hotkeys).pack(side="right")

        self.hk_conflict_var = tk.StringVar(value="")
        ttk.Label(tab, textvariable=self.hk_conflict_var, foreground="#DC2626", font=("Segoe UI", 8, "bold")).pack(
            anchor="w", pady=(0, 4)
        )

        wrap = ttk.Frame(tab)
        wrap.pack(fill="both", expand=True)
        canvas = tk.Canvas(wrap, highlightthickness=0)
        sb = ttk.Scrollbar(wrap, orient="vertical", command=canvas.yview)
        inner = ttk.Frame(canvas)
        inner.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=sb.set)
        canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        hotkeys_cfg = self.cfg.get("hotkeys", {})
        for row_idx, (action_id, desc, _default) in enumerate(HOTKEY_DEFINITIONS):
            ttk.Label(inner, text=desc, width=42, anchor="w").grid(row=row_idx, column=0, sticky="w", pady=3, padx=(2, 8))
            var = tk.StringVar(value=hotkeys_cfg.get(action_id, ""))
            var.trace_add("write", lambda *_a: self._check_hotkey_conflicts())
            self.hotkey_vars[action_id] = var

            ent = ttk.Entry(inner, textvariable=var, width=22)
            ent.grid(row=row_idx, column=1, padx=4, pady=3)

            rec_btn = ttk.Button(inner, text="Record", width=10, command=lambda aid=action_id: self._record_hotkey(aid))
            rec_btn.grid(row=row_idx, column=2, padx=3, pady=3)
            self.hotkey_buttons[action_id] = rec_btn

            ttk.Button(inner, text="Clear", width=7, command=lambda v=var: v.set("")).grid(
                row=row_idx, column=3, padx=2, pady=3
            )

        self._check_hotkey_conflicts()

    def _record_hotkey(self, action_id: str) -> None:
        if self._recording_action is not None:
            old_btn = self.hotkey_buttons.get(self._recording_action)
            if old_btn:
                old_btn.configure(text="Record")
        self._recording_action = action_id
        self.hotkey_buttons[action_id].configure(text="Press keys...")

        def _on_recorded(combo: str) -> None:
            def _ui():
                btn = self.hotkey_buttons.get(action_id)
                if btn and btn.winfo_exists():
                    btn.configure(text="Record")
                self._recording_action = None
                if combo != "__CANCEL__" and combo:
                    self.hotkey_vars[action_id].set(combo)
            if self.win.winfo_exists():
                self.root.after(0, _ui)

        self.input_mgr.start_recording_hotkey(_on_recorded)

    def _reset_hotkeys(self) -> None:
        for action_id, _desc, default in HOTKEY_DEFINITIONS:
            self.hotkey_vars[action_id].set(default)

    def _check_hotkey_conflicts(self) -> None:
        seen: Dict[Tuple[frozenset, int], str] = {}
        msgs = []
        for action_id, desc, _ in HOTKEY_DEFINITIONS:
            raw = self.hotkey_vars[action_id].get().strip()
            if not raw:
                continue
            parsed = parse_hotkey_string(raw)
            if parsed is None:
                msgs.append(f"Invalid syntax for '{desc}': '{raw}'")
            elif parsed in seen:
                msgs.append(f"Duplicate hotkey '{raw}' on '{desc}' and '{seen[parsed]}'")
            else:
                seen[parsed] = desc
        self.hk_conflict_var.set("  |  ".join(msgs[:2]))

    # --- TAB 3: Virtual Stack ---
    def _build_stack_tab(self, nb: ttk.Notebook) -> None:
        tab = ttk.Frame(nb, padding=14)
        nb.add(tab, text="Virtual Stack")

        s_grp = ttk.LabelFrame(tab, text="Stack Queue & Paste Behavior", padding=12)
        s_grp.pack(fill="x", pady=(0, 12))

        r1 = ttk.Frame(s_grp)
        r1.pack(fill="x", pady=4)
        ttk.Label(r1, text="Stack Order:", width=26).pack(side="left")
        self.stack_order_var = tk.StringVar(value=self.cfg["stack_order"])
        ttk.Combobox(
            r1, textvariable=self.stack_order_var, values=["LIFO", "FIFO"], state="readonly", width=12
        ).pack(side="left", padx=4)
        ttk.Label(r1, text="LIFO = Last captured pasted first  |  FIFO = First captured pasted first", font=("Segoe UI", 8)).pack(
            side="left", padx=6
        )

        self.auto_pop_var = tk.BooleanVar(value=self.cfg["auto_pop_on_paste"])
        ttk.Checkbutton(
            s_grp,
            text="Automatically pop & advance to next screenshot on Paste (Ctrl+V / Shift+Insert)",
            variable=self.auto_pop_var,
        ).pack(anchor="w", pady=4)

        r2 = ttk.Frame(s_grp)
        r2.pack(fill="x", pady=4)
        ttk.Label(r2, text="Post-Paste Swap Delay (ms):", width=26).pack(side="left")
        self.paste_delay_var = tk.IntVar(value=int(self.cfg["paste_pop_delay_ms"]))
        ttk.Spinbox(r2, from_=80, to=1500, increment=25, textvariable=self.paste_delay_var, width=8).pack(side="left", padx=4)
        ttk.Label(r2, text="(Wait before swapping clipboard so target app reads image cleanly)", font=("Segoe UI", 8)).pack(
            side="left", padx=6
        )

        self.clear_empty_var = tk.BooleanVar(value=self.cfg["clear_clipboard_when_empty"])
        ttk.Checkbutton(
            s_grp,
            text="Clear Windows clipboard when the last stack item is popped (stack reaches 0)",
            variable=self.clear_empty_var,
        ).pack(anchor="w", pady=4)

        r3 = ttk.Frame(s_grp)
        r3.pack(fill="x", pady=4)
        ttk.Label(r3, text="Rewind Hotkey Step Count:", width=26).pack(side="left")
        self.rewind_steps_var = tk.IntVar(value=int(self.cfg["rewind_steps"]))
        ttk.Spinbox(r3, from_=1, to=50, textvariable=self.rewind_steps_var, width=8).pack(side="left", padx=4)
        ttk.Label(r3, text="spot(s) restored per Rewind hotkey press", font=("Segoe UI", 8)).pack(side="left", padx=6)

        ttk.Button(tab, text="Open Virtual Stack & History Viewer...", command=self.on_open_stack_viewer).pack(anchor="w")

    # --- TAB 4: OCR & Open-Weight Models ---
    def _build_ocr_tab(self, nb: ttk.Notebook) -> None:
        tab = ttk.Frame(nb, padding=12)
        nb.add(tab, text="OCR & Open-Weight Models")

        ocr = self.cfg["ocr"]

        top_bar = ttk.Frame(tab)
        top_bar.pack(fill="x", pady=(0, 8))
        ttk.Label(top_bar, text="OCR Backend Mode:", font=("Segoe UI", 9, "bold")).pack(side="left")
        self.ocr_backend_var = tk.StringVar(value=ocr["backend"])
        ttk.Radiobutton(
            top_bar, text="Local Open-Weight Model", variable=self.ocr_backend_var, value="local"
        ).pack(side="left", padx=(12, 8))
        ttk.Radiobutton(
            top_bar, text="Remote Endpoint (API / vLLM / Ollama)", variable=self.ocr_backend_var, value="remote"
        ).pack(side="left", padx=4)

        # Local Model Frame
        loc_grp = ttk.LabelFrame(tab, text="Local Open-Weight OCR Model (6 Curated Tiers + Custom HF)", padding=10)
        loc_grp.pack(fill="x", pady=(0, 8))

        r_m = ttk.Frame(loc_grp)
        r_m.pack(fill="x", pady=2)
        ttk.Label(r_m, text="Select Model:", width=18).pack(side="left")
        self._model_display_map = {f"{m['name']}  [{m['size']} | {m['hardware']}]": m["key"] for m in OCR_MODEL_REGISTRY}
        self._key_to_display = {v: k for k, v in self._model_display_map.items()}
        cur_disp = self._key_to_display.get(ocr["local_model_key"], list(self._model_display_map.keys())[0])
        self.ocr_model_disp_var = tk.StringVar(value=cur_disp)
        m_combo = ttk.Combobox(
            r_m,
            textvariable=self.ocr_model_disp_var,
            values=list(self._model_display_map.keys()),
            state="readonly",
        )
        m_combo.pack(side="left", fill="x", expand=True, padx=4)
        m_combo.bind("<<ComboboxSelected>>", lambda _e: self._update_model_info())

        self.model_info_var = tk.StringVar()
        ttk.Label(loc_grp, textvariable=self.model_info_var, font=("Segoe UI", 8), wraplength=730, foreground="#1E40AF").pack(
            anchor="w", pady=(4, 4)
        )

        r_cust = ttk.Frame(loc_grp)
        r_cust.pack(fill="x", pady=2)
        ttk.Label(r_cust, text="Custom HF Repo:", width=18).pack(side="left")
        self.custom_repo_var = tk.StringVar(value=ocr.get("custom_hf_model_id", ""))
        ttk.Entry(r_cust, textvariable=self.custom_repo_var, width=32).pack(side="left", padx=4)
        ttk.Label(r_cust, text="Custom Prompt:").pack(side="left", padx=(6, 4))
        self.custom_prompt_var = tk.StringVar(value=ocr.get("custom_hf_prompt", "OCR:"))
        ttk.Entry(r_cust, textvariable=self.custom_prompt_var).pack(side="left", fill="x", expand=True)

        r_hw = ttk.Frame(loc_grp)
        r_hw.pack(fill="x", pady=(6, 2))
        ttk.Label(r_hw, text="Device:", width=18).pack(side="left")
        self.ocr_device_var = tk.StringVar(value=ocr.get("device", "auto"))
        ttk.Combobox(r_hw, textvariable=self.ocr_device_var, values=["auto", "cuda", "cpu"], state="readonly", width=10).pack(
            side="left", padx=4
        )
        ttk.Label(r_hw, text="Precision:").pack(side="left", padx=(10, 4))
        self.ocr_dtype_var = tk.StringVar(value=ocr.get("dtype", "auto"))
        ttk.Combobox(
            r_hw,
            textvariable=self.ocr_dtype_var,
            values=["auto", "bfloat16", "float16", "float32"],
            state="readonly",
            width=10,
        ).pack(side="left", padx=4)
        self.keep_loaded_var = tk.BooleanVar(value=ocr.get("keep_loaded", True))
        ttk.Checkbutton(r_hw, text="Keep model loaded in RAM/VRAM", variable=self.keep_loaded_var).pack(side="left", padx=10)
        ttk.Button(r_hw, text="Unload Now", command=self._unload_ocr).pack(side="right")

        self.trust_rc_var = tk.BooleanVar(value=ocr.get("trust_remote_code", False))
        ttk.Checkbutton(
            loc_grp, text="Allow trust_remote_code for custom HF architectures", variable=self.trust_rc_var
        ).pack(anchor="w", pady=(2, 0))

        self._update_model_info()

        # Remote Endpoint Frame
        rem_grp = ttk.LabelFrame(tab, text="Remote Endpoint Settings (OpenAI-Compatible / Ollama / Custom)", padding=10)
        rem_grp.pack(fill="x", pady=(0, 8))

        rr1 = ttk.Frame(rem_grp)
        rr1.pack(fill="x", pady=2)
        ttk.Label(rr1, text="Preset:", width=14).pack(side="left")
        self.rem_preset_var = tk.StringVar(value=ocr.get("remote_preset", "openai_compat"))
        ttk.Combobox(
            rr1,
            textvariable=self.rem_preset_var,
            values=["openai_compat", "ollama", "custom_json"],
            state="readonly",
            width=16,
        ).pack(side="left", padx=4)
        ttk.Label(rr1, text="Model Name:").pack(side="left", padx=(10, 4))
        self.rem_model_var = tk.StringVar(value=ocr.get("remote_model", "glm-ocr"))
        ttk.Entry(rr1, textvariable=self.rem_model_var, width=26).pack(side="left", fill="x", expand=True)

        rr2 = ttk.Frame(rem_grp)
        rr2.pack(fill="x", pady=2)
        ttk.Label(rr2, text="Endpoint URL:", width=14).pack(side="left")
        self.rem_url_var = tk.StringVar(value=ocr.get("remote_url", ""))
        ttk.Entry(rr2, textvariable=self.rem_url_var).pack(side="left", fill="x", expand=True, padx=4)

        rr3 = ttk.Frame(rem_grp)
        rr3.pack(fill="x", pady=2)
        ttk.Label(rr3, text="API Key (opt):", width=14).pack(side="left")
        self.rem_key_var = tk.StringVar(value=ocr.get("remote_api_key", ""))
        self.rem_key_entry = ttk.Entry(rr3, textvariable=self.rem_key_var, show="*")
        self.rem_key_entry.pack(side="left", fill="x", expand=True, padx=4)
        ttk.Button(rr3, text="Test Endpoint", command=self._test_remote_ocr).pack(side="left", padx=4)

        # Shared OCR Options
        opt_grp = ttk.LabelFrame(tab, text="OCR Output & Generalist Prompt", padding=8)
        opt_grp.pack(fill="x")

        ro1 = ttk.Frame(opt_grp)
        ro1.pack(fill="x", pady=2)
        ttk.Label(ro1, text="Prompt:", width=14).pack(side="left")
        self.ocr_prompt_var = tk.StringVar(value=ocr.get("prompt", ""))
        ttk.Entry(ro1, textvariable=self.ocr_prompt_var).pack(side="left", fill="x", expand=True, padx=4)
        ttk.Label(ro1, text="Max Tokens:").pack(side="left", padx=(8, 4))
        self.ocr_max_tok_var = tk.IntVar(value=int(ocr.get("max_new_tokens", 2048)))
        ttk.Spinbox(ro1, from_=128, to=8192, increment=128, textvariable=self.ocr_max_tok_var, width=7).pack(side="left")

        ro2 = ttk.Frame(opt_grp)
        ro2.pack(fill="x", pady=(4, 0))
        self.ocr_copy_var = tk.BooleanVar(value=ocr.get("copy_to_clipboard", True))
        ttk.Checkbutton(ro2, text="Automatically copy OCR text to clipboard", variable=self.ocr_copy_var).pack(
            side="left", padx=(0, 16)
        )
        self.ocr_popup_var = tk.BooleanVar(value=ocr.get("show_result_popup", True))
        ttk.Checkbutton(ro2, text="Show editable OCR Result window", variable=self.ocr_popup_var).pack(side="left")

    def _update_model_info(self) -> None:
        key = self._model_display_map.get(self.ocr_model_disp_var.get(), "rapidocr")
        m = OCR_MODELS_BY_KEY[key]
        self.model_info_var.set(
            f"Repo: {m['repo_id'] or '(Custom)'}  |  License: {m['license']}  |  {m['notes']}\nInstall: {m['install_hint']}"
        )

    def _unload_ocr(self) -> None:
        self.ocr_engine.unload()
        messagebox.showinfo(APP_NAME, "Unloaded cached local OCR model from memory/VRAM.", parent=self.win)

    def _test_remote_ocr(self) -> None:
        # Synthesize a crisp test image containing text and run remote OCR
        test_img = Image.new("RGB", (340, 80), (255, 255, 255))
        d = ImageDraw.Draw(test_img)
        try:
            font = ImageFont.truetype("arial.ttf", 26)
        except Exception:
            font = ImageFont.load_default()
        d.text((20, 24), "SnipStack OCR Test 123", fill=(0, 0, 0), font=font)

        tmp_ocr_cfg = {
            "remote_preset": self.rem_preset_var.get(),
            "remote_url": self.rem_url_var.get(),
            "remote_api_key": self.rem_key_var.get(),
            "remote_model": self.rem_model_var.get(),
            "prompt": "Read the exact text in this image.",
            "remote_timeout_s": 25,
            "max_new_tokens": 128,
        }

        def _worker():
            try:
                txt, _lbl = self.ocr_engine._run_remote(test_img, tmp_ocr_cfg)
                self.root.after(
                    0,
                    lambda: messagebox.showinfo(
                        APP_NAME, f"Remote Endpoint Success!\n\nReturned text:\n{txt}", parent=self.win
                    ),
                )
            except Exception as exc:
                self.root.after(
                    0,
                    lambda e=str(exc): messagebox.showerror(APP_NAME, f"Remote Endpoint Failed:\n{e}", parent=self.win),
                )

        threading.Thread(target=_worker, daemon=True).start()

    def _save_and_apply(self) -> None:
        # Validate hotkeys first
        seen: Dict[Tuple[frozenset, int], str] = {}
        new_hotkeys: Dict[str, str] = {}
        for action_id, desc, _ in HOTKEY_DEFINITIONS:
            val = self.hotkey_vars[action_id].get().strip().lower()
            new_hotkeys[action_id] = val
            if val:
                parsed = parse_hotkey_string(val)
                if parsed is None:
                    messagebox.showerror(
                        APP_NAME,
                        f"Invalid hotkey '{val}' for '{desc}'.\nUse formats like 'ctrl+alt+1' or 'print_screen'.",
                        parent=self.win,
                    )
                    return
                if parsed in seen:
                    messagebox.showerror(
                        APP_NAME,
                        f"Duplicate hotkey '{val}' assigned to '{desc}' and '{seen[parsed]}'.",
                        parent=self.win,
                    )
                    return
                seen[parsed] = desc

        model_key = self._model_display_map.get(self.ocr_model_disp_var.get(), "rapidocr")

        updated = {
            "save_folder": self.save_folder_var.get().strip() or DEFAULT_SETTINGS["save_folder"],
            "save_stack_session_to_folder": bool(self.save_stack_var.get()),
            "save_direct_clipboard_captures": bool(self.save_direct_var.get()),
            "image_format": self.img_fmt_var.get(),
            "jpeg_quality": int(self.jpeg_q_var.get()),
            "fullscreen_scope": self.fs_scope_var.get(),
            "notification_style": self.notif_var.get(),
            "region_always_show_action_bar": bool(self.always_bar_var.get()),
            "stack_order": self.stack_order_var.get(),
            "auto_pop_on_paste": bool(self.auto_pop_var.get()),
            "paste_pop_delay_ms": int(self.paste_delay_var.get()),
            "clear_clipboard_when_empty": bool(self.clear_empty_var.get()),
            "rewind_steps": int(self.rewind_steps_var.get()),
            "hotkeys": new_hotkeys,
            "ocr": {
                "backend": self.ocr_backend_var.get(),
                "local_model_key": model_key,
                "custom_hf_model_id": self.custom_repo_var.get().strip(),
                "custom_hf_prompt": self.custom_prompt_var.get(),
                "trust_remote_code": bool(self.trust_rc_var.get()),
                "device": self.ocr_device_var.get(),
                "dtype": self.ocr_dtype_var.get(),
                "keep_loaded": bool(self.keep_loaded_var.get()),
                "prompt": self.ocr_prompt_var.get(),
                "max_new_tokens": int(self.ocr_max_tok_var.get()),
                "copy_to_clipboard": bool(self.ocr_copy_var.get()),
                "show_result_popup": bool(self.ocr_popup_var.get()),
                "remote_preset": self.rem_preset_var.get(),
                "remote_url": self.rem_url_var.get().strip(),
                "remote_api_key": self.rem_key_var.get().strip(),
                "remote_model": self.rem_model_var.get().strip(),
                "remote_timeout_s": int(self.cfg["ocr"].get("remote_timeout_s", 60)),
            },
        }

        self.settings_mgr.save(updated)
        self.on_applied()
        self._close()


# ==============================================================================
# 12. DYNAMIC SYSTEM TRAY ICON RENDERER
# ==============================================================================

def build_tray_icon_image(stack_count: int = 0) -> Image.Image:
    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # Rounded dark slate square background
    d.rounded_rectangle((4, 4, 60, 60), radius=14, fill=(15, 23, 42, 255), outline=(56, 189, 248, 255), width=3)

    # Viewfinder / snip corner brackets
    c = (56, 189, 248, 255)
    # Top-left
    d.line((14, 24, 14, 14, 24, 14), fill=c, width=4)
    # Top-right
    d.line((40, 14, 50, 14, 50, 24), fill=c, width=4)
    # Bottom-left
    d.line((14, 40, 14, 50, 24, 50), fill=c, width=4)
    # Bottom-right
    d.line((40, 50, 50, 50, 50, 40), fill=c, width=4)

    # Inner lens / stack layer motif
    d.rectangle((22, 22, 42, 42), outline=(248, 250, 252, 230), width=3)

    if stack_count > 0:
        badge_txt = str(stack_count) if stack_count < 100 else "99+"
        bx1, by1, bx2, by2 = 30, 30, 62, 62
        d.ellipse((bx1, by1, bx2, by2), fill=(239, 68, 68, 255), outline=(255, 255, 255, 255), width=2)
        try:
            font = ImageFont.truetype("arialbd.ttf", 19 if len(badge_txt) <= 2 else 13)
        except Exception:
            font = ImageFont.load_default()
        bbox = d.textbbox((0, 0), badge_txt, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        tx = (bx1 + bx2 - tw) // 2 - bbox[0]
        ty = (by1 + by2 - th) // 2 - bbox[1]
        d.text((tx, ty), badge_txt, fill=(255, 255, 255, 255), font=font)

    return img


# ==============================================================================
# 13. MAIN APPLICATION CONTROLLER (TKINTER MAIN THREAD + PYSTRAY + DISPATCH)
# ==============================================================================

class SnipStackApp:
    def __init__(self):
        self.settings_mgr = SettingsManager()
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title(APP_NAME)

        self.toast = ToastManager(self.root)
        self.ocr_engine = OCREngine(self.settings_mgr)
        self.stack_mgr = VirtualStackManager(
            self.settings_mgr,
            on_state_change=self._on_stack_state_changed,
            on_notify=self.notify,
        )
        self.input_mgr = GlobalInputManager(
            on_action=self.trigger_action,
            on_paste_detected=self.stack_mgr.handle_paste_trigger,
        )

        self._active_overlay: Optional[SnipOverlay] = None
        self._settings_win: Optional[SettingsWindow] = None
        self._stack_win: Optional[StackViewerWindow] = None
        self._tray_icon: Optional[pystray.Icon] = None
        self._ocr_busy = False
        self._quitting = False

        self.input_mgr.update_bindings(self.settings_mgr.get().get("hotkeys", {}))
        self.input_mgr.start()
        self._start_tray()

    def dispatch_ui(self, fn: Callable[[], None]) -> None:
        if not self._quitting:
            self.root.after(0, fn)

    def notify(self, title: str, body: str) -> None:
        style = self.settings_mgr.get().get("notification_style", "toast")
        if style == "none":
            return
        if style == "tray" and self._tray_icon is not None:
            try:
                self._tray_icon.notify(body, title)
                return
            except Exception:
                pass
        self.dispatch_ui(lambda: self.toast.show(title, body))

    def _on_stack_state_changed(self) -> None:
        self._update_tray_appearance()
        if self._stack_win is not None and self._stack_win.win.winfo_exists():
            self.dispatch_ui(self._stack_win.refresh)

    def _update_tray_appearance(self) -> None:
        if self._tray_icon is None:
            return
        snap = self.stack_mgr.snapshot_state()
        cnt = snap["active_count"]
        try:
            self._tray_icon.icon = build_tray_icon_image(cnt)
            self._tray_icon.title = f"{APP_NAME} (Stack: {cnt})" if cnt > 0 else APP_NAME
            self._tray_icon.update_menu()
        except Exception:
            pass

    def _hk_suffix(self, action_id: str) -> str:
        hk = self.settings_mgr.get().get("hotkeys", {}).get(action_id, "")
        return f" [{hk}]" if hk else ""

    def _build_tray_menu(self) -> pystray.Menu:
        snap = self.stack_mgr.snapshot_state()
        cfg = self.settings_mgr.get()
        rw_steps = int(cfg.get("rewind_steps", 1))
        active_cnt = snap["active_count"]
        popped_cnt = snap["popped_count"]

        def _status_text(_item):
            return f"Stack: {active_cnt} active  |  {popped_cnt} pasted (Rewindable)"

        capture_clip_menu = pystray.Menu(
            pystray.MenuItem(
                f"Fullscreen -> Clipboard{self._hk_suffix('fullscreen_clipboard')}",
                lambda: self.trigger_action("fullscreen_clipboard", from_tray=True),
            ),
            pystray.MenuItem(
                f"Active Window -> Clipboard{self._hk_suffix('window_clipboard')}",
                lambda: self.trigger_action("window_clipboard", from_tray=True),
            ),
            pystray.MenuItem(
                f"Drag Region -> Clipboard{self._hk_suffix('region_clipboard')}",
                lambda: self.trigger_action("region_clipboard", from_tray=True),
            ),
        )

        capture_stack_menu = pystray.Menu(
            pystray.MenuItem(
                f"Fullscreen -> Stack{self._hk_suffix('fullscreen_stack')}",
                lambda: self.trigger_action("fullscreen_stack", from_tray=True),
            ),
            pystray.MenuItem(
                f"Active Window -> Stack{self._hk_suffix('window_stack')}",
                lambda: self.trigger_action("window_stack", from_tray=True),
            ),
            pystray.MenuItem(
                f"Drag Region -> Stack{self._hk_suffix('region_stack')}",
                lambda: self.trigger_action("region_stack", from_tray=True),
            ),
        )

        capture_folder_menu = pystray.Menu(
            pystray.MenuItem(
                f"Fullscreen -> Save Folder{self._hk_suffix('fullscreen_folder')}",
                lambda: self.trigger_action("fullscreen_folder", from_tray=True),
            ),
            pystray.MenuItem(
                f"Active Window -> Save Folder{self._hk_suffix('window_folder')}",
                lambda: self.trigger_action("window_folder", from_tray=True),
            ),
            pystray.MenuItem(
                f"Drag Region -> Save Folder{self._hk_suffix('region_folder')}",
                lambda: self.trigger_action("region_folder", from_tray=True),
            ),
        )

        rewind_menu = pystray.Menu(
            pystray.MenuItem("Rewind 1 Spot", lambda: self.stack_mgr.rewind(1)),
            pystray.MenuItem("Rewind 2 Spots", lambda: self.stack_mgr.rewind(2)),
            pystray.MenuItem("Rewind 3 Spots", lambda: self.stack_mgr.rewind(3)),
            pystray.MenuItem("Rewind 5 Spots", lambda: self.stack_mgr.rewind(5)),
            pystray.MenuItem("Rewind Entire Session", lambda: self.stack_mgr.rewind(999)),
        )

        return pystray.Menu(
            pystray.MenuItem(_status_text, lambda: None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Capture -> Clipboard (No Disk)", capture_clip_menu),
            pystray.MenuItem("Capture -> Virtual Stack", capture_stack_menu),
            pystray.MenuItem("Capture -> Save Folder", capture_folder_menu),
            pystray.MenuItem(
                f"Snip Region (Choose Action)...{self._hk_suffix('region_menu')}",
                lambda: self.trigger_action("region_menu", from_tray=True),
            ),
            pystray.MenuItem(
                f"Drag Region -> OCR{self._hk_suffix('region_ocr')}",
                lambda: self.trigger_action("region_ocr", from_tray=True),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                f"Rewind Stack ({rw_steps} spot{'s' if rw_steps != 1 else ''}){self._hk_suffix('stack_rewind')}",
                lambda: self.stack_mgr.rewind(None),
                enabled=popped_cnt > 0,
            ),
            pystray.MenuItem("Rewind Custom...", rewind_menu, enabled=popped_cnt > 0),
            pystray.MenuItem(
                f"Pop / Advance Stack Manually{self._hk_suffix('stack_advance')}",
                lambda: self.stack_mgr.manual_advance(),
                enabled=active_cnt > 0,
            ),
            pystray.MenuItem(
                "Restore Current Top to Clipboard",
                lambda: self.stack_mgr.restore_top_to_clipboard(),
                enabled=active_cnt > 0,
            ),
            pystray.MenuItem("View Stack & History...", self.open_stack_viewer),
            pystray.MenuItem("Clear Stack", lambda: self.stack_mgr.clear_stack(), enabled=(active_cnt + popped_cnt) > 0),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Open Session / Save Folder", self._open_active_folder),
            pystray.MenuItem("Unload Local OCR Model", self._unload_ocr_from_tray, enabled=self.ocr_engine.is_model_loaded()),
            pystray.MenuItem("Settings...", self.open_settings, default=True),
            pystray.MenuItem("Quit", self.quit),
        )

    def _start_tray(self) -> None:
        self._tray_icon = pystray.Icon(
            "SnipStackOCR",
            build_tray_icon_image(0),
            APP_NAME,
            menu=self._build_tray_menu(),
        )
        self._tray_icon.run_detached()

    # --- Action Dispatcher ---
    def trigger_action(self, action_id: str, from_tray: bool = False) -> None:
        try:
            if action_id == "stack_rewind":
                self.stack_mgr.rewind(None)
                return
            if action_id == "stack_advance":
                self.stack_mgr.manual_advance()
                return

            if action_id.startswith("fullscreen_"):
                dest = action_id.split("_", 1)[1]
                self._do_fullscreen_capture(dest)
            elif action_id.startswith("window_"):
                dest = action_id.split("_", 1)[1]
                # Small settle if launched from tray menu so menu closes before screenshot
                if from_tray:
                    time.sleep(0.22)
                self._do_window_capture(dest, from_tray=from_tray)
            elif action_id.startswith("region_"):
                mode = action_id.split("_", 1)[1]
                if from_tray:
                    time.sleep(0.18)
                self.dispatch_ui(lambda m=mode: self._open_snip_overlay(m))
        except Exception as exc:
            log(f"Action '{action_id}' failed: {traceback.format_exc()}")
            self.notify(f"{APP_NAME} Error", str(exc))

    def _do_fullscreen_capture(self, dest: str) -> None:
        cfg = self.settings_mgr.get()
        scope = cfg.get("fullscreen_scope", "current_monitor")
        img = capture_fullscreen(scope)
        self._route_captured_image(img, dest, source_mode="Fullscreen", title=scope)

    def _do_window_capture(self, dest: str, from_tray: bool = False) -> None:
        img, title = capture_active_window(from_tray=from_tray)
        self._route_captured_image(img, dest, source_mode="Window", title=title)

    def _open_snip_overlay(self, mode: str) -> None:
        if self._active_overlay is not None:
            try:
                self._active_overlay.cancel()
            except Exception:
                pass
            self._active_overlay = None

        cfg = self.settings_mgr.get()
        show_bar = bool(cfg.get("region_always_show_action_bar", False))
        stack_cnt = self.stack_mgr.snapshot_state()["active_count"]

        def _on_snip_done(cropped: Image.Image, chosen_mode: str) -> None:
            self._active_overlay = None
            threading.Thread(
                target=self._route_captured_image,
                args=(cropped, chosen_mode, "Region", f"{cropped.width}x{cropped.height}"),
                daemon=True,
            ).start()

        self._active_overlay = SnipOverlay(
            self.root,
            initial_mode=mode,
            show_action_bar=show_bar,
            stack_count=stack_cnt,
            on_complete=_on_snip_done,
        )

    def _route_captured_image(self, img: Image.Image, dest: str, source_mode: str, title: str) -> None:
        cfg = self.settings_mgr.get()
        fmt = cfg.get("image_format", "PNG")
        jq = int(cfg.get("jpeg_quality", 95))
        base_dir = Path(cfg["save_folder"]).expanduser()

        if dest == "clipboard":
            set_clipboard_image(img)
            extra = ""
            if cfg.get("save_direct_clipboard_captures", False):
                fname = make_timestamped_filename(source_mode, fmt=fmt)
                saved = save_image_to_path(img, base_dir / fname, fmt=fmt, jpeg_quality=jq)
                extra = f"\nAlso saved: {saved.name}"
            self.notify("Copied to Clipboard", f"{source_mode} ({img.width}×{img.height}){extra}")

        elif dest == "stack":
            self.stack_mgr.push_capture(img, source_mode=source_mode, title=title)

        elif dest == "folder":
            fname = make_timestamped_filename(source_mode, fmt=fmt)
            saved = save_image_to_path(img, base_dir / fname, fmt=fmt, jpeg_quality=jq)
            self.notify("Screenshot Saved", f"{saved}")

        elif dest == "ocr":
            self._start_ocr_flow(img)

    # --- OCR Flow ---
    def _start_ocr_flow(self, img: Image.Image) -> None:
        if self._ocr_busy:
            self.notify("OCR Busy", "Another OCR job is currently running. Please wait.")
            return
        self._ocr_busy = True
        cfg = self.settings_mgr.get()
        ocr_cfg = cfg["ocr"]
        if ocr_cfg.get("backend", "local") == "remote":
            model_hint = f"Remote ({ocr_cfg.get('remote_model', '')})"
        else:
            m = OCR_MODELS_BY_KEY.get(ocr_cfg.get("local_model_key", "rapidocr"), OCR_MODELS_BY_KEY["rapidocr"])
            model_hint = m["name"]

        self.notify("Running OCR...", f"Model: {model_hint}\n(First run may download weights)")

        def _worker():
            try:
                text, label, dt = self.ocr_engine.run_ocr(img)
                copied = False
                if ocr_cfg.get("copy_to_clipboard", True):
                    try:
                        set_clipboard_text(text)
                        copied = True
                    except Exception as clip_exc:
                        log(f"OCR clipboard write failed: {clip_exc}")

                if ocr_cfg.get("show_result_popup", True):
                    self.dispatch_ui(
                        lambda: OCRResultWindow(
                            self.root,
                            img,
                            text,
                            label,
                            dt,
                            copied,
                            self._rerun_ocr_async,
                        )
                    )
                else:
                    preview = (text[:110] + "...") if len(text) > 110 else (text or "(No text detected)")
                    self.notify(
                        f"OCR Complete ({dt:.2f}s)" + (" - Copied!" if copied else ""),
                        preview,
                    )
            except Exception as exc:
                log(f"OCR failed:\n{traceback.format_exc()}")
                err_msg = str(exc)
                self.dispatch_ui(
                    lambda e=err_msg: messagebox.showerror(f"{APP_NAME} - OCR Error", e)
                )
            finally:
                self._ocr_busy = False
                self._update_tray_appearance()

        threading.Thread(target=_worker, daemon=True).start()

    def _rerun_ocr_async(
        self,
        img: Image.Image,
        backend: str,
        local_key: Optional[str],
        callback: Callable[[str, str, float, Optional[str]], None],
    ) -> None:
        def _worker():
            try:
                text, label, dt = self.ocr_engine.run_ocr(
                    img, override_backend=backend, override_local_key=local_key
                )
                self.dispatch_ui(lambda: callback(text, label, dt, None))
            except Exception as exc:
                log(f"OCR re-run failed:\n{traceback.format_exc()}")
                err = str(exc)
                self.dispatch_ui(lambda: callback("", "", 0.0, err))
            finally:
                self._update_tray_appearance()

        threading.Thread(target=_worker, daemon=True).start()

    # --- Windows / Tray Callbacks ---
    def open_settings(self) -> None:
        def _open():
            if self._settings_win is not None and self._settings_win.win.winfo_exists():
                self._settings_win.win.lift()
                self._settings_win.win.focus_force()
                return
            self._settings_win = SettingsWindow(
                self.root,
                self.settings_mgr,
                self.input_mgr,
                self.ocr_engine,
                on_applied=self._on_settings_applied,
                on_open_stack_viewer=self.open_stack_viewer,
            )
        self.dispatch_ui(_open)

    def _on_settings_applied(self) -> None:
        cfg = self.settings_mgr.get()
        self.input_mgr.update_bindings(cfg.get("hotkeys", {}))
        self._update_tray_appearance()
        self.notify("Settings Saved", "Hotkeys and preferences updated immediately.")

    def open_stack_viewer(self) -> None:
        def _open():
            if self._stack_win is not None and self._stack_win.win.winfo_exists():
                self._stack_win.refresh()
                self._stack_win.win.lift()
                self._stack_win.win.focus_force()
                return
            self._stack_win = StackViewerWindow(self.root, self.stack_mgr)
        self.dispatch_ui(_open)

    def _open_active_folder(self) -> None:
        snap = self.stack_mgr.snapshot_state()
        target = snap["session_dir"]
        if target is None or not Path(target).exists():
            target = Path(self.settings_mgr.get()["save_folder"]).expanduser()
        target.mkdir(parents=True, exist_ok=True)
        os.startfile(str(target))

    def _unload_ocr_from_tray(self) -> None:
        self.ocr_engine.unload()
        self._update_tray_appearance()
        self.notify("OCR Memory Freed", "Unloaded local OCR model from RAM/VRAM.")

    def quit(self) -> None:
        self._quitting = True
        log("Shutting down SnipStack OCR...")
        try:
            self.input_mgr.stop()
        except Exception:
            pass
        try:
            self.ocr_engine.unload()
        except Exception:
            pass
        if self._tray_icon is not None:
            try:
                self._tray_icon.stop()
            except Exception:
                pass
        self.root.after(0, self._destroy_tk)

    def _destroy_tk(self) -> None:
        try:
            self.root.quit()
            self.root.destroy()
        except Exception:
            pass

    def run(self) -> None:
        log(f"{APP_NAME} started (PID {os.getpid()}).")
        self.notify(f"{APP_NAME} Ready", "Running in the system tray.\nRight-click tray icon or press hotkeys.")
        self.root.mainloop()
        os._exit(0)


# ==============================================================================
# 14. ENTRY POINT
# ==============================================================================

if __name__ == "__main__":
    main()