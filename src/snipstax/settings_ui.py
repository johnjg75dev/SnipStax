"""Tabbed settings GUI with interactive hotkey recorder and OCR configuration.

Extracted verbatim from src/snipstax/main.py section 11 (SettingsWindow
original lines 2596-3142)."""

from __future__ import annotations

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
)
from snipstax.deps import Image, ImageDraw, ImageFont
from snipstax.hotkeys import GlobalInputManager, parse_hotkey_string
from snipstax.ocr import OCREngine
from snipstax.paths import APP_NAME, CONFIG_PATH, LOG_PATH
from snipstax.shortcut import create_desktop_shortcut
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
        d.text((20, 24), "SnipStax Test 123", fill=(0, 0, 0), font=font)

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
