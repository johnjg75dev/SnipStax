"""Settings workspace for capture, stack, history, OCR and shortcuts."""
from __future__ import annotations

import copy
import os
import threading
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from snipstax.config import (
    DEFAULT_SETTINGS,
    HOTKEY_DEFINITIONS,
    OCR_MODEL_REGISTRY,
    OCR_MODELS_BY_KEY,
    SettingsManager,
    all_ocr_menu_choices,
)
from snipstax.deps import Image, ImageDraw, ImageFont
from snipstax.hotkeys import GlobalInputManager, parse_hotkey_string
from snipstax.ocr import OCREngine
from snipstax.paths import APP_NAME, LOG_PATH
from snipstax.shortcut import create_desktop_shortcut

# Local styles are deliberately namespaced; the settings window never switches
# the application's global ttk theme.
BG = "#f3f6fa"
CARD = "#ffffff"
INK = "#142239"
MUTED = "#64748b"
BORDER = "#dfe7ef"
NAV = "#10243b"
NAV_ACTIVE = "#1e4158"
ACCENT = "#087f95"


class SettingsWindow:
    """Scrollable settings workspace with persistent navigation and footer."""

    PAGES = (
        ("capture", "Capture", "01", "Capture & files", "Where your captures go, and how they behave."),
        ("stack", "Virtual stack", "02", "Virtual stack", "Tune the order, timing, and contents of your paste stack."),
        ("history", "Clipboard history", "03", "Clipboard history", "Keep useful text close, with privacy in your control."),
        ("ocr", "OCR & models", "04", "OCR & models", "Choose a recognition engine and configure its output."),
        ("hotkeys", "Keyboard shortcuts", "05", "Keyboard shortcuts", "Make SnipStax feel natural to use."),
    )

    def __init__(self, root: tk.Tk, settings_mgr: SettingsManager, input_mgr: GlobalInputManager,
                 ocr_engine: OCREngine, on_applied: Callable[[], None],
                 on_open_stack_viewer: Callable[[], None], clipboard_history_mgr=None):
        self.root, self.settings_mgr, self.input_mgr = root, settings_mgr, input_mgr
        self.ocr_engine, self.on_applied = ocr_engine, on_applied
        self.on_open_stack_viewer, self.clipboard_history_mgr = on_open_stack_viewer, clipboard_history_mgr
        self.cfg = settings_mgr.get()
        self.hotkey_vars: Dict[str, tk.StringVar] = {}
        self.hotkey_buttons: Dict[str, ttk.Button] = {}
        self._recording_action: Optional[str] = None
        self._recording_generation = 0
        self._active_page = "capture"
        self._pages = {}
        self._canvases = {}
        self._nav_buttons = {}

        self.win = tk.Toplevel(root)
        self.win.title(f"{APP_NAME} · Settings")
        self.win.geometry("1000x720")
        self.win.minsize(760, 560)
        self.win.configure(bg=BG)
        self.win.protocol("WM_DELETE_WINDOW", self._close)
        self.win.bind("<Escape>", self._escape)
        self._configure_styles()
        self._init_variables()
        self._build_shell()
        self._build_capture(self._pages["capture"])
        self._build_stack(self._pages["stack"])
        self._build_history(self._pages["history"])
        self._build_ocr(self._pages["ocr"])
        self._build_hotkeys(self._pages["hotkeys"])
        self._wire_states()
        self._show_page("capture")
        self.win.bind("<MouseWheel>", self._on_mousewheel, add="+")
        self.win.bind("<Button-4>", self._on_mousewheel, add="+")
        self.win.bind("<Button-5>", self._on_mousewheel, add="+")
        self.win.lift()
        self.win.focus_force()

    def _configure_styles(self) -> None:
        style = ttk.Style(self.win)
        style.configure("SS.TButton", padding=(12, 7), font=("Segoe UI", 9))
        style.configure("SSPrimary.TButton", padding=(17, 9), font=("Segoe UI", 9, "bold"), foreground="#ffffff", background=ACCENT)
        style.map("SSPrimary.TButton", background=[("active", "#066c7e"), ("disabled", "#a8bdc3")], foreground=[("disabled", "#eef2f5")])
        style.configure("SS.TCheckbutton", background=CARD, foreground=INK, font=("Segoe UI", 9))
        style.map("SS.TCheckbutton", background=[("active", CARD)], foreground=[("disabled", "#9aa8b8")])
        style.configure("SS.TRadiobutton", background=CARD, foreground=INK, font=("Segoe UI", 9))
        style.map("SS.TRadiobutton", background=[("active", CARD)], foreground=[("disabled", "#9aa8b8")])
        style.configure("SS.TEntry", padding=(7, 6), font=("Segoe UI", 9))
        style.configure("SS.TCombobox", padding=(5, 5), font=("Segoe UI", 9))
        style.configure("SS.TSpinbox", padding=(5, 5), font=("Segoe UI", 9))

    def _init_variables(self) -> None:
        cfg, ocr = self.cfg, self.cfg["ocr"]
        def string(value): return tk.StringVar(master=self.win, value=value)
        def boolean(value): return tk.BooleanVar(master=self.win, value=value)
        def integer(value): return tk.IntVar(master=self.win, value=int(value))
        self.save_folder_var = string(cfg["save_folder"])
        self.save_stack_var = boolean(cfg["save_stack_session_to_folder"])
        self.save_direct_var = boolean(cfg["save_direct_clipboard_captures"])
        self.img_fmt_var = string(cfg["image_format"])
        self.jpeg_q_var = integer(cfg["jpeg_quality"])
        self.fs_scope_var = string(cfg["fullscreen_scope"])
        self.notif_var = string(cfg["notification_style"])
        self.always_bar_var = boolean(cfg["region_always_show_action_bar"])
        self.region_editor_var = boolean(cfg.get("region_edit_after_capture", False))
        self.stack_order_var = string(cfg["stack_order"])
        self.multimodal_stack_var = boolean(cfg.get("multimodal_stack", False))
        self.auto_pop_var = boolean(cfg["auto_pop_on_paste"])
        self.paste_delay_var = integer(cfg["paste_pop_delay_ms"])
        self.clear_empty_var = boolean(cfg["clear_clipboard_when_empty"])
        self.rewind_steps_var = integer(cfg["rewind_steps"])
        self.history_enabled_var = boolean(cfg.get("clipboard_history_enabled", False))
        self.history_limit_var = integer(cfg.get("clipboard_history_limit", 100))
        self.ocr_backend_var = string(ocr.get("backend", "local"))
        self._model_display_map = {f"{m['name']}  ·  {m['size']}": m["key"] for m in OCR_MODEL_REGISTRY}
        self._key_to_display = {v: k for k, v in self._model_display_map.items()}
        self.ocr_model_disp_var = string(self._key_to_display.get(ocr.get("local_model_key"), next(iter(self._model_display_map))))
        self.model_info_var = string("")
        self.custom_repo_var = string(ocr.get("custom_hf_model_id", ""))
        self.custom_prompt_var = string(ocr.get("custom_hf_prompt", "OCR:"))
        self.ocr_device_var = string(ocr.get("device", "auto"))
        self.ocr_dtype_var = string(ocr.get("dtype", "auto"))
        self.keep_loaded_var = boolean(ocr.get("keep_loaded", True))
        self.trust_rc_var = boolean(ocr.get("trust_remote_code", False))
        self.llama_dll_var = string(ocr.get("llama_dll_folder", ""))
        self.llama_model_var = string(ocr.get("llama_model_path", ""))
        self.llama_projector_var = string(ocr.get("llama_projector_path", ""))
        self.llama_gpu_var = integer(ocr.get("llama_gpu_layers", 0))
        self.llama_context_var = integer(ocr.get("llama_context_size", 8192))
        self.llama_keep_loaded_var = boolean(ocr.get("llama_keep_loaded", True))
        self._llama_keep_alive_options = [
            ("Indefinite (until unloaded or quit)", 0),
            ("1 minute after last use", 60),
            ("5 minutes after last use", 300),
            ("15 minutes after last use", 900),
            ("30 minutes after last use", 1800),
            ("60 minutes after last use", 3600),
        ]
        self._keep_alive_label_to_sec = dict(self._llama_keep_alive_options)
        self._keep_alive_sec_to_label = {sec: lbl for lbl, sec in self._llama_keep_alive_options}
        saved_keep_s = int(ocr.get("llama_keep_alive_s", 0))
        default_keep_lbl = self._keep_alive_sec_to_label.get(saved_keep_s)
        if default_keep_lbl is None:
            default_keep_lbl = f"{max(1, saved_keep_s)} seconds after last use"
            self._keep_alive_label_to_sec[default_keep_lbl] = saved_keep_s
        self.llama_keep_alive_var = string(default_keep_lbl)
        saved_drag_models = set(ocr.get("drag_menu_models") or [])
        all_drag_choices = all_ocr_menu_choices()
        self.drag_menu_model_vars: Dict[str, tk.BooleanVar] = {
            cid: boolean((not saved_drag_models) or (cid in saved_drag_models))
            for cid, _lbl, _backend, _key in all_drag_choices
        }
        self.rem_preset_var = string(ocr.get("remote_preset", "openai_compat"))
        self.rem_url_var = string(ocr.get("remote_url", ""))
        self.rem_key_var = string(ocr.get("remote_api_key", ""))
        self.rem_model_var = string(ocr.get("remote_model", ""))
        self.allow_insecure_var = boolean(ocr.get("allow_insecure_remote", False))
        self.ocr_prompt_var = string(ocr.get("prompt", ""))
        self.ocr_max_tok_var = integer(ocr.get("max_new_tokens", 2048))
        self.ocr_copy_var = boolean(ocr.get("copy_to_clipboard", True))
        self.ocr_popup_var = boolean(ocr.get("show_result_popup", True))
        self.hk_conflict_var = string("")

    def _build_shell(self) -> None:
        sidebar = tk.Frame(self.win, bg=NAV, width=208)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)
        brand = tk.Frame(sidebar, bg=NAV)
        brand.pack(fill="x", padx=22, pady=(27, 31))
        tk.Label(brand, text="▰", bg=NAV, fg="#58d5dc", font=("Segoe UI", 21, "bold")).pack(side="left", padx=(0, 10))
        name = tk.Frame(brand, bg=NAV)
        name.pack(side="left")
        tk.Label(name, text="SNIPSTAX", bg=NAV, fg="white", font=("Segoe UI", 12, "bold")).pack(anchor="w")
        tk.Label(name, text="SETTINGS", bg=NAV, fg="#85a3b8", font=("Segoe UI", 8, "bold")).pack(anchor="w")
        tk.Label(sidebar, text="WORKSPACE", bg=NAV, fg="#7895aa", font=("Segoe UI", 8, "bold")).pack(anchor="w", padx=25, pady=(0, 10))
        for key, label, number, _title, _desc in self.PAGES:
            btn = tk.Button(sidebar, text=f"{number}    {label}", anchor="w", relief="flat", borderwidth=0,
                            bg=NAV, fg="#c7d5e1", activebackground=NAV_ACTIVE, activeforeground="white",
                            highlightthickness=2, highlightbackground=NAV, highlightcolor="#58d5dc", padx=18, pady=11, font=("Segoe UI", 9),
                            takefocus=True, command=lambda k=key: self._show_page(k))
            btn.pack(fill="x", padx=8, pady=2)
            self._nav_buttons[key] = btn
        tk.Label(sidebar, text="Your workflow,\nyour way.", justify="left", bg=NAV, fg="#7895aa",
                 font=("Segoe UI", 9), anchor="w").pack(side="bottom", fill="x", padx=25, pady=25)

        main = tk.Frame(self.win, bg=BG)
        main.pack(side="left", fill="both", expand=True)
        # Footer is packed first so it remains reachable when the window is small.
        footer = tk.Frame(main, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        footer.pack(side="bottom", fill="x")
        tk.Label(footer, text="Changes apply when saved", bg=CARD, fg=MUTED, font=("Segoe UI", 9)).pack(side="left", padx=25, pady=15)
        tk.Button(footer, text="Save changes", command=self._save_and_apply, bg=ACCENT, fg="white",
                  activebackground="#066c7e", activeforeground="white", relief="flat", borderwidth=0,
                  padx=18, pady=9, font=("Segoe UI", 9, "bold"), takefocus=True).pack(side="right", padx=(6, 22), pady=11)
        ttk.Button(footer, text="Cancel", style="SS.TButton", command=self._close).pack(side="right", pady=11)

        header = tk.Frame(main, bg=BG)
        header.pack(fill="x", padx=30, pady=(25, 8))
        tk.Label(header, text="PREFERENCES", bg=BG, fg=ACCENT, font=("Segoe UI", 8, "bold")).pack(anchor="w")
        self.page_title = tk.Label(header, bg=BG, fg=INK, font=("Segoe UI", 22, "bold"), anchor="w")
        self.page_title.pack(fill="x", pady=(3, 0))
        self.page_description = tk.Label(header, bg=BG, fg=MUTED, font=("Segoe UI", 10), anchor="w", justify="left")
        self.page_description.pack(fill="x", pady=(2, 0))
        self.page_host = tk.Frame(main, bg=BG)
        self.page_host.pack(fill="both", expand=True, padx=(16, 12), pady=(3, 5))
        for key, *_ in self.PAGES:
            self._make_scroll_page(key)

    def _make_scroll_page(self, key: str) -> None:
        wrapper = tk.Frame(self.page_host, bg=BG)
        canvas = tk.Canvas(wrapper, bg=BG, highlightthickness=0, bd=0)
        scrollbar = ttk.Scrollbar(wrapper, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        content = tk.Frame(canvas, bg=BG, padx=14, pady=12)
        window = canvas.create_window((0, 0), window=content, anchor="nw")
        content.bind("<Configure>", lambda _e, c=canvas: c.configure(scrollregion=c.bbox("all")))
        canvas.bind("<Configure>", lambda event, c=canvas, w=window: c.itemconfigure(w, width=event.width))
        self._pages[key] = content
        self._canvases[key] = (wrapper, canvas)

    def _show_page(self, key: str) -> None:
        if self._active_page == "hotkeys" and key != "hotkeys" and self._recording_action is not None:
            self._cancel_recording()
        self._active_page = key
        for page_key, (wrapper, _canvas) in self._canvases.items():
            if page_key == key:
                wrapper.pack(fill="both", expand=True)
            else:
                wrapper.pack_forget()
        for page_key, button in self._nav_buttons.items():
            button.configure(bg=NAV_ACTIVE if page_key == key else NAV,
                             fg="white" if page_key == key else "#c7d5e1",
                             font=("Segoe UI", 9, "bold" if page_key == key else "normal"))
        _, _, _, title, desc = next(p for p in self.PAGES if p[0] == key)
        self.page_title.configure(text=title)
        self.page_description.configure(text=desc)

    def _on_mousewheel(self, event):
        # Only scroll when the pointer is over the active page. Let numeric and
        # choice controls handle their own wheel interactions.
        try:
            widget = self.win.winfo_containing(event.x_root, event.y_root)
            if isinstance(widget, (ttk.Spinbox, ttk.Combobox)):
                return
            canvas = self._canvases[self._active_page][1]
            current = widget
            while current is not None and current != canvas:
                current = getattr(current, "master", None)
            if current != canvas:
                return
            direction = -1 if getattr(event, "num", 0) == 4 else 1 if getattr(event, "num", 0) == 5 else -1 if event.delta > 0 else 1
            canvas.yview_scroll(direction * 3, "units")
            return "break"
        except tk.TclError:
            return

    @staticmethod
    def _label(parent, text, *, size=9, color=INK, bold=False, wrap=560):
        return tk.Label(parent, text=text, bg=CARD, fg=color, font=("Segoe UI", size, "bold" if bold else "normal"),
                        anchor="w", justify="left", wraplength=wrap)

    def _card(self, parent, title: str, subtitle: str = ""):
        shell = tk.Frame(parent, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        shell.pack(fill="x", pady=(0, 12))
        inner = tk.Frame(shell, bg=CARD, padx=18, pady=15)
        inner.pack(fill="x", expand=True)
        self._label(inner, title, size=11, bold=True).pack(anchor="w")
        if subtitle:
            self._label(inner, subtitle, color=MUTED, wrap=560).pack(anchor="w", pady=(3, 10))
        else:
            tk.Frame(inner, bg=CARD, height=8).pack(fill="x")
        return inner

    @staticmethod
    def _row(parent):
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x", pady=5)
        return row

    def _field(self, parent, label: str, variable, *, width=24, values=None, show=None):
        row = self._row(parent)
        self._label(row, label, bold=True).pack(anchor="w", pady=(0, 4))
        if values is None:
            widget = ttk.Entry(row, textvariable=variable, style="SS.TEntry", width=width, show=show or "")
        else:
            widget = ttk.Combobox(row, textvariable=variable, values=values, state="readonly", style="SS.TCombobox", width=width)
        widget.pack(fill="x")
        return widget

    def _path_field(self, parent, label, variable, command, open_command=None):
        row = self._row(parent)
        self._label(row, label, bold=True).pack(anchor="w", pady=(0, 4))
        controls = tk.Frame(row, bg=CARD)
        controls.pack(fill="x")
        ttk.Entry(controls, textvariable=variable, style="SS.TEntry").pack(side="left", fill="x", expand=True)
        ttk.Button(controls, text="Browse…", style="SS.TButton", command=command).pack(side="left", padx=(8, 0))
        if open_command:
            ttk.Button(controls, text="Open", style="SS.TButton", command=open_command).pack(side="left", padx=(6, 0))

    def _check(self, parent, text, variable):
        control = ttk.Checkbutton(parent, text=text, variable=variable, style="SS.TCheckbutton")
        control.pack(anchor="w", pady=5)
        return control

    def _spin(self, parent, label, variable, lower, upper, increment=1):
        row = self._row(parent)
        self._label(row, label, bold=True).pack(side="left", padx=(0, 14))
        control = ttk.Spinbox(row, from_=lower, to=upper, increment=increment, textvariable=variable, width=9, style="SS.TSpinbox")
        control.pack(side="right")
        return control

    def _build_capture(self, page):
        card = self._card(page, "Save locations", "Keep captures organized in one place.")
        self._path_field(card, "Base save folder", self.save_folder_var, self._browse_folder, self._open_save_folder)
        self._check(card, "Save stack items in timestamped session folders", self.save_stack_var)
        self._check(card, "Also save direct-to-clipboard captures", self.save_direct_var)
        card = self._card(page, "Image format", "Choose the format used when captures are saved.")
        self._field(card, "Format", self.img_fmt_var, values=["PNG", "JPEG"])
        self.jpeg_quality_spin = self._spin(card, "JPEG quality", self.jpeg_q_var, 50, 100)
        card = self._card(page, "Capture experience", "Adjust what is captured and how you are notified.")
        self._field(card, "Fullscreen scope", self.fs_scope_var, values=["current_monitor", "primary_monitor", "all_monitors"])
        self._field(card, "Notifications", self.notif_var, values=["toast", "tray", "none"])
        self.always_bar_check = self._check(card, "Show the action bar after every region capture", self.always_bar_var)
        self._check(card, "Open the marker editor after every region capture", self.region_editor_var)
        self._label(card, "When enabled, the editor opens directly instead of the action bar.", color=MUTED).pack(anchor="w")
        card = self._card(page, "Desktop & diagnostics", "Handy shortcuts for launching and troubleshooting.")
        row = self._row(card)
        ttk.Button(row, text="Create desktop shortcut", style="SS.TButton", command=self._make_shortcut).pack(side="left")
        ttk.Button(row, text="Open log", style="SS.TButton", command=self._open_log).pack(side="left", padx=(8, 0))

    def _build_stack(self, page):
        card = self._card(page, "Stack behavior", "Choose which item is pasted next and what the stack can hold.")
        self._field(card, "Paste order", self.stack_order_var, values=["LIFO", "FIFO"])
        self._label(card, "LIFO pastes the newest item first; FIFO pastes the oldest first.", color=MUTED).pack(anchor="w", pady=(0, 4))
        self._check(card, "Allow both text and images in the stack", self.multimodal_stack_var)
        card = self._card(page, "Paste & rewind", "The clipboard updates after the target app has read the current item.")
        self._check(card, "Automatically advance after Ctrl+V or Shift+Insert", self.auto_pop_var)
        self.paste_delay_spin = self._spin(card, "Post-paste delay (ms)", self.paste_delay_var, 80, 2000, 25)
        self._check(card, "Clear our clipboard item when the stack becomes empty", self.clear_empty_var)
        self._spin(card, "Items per rewind hotkey", self.rewind_steps_var, 1, 50)
        card = self._card(page, "Your current session", "Review active items and rewind past items.")
        ttk.Button(card, text="Open stack viewer", style="SS.TButton", command=self.on_open_stack_viewer).pack(anchor="w")

    def _build_history(self, page):
        card = self._card(page, "Text history", "Capture text copies while SnipStax is running.")
        self._check(card, "Record clipboard text history", self.history_enabled_var)
        self.history_limit_spin = self._spin(card, "Maximum items, including pins", self.history_limit_var, 1, 5000)
        self._label(card, "Oldest unpinned copies are removed first. Pins are never automatically evicted.", color=MUTED).pack(anchor="w", pady=(4, 0))
        card = self._card(page, "Privacy & storage", "Please review before turning on history.")
        self._label(card, "History and pins are saved as plaintext in local app data. Copied passwords, tokens, or other sensitive text may be recorded.", color="#985921").pack(anchor="w")
        self._label(card, "Use the history picker to pin, organize, delete, or clear items. Disabling recording does not erase existing history.", color=MUTED).pack(anchor="w", pady=(8, 0))
        self._label(card, "Default shortcut  ·  Ctrl + Alt + H", color=ACCENT, bold=True).pack(anchor="w", pady=(10, 0))

    def _build_ocr(self, page):
        card = self._card(page, "Recognition engine", "Select an engine. Its configuration appears below.")
        choices = tk.Frame(card, bg=CARD)
        choices.pack(fill="x", pady=4)
        for text, value in (("Local model", "local"), ("llama.cpp GGUF", "llama_cpp"), ("Remote API", "remote")):
            ttk.Radiobutton(choices, text=text, value=value, variable=self.ocr_backend_var, style="SS.TRadiobutton").pack(side="left", padx=(0, 14))
        self.backend_host = tk.Frame(page, bg=BG)
        self.backend_host.pack(fill="x")
        self.local_group = tk.Frame(self.backend_host, bg=BG)
        self.llama_group = tk.Frame(self.backend_host, bg=BG)
        self.remote_group = tk.Frame(self.backend_host, bg=BG)
        self._build_local_ocr(self.local_group)
        self._build_llama_ocr(self.llama_group)
        self._build_remote_ocr(self.remote_group)
        card = self._card(page, "Drag-menu OCR dropdown", "Choose which models appear in the OCR drop-up/down menu on the drag snip bar.")
        grid = tk.Frame(card, bg=CARD)
        grid.pack(fill="x", pady=2)
        for idx, (cid, lbl, _backend, _key) in enumerate(all_ocr_menu_choices()):
            cb = ttk.Checkbutton(grid, text=lbl, variable=self.drag_menu_model_vars[cid], style="SS.TCheckbutton")
            cb.grid(row=idx // 2, column=idx % 2, sticky="w", padx=(0, 18), pady=3)
        card = self._card(page, "Output", "Control what happens after recognition.")
        self.prompt_entry = self._field(card, "Recognition prompt", self.ocr_prompt_var)
        self.max_tokens_spin = self._spin(card, "Maximum new tokens", self.ocr_max_tok_var, 64, 8192, 128)
        self._check(card, "Copy recognized text to the clipboard", self.ocr_copy_var)
        self._check(card, "Show the editable OCR result window", self.ocr_popup_var)

    def _build_local_ocr(self, parent):
        card = self._card(parent, "Local model", "Run RapidOCR or a Hugging Face vision model on this device.")
        self._field(card, "Model", self.ocr_model_disp_var, values=list(self._model_display_map))
        tk.Label(card, textvariable=self.model_info_var, bg=CARD, fg=MUTED, font=("Segoe UI", 9),
                 anchor="w", justify="left", wraplength=560).pack(fill="x", pady=(2, 8))
        self.custom_group = tk.Frame(card, bg=CARD)
        self.custom_group.pack(fill="x")
        self._field(self.custom_group, "Custom Hugging Face repository", self.custom_repo_var)
        self._field(self.custom_group, "Custom model prompt", self.custom_prompt_var)
        self.hardware_group = tk.Frame(card, bg=CARD)
        self.hardware_group.pack(fill="x")
        self.device_combo = self._field(self.hardware_group, "Device", self.ocr_device_var, values=["auto", "cuda", "cpu"])
        self.dtype_combo = self._field(self.hardware_group, "Precision", self.ocr_dtype_var, values=["auto", "bfloat16", "float16", "float32"])
        self._check(card, "Keep the local model loaded", self.keep_loaded_var)
        self.trust_check = self._check(card, "Allow remote model code for trusted repositories", self.trust_rc_var)
        ttk.Button(card, text="Unload local model", style="SS.TButton", command=self._unload_ocr).pack(anchor="w", pady=(6, 0))

    def _build_llama_ocr(self, parent):
        card = self._card(parent, "llama.cpp GGUF", "Use matching 64-bit v1.1.1 DLLs and a vision model with its projector.")
        for label, var, is_dir in (("DLL folder", self.llama_dll_var, True), ("Vision model GGUF", self.llama_model_var, False),
                                   ("Projector GGUF", self.llama_projector_var, False)):
            self._path_field(card, label, var, lambda v=var, d=is_dir: self._browse_llama_path(v, d))
        self._spin(card, "GPU layers  ·  0 = CPU, -1 = all", self.llama_gpu_var, -1, 999)
        self._spin(card, "Context tokens", self.llama_context_var, 1024, 131072, 1024)
        self.llama_keep_loaded_check = self._check(card, "Keep llama.cpp model loaded after OCR", self.llama_keep_loaded_var)
        self.llama_keep_alive_combo = self._field(
            card,
            "Keep loaded duration after last use",
            self.llama_keep_alive_var,
            values=list(self._keep_alive_label_to_sec),
        )
        ttk.Button(card, text="Unload llama.cpp model", style="SS.TButton", command=self._unload_ocr).pack(anchor="w", pady=(6, 0))
        self._label(card, "Runs locally in an isolated worker process so native crashes never affect the tray app.", color=MUTED).pack(anchor="w", pady=(6, 0))

    def _build_remote_ocr(self, parent):
        card = self._card(parent, "Remote endpoint", "Images and prompts are sent to the configured provider.")
        self._field(card, "API format", self.rem_preset_var, values=["openai_compat", "ollama", "custom_json"])
        self._field(card, "Endpoint URL", self.rem_url_var)
        self._field(card, "Model name", self.rem_model_var)
        self.rem_key_entry = self._field(card, "API key (optional)", self.rem_key_var, show="•")
        self._check(card, "Allow insecure non-local HTTP", self.allow_insecure_var)
        self._label(card, "HTTP can expose images and API keys. Use HTTPS for remote services.", color="#985921").pack(anchor="w", pady=(0, 5))
        ttk.Button(card, text="Test endpoint", style="SS.TButton", command=self._test_remote_ocr).pack(anchor="w", pady=(4, 0))

    def _build_hotkeys(self, page):
        card = self._card(page, "Your shortcuts", "Click Record and press a combination, or edit it directly. Esc cancels recording.")
        ttk.Button(card, text="Reset shortcuts to defaults", style="SS.TButton", command=self._reset_hotkeys).pack(anchor="w", pady=(0, 7))
        tk.Label(card, textvariable=self.hk_conflict_var, bg=CARD, fg="#b42318", font=("Segoe UI", 9),
                 anchor="w", justify="left", wraplength=560).pack(fill="x")
        hotkeys = self.cfg.get("hotkeys", {})
        for action, desc, _default in HOTKEY_DEFINITIONS:
            row = tk.Frame(card, bg=CARD)
            row.pack(fill="x", pady=(7, 4))
            self._label(row, desc, bold=True).pack(anchor="w", pady=(0, 4))
            controls = tk.Frame(row, bg=CARD)
            controls.pack(fill="x")
            var = tk.StringVar(master=self.win, value=hotkeys.get(action, ""))
            self.hotkey_vars[action] = var
            var.trace_add("write", lambda *_: self._check_hotkey_conflicts())
            ttk.Entry(controls, textvariable=var, style="SS.TEntry").pack(side="left", fill="x", expand=True)
            button = ttk.Button(controls, text="Record", style="SS.TButton", command=lambda aid=action: self._record_hotkey(aid))
            button.pack(side="left", padx=(8, 0))
            self.hotkey_buttons[action] = button
            ttk.Button(controls, text="Clear", style="SS.TButton", command=lambda v=var: v.set("")).pack(side="left", padx=(6, 0))
        self._check_hotkey_conflicts()

    def _wire_states(self) -> None:
        self.img_fmt_var.trace_add("write", lambda *_: self._update_general_state())
        self.region_editor_var.trace_add("write", lambda *_: self._update_general_state())
        self.auto_pop_var.trace_add("write", lambda *_: self._update_stack_state())
        self.history_enabled_var.trace_add("write", lambda *_: self._update_history_state())
        self.ocr_backend_var.trace_add("write", lambda *_: self._update_ocr_state())
        self.ocr_model_disp_var.trace_add("write", lambda *_: (self._update_model_info(), self._update_ocr_state()))
        self.llama_keep_loaded_var.trace_add("write", lambda *_: self._update_ocr_state())
        self._update_general_state()
        self._update_stack_state()
        self._update_history_state()
        self._update_model_info()
        self._update_ocr_state()

    def _update_general_state(self) -> None:
        self.jpeg_quality_spin.state(["!disabled"] if self.img_fmt_var.get() == "JPEG" else ["disabled"])
        self.always_bar_check.state(["disabled"] if self.region_editor_var.get() else ["!disabled"])

    def _update_stack_state(self) -> None:
        self.paste_delay_spin.state(["!disabled"] if self.auto_pop_var.get() else ["disabled"])

    def _update_history_state(self) -> None:
        self.history_limit_spin.state(["!disabled"] if self.history_enabled_var.get() else ["disabled"])

    @staticmethod
    def _set_controls(container, enabled: bool) -> None:
        for widget in container.winfo_children():
            if isinstance(widget, (ttk.Entry, ttk.Combobox, ttk.Spinbox, ttk.Button, ttk.Checkbutton, ttk.Radiobutton)):
                widget.state(["!disabled"] if enabled else ["disabled"])
            SettingsWindow._set_controls(widget, enabled)

    def _update_ocr_state(self) -> None:
        backend = self.ocr_backend_var.get()
        key = self._model_display_map.get(self.ocr_model_disp_var.get(), "rapidocr")
        groups = {"local": self.local_group, "llama_cpp": self.llama_group, "remote": self.remote_group}
        for name, group in groups.items():
            self._set_controls(group, backend == name)
            if backend == name:
                group.pack(fill="x")
            else:
                group.pack_forget()
        self._set_controls(self.custom_group, backend == "local" and key == "custom_hf")
        hf = backend == "local" and key != "rapidocr"
        for control in (self.device_combo, self.dtype_combo, self.trust_check):
            control.state(["!disabled"] if hf else ["disabled"])
        use_prompt = backend != "local" or key in ("custom_hf", "qwen3-vl-2b")
        self.prompt_entry.state(["!disabled"] if use_prompt else ["disabled"])
        self.max_tokens_spin.state(["!disabled"] if backend != "local" or key != "rapidocr" else ["disabled"])
        if hasattr(self, "llama_keep_alive_combo"):
            keep_llama = backend == "llama_cpp" and bool(self.llama_keep_loaded_var.get())
            self.llama_keep_alive_combo.state(["!disabled"] if keep_llama else ["disabled"])

    def _update_model_info(self) -> None:
        key = self._model_display_map.get(self.ocr_model_disp_var.get(), "rapidocr")
        model = OCR_MODELS_BY_KEY[key]
        self.model_info_var.set(f"{model['hardware']}  ·  {model['license']}\n{model['notes']}\nInstall: {model['install_hint']}")

    def _browse_folder(self) -> None:
        chosen = filedialog.askdirectory(parent=self.win, initialdir=self.save_folder_var.get())
        if chosen:
            self.save_folder_var.set(chosen)

    def _browse_llama_path(self, variable: tk.StringVar, directory: bool) -> None:
        if directory:
            chosen = filedialog.askdirectory(parent=self.win, title="Select llama.cpp DLL folder")
        else:
            chosen = filedialog.askopenfilename(parent=self.win, title="Select GGUF file",
                                                filetypes=[("GGUF models", "*.gguf"), ("All files", "*.*")])
        if chosen:
            variable.set(chosen)

    def _open_save_folder(self) -> None:
        try:
            path = Path(self.save_folder_var.get()).expanduser()
            path.mkdir(parents=True, exist_ok=True)
            os.startfile(str(path))
        except Exception as exc:
            messagebox.showerror(APP_NAME, f"Could not open folder:\n{exc}", parent=self.win)

    def _open_log(self) -> None:
        try:
            os.startfile(str(LOG_PATH))
        except Exception as exc:
            messagebox.showerror(APP_NAME, f"Could not open log:\n{exc}", parent=self.win)

    def _make_shortcut(self) -> None:
        try:
            shortcut = create_desktop_shortcut()
            messagebox.showinfo(APP_NAME, f"Desktop shortcut created:\n{shortcut}", parent=self.win)
        except Exception as exc:
            messagebox.showerror(APP_NAME, f"Could not create shortcut:\n{exc}", parent=self.win)

    def _unload_ocr(self) -> None:
        self.ocr_engine.unload()
        messagebox.showinfo(APP_NAME, "Unloaded cached local OCR model from memory/VRAM.", parent=self.win)

    def _record_hotkey(self, action_id: str) -> None:
        if self._recording_action is not None:
            self.hotkey_buttons[self._recording_action].configure(text="Record")
        self._recording_action = action_id
        self._recording_generation += 1
        generation = self._recording_generation
        self.hotkey_buttons[action_id].configure(text="Press keys…")

        def recorded(combo: str) -> None:
            def apply_recording():
                if not self.win.winfo_exists() or self._recording_action != action_id or self._recording_generation != generation:
                    return
                self.hotkey_buttons[action_id].configure(text="Record")
                self._recording_action = None
                if combo != "__CANCEL__" and combo:
                    self.hotkey_vars[action_id].set(combo)
            try:
                self.root.after(0, apply_recording)
            except RuntimeError:
                pass
        self.input_mgr.start_recording_hotkey(recorded)

    def _reset_hotkeys(self) -> None:
        for action_id, _desc, default in HOTKEY_DEFINITIONS:
            self.hotkey_vars[action_id].set(default)

    def _check_hotkey_conflicts(self) -> None:
        seen: Dict[Tuple[frozenset, int], str] = {}
        messages = []
        for action_id, desc, _ in HOTKEY_DEFINITIONS:
            if action_id not in self.hotkey_vars:
                continue
            raw = self.hotkey_vars[action_id].get().strip()
            if not raw:
                continue
            parsed = parse_hotkey_string(raw)
            if parsed is None:
                messages.append(f"Invalid shortcut '{raw}' for {desc}.")
            elif parsed in seen:
                messages.append(f"'{raw}' is assigned to both {desc} and {seen[parsed]}.")
            else:
                seen[parsed] = desc
        self.hk_conflict_var.set("\n".join(messages[:2]))

    def _cancel_recording(self) -> None:
        if self._recording_action is not None:
            self.hotkey_buttons[self._recording_action].configure(text="Record")
            self._recording_action = None
            self._recording_generation += 1
            self.input_mgr.stop_recording_hotkey()

    def _escape(self, _event=None):
        if self._recording_action is not None:
            self._cancel_recording()
        else:
            self._close()
        return "break"

    def _close(self) -> None:
        self._recording_generation += 1
        self.input_mgr.stop_recording_hotkey()
        self.win.destroy()

    def _test_remote_ocr(self) -> None:
        test_img = Image.new("RGB", (340, 80), (255, 255, 255))
        draw = ImageDraw.Draw(test_img)
        try:
            font = ImageFont.truetype("arial.ttf", 26)
        except Exception:
            font = ImageFont.load_default()
        draw.text((20, 24), "SnipStax Test 123", fill=(0, 0, 0), font=font)
        cfg = {"remote_preset": self.rem_preset_var.get(), "remote_url": self.rem_url_var.get(),
               "remote_api_key": self.rem_key_var.get(), "allow_insecure_remote": bool(self.allow_insecure_var.get()),
               "remote_model": self.rem_model_var.get(), "prompt": "Read the exact text in this image.",
               "remote_timeout_s": 25, "max_new_tokens": 128}

        def worker():
            try:
                text, _label = self.ocr_engine._run_remote(test_img, cfg)
                title, body, ok = "Endpoint connected", f"Returned text:\n{text}", True
            except Exception as exc:
                title, body, ok = "Endpoint failed", str(exc), False
            def show():
                if self.win.winfo_exists():
                    (messagebox.showinfo if ok else messagebox.showerror)(title, body, parent=self.win)
            try:
                self.root.after(0, show)
            except RuntimeError:
                pass
        threading.Thread(target=worker, daemon=True).start()

    @staticmethod
    def _number(variable, label: str, lower: int, upper: int) -> int:
        try:
            value = int(variable.get())
        except (ValueError, tk.TclError) as exc:
            raise ValueError(f"{label} must be a whole number between {lower} and {upper}.") from exc
        if not lower <= value <= upper:
            raise ValueError(f"{label} must be between {lower} and {upper}.")
        return value

    def _save_and_apply(self) -> None:
        seen: Dict[Tuple[frozenset, int], str] = {}
        new_hotkeys: Dict[str, str] = {}
        for action_id, desc, _ in HOTKEY_DEFINITIONS:
            value = self.hotkey_vars[action_id].get().strip().lower()
            new_hotkeys[action_id] = value
            if not value:
                continue
            parsed = parse_hotkey_string(value)
            if parsed is None or parsed in seen:
                self._show_page("hotkeys")
                reason = f"Invalid shortcut '{value}' for {desc}." if parsed is None else f"'{value}' is assigned to both {desc} and {seen[parsed]}."
                messagebox.showerror(APP_NAME, reason, parent=self.win)
                return
            seen[parsed] = desc

        checks = (
            ("capture", "jpeg", self.jpeg_q_var, "JPEG quality", 50, 100),
            ("stack", "delay", self.paste_delay_var, "Post-paste delay", 80, 2000),
            ("stack", "rewind", self.rewind_steps_var, "Rewind count", 1, 50),
            ("history", "history", self.history_limit_var, "Clipboard history limit", 1, 5000),
            ("ocr", "tokens", self.ocr_max_tok_var, "Maximum new tokens", 64, 8192),
            ("ocr", "gpu", self.llama_gpu_var, "GPU layers", -1, 999),
            ("ocr", "context", self.llama_context_var, "Context tokens", 1024, 131072),
        )
        numbers = {}
        for page, name, variable, label, lower, upper in checks:
            try:
                numbers[name] = self._number(variable, label, lower, upper)
            except ValueError as exc:
                self._show_page(page)
                messagebox.showerror(APP_NAME, str(exc), parent=self.win)
                return
        jpeg, delay, rewind = numbers["jpeg"], numbers["delay"], numbers["rewind"]
        history_limit, tokens, gpu, context = (numbers[k] for k in ("history", "tokens", "gpu", "context"))
        try:
            if self.clipboard_history_mgr is not None:
                self.clipboard_history_mgr.validate_limit(history_limit)
            elif self.history_enabled_var.get():
                raise ValueError("Clipboard history could not be loaded. Check the log and history file before enabling it.")
        except ValueError as exc:
            self._show_page("history")
            messagebox.showerror(APP_NAME, str(exc), parent=self.win)
            return

        # Preserve settings that are not exposed by this window (including
        # remote timeout and future or third-party configuration keys).
        updated = copy.deepcopy(self.settings_mgr.get())
        retained_hotkeys = dict(updated.get("hotkeys", {}))
        retained_hotkeys.update(new_hotkeys)
        updated.update({
            "save_folder": self.save_folder_var.get().strip() or DEFAULT_SETTINGS["save_folder"],
            "save_stack_session_to_folder": bool(self.save_stack_var.get()),
            "save_direct_clipboard_captures": bool(self.save_direct_var.get()),
            "image_format": self.img_fmt_var.get(), "jpeg_quality": jpeg,
            "fullscreen_scope": self.fs_scope_var.get(), "notification_style": self.notif_var.get(),
            "region_always_show_action_bar": bool(self.always_bar_var.get()),
            "region_edit_after_capture": bool(self.region_editor_var.get()),
            "stack_order": self.stack_order_var.get(), "multimodal_stack": bool(self.multimodal_stack_var.get()),
            "clipboard_history_enabled": bool(self.history_enabled_var.get()), "clipboard_history_limit": history_limit,
            "auto_pop_on_paste": bool(self.auto_pop_var.get()), "paste_pop_delay_ms": delay,
            "clear_clipboard_when_empty": bool(self.clear_empty_var.get()), "rewind_steps": rewind,
            "hotkeys": retained_hotkeys,
        })
        selected_drag_models = [cid for cid, var in self.drag_menu_model_vars.items() if var.get()]
        if len(selected_drag_models) == len(self.drag_menu_model_vars):
            selected_drag_models = []
        updated["ocr"].update({
            "backend": self.ocr_backend_var.get(),
            "local_model_key": self._model_display_map.get(self.ocr_model_disp_var.get(), "rapidocr"),
            "custom_hf_model_id": self.custom_repo_var.get().strip(), "custom_hf_prompt": self.custom_prompt_var.get(),
            "trust_remote_code": bool(self.trust_rc_var.get()), "device": self.ocr_device_var.get(),
            "dtype": self.ocr_dtype_var.get(), "keep_loaded": bool(self.keep_loaded_var.get()),
            "prompt": self.ocr_prompt_var.get(), "max_new_tokens": tokens,
            "copy_to_clipboard": bool(self.ocr_copy_var.get()), "show_result_popup": bool(self.ocr_popup_var.get()),
            "llama_dll_folder": self.llama_dll_var.get().strip(), "llama_model_path": self.llama_model_var.get().strip(),
            "llama_projector_path": self.llama_projector_var.get().strip(), "llama_gpu_layers": gpu,
            "llama_context_size": context,
            "llama_keep_loaded": bool(self.llama_keep_loaded_var.get()),
            "llama_keep_alive_s": int(self._keep_alive_label_to_sec.get(self.llama_keep_alive_var.get(), 0)),
            "drag_menu_models": selected_drag_models,
            "remote_preset": self.rem_preset_var.get(),
            "remote_url": self.rem_url_var.get().strip(), "remote_api_key": self.rem_key_var.get().strip(),
            "allow_insecure_remote": bool(self.allow_insecure_var.get()), "remote_model": self.rem_model_var.get().strip(),
        })
        try:
            self.settings_mgr.save(updated)
        except Exception as exc:
            messagebox.showerror(APP_NAME, f"Could not save settings:\n{exc}", parent=self.win)
            return
        try:
            self.on_applied()
        except Exception as exc:
            messagebox.showerror(APP_NAME, f"Settings were saved, but could not be applied:\n{exc}", parent=self.win)
            return
        self._close()
