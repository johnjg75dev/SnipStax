"""OCR result viewer & virtual stack viewer windows.

Extracted verbatim from src/snipstax/main.py section 11 (OCRResultWindow
original lines 2337-2469, StackViewerWindow original lines 2472-2593)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import time
from typing import Any, Callable, List, Optional

import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk

from snipstax.config import OCR_MODEL_REGISTRY
from snipstax.deps import Image, ImageTk
from snipstax.paths import APP_NAME
from snipstax.stack import StackItem, VirtualStackManager
from snipstax.win32 import set_clipboard_text


class OCRProgressDialog:
    """Small live progress dialog showing model name, phase, elapsed time, and tokens generated."""

    def __init__(self, root: tk.Tk, model_label: str):
        self.root = root
        self._closed = False
        self._t0 = time.perf_counter()
        self._tokens = 0
        self._tick_id: Optional[str] = None

        self.win = tk.Toplevel(root)
        self.win.title(f"{APP_NAME} - Running OCR")
        self.win.resizable(False, False)
        self.win.attributes("-topmost", True)
        self.win.protocol("WM_DELETE_WINDOW", self.close)

        wrap = ttk.Frame(self.win, padding=(16, 12))
        wrap.pack(fill="both", expand=True)

        self.model_var = tk.StringVar(master=self.win, value=f"Model: {model_label}")
        self.status_var = tk.StringVar(master=self.win, value="Initializing OCR...")
        self.tokens_var = tk.StringVar(master=self.win, value="Tokens generated: 0   |   0.0s")

        ttk.Label(wrap, textvariable=self.model_var, font=("Segoe UI", 9, "bold")).pack(anchor="w")
        ttk.Label(wrap, textvariable=self.status_var, font=("Segoe UI", 9)).pack(anchor="w", pady=(3, 6))

        self.progress = ttk.Progressbar(wrap, mode="indeterminate", length=330)
        self.progress.pack(fill="x", pady=(0, 6))
        self.progress.start(14)

        ttk.Label(wrap, textvariable=self.tokens_var, font=("Segoe UI", 8)).pack(anchor="w")

        self.win.update_idletasks()
        w = max(360, self.win.winfo_reqwidth())
        h = self.win.winfo_reqheight()
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        self.win.geometry(f"{w}x{h}+{max(20, sw - w - 24)}+{max(20, sh - h - 72)}")
        self.win.lift()
        self._schedule_tick()

    def _schedule_tick(self) -> None:
        if self._closed:
            return
        try:
            if not self.win.winfo_exists():
                return
            dt = time.perf_counter() - self._t0
            self.tokens_var.set(f"Tokens generated: {self._tokens}   |   {dt:.1f}s")
            self._tick_id = self.win.after(150, self._schedule_tick)
        except tk.TclError:
            pass

    def update_progress(self, status: str, tokens: int) -> None:
        if self._closed:
            return
        try:
            if not self.win.winfo_exists():
                return
            if status:
                self.status_var.set(status)
            if tokens >= 0:
                self._tokens = max(self._tokens, int(tokens))
            dt = time.perf_counter() - self._t0
            self.tokens_var.set(f"Tokens generated: {self._tokens}   |   {dt:.1f}s")
        except tk.TclError:
            pass

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            if self._tick_id is not None and self.win.winfo_exists():
                self.win.after_cancel(self._tick_id)
        except Exception:
            pass
        try:
            self.progress.stop()
        except Exception:
            pass
        try:
            if self.win.winfo_exists():
                self.win.destroy()
        except Exception:
            pass


class OCRResultWindow:
    """Interactive OCR viewer with copy, .txt save, preview thumbnail, and live model switcher."""

    def __init__(
        self,
        root: tk.Tk,
        image: Image.Image,
        initial_text: str,
        model_label: str,
        elapsed_s: float,
        copied_initially: bool,
        rerun_fn: Callable[[Image.Image, str, Optional[str], Callable[[str, str, float, Optional[str]], None]], None],
        add_text_to_stack: Optional[Callable[[str], None]] = None,
    ):
        self.root = root
        self.image = image
        self.rerun_fn = rerun_fn
        self.add_text_to_stack = add_text_to_stack

        self.win = tk.Toplevel(root)
        self.win.title(f"{APP_NAME} - OCR Result")
        self.win.geometry("760x560")
        self.win.minsize(560, 400)
        self.win.attributes("-topmost", False)

        # Header metadata
        top = ttk.Frame(self.win, padding=(12, 10, 12, 6))
        top.pack(fill="x")

        self.meta_var = tk.StringVar(
            value=self._format_meta(model_label, elapsed_s, initial_text, copied_initially)
        )
        ttk.Label(top, textvariable=self.meta_var, font=("Segoe UI", 9, "bold")).pack(side="left")

        # Preview thumbnail + text area split
        body = ttk.Frame(self.win, padding=(12, 4, 12, 8))
        body.pack(fill="both", expand=True)

        left = ttk.LabelFrame(body, text="Captured Crop", padding=6)
        left.pack(side="left", fill="y", padx=(0, 8))

        thumb = image.copy()
        thumb.thumbnail((200, 260), Image.Resampling.LANCZOS)
        self._tk_thumb = ImageTk.PhotoImage(thumb, master=self.win)
        ttk.Label(left, image=self._tk_thumb).pack(pady=4)
        ttk.Label(left, text=f"{image.width} × {image.height} px", font=("Segoe UI", 8)).pack()

        # Re-run switcher inside left panel
        ttk.Separator(left, orient="horizontal").pack(fill="x", pady=8)
        ttk.Label(left, text="Re-run with Model:", font=("Segoe UI", 8, "bold")).pack(anchor="w")

        self._choices = [(m["name"], "local", m["key"]) for m in OCR_MODEL_REGISTRY if m["key"] != "custom_hf"]
        self._choices.append(("Custom HF Model", "local", "custom_hf"))
        self._choices.append(("Remote Endpoint", "remote", None))
        self._choices.append(("llama.cpp GGUF", "llama_cpp", None))
        choice_labels = [c[0] for c in self._choices]

        self.rerun_var = tk.StringVar(value=choice_labels[0])
        self.rerun_combo = ttk.Combobox(left, textvariable=self.rerun_var, values=choice_labels, state="readonly", width=24)
        self.rerun_combo.pack(fill="x", pady=(4, 6))

        self.rerun_btn = ttk.Button(left, text="Re-run OCR", command=self._on_rerun)
        self.rerun_btn.pack(fill="x")

        right = ttk.LabelFrame(body, text="Extracted Text (Editable)", padding=6)
        right.pack(side="left", fill="both", expand=True)

        self.text_box = scrolledtext.ScrolledText(right, wrap="word", font=("Consolas", 10), undo=True)
        self.text_box.pack(fill="both", expand=True)
        self.text_box.insert("1.0", initial_text)

        # Bottom action buttons
        bottom = ttk.Frame(self.win, padding=(12, 4, 12, 12))
        bottom.pack(fill="x")

        ttk.Button(bottom, text="Copy Text to Clipboard", command=self._copy_text).pack(side="left", padx=(0, 6))
        ttk.Button(bottom, text="Save as .txt...", command=self._save_txt).pack(side="left", padx=(0, 6))
        if self.add_text_to_stack is not None:
            ttk.Button(bottom, text="Add Text to Stack", command=self._add_to_stack).pack(side="left", padx=(0, 6))
        ttk.Button(bottom, text="Close", command=self.win.destroy).pack(side="right")

        self.win.lift()
        self.win.focus_force()

    @staticmethod
    def _format_meta(model_label: str, elapsed_s: float, text: str, copied: bool) -> str:
        chars = len(text)
        lines = len(text.splitlines()) if text else 0
        clip_note = "Copied to clipboard" if copied else "Not copied"
        return f"Model: {model_label}   |   Time: {elapsed_s:.2f}s   |   {lines} lines, {chars} chars   |   {clip_note}"

    def _copy_text(self) -> None:
        txt = self.text_box.get("1.0", "end-1c")
        try:
            set_clipboard_text(txt)
            self.meta_var.set("Copied current text to clipboard!")
        except Exception as exc:
            messagebox.showerror(APP_NAME, f"Clipboard copy failed:\n{exc}", parent=self.win)

    def _add_to_stack(self) -> None:
        try:
            if self.add_text_to_stack is not None:
                self.add_text_to_stack(self.text_box.get("1.0", "end-1c"))
                self.meta_var.set("Added edited OCR text to the stack.")
        except Exception as exc:
            messagebox.showerror(APP_NAME, f"Could not add text to stack:\n{exc}", parent=self.win)

    def _save_txt(self) -> None:
        txt = self.text_box.get("1.0", "end-1c")
        path = filedialog.asksaveasfilename(
            parent=self.win,
            defaultextension=".txt",
            filetypes=[("Text Files", "*.txt"), ("Markdown Files", "*.md"), ("All Files", "*.*")],
            initialfile=f"ocr_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt",
        )
        if path:
            Path(path).write_text(txt, encoding="utf-8")

    def _on_rerun(self) -> None:
        sel_name = self.rerun_var.get()
        match = next((c for c in self._choices if c[0] == sel_name), None)
        if not match:
            return
        _, backend, local_key = match
        self.rerun_btn.configure(state="disabled", text="Running...")
        self.meta_var.set(f"Running {sel_name}...")

        def _done(new_text: str, new_label: str, dt: float, err: Optional[str]) -> None:
            if not self.win.winfo_exists():
                return
            self.rerun_btn.configure(state="normal", text="Re-run OCR")
            if err:
                self.meta_var.set("OCR error occurred.")
                messagebox.showerror(f"{APP_NAME} - OCR Error", err, parent=self.win)
            else:
                self.text_box.delete("1.0", "end")
                self.text_box.insert("1.0", new_text)
                copied = False
                try:
                    set_clipboard_text(new_text)
                    copied = True
                except Exception:
                    pass
                self.meta_var.set(self._format_meta(new_label, dt, new_text, copied))

        self.rerun_fn(self.image, backend, local_key, _done)

class StackViewerWindow:
    """Visual inspection & control panel for the Virtual Stack and Rewind history."""

    def __init__(self, root: tk.Tk, stack_mgr: VirtualStackManager):
        self.root = root
        self.stack_mgr = stack_mgr
        self._thumbs: List[ImageTk.PhotoImage] = []

        self.win = tk.Toplevel(root)
        self.win.title(f"{APP_NAME} - Virtual Stack & Session Viewer")
        self.win.geometry("680x500")
        self.win.minsize(540, 380)

        top = ttk.Frame(self.win, padding=10)
        top.pack(fill="x")
        self.status_var = tk.StringVar()
        ttk.Label(top, textvariable=self.status_var, font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self.folder_var = tk.StringVar()
        ttk.Label(top, textvariable=self.folder_var, font=("Segoe UI", 8)).pack(anchor="w", pady=(2, 0))

        # Scrollable list of items
        list_wrap = ttk.Frame(self.win, padding=(10, 0, 10, 6))
        list_wrap.pack(fill="both", expand=True)

        self.canvas = tk.Canvas(list_wrap, highlightthickness=0)
        sb = ttk.Scrollbar(list_wrap, orient="vertical", command=self.canvas.yview)
        self.inner = ttk.Frame(self.canvas)
        self.inner.bind("<Configure>", lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=sb.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        # Controls bar
        ctrl = ttk.Frame(self.win, padding=10)
        ctrl.pack(fill="x")
        ttk.Button(ctrl, text="Rewind 1", command=lambda: self._act(lambda: self.stack_mgr.rewind(1))).pack(side="left", padx=3)
        ttk.Button(ctrl, text="Rewind 3", command=lambda: self._act(lambda: self.stack_mgr.rewind(3))).pack(side="left", padx=3)
        ttk.Button(ctrl, text="Rewind All", command=lambda: self._act(lambda: self.stack_mgr.rewind(999))).pack(side="left", padx=3)
        ttk.Button(ctrl, text="Pop Next", command=lambda: self._act(self.stack_mgr.manual_advance)).pack(side="left", padx=3)
        ttk.Button(ctrl, text="Save Session Now", command=self._save_now).pack(side="left", padx=3)
        ttk.Button(ctrl, text="Clear Stack", command=lambda: self._act(self.stack_mgr.clear_stack)).pack(side="left", padx=3)
        ttk.Button(ctrl, text="Refresh", command=self.refresh).pack(side="right", padx=3)

        self.refresh()

    def _act(self, fn: Callable[[], Any]) -> None:
        fn()
        self.refresh()

    def _save_now(self) -> None:
        out = self.stack_mgr.save_session_now()
        if out:
            messagebox.showinfo(APP_NAME, f"Session saved to:\n{out}", parent=self.win)
        self.refresh()

    def refresh(self) -> None:
        if not self.win.winfo_exists():
            return
        for w in self.inner.winfo_children():
            w.destroy()
        self._thumbs.clear()

        snap = self.stack_mgr.snapshot_state()
        self.status_var.set(
            f"Active in Stack: {snap['active_count']}   |   Pasted (Rewindable): {snap['popped_count']}   |   Mode: {snap['order']}"
        )
        sdir = snap["session_dir"]
        self.folder_var.set(f"Session Folder: {sdir}" if sdir else "Session Folder: None (RAM-only or empty)")

        # Display active items in paste order (next-to-paste first)
        active_list: List[StackItem] = list(snap["active_items"])
        if snap["order"] == "LIFO":
            active_list.reverse()

        if active_list:
            ttk.Label(self.inner, text="ACTIVE STACK (Next to Paste at Top)", font=("Segoe UI", 9, "bold")).pack(
                anchor="w", pady=(6, 4)
            )
            for pos, item in enumerate(active_list):
                self._add_row(item, badge="NEXT ON CLIPBOARD" if pos == 0 else f"Queued #{pos + 1}", active=True)

        popped_list: List[StackItem] = list(reversed(snap["popped_items"]))
        if popped_list:
            ttk.Label(self.inner, text="PASTED HISTORY (Most Recent Rewind First)", font=("Segoe UI", 9, "bold")).pack(
                anchor="w", pady=(12, 4)
            )
            for pos, item in enumerate(popped_list):
                self._add_row(item, badge=f"Pasted (Rewind {pos + 1})", active=False)

        if not active_list and not popped_list:
            ttk.Label(
                self.inner,
                text="Stack is currently empty. Use a '... -> Stack' hotkey to begin a session.",
                padding=20,
            ).pack(anchor="center")

    def _add_row(self, item: StackItem, badge: str, active: bool) -> None:
        row = ttk.Frame(self.inner, padding=6, relief="groove", borderwidth=1)
        row.pack(fill="x", pady=3, padx=2)

        if item.image is not None:
            thumb = item.image.copy()
            thumb.thumbnail((110, 70), Image.Resampling.LANCZOS)
            tk_img = ImageTk.PhotoImage(thumb, master=self.win)
            self._thumbs.append(tk_img)
            ttk.Label(row, image=tk_img).pack(side="left", padx=(0, 10))
        else:
            ttk.Label(row, text="TEXT", width=10, anchor="center", font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 10))

        info = ttk.Frame(row)
        info.pack(side="left", fill="both", expand=True)
        ttk.Label(
            info,
            text=f"#{item.item_id}  •  {badge}  •  {item.captured_at}",
            font=("Segoe UI", 9, "bold"),
            foreground="#0284C7" if active else "#6B7280",
        ).pack(anchor="w")
        if item.image is not None:
            description = f"{item.source_mode} ({item.image.width}×{item.image.height})  —  {item.title}"
        else:
            text = item.text or ""
            preview = " ".join(text.split())
            if len(preview) > 120:
                preview = preview[:117] + "..."
            description = f"{item.source_mode} ({len(text)} chars)  —  {preview}"
        ttk.Label(info, text=description, wraplength=480, font=("Segoe UI", 8)).pack(anchor="w")
        if item.saved_path:
            ttk.Label(info, text=f"File: {item.saved_path.name}", font=("Segoe UI", 8)).pack(anchor="w")
