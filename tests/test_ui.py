"""Tray icon rendering and dialog/format helpers (pure + light GUI)."""

from __future__ import annotations


def test_build_tray_icon_default():
    from snipstax.tray_icon import build_tray_icon_image

    img = build_tray_icon_image()
    assert img.size == (64, 64)
    assert img.mode == "RGBA"


def test_build_tray_icon_badge_for_count():
    from snipstax.tray_icon import build_tray_icon_image

    plain = build_tray_icon_image(0)
    badged = build_tray_icon_image(3)
    assert badged.tobytes() != plain.tobytes()
    assert badged.getpixel((46, 46)) != plain.getpixel((46, 46))


def test_build_tray_icon_large_count_uses_99_plus():
    from snipstax.tray_icon import build_tray_icon_image

    big = build_tray_icon_image(250)
    normal = build_tray_icon_image(12)
    assert big.size == normal.size == (64, 64)


def test_build_tray_icon_negative_count():
    from snipstax.tray_icon import build_tray_icon_image

    assert build_tray_icon_image(-5).tobytes() == build_tray_icon_image(0).tobytes()


def test_build_tray_icon_deterministic():
    from snipstax.tray_icon import build_tray_icon_image

    assert build_tray_icon_image(4).tobytes() == build_tray_icon_image(4).tobytes()


def test_format_meta():
    from snipstax.dialogs import OCRResultWindow

    out = OCRResultWindow._format_meta("RapidOCR", 1.234, "line1\nline2", True)
    assert "Model: RapidOCR" in out
    assert "Time: 1.23s" in out
    assert "2 lines, 11 chars" in out
    assert "Copied to clipboard" in out


def test_format_meta_empty_text():
    from snipstax.dialogs import OCRResultWindow

    out = OCRResultWindow._format_meta("M", 0.0, "", False)
    assert "0 lines, 0 chars" in out
    assert "Not copied" in out


def test_format_meta_multiline():
    from snipstax.dialogs import OCRResultWindow

    out = OCRResultWindow._format_meta("M", 0.5, "a\nb\nc", False)
    assert "3 lines" in out


def test_toast_show_and_hide(tk_root):
    from snipstax.toast import ToastManager

    toast = ToastManager(tk_root)
    toast.show("Title", "Body", duration_ms=50)
    assert toast._win is not None
    toast.hide()
    assert toast._win is None


def test_toast_replaces_previous_window(tk_root):
    from snipstax.toast import ToastManager

    toast = ToastManager(tk_root)
    toast.show("First", "body", duration_ms=5000)
    first = toast._win
    toast.show("Second", "body", duration_ms=50)
    assert toast._win is not first
    toast.hide()


def test_toast_hide_without_show(tk_root):
    from snipstax.toast import ToastManager

    toast = ToastManager(tk_root)
    toast.hide()
    assert toast._win is None


def test_gui_classes_exist():
    from snipstax.dialogs import OCRResultWindow, StackViewerWindow
    from snipstax.overlay import SnipOverlay
    from snipstax.settings_ui import SettingsWindow
    from snipstax.app import SnipStaxApp

    for cls in (OCRResultWindow, StackViewerWindow, SnipOverlay, SettingsWindow, SnipStaxApp):
        assert isinstance(cls, type)


def test_app_public_api():
    from snipstax.app import SnipStaxApp

    for name in ("run", "quit", "trigger_action", "open_settings", "open_stack_viewer", "dispatch_ui", "notify"):
        assert hasattr(SnipStaxApp, name), name


def test_app_module_imports_without_torch():
    import snipstax.app  # noqa: F401

    import sys

    assert "torch" not in sys.modules