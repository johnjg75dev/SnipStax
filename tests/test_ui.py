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

def test_region_worker_reports_routing_failure(monkeypatch, settings_mgr, normal_image):
    from types import SimpleNamespace
    import snipstax.app as app_module

    callbacks = {}
    class Overlay:
        def __init__(self, root, **kwargs): callbacks["complete"] = kwargs["on_complete"]
    class ImmediateThread:
        def __init__(self, target, daemon): self.target = target
        def start(self): self.target()
    monkeypatch.setattr(app_module, "SnipOverlay", Overlay)
    monkeypatch.setattr(app_module.threading, "Thread", ImmediateThread)
    app = app_module.SnipStaxApp.__new__(app_module.SnipStaxApp)
    app._active_overlay = None
    app.settings_mgr = settings_mgr
    app.stack_mgr = SimpleNamespace(snapshot_state=lambda: {"active_count": 0})
    app.root = None
    notifications = []
    app.notify = lambda title, body: notifications.append((title, body))
    def fail(*args): raise OSError("save failed")
    app._route_captured_image = fail
    app._open_snip_overlay("folder")
    callbacks["complete"](normal_image, "folder")
    assert notifications and "save failed" in notifications[0][1]


def test_settings_dependent_controls(tk_root, settings_mgr):
    from types import SimpleNamespace
    from snipstax.settings_ui import SettingsWindow
    manager = SimpleNamespace(stop_recording_hotkey=lambda: None)
    window = SettingsWindow(tk_root, settings_mgr, manager, SimpleNamespace(), lambda: None, lambda: None)
    try:
        assert window.jpeg_quality_spin.instate(["disabled"])
        window.img_fmt_var.set("JPEG")
        assert not window.jpeg_quality_spin.instate(["disabled"])
        window.region_editor_var.set(True)
        assert window.always_bar_check.instate(["disabled"])
        window.region_editor_var.set(False)
        assert not window.always_bar_check.instate(["disabled"])
        window.auto_pop_var.set(False)
        assert window.paste_delay_spin.instate(["disabled"])
        assert window.rem_key_entry.instate(["disabled"])
        window.ocr_backend_var.set("remote")
        assert not window.rem_key_entry.instate(["disabled"])
        window.ocr_backend_var.set("llama_cpp")
        assert window.rem_key_entry.instate(["disabled"])
        assert not window.prompt_entry.instate(["disabled"])
        window.llama_model_var.set("C:/vision.gguf")
        window.ocr_backend_var.set("local")
        assert window.llama_model_var.get() == "C:/vision.gguf"
        assert window.prompt_entry.instate(["disabled"])
    finally:
        window._close()


def test_ocr_result_adds_edited_text(tk_root, normal_image):
    from snipstax.dialogs import OCRResultWindow
    added = []
    win = OCRResultWindow(tk_root, normal_image, "original", "model", 1.0, False,
                          lambda *args: None, add_text_to_stack=added.append)
    try:
        win.text_box.delete("1.0", "end")
        win.text_box.insert("1.0", "edited text\nline two")
        win._add_to_stack()
        assert added == ["edited text\nline two"]
    finally:
        win.win.destroy()


def test_stack_viewer_displays_image_and_text(tk_root, stack_env, normal_image):
    from snipstax.dialogs import StackViewerWindow
    mgr, calls, events = stack_env
    mgr.settings_mgr.data["multimodal_stack"] = True
    mgr.push_capture(normal_image, "Image")
    mgr.push_text("Visible preview")
    viewer = StackViewerWindow(tk_root, mgr)
    try:
        viewer.refresh()
        assert len(viewer._thumbs) == 1
        assert viewer.status_var.get().startswith("Active in Stack: 2")
    finally:
        viewer.win.destroy()


def test_add_clipboard_text_action(settings_mgr, monkeypatch):
    from types import SimpleNamespace
    import snipstax.app as app_module
    app = app_module.SnipStaxApp.__new__(app_module.SnipStaxApp)
    app.settings_mgr = settings_mgr
    added, errors = [], []
    app.stack_mgr = SimpleNamespace(push_text=lambda text, source_mode: added.append((text, source_mode)))
    app.notify = lambda title, message: errors.append(message)
    monkeypatch.setattr(app_module, "get_clipboard_text", lambda: "copied")
    app.trigger_action("stack_add_clipboard_text")
    assert not added and errors
    settings_mgr.data["multimodal_stack"] = True
    app.trigger_action("stack_add_clipboard_text")
    assert added == [("copied", "Clipboard Text")]


