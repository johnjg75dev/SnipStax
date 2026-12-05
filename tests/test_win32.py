"""Win32 ctypes wrappers: constants, clipboard, window info, single-instance mutex."""

from __future__ import annotations

import threading

import pytest

pytestmark = pytest.mark.win32


def test_win32_constants():
    from snipstax import win32

    assert win32.CF_DIB == 8
    assert win32.CF_UNICODETEXT == 13
    assert win32.GMEM_MOVEABLE == 0x0002
    assert win32.DWMWA_EXTENDED_FRAME_BOUNDS == 9
    assert win32.DWMWA_CLOAKED == 14
    assert win32.SM_XVIRTUALSCREEN == 76
    assert win32.SM_YVIRTUALSCREEN == 77
    assert win32.SM_CXVIRTUALSCREEN == 78
    assert win32.SM_CYVIRTUALSCREEN == 79
    assert win32.GWL_EXSTYLE == -20
    assert win32.WS_EX_TOOLWINDOW == 0x00000080
    assert win32.WS_EX_NOACTIVATE == 0x08000000
    assert win32.user32 is not None
    assert win32.kernel32 is not None


def test_clipboard_lock_is_threading_lock():
    from snipstax import win32

    assert isinstance(win32._CLIPBOARD_LOCK, type(threading.Lock()))


def test_virtual_screen_rect():
    from snipstax.win32 import get_virtual_screen_rect

    x, y, w, h = get_virtual_screen_rect()
    assert w > 0 and h > 0
    assert all(isinstance(v, int) for v in (x, y, w, h))


def test_cursor_pos():
    from snipstax.win32 import get_cursor_pos

    x, y = get_cursor_pos()
    assert isinstance(x, int) and isinstance(y, int)


def test_is_vk_down_returns_bool():
    from snipstax.win32 import is_vk_down

    assert isinstance(is_vk_down(0x01), bool)
    assert isinstance(is_vk_down(0x10), bool)


def test_clipboard_seq_is_int():
    from snipstax.win32 import get_clipboard_seq

    assert isinstance(get_clipboard_seq(), int)


def test_set_clipboard_text_returns_seq():
    from snipstax.win32 import get_clipboard_seq, set_clipboard_text

    seq = set_clipboard_text("snipstax-test-text")
    assert isinstance(seq, int)
    assert seq >= get_clipboard_seq() - 1


def test_clear_clipboard_no_crash():
    from snipstax.win32 import clear_clipboard

    clear_clipboard()
    assert True


def test_set_clipboard_image_roundtrip(small_image):
    from snipstax.win32 import set_clipboard_image

    seq = set_clipboard_image(small_image)
    assert isinstance(seq, int)


def test_open_clipboard_with_retry():
    from snipstax.win32 import _open_clipboard_with_retry

    assert isinstance(_open_clipboard_with_retry(), bool)


def test_window_info_helpers_survive_bad_hwnd():
    from snipstax.win32 import _get_window_bounds, _get_window_class, _get_window_pid, _get_window_title, _is_window_cloaked

    assert isinstance(_get_window_title(0), str)
    assert isinstance(_get_window_class(0), str)
    assert _get_window_pid(0) >= 0
    assert isinstance(_is_window_cloaked(0), bool)
    assert _get_window_bounds(0) is None or len(_get_window_bounds(0)) == 4


def test_get_active_window_info_shape():
    from snipstax.win32 import get_active_window_info

    info = get_active_window_info()
    if info is not None:
        assert len(info) == 5
        assert isinstance(info[4], str)


def test_single_instance_mutex_name():
    from snipstax.win32 import MUTEX_NAME

    assert MUTEX_NAME == "SnipStax_SingleInstance"


def test_single_instance_mutex_acquired(monkeypatch):
    """Acquiring an unused mutex name returns a live handle and closes cleanly."""
    import ctypes.wintypes as wintypes
    import os
    from snipstax import win32

    monkeypatch.setattr(win32, "MUTEX_NAME", f"SnipStax_TestMutex_{os.getpid()}")
    handle = win32._acquire_single_instance_mutex()
    assert handle is not None
    try:
        # Second acquisition while held must return None.
        assert win32._acquire_single_instance_mutex() is None
    finally:
        win32.kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        win32.kernel32.CloseHandle(wintypes.HANDLE(handle))


def test_make_tk_window_noactivate(tk_root):
    import tkinter as tk

    from snipstax.win32 import make_tk_window_noactivate

    win = tk.Toplevel(tk_root)
    make_tk_window_noactivate(win)
    win.destroy()
    assert True

