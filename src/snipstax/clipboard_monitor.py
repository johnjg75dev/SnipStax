"""Windows clipboard change notifications on a dedicated message-only window."""
from __future__ import annotations

import ctypes
import ctypes.wintypes as W
import os
import threading
from typing import Callable, Optional

from snipstax.logutil import log
from snipstax.win32 import get_clipboard_seq, get_clipboard_text

WM_CLIPBOARDUPDATE = 0x031D
WM_CLOSE = 0x0010
WM_DESTROY = 0x0002
WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, W.HWND, W.UINT, W.WPARAM, W.LPARAM)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", W.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", W.HINSTANCE), ("hIcon", W.HICON),
                ("hCursor", W.HANDLE), ("hbrBackground", W.HBRUSH), ("lpszMenuName", W.LPCWSTR),
                ("lpszClassName", W.LPCWSTR)]


class ClipboardMonitor:
    """Watch notifications until stopped; callbacks never run on Tk's thread."""
    def __init__(self, history, on_error: Optional[Callable[[str], None]] = None):
        self.history = history
        self.on_error = on_error
        self._thread = None
        self._hwnd = None
        self._ready = threading.Event()
        self._last_sequence = None
        self._state_lock = threading.Lock()
        self._desired = False

    def start(self) -> None:
        with self._state_lock:
            self._desired = True
            if self._thread is not None and self._thread.is_alive():
                return
            self._ready.clear()
            self._last_sequence = None
            self._thread = threading.Thread(target=self._run, name="Clipboard history listener", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        with self._state_lock:
            self._desired = False
            thread = self._thread
        if thread is None:
            return
        self._ready.wait(2)
        if self._hwnd:
            ctypes.windll.user32.PostMessageW(self._hwnd, WM_CLOSE, 0, 0)
        thread.join(timeout=3)
        with self._state_lock:
            if not thread.is_alive() and self._thread is thread:
                self._thread = None

    def _capture(self) -> None:
        if not self.history.enabled:
            return
        try:
            before = get_clipboard_seq()
            if before == self._last_sequence:
                return
            text = get_clipboard_text()
            after = get_clipboard_seq()
            if before != after:
                return  # a newer notification will handle the replacement
            self._last_sequence = after
            self.history.record(text)
        except ValueError:
            pass  # Clipboard does not currently contain Unicode text.
        except Exception as exc:
            log(f"Clipboard history capture failed: {exc}")

    def _run(self) -> None:
        user = ctypes.windll.user32
        kernel = ctypes.windll.kernel32
        user.DefWindowProcW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
        user.DefWindowProcW.restype = ctypes.c_ssize_t
        user.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
        user.RegisterClassW.restype = W.ATOM
        user.UnregisterClassW.argtypes = [W.LPCWSTR, W.HINSTANCE]
        user.CreateWindowExW.argtypes = [W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, ctypes.c_int, ctypes.c_int,
                                         ctypes.c_int, ctypes.c_int, W.HWND, W.HMENU, W.HINSTANCE, ctypes.c_void_p]
        user.CreateWindowExW.restype = W.HWND
        user.AddClipboardFormatListener.argtypes = [W.HWND]
        user.AddClipboardFormatListener.restype = W.BOOL
        user.RemoveClipboardFormatListener.argtypes = [W.HWND]
        user.DestroyWindow.argtypes = [W.HWND]
        user.PostMessageW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
        user.PostMessageW.restype = W.BOOL
        user.GetMessageW.argtypes = [ctypes.POINTER(W.MSG), W.HWND, W.UINT, W.UINT]
        user.GetMessageW.restype = W.BOOL
        user.TranslateMessage.argtypes = [ctypes.POINTER(W.MSG)]
        user.DispatchMessageW.argtypes = [ctypes.POINTER(W.MSG)]
        user.DispatchMessageW.restype = ctypes.c_ssize_t
        kernel.GetModuleHandleW.argtypes = [W.LPCWSTR]
        kernel.GetModuleHandleW.restype = W.HINSTANCE
        instance = kernel.GetModuleHandleW(None)
        class_name = f"SnipStaxClipboardHistory_{os.getpid()}_{id(self)}"
        registered = False
        listener = False
        failed = False
        hwnd = None
        @WNDPROC
        def wndproc(window, message, wparam, lparam):
            nonlocal listener, hwnd
            if message == WM_CLIPBOARDUPDATE:
                self._capture()
                return 0
            if message == WM_CLOSE:
                if listener:
                    user.RemoveClipboardFormatListener(window)
                    listener = False
                user.DestroyWindow(window)
                hwnd = None
                self._hwnd = None
                return 0
            if message == WM_DESTROY:
                user.PostQuitMessage(0)
                return 0
            return user.DefWindowProcW(window, message, wparam, lparam)
        try:
            wc = WNDCLASSW(0, wndproc, 0, 0, instance, None, None, None, None, class_name)
            if not user.RegisterClassW(ctypes.byref(wc)):
                raise ctypes.WinError()
            registered = True
            hwnd = user.CreateWindowExW(0, class_name, "", 0, 0, 0, 0, 0, W.HWND(-3), None, instance, None)
            if not hwnd:
                raise ctypes.WinError()
            self._hwnd = hwnd
            if not user.AddClipboardFormatListener(hwnd):
                raise ctypes.WinError()
            listener = True
            self._ready.set()
            with self._state_lock:
                should_stop = not self._desired
            if should_stop:
                user.PostMessageW(hwnd, WM_CLOSE, 0, 0)
            msg = W.MSG()
            while True:
                result = user.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if result == 0:
                    break
                if result == -1:
                    raise ctypes.WinError()
                user.TranslateMessage(ctypes.byref(msg))
                user.DispatchMessageW(ctypes.byref(msg))
        except Exception as exc:
            failed = True
            log(f"Clipboard history listener failed: {exc}")
            if self.on_error:
                self.on_error(str(exc))
        finally:
            self._ready.set()
            if listener and hwnd:
                user.RemoveClipboardFormatListener(hwnd)
            if hwnd:
                user.DestroyWindow(hwnd)
            self._hwnd = None
            if registered:
                user.UnregisterClassW(class_name, instance)
            with self._state_lock:
                if self._thread is threading.current_thread():
                    self._thread = None
                restart = self._desired and not failed
            if restart:
                self.start()