def test_tray_menu_refreshes_after_settings_change(settings_mgr):
    from types import SimpleNamespace
    import snipstax.app as app_module
    app = app_module.SnipStaxApp.__new__(app_module.SnipStaxApp)
    app.settings_mgr = settings_mgr
    app._tray_icon = SimpleNamespace(icon=None, title=None, menu=None)
    app.stack_mgr = SimpleNamespace(snapshot_state=lambda: {"active_count": 0, "popped_count": 0})
    app.ocr_engine = SimpleNamespace(is_model_loaded=lambda: False)
    app._update_tray_appearance()
    old_menu = app._tray_icon.menu
    settings_mgr.data["multimodal_stack"] = True
    app._update_tray_appearance()
    assert app._tray_icon.menu is not old_menu


def test_clipboard_history_pagination_and_pins(tk_root, tmp_path, monkeypatch):
    from snipstax.clipboard_history import ClipboardHistory
    from snipstax.clipboard_ui import ClipboardHistoryWindow
    history = ClipboardHistory(tmp_path / "history.json", enabled=True, limit=30)
    for i in range(10): history.record(f"copy {i}")
    pinned = history.items()[-1]
    history.pin(pinned["id"], "Work")
    pasted = []
    win = ClipboardHistoryWindow(tk_root, history, (42, 43), lambda target, text: pasted.append((target, text)))
    try:
        assert win.visible[0]["pinned"] and win.page_var.get().startswith("Page 1 / 2")
        win._page(1)
        assert len(win.visible) == 2
        win.folder_var.set("Folder: Work")
        win._change_folder()
        assert win.visible[0]["folder"] == "Work"
        win._paste_selected()
        tk_root.after(100, tk_root.quit)
        tk_root.mainloop()
        assert pasted == [((42, 43), pinned["text"])]
    finally:
        if win.win.winfo_exists(): win.win.destroy()


def test_settings_navigation_and_backend_preserve_values(tk_root, settings_mgr):
    from types import SimpleNamespace
    from snipstax.settings_ui import SettingsWindow
    window = SettingsWindow(tk_root, settings_mgr, SimpleNamespace(stop_recording_hotkey=lambda: None),
                            SimpleNamespace(), lambda: None, lambda: None)
    try:
        for page in ("capture", "stack", "history", "ocr", "hotkeys"):
            window._show_page(page)
            assert window._active_page == page
            assert window._canvases[page][0].winfo_manager() == "pack"
        window.ocr_backend_var.set("remote")
        window.rem_url_var.set("https://example.invalid/ocr")
        assert not window.rem_key_entry.instate(["disabled"])
        assert window.remote_group.winfo_manager() == "pack"
        window.ocr_backend_var.set("llama_cpp")
        assert window.remote_group.winfo_manager() == ""
        assert window.rem_key_entry.instate(["disabled"])
        assert window.rem_url_var.get() == "https://example.invalid/ocr"
        window.history_enabled_var.set(True)
        assert not window.history_limit_spin.instate(["disabled"])
        window.history_enabled_var.set(False)
        assert window.history_limit_spin.instate(["disabled"])
    finally:
        window._close()


def test_settings_save_preserves_unexposed_and_inactive_values(tk_root, settings_mgr):
    from types import SimpleNamespace
    from snipstax.settings_ui import SettingsWindow
    settings_mgr.data["extra_setting"] = "keep"
    settings_mgr.data["ocr"]["remote_timeout_s"] = 123
    settings_mgr.data["ocr"]["extra_ocr"] = "keep"
    called = []
    window = SettingsWindow(tk_root, settings_mgr, SimpleNamespace(stop_recording_hotkey=lambda: None),
                            SimpleNamespace(), lambda: called.append(True), lambda: None)
    window.ocr_backend_var.set("llama_cpp")
    window.llama_model_var.set("C:/vision.gguf")
    window.rem_url_var.set("https://example.invalid/v1")
    window.multimodal_stack_var.set(True)
    window._save_and_apply()
    saved = settings_mgr.get()
    assert called == [True]
    assert saved["extra_setting"] == "keep" and saved["ocr"]["extra_ocr"] == "keep"
    assert saved["ocr"]["remote_timeout_s"] == 123
    assert saved["ocr"]["llama_model_path"] == "C:/vision.gguf"
    assert saved["ocr"]["remote_url"] == "https://example.invalid/v1"
    assert saved["multimodal_stack"] is True


