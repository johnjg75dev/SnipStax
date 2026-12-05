"""Windows 11-style multi-monitor drag-to-snip overlay.

Extracted verbatim from src/snipstax/main.py section 11 (original lines
2007-2334)."""

from __future__ import annotations

import time
import tkinter as tk
from tkinter import messagebox
from typing import Callable, Dict, Optional, Tuple

from snipstax.capture import capture_virtual_screen
from snipstax.deps import Image, ImageEnhance, ImageTk, mss
from snipstax.win32 import get_cursor_pos
from snipstax.marker_editor import MarkerEditor
from snipstax.logutil import log
class SnipOverlay:
    """
    Windows 11-style multi-monitor drag-to-snip overlay.
    Freezes the desktop across all monitors, tracks exact physical cursor position,
    provides a quick mode HUD, and supports immediate completion or post-drag action bar.
    """

    MODES = [
        ("clipboard", "1: Clipboard"),
        ("stack", "2: +Stack"),
        ("folder", "3: Save Folder"),
        ("ocr", "4: OCR"),
    ]

    def __init__(
        self,
        root: tk.Tk,
        initial_mode: str,  # clipboard | stack | folder | ocr | menu
        show_action_bar: bool,
        stack_count: int,
        on_complete: Callable[[Image.Image, str], None],
        edit_after_capture: bool = False,
        on_cancel: Optional[Callable[[], None]] = None,
    ):
        self.root = root
        self.show_action_bar = show_action_bar or (initial_mode == "menu")
        self.edit_after_capture = edit_after_capture or initial_mode == "edit"
        self.mode = "clipboard" if initial_mode in ("menu", "edit") else initial_mode
        self.on_cancel = on_cancel
        self._editor: Optional[MarkerEditor] = None
        self._finished = False
        self.stack_count = stack_count
        self.on_complete = on_complete

        # Capture full virtual desktop BEFORE showing any overlay window
        self.full_img, (self.vx, self.vy, self.vw, self.vh) = capture_virtual_screen()
        self.dim_img = ImageEnhance.Brightness(self.full_img).enhance(0.40)

        self.win = tk.Toplevel(root)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.configure(bg="black", cursor="crosshair")
        self.win.geometry(f"{self.vw}x{self.vh}{self.vx:+d}{self.vy:+d}")

        self.canvas = tk.Canvas(
            self.win,
            width=self.vw,
            height=self.vh,
            highlightthickness=0,
            bd=0,
            bg="black",
            cursor="crosshair",
        )
        self.canvas.pack(fill="both", expand=True)

        self._tk_dim = ImageTk.PhotoImage(self.dim_img, master=self.win)
        self.canvas.create_image(0, 0, anchor="nw", image=self._tk_dim, tags="bg")

        self._tk_crop: Optional[ImageTk.PhotoImage] = None
        self._dragging = False
        self._has_selection = False
        self._start_xy = (0, 0)
        self._cur_xy = (0, 0)
        self._sel_box: Optional[Tuple[int, int, int, int]] = None
        self._last_draw_ts = 0.0
        self._action_bar: Optional[tk.Frame] = None
        self._mode_buttons: Dict[str, tk.Button] = {}

        self._build_hud()
        self._bind_events()

        self.win.deiconify()
        self.win.lift()
        self.win.focus_force()

    def _current_monitor_center_top(self) -> Tuple[int, int]:
        """Find top-center in canvas coords of whichever monitor contains the cursor."""
        cx, cy = get_cursor_pos()
        try:
            with mss.mss() as sct:
                for m in sct.monitors[1:]:
                    if m["left"] <= cx < m["left"] + m["width"] and m["top"] <= cy < m["top"] + m["height"]:
                        rel_x = (m["left"] - self.vx) + m["width"] // 2
                        rel_y = (m["top"] - self.vy) + 18
                        return rel_x, rel_y
        except Exception:
            pass
        return self.vw // 2, 18

    def _build_hud(self) -> None:
        hud = tk.Frame(
            self.win,
            bg="#1F2430",
            highlightbackground="#3B4252",
            highlightthickness=1,
            padx=8,
            pady=5,
            cursor="arrow",
        )
        for mode_id, label in self.MODES:
            text = label
            if mode_id == "stack":
                text = f"2: +Stack ({self.stack_count})"
            btn = tk.Button(
                hud,
                text=text,
                font=("Segoe UI", 9, "bold"),
                bd=0,
                padx=10,
                pady=4,
                cursor="hand2",
                command=lambda m=mode_id: self._set_mode(m),
            )
            btn.pack(side="left", padx=3)
            self._mode_buttons[mode_id] = btn

        tk.Frame(hud, width=1, height=20, bg="#4B5563").pack(side="left", padx=6, fill="y")
        tk.Button(
            hud,
            text="Esc: Cancel",
            font=("Segoe UI", 9),
            bg="#2E3440",
            fg="#D1D5DB",
            activebackground="#EF4444",
            activeforeground="white",
            bd=0,
            padx=8,
            pady=4,
            cursor="hand2",
            command=self.cancel,
        ).pack(side="left", padx=2)

        self.hud = hud
        self._refresh_hud_styles()
        hx, hy = self._current_monitor_center_top()
        self.canvas.create_window(hx, hy, anchor="n", window=hud, tags="hud")

    def _refresh_hud_styles(self) -> None:
        for mode_id, btn in self._mode_buttons.items():
            if mode_id == self.mode:
                btn.configure(bg="#0284C7", fg="white", activebackground="#0369A1", activeforeground="white")
            else:
                btn.configure(bg="#2E3440", fg="#E5E7EB", activebackground="#3B4252", activeforeground="white")

    def _set_mode(self, mode_id: str) -> None:
        self.mode = mode_id
        self._refresh_hud_styles()
        if self._sel_box is not None and not self._dragging:
            self._draw_selection(*self._sel_box)

    def _bind_events(self) -> None:
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_motion)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.canvas.bind("<ButtonPress-3>", lambda _e: self.cancel())
        self.win.bind("<Escape>", lambda _e: self.cancel())
        self.win.bind("<Return>", lambda _e: self._confirm_if_selected())
        self.win.bind("1", lambda _e: self._set_mode("clipboard"))
        self.win.bind("2", lambda _e: self._set_mode("stack"))
        self.win.bind("3", lambda _e: self._set_mode("folder"))
        self.win.bind("4", lambda _e: self._set_mode("ocr"))

    def _canvas_cursor_xy(self) -> Tuple[int, int]:
        px, py = get_cursor_pos()
        cx = max(0, min(self.vw, px - self.vx))
        cy = max(0, min(self.vh, py - self.vy))
        return cx, cy

    def _destroy_action_bar(self) -> None:
        self.canvas.delete("action_bar")
        if self._action_bar is not None and self._action_bar.winfo_exists():
            self._action_bar.destroy()
        self._action_bar = None

    def _on_press(self, _event) -> None:
        self._destroy_action_bar()
        self._dragging = True
        self._has_selection = False
        self._start_xy = self._canvas_cursor_xy()
        self._cur_xy = self._start_xy
        self.canvas.delete("sel")

    def _on_motion(self, _event) -> None:
        if not self._dragging:
            return
        self._cur_xy = self._canvas_cursor_xy()
        now = time.perf_counter()
        if now - self._last_draw_ts < 0.015:
            return
        self._last_draw_ts = now
        x1, y1 = min(self._start_xy[0], self._cur_xy[0]), min(self._start_xy[1], self._cur_xy[1])
        x2, y2 = max(self._start_xy[0], self._cur_xy[0]), max(self._start_xy[1], self._cur_xy[1])
        if x2 - x1 >= 2 and y2 - y1 >= 2:
            self._draw_selection(x1, y1, x2, y2)

    def _on_release(self, _event) -> None:
        if not self._dragging:
            return
        self._dragging = False
        self._cur_xy = self._canvas_cursor_xy()
        x1, y1 = min(self._start_xy[0], self._cur_xy[0]), min(self._start_xy[1], self._cur_xy[1])
        x2, y2 = max(self._start_xy[0], self._cur_xy[0]), max(self._start_xy[1], self._cur_xy[1])

        if (x2 - x1) < 6 or (y2 - y1) < 6:
            self.canvas.delete("sel")
            self._sel_box = None
            return

        self._sel_box = (x1, y1, x2, y2)
        self._has_selection = True
        self._draw_selection(x1, y1, x2, y2)

        if self.edit_after_capture:
            self._edit_selection()
        elif self.show_action_bar:
            self._show_post_drag_bar(x1, y1, x2, y2)
        else:
            self._finish_with_mode(self.mode)

    def _draw_selection(self, x1: int, y1: int, x2: int, y2: int) -> None:
        self.canvas.delete("sel")
        crop = self.full_img.crop((x1, y1, x2, y2))
        self._tk_crop = ImageTk.PhotoImage(crop, master=self.win)
        self.canvas.create_image(x1, y1, anchor="nw", image=self._tk_crop, tags="sel")

        # Crisp border + corner handles
        self.canvas.create_rectangle(x1, y1, x2, y2, outline="#38BDF8", width=2, tags="sel")
        for hx, hy in ((x1, y1), (x2, y1), (x1, y2), (x2, y2)):
            self.canvas.create_oval(hx - 4, hy - 4, hx + 4, hy + 4, fill="#38BDF8", outline="#0F172A", tags="sel")

        # Dimension & active mode pill
        mode_label = dict(self.MODES).get(self.mode, self.mode).split(": ", 1)[-1]
        info_txt = f" {x2 - x1} × {y2 - y1} px  •  {mode_label} "
        ty = y1 - 24 if y1 >= 28 else y2 + 8
        tx = max(6, min(self.vw - 210, x1))
        tid = self.canvas.create_text(
            tx + 6, ty + 2, anchor="nw", text=info_txt, fill="white", font=("Segoe UI", 9, "bold"), tags="sel"
        )
        bbox = self.canvas.bbox(tid)
        if bbox:
            rid = self.canvas.create_rectangle(
                bbox[0] - 4, bbox[1] - 2, bbox[2] + 4, bbox[3] + 2, fill="#0F172A", outline="#38BDF8", tags="sel"
            )
            self.canvas.tag_lower(rid, tid)
        self.canvas.tag_raise("hud")

    def _show_post_drag_bar(self, x1: int, y1: int, x2: int, y2: int) -> None:
        self._destroy_action_bar()
        bar = tk.Frame(
            self.win,
            bg="#1F2430",
            highlightbackground="#38BDF8",
            highlightthickness=1,
            padx=6,
            pady=4,
            cursor="arrow",
        )
        actions = [
            ("Copy", "clipboard", "#0284C7"),
            ("+Stack", "stack", "#0D9488"),
            ("Save", "folder", "#2563EB"),
            ("OCR", "ocr", "#7C3AED"),
        ]
        for lbl, m, bg in actions:
            tk.Button(
                bar,
                text=lbl,
                font=("Segoe UI", 9, "bold"),
                bg=bg,
                fg="white",
                bd=0,
                padx=10,
                pady=4,
                cursor="hand2",
                command=lambda mode_name=m: self._finish_with_mode(mode_name),
            ).pack(side="left", padx=3)

        tk.Button(
            bar, text="Edit…", font=("Segoe UI", 9, "bold"), bg="#8b5cf6", fg="white",
            bd=0, padx=10, pady=4, cursor="hand2", command=self._edit_selection,
        ).pack(side="left", padx=3)

        tk.Button(
            bar,
            text="Redo",
            font=("Segoe UI", 9),
            bg="#374151",
            fg="#E5E7EB",
            bd=0,
            padx=8,
            pady=4,
            cursor="hand2",
            command=self._redo_selection,
        ).pack(side="left", padx=3)

        tk.Button(
            bar,
            text="Cancel",
            font=("Segoe UI", 9),
            bg="#374151",
            fg="#FCA5A5",
            bd=0,
            padx=8,
            pady=4,
            cursor="hand2",
            command=self.cancel,
        ).pack(side="left", padx=3)

        self._action_bar = bar
        by = y2 + 10 if (y2 + 58) < self.vh else max(60, y1 - 48)
        bar.update_idletasks()
        bar_width = bar.winfo_reqwidth()
        bx = max(0, min(max(0, self.vw - bar_width), x1))
        self.canvas.create_window(bx, by, anchor="nw", window=bar, tags="action_bar")

    def _edit_selection(self) -> None:
        if self._sel_box is None or self._finished:
            return
        cropped = self.full_img.crop(self._sel_box)
        self._cleanup()

        def complete(image: Image.Image, mode: str) -> None:
            if self._finished:
                return
            self._editor = None
            self._finished = True
            self.on_complete(image, mode)

        def cancelled() -> None:
            if self._finished:
                return
            self._editor = None
            self._finished = True
            if self.on_cancel is not None:
                self.on_cancel()

        try:
            self._editor = MarkerEditor(self.root, cropped, self.mode, complete, cancelled)
        except Exception as exc:
            log(f"Could not open marker editor: {exc}")
            cancelled()
            messagebox.showerror("SnipStax", f"Could not open marker editor:\n{exc}", parent=self.root)

    def _redo_selection(self) -> None:
        self._destroy_action_bar()
        self.canvas.delete("sel")
        self._sel_box = None
        self._has_selection = False

    def _confirm_if_selected(self) -> None:
        if self._has_selection and self._sel_box is not None:
            self._finish_with_mode(self.mode)

    def _finish_with_mode(self, mode_name: str) -> None:
        if self._finished:
            return
        if self._sel_box is None:
            self.cancel()
            return
        x1, y1, x2, y2 = self._sel_box
        cropped = self.full_img.crop((x1, y1, x2, y2))
        self._finished = True
        self._cleanup()
        self.on_complete(cropped, mode_name)

    def cancel(self) -> None:
        if self._finished:
            return
        if self._editor is not None:
            self._editor.cancel()
            return
        self._finished = True
        self._cleanup()
        if self.on_cancel is not None:
            self.on_cancel()

    def _cleanup(self) -> None:
        try:
            self.win.destroy()
        except Exception:
            pass
