"""Win32 ctypes wrappers (64-bit safe).

Extracted verbatim from src/snipstax/main.py section 4 (original lines
194-196 and 198-528)."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import io
import os
import threading
import time
from typing import List, Optional, Tuple

from snipstax.deps import Image
from snipstax.paths import APP_NAME

import tkinter as tk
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
kernel32.GlobalSize.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalSize.restype = ctypes.c_size_t

user32.OpenClipboard.argtypes = [wintypes.HWND]
user32.OpenClipboard.restype = wintypes.BOOL
user32.CloseClipboard.argtypes = []
user32.CloseClipboard.restype = wintypes.BOOL
user32.EmptyClipboard.argtypes = []
user32.EmptyClipboard.restype = wintypes.BOOL
user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
user32.SetClipboardData.restype = wintypes.HANDLE
user32.GetClipboardData.argtypes = [wintypes.UINT]
user32.GetClipboardData.restype = wintypes.HANDLE
user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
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


def get_clipboard_text() -> str:
    """Read Unicode clipboard text while holding the clipboard open.

    Clipboard memory is owned by Windows; never free the returned handle.
    """
    with _CLIPBOARD_LOCK:
        if not _open_clipboard_with_retry():
            raise RuntimeError("Could not open Windows clipboard (locked by another app).")
        try:
            if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
                raise ValueError("The clipboard does not contain Unicode text.")
            handle = user32.GetClipboardData(CF_UNICODETEXT)
            if not handle:
                raise RuntimeError("Could not read clipboard text.")
            size = kernel32.GlobalSize(handle)
            if size < 2 or size % 2:
                raise ValueError("The clipboard text has an invalid size.")
            ptr = kernel32.GlobalLock(handle)
            if not ptr:
                raise RuntimeError("Could not lock clipboard text.")
            try:
                data = ctypes.string_at(ptr, size)
            finally:
                kernel32.GlobalUnlock(handle)
            # Find the UTF-16 terminator only at code-unit boundaries.
            end = next((i for i in range(0, len(data), 2) if data[i:i + 2] == b"\0\0"), None)
            if end is None:
                raise ValueError("The clipboard text is not terminated.")
            return data[:end].decode("utf-16-le")
        finally:
            user32.CloseClipboard()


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


def clear_clipboard(expected_seq: Optional[int] = None) -> None:
    with _CLIPBOARD_LOCK:
        if _open_clipboard_with_retry():
            try:
                if expected_seq is None or get_clipboard_seq() == expected_seq:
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
# 4b. SINGLE-INSTANCE MUTEX
# ==============================================================================

MUTEX_NAME = f"{APP_NAME}_SingleInstance"
_ERROR_ALREADY_EXISTS = 183

_CreateMutexW = ctypes.WINFUNCTYPE(
    wintypes.HANDLE, wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR,
    use_last_error=True,
)(("CreateMutexW", kernel32))


def _acquire_single_instance_mutex() -> Optional[int]:
    """Create the global single-instance mutex.

    Returns the mutex handle when this process is the first/only SnipStax
    instance, or ``None`` when another instance already holds it. The caller
    keeps the returned handle alive for the process lifetime; Windows releases
    it automatically at exit.
    """
    handle = _CreateMutexW(None, True, MUTEX_NAME)
    if not handle:
        return None
    if ctypes.get_last_error() == _ERROR_ALREADY_EXISTS:
        # Another instance owns it — drop our duplicate and report busy.
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle(wintypes.HANDLE(handle))
        return None
    return int(handle)


# ctypes INPUT layouts must include the entire native union on 64-bit Windows.
class _MouseInput(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _KeyboardInput(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _HardwareInput(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _InputUnion(ctypes.Union):
    _fields_ = [("mi", _MouseInput), ("ki", _KeyboardInput), ("hi", _HardwareInput)]


class _Input(ctypes.Structure):
    _anonymous_ = ("data",)
    _fields_ = [("type", wintypes.DWORD), ("data", _InputUnion)]


user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsWindow.restype = wintypes.BOOL
user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_Input), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT


class _GUIThreadInfo(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD), ("hwndActive", wintypes.HWND),
                ("hwndFocus", wintypes.HWND), ("hwndCapture", wintypes.HWND), ("hwndMenuOwner", wintypes.HWND),
                ("hwndMoveSize", wintypes.HWND), ("hwndCaret", wintypes.HWND), ("rcCaret", wintypes.RECT)]


user32.GetGUIThreadInfo.argtypes = [wintypes.DWORD, ctypes.POINTER(_GUIThreadInfo)]
user32.GetGUIThreadInfo.restype = wintypes.BOOL


def foreground_window() -> int:
    return int(user32.GetForegroundWindow() or 0)


def focused_child(hwnd: int) -> int:
    thread_id = user32.GetWindowThreadProcessId(hwnd, None)
    info = _GUIThreadInfo()
    info.cbSize = ctypes.sizeof(info)
    if not thread_id or not user32.GetGUIThreadInfo(thread_id, ctypes.byref(info)):
        return 0
    return int(info.hwndFocus or 0)


def foreground_target() -> Tuple[int, int]:
    hwnd = foreground_window()
    return hwnd, focused_child(hwnd) if hwnd else 0


def paste_text_to_window(target: Tuple[int, int], text: str) -> None:
    """Restore the original foreground window, then synthesize Ctrl+V.

    Refuse to paste if Windows cannot restore the original window or if a
    modifier remains physically held; never type into an unintended window.
    """
    hwnd, original_focus = target
    if not hwnd or not original_focus or not user32.IsWindow(hwnd) or not user32.IsWindow(original_focus):
        raise RuntimeError("The original window is no longer available; nothing was pasted.")
    if any(is_vk_down(vk) for vk in (0x10, 0x11, 0x12, 0x5B, 0x5C)):
        raise RuntimeError("Release Ctrl, Alt, Shift and Windows keys before selecting an item.")
    if foreground_window() != hwnd and not user32.SetForegroundWindow(hwnd):
        raise RuntimeError("Windows could not restore the original window; nothing was pasted.")
    if foreground_window() != hwnd or focused_child(hwnd) != original_focus:
        raise RuntimeError("The original field is no longer focused; nothing was pasted.")
    set_clipboard_text(text)
    if foreground_window() != hwnd or focused_child(hwnd) != original_focus:
        raise RuntimeError("Focus changed before paste; the text was copied but not pasted.")
    def key(vk: int, flags: int) -> _Input:
        return _Input(type=1, data=_InputUnion(ki=_KeyboardInput(vk, 0, flags, 0, 0)))
    inputs = (_Input * 4)(key(0x11, 0), key(0x56, 0), key(0x56, 2), key(0x11, 2))
    if user32.SendInput(4, inputs, ctypes.sizeof(_Input)) != 4:
        # A partial send may have pressed Ctrl without releasing it.
        release = (_Input * 1)(key(0x11, 2))
        user32.SendInput(1, release, ctypes.sizeof(_Input))
        raise RuntimeError("Windows could not send the paste keys. The text is on the clipboard; paste manually.")