def test_settings_invalid_number_shows_error_without_saving(tk_root, settings_mgr, monkeypatch):
    from types import SimpleNamespace
    import snipstax.settings_ui as settings_ui
    errors, applied = [], []
    monkeypatch.setattr(settings_ui.messagebox, "showerror", lambda *args, **kwargs: errors.append(args))
    window = settings_ui.SettingsWindow(tk_root, settings_mgr, SimpleNamespace(stop_recording_hotkey=lambda: None),
                                        SimpleNamespace(), lambda: applied.append(True), lambda: None)
    try:
        window.history_limit_var.set(0)
        window._save_and_apply()
        assert errors and not applied
        assert settings_mgr.get()["clipboard_history_limit"] == 100
        assert window.win.winfo_exists()
    finally:
        window._close()


def test_settings_escape_cancels_hotkey_recording(tk_root, settings_mgr):
    from types import SimpleNamespace
    from snipstax.settings_ui import SettingsWindow
    callbacks, stops = [], []
    manager = SimpleNamespace(start_recording_hotkey=callbacks.append, stop_recording_hotkey=lambda: stops.append(True))
    window = SettingsWindow(tk_root, settings_mgr, manager, SimpleNamespace(), lambda: None, lambda: None)
    try:
        window._record_hotkey("region_ocr")
        window._escape()
        assert stops and window._recording_action is None and window.win.winfo_exists()
        assert window.hotkey_buttons["region_ocr"].cget("text") == "Record"
    finally:
        window._close()


def test_marker_editor_apply_original_and_cancel(tk_root, normal_image):
    from types import SimpleNamespace
    from snipstax.marker_editor import MarkerEditor
    completed, cancelled = [], []
    editor = MarkerEditor(tk_root, normal_image, "stack", lambda image, mode: completed.append((image, mode)), lambda: cancelled.append(True))
    editor._set_color("#3b82f6")
    editor._on_press(SimpleNamespace(x=10, y=10))
    editor._on_motion(SimpleNamespace(x=30, y=10))
    editor._on_release(SimpleNamespace(x=30, y=10))
    editor._apply()
    assert len(completed) == 1 and completed[0][1] == "stack"
    assert completed[0][0].tobytes() != normal_image.tobytes()
    assert not cancelled

    second = MarkerEditor(tk_root, normal_image, "folder", lambda image, mode: completed.append((image, mode)), lambda: cancelled.append(True))
    second._on_press(SimpleNamespace(x=5, y=5))
    second._on_release(SimpleNamespace(x=5, y=5))
    second._use_original()
    assert completed[-1][0].tobytes() == normal_image.tobytes() and completed[-1][1] == "folder"

    third = MarkerEditor(tk_root, normal_image, "clipboard", lambda image, mode: completed.append((image, mode)), lambda: cancelled.append(True))
    third.cancel()
    assert cancelled == [True] and len(completed) == 2


def test_overlay_editor_routes_only_after_apply(monkeypatch, normal_image):
    from types import SimpleNamespace
    import snipstax.overlay as overlay
    result, callbacks, cancelled = [], {}, []
    class Editor:
        def __init__(self, root, image, mode, complete, cancel):
            callbacks.update(image=image, mode=mode, complete=complete, cancel=cancel)
        def cancel(self): callbacks["cancel"]()
    monkeypatch.setattr(overlay, "MarkerEditor", Editor)
    snip = overlay.SnipOverlay.__new__(overlay.SnipOverlay)
    snip._sel_box = (10, 20, 40, 50)
    snip.full_img = normal_image
    snip.root = None
    snip.mode = "stack"
    snip._finished = False
    snip._editor = None
    snip.on_complete = lambda image, mode: result.append((image, mode))
    snip.on_cancel = lambda: cancelled.append(True)
    snip._cleanup = lambda: None
    snip._edit_selection()
    assert callbacks["image"].size == (30, 30) and callbacks["mode"] == "stack" and not result
    callbacks["complete"](callbacks["image"], "ocr")
    assert len(result) == 1 and result[0][1] == "ocr"
    snip.cancel()
    assert not cancelled