def test_clipboard_unicode_text_roundtrip():
    from snipstax.win32 import get_clipboard_text, set_clipboard_text
    value = "multimodal stack\r\nUnicode 😀"
    set_clipboard_text(value)
    assert get_clipboard_text() == value


def test_history_paste_restores_focus_and_injects_keys(monkeypatch):
    from types import SimpleNamespace
    import snipstax.win32 as win32
    state = {"focus": 5, "calls": [], "clipboard": None}
    def set_focus(hwnd): state["focus"] = hwnd; return 1
    def send_input(count, values, size):
        state["calls"].append([(values[i].ki.wVk, values[i].ki.dwFlags) for i in range(count)])
        return count
    monkeypatch.setattr(win32, "user32", SimpleNamespace(IsWindow=lambda h: True, GetForegroundWindow=lambda: state["focus"], SetForegroundWindow=set_focus, SendInput=send_input))
    monkeypatch.setattr(win32, "is_vk_down", lambda vk: False)
    monkeypatch.setattr(win32, "set_clipboard_text", lambda text: state.update(clipboard=text))
    monkeypatch.setattr(win32, "focused_child", lambda hwnd: 43)
    win32.paste_text_to_window((42, 43), "copied")
    assert state["focus"] == 42 and state["clipboard"] == "copied"
    assert state["calls"] == [[(0x11, 0), (0x56, 0), (0x56, 2), (0x11, 2)]]


def test_history_paste_refuses_wrong_focus(monkeypatch):
    from types import SimpleNamespace
    import snipstax.win32 as win32
    monkeypatch.setattr(win32, "user32", SimpleNamespace(IsWindow=lambda h: True, GetForegroundWindow=lambda: 5, SetForegroundWindow=lambda h: False))
    monkeypatch.setattr(win32, "is_vk_down", lambda vk: False)
    copied = []
    monkeypatch.setattr(win32, "set_clipboard_text", copied.append)
    with pytest.raises(RuntimeError, match="restore"):
        win32.paste_text_to_window((42, 43), "secret")
    assert copied == []


def test_history_partial_send_releases_ctrl(monkeypatch):
    from types import SimpleNamespace
    import snipstax.win32 as win32
    calls = []
    def send(count, inputs, size):
        calls.append([(inputs[i].ki.wVk, inputs[i].ki.dwFlags) for i in range(count)])
        return 1
    monkeypatch.setattr(win32, "user32", SimpleNamespace(IsWindow=lambda h: True, GetForegroundWindow=lambda: 42, SetForegroundWindow=lambda h: True, SendInput=send))
    monkeypatch.setattr(win32, "is_vk_down", lambda vk: False)
    monkeypatch.setattr(win32, "set_clipboard_text", lambda value: None)
    monkeypatch.setattr(win32, "focused_child", lambda hwnd: 43)
    with pytest.raises(RuntimeError, match="paste keys"):
        win32.paste_text_to_window((42, 43), "text")
    assert calls[-1] == [(0x11, 2)]


def test_clipboard_history_listener_receives_copy():
    import threading
    from snipstax.clipboard_monitor import ClipboardMonitor
    from snipstax.win32 import set_clipboard_text
    seen = []
    received = threading.Event()
    class History:
        enabled = True
        def record(self, text):
            seen.append(text)
            if text == "history-listener-test":
                received.set()
    monitor = ClipboardMonitor(History())
    monitor.start()
    try:
        assert monitor._ready.wait(5) and monitor._hwnd
        set_clipboard_text("history-listener-test")
        assert received.wait(5)
        assert "history-listener-test" in seen
    finally:
        monitor.stop()
    assert monitor._hwnd is None


def test_history_paste_refuses_changed_child_focus(monkeypatch):
    from types import SimpleNamespace
    import snipstax.win32 as win32
    monkeypatch.setattr(win32, "user32", SimpleNamespace(IsWindow=lambda h: True, GetForegroundWindow=lambda: 42))
    monkeypatch.setattr(win32, "is_vk_down", lambda vk: False)
    monkeypatch.setattr(win32, "focused_child", lambda hwnd: 99)
    copied = []
    monkeypatch.setattr(win32, "set_clipboard_text", copied.append)
    with pytest.raises(RuntimeError, match="field"):
        win32.paste_text_to_window((42, 43), "secret")
    assert copied == []
