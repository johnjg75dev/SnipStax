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