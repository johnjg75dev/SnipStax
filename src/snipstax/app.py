"""Main application controller (tkinter main thread + pystray + dispatch).

Extracted verbatim from src/snipstax/main.py section 13 (original lines
3188-3190 and 3192-3617). GUI modules never import this module at
runtime; SnipStaxApp wires everything together through callbacks."""

from __future__ import annotations

import os
import threading
import time
import traceback
from pathlib import Path
from typing import Callable, Optional

import tkinter as tk
from tkinter import messagebox

from snipstax.appicon import apply_window_icon
from snipstax.clipboard_history import ClipboardHistory
from snipstax.clipboard_monitor import ClipboardMonitor
from snipstax.clipboard_ui import ClipboardHistoryWindow
from snipstax.capture import (
    capture_active_window,
    capture_fullscreen,
    make_timestamped_filename,
    save_image_to_path,
)
from snipstax.config import (
    OCR_MODELS_BY_KEY,
    SettingsManager,
    get_active_ocr_choice,
    get_drag_menu_ocr_choices,
)
from snipstax.deps import Image, pystray
from snipstax.dialogs import OCRProgressDialog, OCRResultWindow, StackViewerWindow
from snipstax.hotkeys import GlobalInputManager
from snipstax.logutil import log
from snipstax.ocr import OCREngine
from snipstax.overlay import SnipOverlay
from snipstax.paths import APP_NAME
from snipstax.settings_ui import SettingsWindow
from snipstax.stack import VirtualStackManager
from snipstax.toast import ToastManager
from snipstax.tray_icon import build_tray_icon_image
from snipstax.win32 import foreground_target, get_clipboard_text, paste_text_to_window, set_clipboard_image, set_clipboard_text
# ==============================================================================
# 13. MAIN APPLICATION CONTROLLER (TKINTER MAIN THREAD + PYSTRAY + DISPATCH)
# ==============================================================================

