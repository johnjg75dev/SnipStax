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

from snipstax.capture import (
    capture_active_window,
    capture_fullscreen,
    make_timestamped_filename,
    save_image_to_path,
)
from snipstax.config import OCR_MODELS_BY_KEY, SettingsManager
from snipstax.deps import Image, pystray
from snipstax.dialogs import OCRResultWindow, StackViewerWindow
from snipstax.hotkeys import GlobalInputManager
from snipstax.logutil import log
from snipstax.ocr import OCREngine
from snipstax.overlay import SnipOverlay
from snipstax.paths import APP_NAME
from snipstax.settings_ui import SettingsWindow
from snipstax.stack import VirtualStackManager
from snipstax.toast import ToastManager
from snipstax.tray_icon import build_tray_icon_image
from snipstax.win32 import set_clipboard_image, set_clipboard_text
# ==============================================================================
# 13. MAIN APPLICATION CONTROLLER (TKINTER MAIN THREAD + PYSTRAY + DISPATCH)
# ==============================================================================

class SnipStaxApp:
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
            "SnipStax",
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
        log("Shutting down SnipStax...")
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