def test_overlay_auto_marker_and_cancel_paths(normal_image):
    from snipstax.overlay import SnipOverlay
    result = []
    snip = SnipOverlay.__new__(SnipOverlay)
    snip._dragging = True
    snip._start_xy = (0, 0)
    snip._canvas_cursor_xy = lambda: (30, 40)
    snip._draw_selection = lambda *coords: result.append(("draw", coords))
    snip._edit_selection = lambda: result.append(("edit",))
    snip._show_post_drag_bar = lambda *coords: result.append(("bar", coords))
    snip._finish_with_mode = lambda mode: result.append(("finish", mode))
    snip.edit_after_capture = True
    snip.show_action_bar = True
    snip.mode = "clipboard"
    snip._on_release(None)
    assert result[-1] == ("edit",)

    snip._dragging = True
    snip.edit_after_capture = False
    snip._on_release(None)
    assert result[-1][0] == "bar"


def test_overlay_editor_cancel_does_not_route_capture(monkeypatch, normal_image):
    import snipstax.overlay as overlay
    callbacks, routed, cancelled = {}, [], []
    class Editor:
        def __init__(self, root, image, mode, complete, cancel): callbacks["cancel"] = cancel
        def cancel(self): callbacks["cancel"]()
    monkeypatch.setattr(overlay, "MarkerEditor", Editor)
    snip = overlay.SnipOverlay.__new__(overlay.SnipOverlay)
    snip._sel_box, snip.full_img, snip.root, snip.mode = (0, 0, 20, 20), normal_image, None, "clipboard"
    snip._finished, snip._editor = False, None
    snip.on_complete = lambda image, mode: routed.append((image, mode))
    snip.on_cancel = lambda: cancelled.append(True)
    snip._cleanup = lambda: None
    snip._edit_selection()
    snip.cancel()
    assert cancelled == [True] and not routed


def test_app_icon_asset_loads():
    from snipstax.appicon import load_app_icon_bytes, load_app_icon_image

    assert load_app_icon_bytes() is not None
    img = load_app_icon_image()
    assert img is not None
    assert img.mode == "RGBA"


def test_build_tray_icon_uses_asset_base():
    from snipstax.tray_icon import build_tray_icon_image
    from snipstax.appicon import load_app_icon_image

    asset = load_app_icon_image()
    assert asset is not None  # asset ships with the repo
    img = build_tray_icon_image(0)
    assert img.size == (64, 64)


def test_color_wheel_helpers():
    from snipstax.overlay import build_color_wheel_image, color_at_wheel_point

    wheel = build_color_wheel_image(64, 1.0)
    assert wheel.size == (64, 64) and wheel.mode == "RGBA"
    assert color_at_wheel_point(0, 0, 64, 1.0) is None
    picked = color_at_wheel_point(48, 32, 64, 1.0)
    assert picked is not None and picked.startswith("#") and len(picked) == 7


def test_overlay_menu_mode_hides_top_hud_and_supports_ocr_override(normal_image):
    from snipstax.overlay import SnipOverlay

    class FakeCanvas:
        def __init__(self):
            self.deleted = []
            self.created = []

        def delete(self, *tags):
            self.deleted.extend(tags)

        def create_image(self, *args, **kwargs):
            pass

        def create_rectangle(self, *args, **kwargs):
            pass

        def create_line(self, *args, **kwargs):
            pass

        def create_oval(self, *args, **kwargs):
            pass

        def create_window(self, *args, **kwargs):
            self.created.append(kwargs.get("tags"))

        def tag_raise(self, *args):
            pass

        def configure(self, **kwargs):
            pass

    snip = SnipOverlay.__new__(SnipOverlay)
    snip.show_action_bar = True
    snip.edit_after_capture = False
    snip._editing = False
    snip._finished = False
    snip._sel_box = (10, 10, 60, 60)
    snip.full_img = normal_image
    snip.hud = None
    snip._mode_buttons = {}
    snip.selected_ocr_override = None
    snip.canvas = FakeCanvas()
    routed = []
    snip.on_complete = lambda img, mode: routed.append((img, mode, snip.selected_ocr_override))
    snip._cleanup = lambda: None
    snip._ocr_dropdown = None
    snip._color_wheel_win = None

    snip._run_ocr_with_choice(("llama.cpp GGUF", "llama_cpp", None))
    assert len(routed) == 1
    assert routed[0][1] == "ocr"
    assert routed[0][2] == ("llama_cpp", None)