class SnipStaxApp:
    def __init__(self):
        self.settings_mgr = SettingsManager()
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title(APP_NAME)
        apply_window_icon(self.root)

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
        self._clipboard_history_win = None
        self.clipboard_history = None
        self.clipboard_monitor = None
        self._history_start_error = None
        try:
            cfg = self.settings_mgr.get()
            self.clipboard_history = ClipboardHistory(enabled=cfg.get("clipboard_history_enabled", False),
                                                      limit=cfg.get("clipboard_history_limit", 100))
            self.clipboard_monitor = ClipboardMonitor(self.clipboard_history, on_error=self._history_listener_error)
        except Exception as exc:
            self._history_start_error = str(exc)
            log(f"Clipboard history unavailable: {exc}")

        self.input_mgr.update_bindings(self.settings_mgr.get().get("hotkeys", {}))
        self.input_mgr.start()
        self._start_tray()
        if self._history_start_error:
            self.root.after(0, lambda: self.notify("Clipboard History Unavailable", self._history_start_error))
        elif self.clipboard_history is not None and self.clipboard_history.enabled:
            self.root.after(0, self.clipboard_monitor.start)

    def _history_listener_error(self, message: str) -> None:
        self.notify("Clipboard History Unavailable", message)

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
            # Menu labels and enabled states depend on the current stack/settings.
            self._tray_icon.menu = self._build_tray_menu()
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
                f"Edit Region Capture...{self._hk_suffix('region_edit')}",
                lambda: self.trigger_action("region_edit", from_tray=True),
            ),
            pystray.MenuItem(
                f"Drag Region -> OCR{self._hk_suffix('region_ocr')}",
                lambda: self.trigger_action("region_ocr", from_tray=True),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                f"Add Clipboard Text to Stack{self._hk_suffix('stack_add_clipboard_text')}",
                lambda: self.trigger_action("stack_add_clipboard_text"),
                enabled=bool(cfg.get("multimodal_stack", False)),
            ),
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
            "SnipStax",
            build_tray_icon_image(0),
            APP_NAME,
            menu=self._build_tray_menu(),
        )
        self._tray_icon.run_detached()

    # --- Action Dispatcher ---
    def trigger_action(self, action_id: str, from_tray: bool = False) -> None:
        try:
            if action_id == "clipboard_history_menu":
                target = foreground_target()
                self.dispatch_ui(lambda: self.open_clipboard_history(target))
                return
            if action_id == "stack_add_clipboard_text":
                if not self.settings_mgr.get().get("multimodal_stack", False):
                    raise ValueError("Enable multimodal stack in Settings before adding text.")
                self.stack_mgr.push_text(get_clipboard_text(), source_mode="Clipboard Text")
                return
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
        ocr_cfg = cfg.get("ocr", {})
        ocr_choices = get_drag_menu_ocr_choices(ocr_cfg)
        active_ocr = get_active_ocr_choice(ocr_cfg)

        def _on_snip_done(cropped: Image.Image, chosen_mode: str) -> None:
            ocr_override = getattr(self._active_overlay, "selected_ocr_override", None)
            self._active_overlay = None
            def _route():
                try:
                    if ocr_override is not None:
                        self._route_captured_image(
                            cropped,
                            chosen_mode,
                            "Region",
                            f"{cropped.width}x{cropped.height}",
                            ocr_override=ocr_override,
                        )
                    else:
                        self._route_captured_image(
                            cropped,
                            chosen_mode,
                            "Region",
                            f"{cropped.width}x{cropped.height}",
                        )
                except Exception as exc:
                    log(f"Region capture failed: {traceback.format_exc()}")
                    self.notify(f"{APP_NAME} Error", str(exc))

            threading.Thread(target=_route, daemon=True).start()

        self._active_overlay = SnipOverlay(
            self.root,
            initial_mode=mode,
            show_action_bar=show_bar,
            stack_count=stack_cnt,
            on_complete=_on_snip_done,
            edit_after_capture=bool(cfg.get("region_edit_after_capture", False)),
            on_cancel=lambda: setattr(self, "_active_overlay", None),
            ocr_choices=ocr_choices,
            active_ocr_choice=active_ocr,
        )

    def _route_captured_image(
        self,
        img: Image.Image,
        dest: str,
        source_mode: str,
        title: str,
        ocr_override: Optional[tuple[str, Optional[str]]] = None,
    ) -> None:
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
            ov_backend = ocr_override[0] if ocr_override else None
            ov_key = ocr_override[1] if ocr_override else None
            self._start_ocr_flow(img, override_backend=ov_backend, override_local_key=ov_key)

    # --- OCR Flow ---
    def _start_ocr_flow(
        self,
        img: Image.Image,
        override_backend: Optional[str] = None,
        override_local_key: Optional[str] = None,
    ) -> None:
        if self._ocr_busy:
            self.notify("OCR Busy", "Another OCR job is currently running. Please wait.")
            return
        self._ocr_busy = True
        cfg = self.settings_mgr.get()
        ocr_cfg = cfg["ocr"]
        eff_backend = override_backend or ocr_cfg.get("backend", "local")
        eff_local_key = override_local_key or ocr_cfg.get("local_model_key", "rapidocr")
        if eff_backend == "llama_cpp":
            model_hint = f"llama.cpp ({Path(ocr_cfg.get('llama_model_path', '')).name or 'GGUF'})"
        elif eff_backend == "remote":
            model_hint = f"Remote ({ocr_cfg.get('remote_model', '')})"
        else:
            m = OCR_MODELS_BY_KEY.get(eff_local_key, OCR_MODELS_BY_KEY["rapidocr"])
            model_hint = m["name"]

        progress_holder: Dict[str, Optional[OCRProgressDialog]] = {"dlg": None}
        latest_state = {"status": "Initializing OCR...", "tokens": 0}
        progress_closed = {"done": False}

        def _open_progress() -> None:
            if progress_closed["done"]:
                return
            try:
                dlg = OCRProgressDialog(self.root, model_hint)
                dlg.update_progress(latest_state["status"], latest_state["tokens"])
                progress_holder["dlg"] = dlg
            except Exception as exc:
                log(f"Could not open OCR progress dialog: {exc}")

        def _update_progress(status: str, tokens: int) -> None:
            latest_state["status"] = status
            latest_state["tokens"] = max(latest_state["tokens"], int(tokens))
            def _apply() -> None:
                dlg = progress_holder["dlg"]
                if dlg is not None and not progress_closed["done"]:
                    dlg.update_progress(latest_state["status"], latest_state["tokens"])
            self.dispatch_ui(_apply)

        def _close_progress() -> None:
            progress_closed["done"] = True
            dlg = progress_holder["dlg"]
            progress_holder["dlg"] = None
            if dlg is not None:
                dlg.close()

        self.dispatch_ui(_open_progress)

        def _worker():
            try:
                text, label, dt = self.ocr_engine.run_ocr(
                    img,
                    override_backend=override_backend,
                    override_local_key=override_local_key,
                    on_progress=_update_progress,
                )
                self.dispatch_ui(_close_progress)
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
                            add_text_to_stack=(self._add_ocr_text_to_stack if cfg.get("multimodal_stack", False) else None),
                        )
                    )
                else:
                    preview = (text[:110] + "...") if len(text) > 110 else (text or "(No text detected)")
                    self.notify(
                        f"OCR Complete ({dt:.2f}s)" + (" - Copied!" if copied else ""),
                        preview,
                    )
            except Exception as exc:
                self.dispatch_ui(_close_progress)
                log(f"OCR failed:\n{traceback.format_exc()}")
                err_msg = str(exc)
                self.dispatch_ui(
                    lambda e=err_msg: messagebox.showerror(f"{APP_NAME} - OCR Error", e)
                )
            finally:
                self.dispatch_ui(_close_progress)
                self._ocr_busy = False
                self._update_tray_appearance()

        threading.Thread(target=_worker, daemon=True).start()

    def _add_ocr_text_to_stack(self, text: str) -> None:
        self.stack_mgr.push_text(text, source_mode="OCR Text")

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
    def open_clipboard_history(self, target: tuple[int, int]) -> None:
        if self.clipboard_history is None:
            self.notify("Clipboard History Unavailable", "Check the log and clipboard history file.")
            return
        if self._clipboard_history_win is not None and self._clipboard_history_win.win.winfo_exists():
            self._clipboard_history_win.refresh()
            self._clipboard_history_win.win.lift()
            self._clipboard_history_win.listbox.focus_set()
            return
        self._clipboard_history_win = ClipboardHistoryWindow(self.root, self.clipboard_history, target, paste_text_to_window)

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
                clipboard_history_mgr=self.clipboard_history,
            )
        self.dispatch_ui(_open)

    def _on_settings_applied(self) -> None:
        cfg = self.settings_mgr.get()
        self.input_mgr.update_bindings(cfg.get("hotkeys", {}))
        if self.clipboard_history is not None:
            try:
                self.clipboard_history.configure(bool(cfg.get("clipboard_history_enabled", False)),
                                                 int(cfg.get("clipboard_history_limit", 100)))
                if self.clipboard_history.enabled:
                    self.clipboard_monitor.start()
                else:
                    self.clipboard_monitor.stop()
            except Exception as exc:
                log(f"Could not apply clipboard history settings: {exc}")
                self.notify("Clipboard History Error", str(exc))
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
        log("Shutting down SnipStax...")
        try:
            if self.clipboard_monitor is not None:
                self.clipboard_monitor.stop()
        except Exception:
            pass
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