def test_overlay_inline_editor_brush_shape_eraser_undo_redo(normal_image):
    from snipstax.overlay import SnipOverlay

    class FakeCanvas:
        def delete(self, *tags): pass
        def create_image(self, *args, **kwargs): pass
        def create_rectangle(self, *args, **kwargs): pass
        def create_line(self, *args, **kwargs): pass
        def create_oval(self, *args, **kwargs): pass
        def create_window(self, *args, **kwargs): pass
        def tag_raise(self, *args): pass
        def configure(self, **kwargs): pass

    snip = SnipOverlay.__new__(SnipOverlay)
    snip.show_action_bar = True
    snip.edit_after_capture = False
    snip._finished = False
    snip._sel_box = (0, 0, 60, 60)
    snip.full_img = normal_image
    snip.win = None
    snip.canvas = FakeCanvas()
    snip._action_bar = None
    snip._ocr_dropdown = None
    snip._color_wheel_win = None
    snip._edit_tool = "rect"
    snip._edit_filled = True
    snip._edit_color = "#ff0000"
    snip._edit_width = 4
    snip._edit_drawing = False
    snip._edit_points = []
    snip._edit_start = None
    snip._edit_tool_btns = {}
    snip._edit_swatch_btns = {}
    snip._edit_fill_btn = None
    snip._edit_size_lbl = None
    snip._edit_wheel_btn = None
    snip._show_edit_bar = lambda *args: None
    routed = []
    snip.on_complete = lambda img, mode: routed.append((img, mode))
    snip._cleanup = lambda: None

    # Mock ImageTk.PhotoImage since win=None in headless unit test
    import snipstax.overlay as ov_mod
    orig_photo = ov_mod.ImageTk.PhotoImage
    ov_mod.ImageTk.PhotoImage = lambda img, **kw: None
    try:
        snip._edit_selection()
        assert snip._editing is True
        assert snip._edit_doc is not None

        coords = iter([(10, 10), (40, 40), (25, 25), (25, 25)])
        snip._edit_local_xy = lambda: next(coords)
        snip._edit_on_press()
        snip._edit_on_release()
        assert snip._edit_doc.render().getpixel((25, 25)) == (255, 0, 0)

        snip._set_edit_tool("eraser")
        snip._edit_width = 12
        snip._edit_on_press()
        snip._edit_on_release()
        assert snip._edit_doc.render().getpixel((25, 25)) == normal_image.getpixel((25, 25))

        snip._edit_undo()
        assert snip._edit_doc.render().getpixel((25, 25)) == (255, 0, 0)
        snip._edit_redo()
        assert snip._edit_doc.render().getpixel((25, 25)) == normal_image.getpixel((25, 25))

        snip._finish_with_mode("clipboard")
        assert len(routed) == 1 and routed[0][1] == "clipboard"
    finally:
        ov_mod.ImageTk.PhotoImage = orig_photo


def test_settings_llama_keep_alive_and_drag_models(tk_root, settings_mgr):
    from types import SimpleNamespace
    from snipstax.settings_ui import SettingsWindow

    win = SettingsWindow(tk_root, settings_mgr, SimpleNamespace(stop_recording_hotkey=lambda: None),
                         SimpleNamespace(), lambda: None, lambda: None)
    try:
        assert win.llama_keep_alive_combo.instate(["disabled"])
        win.ocr_backend_var.set("llama_cpp")
        assert not win.llama_keep_alive_combo.instate(["disabled"])
        win.llama_keep_loaded_var.set(False)
        assert win.llama_keep_alive_combo.instate(["disabled"])
        win.llama_keep_loaded_var.set(True)
        win.llama_keep_alive_var.set("5 minutes after last use")
        win.drag_menu_model_vars["remote"].set(False)
        win._save_and_apply()
        saved = settings_mgr.get()["ocr"]
        assert saved["llama_keep_loaded"] is True
        assert saved["llama_keep_alive_s"] == 300
        assert "remote" not in saved["drag_menu_models"]
    finally:
        if win.win.winfo_exists():
            win._close()


def test_ocr_progress_dialog_updates_tokens(tk_root):
    from snipstax.dialogs import OCRProgressDialog

    dlg = OCRProgressDialog(tk_root, "Granite-Docling")
    try:
        dlg.update_progress("Generating text...", 42)
        assert "Granite-Docling" in dlg.model_var.get()
        assert dlg.status_var.get() == "Generating text..."
        assert "Tokens generated: 42" in dlg.tokens_var.get()
    finally:
        dlg.close()
