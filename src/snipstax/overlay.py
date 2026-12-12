"""Windows 11-style multi-monitor drag-to-snip overlay.

Extracted verbatim from src/snipstax/main.py section 11 (original lines
2007-2334)."""

from __future__ import annotations

import colorsys
import math
import time
import tkinter as tk
from tkinter import messagebox
from typing import Callable, Dict, List, Optional, Tuple

from snipstax.capture import capture_virtual_screen
from snipstax.config import all_ocr_menu_choices
from snipstax.deps import Image, ImageEnhance, ImageTk, mss
from snipstax.marker import MarkerDocument
from snipstax.win32 import get_cursor_pos
from snipstax.marker_editor import MarkerEditor
from snipstax.logutil import log


def build_color_wheel_image(size: int = 144, value: float = 1.0) -> Image.Image:
    """Render an HSV color wheel image (alpha-masked outside the circle) without numpy."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    radius = (size - 2) / 2.0
    cx = cy = (size - 1) / 2.0
    v = max(0.05, min(1.0, float(value)))
    px = img.load()
    for y in range(size):
        dy = y - cy
        for x in range(size):
            dx = x - cx
            dist = math.hypot(dx, dy)
            if dist <= radius:
                sat = dist / radius
                hue = (math.atan2(dy, dx) / (2.0 * math.pi)) % 1.0
                r, g, b = colorsys.hsv_to_rgb(hue, sat, v)
                px[x, y] = (int(r * 255), int(g * 255), int(b * 255), 255)
    return img


def color_at_wheel_point(x: float, y: float, size: int = 144, value: float = 1.0) -> Optional[str]:
    """Return hex color at (x, y) inside the HSV wheel, or None if outside circle."""
    radius = (size - 2) / 2.0
    cx = cy = (size - 1) / 2.0
    dx, dy = x - cx, y - cy
    dist = math.hypot(dx, dy)
    if dist > radius:
        return None
    sat = min(1.0, dist / radius)
    hue = (math.atan2(dy, dx) / (2.0 * math.pi)) % 1.0
    v = max(0.05, min(1.0, float(value)))
    r, g, b = colorsys.hsv_to_rgb(hue, sat, v)
    return f"#{int(r * 255):02x}{int(g * 255):02x}{int(b * 255):02x}"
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

    SWATCHES = ("#ef4444", "#f97316", "#facc15", "#22c55e", "#38bdf8", "#a855f7", "#ffffff", "#111827")
    _editing = False
    _edit_doc = None
    selected_ocr_override = None

    def __init__(
        self,
        root: tk.Tk,
        initial_mode: str,  # clipboard | stack | folder | ocr | menu | edit
        show_action_bar: bool,
        stack_count: int,
        on_complete: Callable[[Image.Image, str], None],
        edit_after_capture: bool = False,
        on_cancel: Optional[Callable[[], None]] = None,
        ocr_choices: Optional[List[Tuple[str, str, Optional[str]]]] = None,
        active_ocr_choice: Optional[Tuple[str, str, Optional[str]]] = None,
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
        self.ocr_choices = ocr_choices or [(lbl, b, k) for _cid, lbl, b, k in all_ocr_menu_choices()]
        self.active_ocr_choice = active_ocr_choice
        self.selected_ocr_override: Optional[Tuple[str, Optional[str]]] = None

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
        self._ocr_dropdown: Optional[tk.Frame] = None
        self._color_wheel_win: Optional[tk.Frame] = None
        self._tk_wheel: Optional[ImageTk.PhotoImage] = None
        self._mode_buttons: Dict[str, tk.Button] = {}
        self.hud: Optional[tk.Frame] = None

        # Inline editor state
        self._editing = False
        self._edit_doc: Optional[MarkerDocument] = None
        self._edit_tool = "brush"  # brush | eraser | rect | oval
        self._edit_filled = False
        self._edit_color = self.SWATCHES[0]
        self._edit_width = 6
        self._edit_drawing = False
        self._edit_points: List[Tuple[int, int]] = []
        self._edit_start: Optional[Tuple[int, int]] = None
        self._edit_tool_btns: Dict[str, tk.Button] = {}
        self._edit_swatch_btns: Dict[str, tk.Button] = {}
        self._edit_fill_btn: Optional[tk.Button] = None
        self._edit_size_lbl: Optional[tk.Label] = None
        self._edit_wheel_btn: Optional[tk.Button] = None

        if not self.show_action_bar and not self.edit_after_capture:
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
        self.win.bind("<Escape>", self._on_escape)
        self.win.bind("<Return>", lambda _e: self._confirm_if_selected())
        self.win.bind("<Control-z>", lambda _e: self._edit_undo())
        self.win.bind("<Control-Z>", lambda _e: self._edit_undo())
        self.win.bind("<Control-y>", lambda _e: self._edit_redo())
        self.win.bind("<Control-Y>", lambda _e: self._edit_redo())
        self.win.bind("1", lambda _e: self._set_mode("clipboard"))
        self.win.bind("2", lambda _e: self._set_mode("stack"))
        self.win.bind("3", lambda _e: self._set_mode("folder"))
        self.win.bind("4", lambda _e: self._set_mode("ocr"))

    def _on_escape(self, _event=None) -> None:
        if getattr(self, "_color_wheel_win", None) is not None and self._color_wheel_win.winfo_exists():
            self._destroy_color_wheel()
            return
        if getattr(self, "_ocr_dropdown", None) is not None and self._ocr_dropdown.winfo_exists():
            self._destroy_ocr_dropdown()
            return
        self.cancel()

    def _canvas_cursor_xy(self) -> Tuple[int, int]:
        px, py = get_cursor_pos()
        cx = max(0, min(self.vw, px - self.vx))
        cy = max(0, min(self.vh, py - self.vy))
        return cx, cy

    def _destroy_ocr_dropdown(self) -> None:
        self.canvas.delete("ocr_dropdown")
        if getattr(self, "_ocr_dropdown", None) is not None and self._ocr_dropdown.winfo_exists():
            self._ocr_dropdown.destroy()
        self._ocr_dropdown = None

    def _destroy_color_wheel(self) -> None:
        self.canvas.delete("color_wheel")
        if getattr(self, "_color_wheel_win", None) is not None and self._color_wheel_win.winfo_exists():
            self._color_wheel_win.destroy()
        self._color_wheel_win = None

    def _destroy_action_bar(self) -> None:
        self._destroy_ocr_dropdown()
        self._destroy_color_wheel()
        self.canvas.delete("action_bar")
        if self._action_bar is not None and self._action_bar.winfo_exists():
            self._action_bar.destroy()
        self._action_bar = None

    def _on_press(self, _event) -> None:
        if self._editing:
            self._edit_on_press()
            return
        self._destroy_action_bar()
        self._dragging = True
        self._has_selection = False
        self._start_xy = self._canvas_cursor_xy()
        self._cur_xy = self._start_xy
        self.canvas.delete("sel")

    def _on_motion(self, _event) -> None:
        if self._editing:
            self._edit_on_motion()
            return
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
        if self._editing:
            self._edit_on_release()
            return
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
        if self.show_action_bar or self.edit_after_capture or self._editing:
            info_txt = f" {x2 - x1} × {y2 - y1} px "
        else:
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

        ocr_btn_wrap = self._build_ocr_split_button(bar)
        ocr_btn_wrap.pack(side="left", padx=3)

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

    def _build_ocr_split_button(self, parent: tk.Frame) -> tk.Frame:
        wrap = tk.Frame(parent, bg="#7C3AED")
        tk.Button(
            wrap,
            text="OCR",
            font=("Segoe UI", 9, "bold"),
            bg="#7C3AED",
            fg="white",
            activebackground="#6D28D9",
            activeforeground="white",
            bd=0,
            padx=9,
            pady=4,
            cursor="hand2",
            command=lambda: self._run_ocr_with_choice(None),
        ).pack(side="left")
        tk.Frame(wrap, width=1, bg="#A78BFA").pack(side="left", fill="y", pady=3)
        drop_btn = tk.Button(
            wrap,
            text="▾",
            font=("Segoe UI", 9, "bold"),
            bg="#7C3AED",
            fg="white",
            activebackground="#6D28D9",
            activeforeground="white",
            bd=0,
            padx=6,
            pady=4,
            cursor="hand2",
        )
        drop_btn.configure(command=lambda b=drop_btn: self._toggle_ocr_dropdown(b))
        drop_btn.pack(side="left")
        return wrap

    def _run_ocr_with_choice(self, choice: Optional[Tuple[str, str, Optional[str]]]) -> None:
        self._destroy_ocr_dropdown()
        if choice is None:
            self.selected_ocr_override = None
        else:
            _lbl, backend, local_key = choice
            self.selected_ocr_override = (backend, local_key)
        self._finish_with_mode("ocr")

    def _toggle_ocr_dropdown(self, anchor_btn: tk.Widget) -> None:
        if getattr(self, "_ocr_dropdown", None) is not None and self._ocr_dropdown.winfo_exists():
            self._destroy_ocr_dropdown()
            return
        self._destroy_color_wheel()
        menu = tk.Frame(
            self.win,
            bg="#1F2430",
            highlightbackground="#7C3AED",
            highlightthickness=1,
            padx=4,
            pady=4,
            cursor="arrow",
        )
        choices = self.ocr_choices or [(lbl, b, k) for _cid, lbl, b, k in all_ocr_menu_choices()]
        active = self.active_ocr_choice
        for choice in choices:
            lbl, backend, local_key = choice
            is_default = active is not None and (backend, local_key) == (active[1], active[2])
            prefix = "✓ " if is_default else "   "
            tk.Button(
                menu,
                text=f"{prefix}{lbl}",
                font=("Segoe UI", 9, "bold" if is_default else "normal"),
                bg="#2E3440" if is_default else "#1F2430",
                fg="#E0E7FF" if is_default else "#E5E7EB",
                activebackground="#6D28D9",
                activeforeground="white",
                anchor="w",
                bd=0,
                padx=10,
                pady=4,
                cursor="hand2",
                command=lambda c=choice: self._run_ocr_with_choice(c),
            ).pack(fill="x", pady=1)

        menu.update_idletasks()
        mw, mh = menu.winfo_reqwidth(), menu.winfo_reqheight()
        btn_x = anchor_btn.winfo_rootx() - self.vx
        btn_y = anchor_btn.winfo_rooty() - self.vy
        btn_h = anchor_btn.winfo_height()
        bar = self._action_bar
        bar_top = (bar.winfo_rooty() - self.vy) if bar is not None else btn_y
        bar_bottom = bar_top + (bar.winfo_height() if bar is not None else btn_h)

        mx = max(4, min(self.vw - mw - 4, btn_x - mw + anchor_btn.winfo_width()))
        if bar_bottom + mh + 8 <= self.vh:
            my = bar_bottom + 4
            anchor = "nw"
        else:
            my = max(4, bar_top - 4)
            anchor = "sw"
        self._ocr_dropdown = menu
        self.canvas.create_window(mx, my, anchor=anchor, window=menu, tags="ocr_dropdown")
        self.canvas.tag_raise("ocr_dropdown")

    def _edit_selection(self) -> None:
        if self._sel_box is None or self._finished:
            return
        # Fallback for unit tests calling _edit_selection on an uninitialized __new__ instance.
        if getattr(self, "canvas", None) is None:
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
            return

        self._destroy_action_bar()
        self._editing = True
        self._edit_doc = MarkerDocument(self.full_img.crop(self._sel_box))
        self.canvas.configure(cursor="crosshair")
        self._refresh_edit_crop()
        self._show_edit_bar(*self._sel_box)

    def _refresh_edit_crop(self) -> None:
        if self._sel_box is None or self._edit_doc is None:
            return
        x1, y1, x2, y2 = self._sel_box
        self.canvas.delete("sel")
        self.canvas.delete("edit_preview")
        rendered = self._edit_doc.render()
        self._tk_crop = ImageTk.PhotoImage(rendered, master=self.win)
        self.canvas.create_image(x1, y1, anchor="nw", image=self._tk_crop, tags="sel")
        self.canvas.create_rectangle(x1, y1, x2, y2, outline="#38BDF8", width=2, tags="sel")
        self.canvas.tag_raise("action_bar")
        self.canvas.tag_raise("ocr_dropdown")
        self.canvas.tag_raise("color_wheel")

    def _show_edit_bar(self, x1: int, y1: int, x2: int, y2: int) -> None:
        self._destroy_action_bar()
        bar = tk.Frame(
            self.win,
            bg="#1F2430",
            highlightbackground="#38BDF8",
            highlightthickness=1,
            padx=6,
            pady=5,
            cursor="arrow",
        )
        row1 = tk.Frame(bar, bg="#1F2430")
        row1.pack(fill="x", pady=(0, 4))

        self._edit_tool_btns = {}
        for tool_id, label in (("brush", "Brush"), ("eraser", "Eraser"), ("rect", "Rect"), ("oval", "Oval")):
            btn = tk.Button(
                row1, text=label, font=("Segoe UI", 8, "bold"), bd=0, padx=8, pady=3, cursor="hand2",
                command=lambda t=tool_id: self._set_edit_tool(t),
            )
            btn.pack(side="left", padx=2)
            self._edit_tool_btns[tool_id] = btn

        self._edit_fill_btn = tk.Button(
            row1, text="Hollow", font=("Segoe UI", 8, "bold"), bd=0, padx=8, pady=3, cursor="hand2",
            command=self._toggle_edit_filled,
        )
        self._edit_fill_btn.pack(side="left", padx=(4, 4))

        tk.Button(row1, text="-", font=("Segoe UI", 8, "bold"), bg="#2E3440", fg="#E5E7EB", bd=0, padx=6, pady=3,
                  cursor="hand2", command=lambda: self._adjust_edit_width(-2)).pack(side="left")
        self._edit_size_lbl = tk.Label(row1, text=f"{self._edit_width}px", bg="#1F2430", fg="#E5E7EB",
                                       font=("Segoe UI", 8, "bold"), width=4)
        self._edit_size_lbl.pack(side="left", padx=2)
        tk.Button(row1, text="+", font=("Segoe UI", 8, "bold"), bg="#2E3440", fg="#E5E7EB", bd=0, padx=6, pady=3,
                  cursor="hand2", command=lambda: self._adjust_edit_width(2)).pack(side="left", padx=(0, 6))

        self._edit_swatch_btns = {}
        for col in self.SWATCHES:
            b = tk.Button(row1, bg=col, activebackground=col, width=2, bd=0, relief="flat",
                          highlightthickness=2, cursor="hand2", command=lambda c=col: self._set_edit_color(c))
            b.pack(side="left", padx=1)
            self._edit_swatch_btns[col] = b

        self._edit_wheel_btn = tk.Button(
            row1, text="Wheel", font=("Segoe UI", 8, "bold"), bg="#2E3440", fg="white", bd=0, padx=8, pady=3,
            highlightthickness=2, cursor="hand2",
        )
        self._edit_wheel_btn.configure(command=lambda b=self._edit_wheel_btn: self._toggle_color_wheel(b))
        self._edit_wheel_btn.pack(side="left", padx=(4, 0))

        row2 = tk.Frame(bar, bg="#1F2430")
        row2.pack(fill="x")

        for lbl, fn in (("Undo", self._edit_undo), ("Redo", self._edit_redo), ("Clear", self._edit_clear)):
            tk.Button(row2, text=lbl, font=("Segoe UI", 8, "bold"), bg="#374151", fg="#E5E7EB",
                      bd=0, padx=8, pady=4, cursor="hand2", command=fn).pack(side="left", padx=2)

        tk.Frame(row2, width=1, bg="#4B5563").pack(side="left", fill="y", padx=6, pady=2)

        for lbl, m, bg in (("Copy", "clipboard", "#0284C7"), ("+Stack", "stack", "#0D9488"), ("Save", "folder", "#2563EB")):
            tk.Button(row2, text=lbl, font=("Segoe UI", 9, "bold"), bg=bg, fg="white",
                      bd=0, padx=9, pady=4, cursor="hand2",
                      command=lambda mode_name=m: self._finish_with_mode(mode_name)).pack(side="left", padx=2)

        self._build_ocr_split_button(row2).pack(side="left", padx=2)

        tk.Button(row2, text="Cancel", font=("Segoe UI", 9), bg="#374151", fg="#FCA5A5",
                  bd=0, padx=8, pady=4, cursor="hand2", command=self.cancel).pack(side="right", padx=2)

        self._refresh_edit_bar_styles()
        self._action_bar = bar
        bar.update_idletasks()
        bar_w, bar_h = bar.winfo_reqwidth(), bar.winfo_reqheight()
        by = y2 + 10 if (y2 + bar_h + 16) < self.vh else max(8, y1 - bar_h - 10)
        bx = max(4, min(max(4, self.vw - bar_w - 4), x1))
        self.canvas.create_window(bx, by, anchor="nw", window=bar, tags="action_bar")

    def _refresh_edit_bar_styles(self) -> None:
        for tid, btn in self._edit_tool_btns.items():
            active = tid == self._edit_tool
            btn.configure(bg="#0284C7" if active else "#2E3440", fg="white" if active else "#D1D5DB")
        if self._edit_fill_btn is not None:
            self._edit_fill_btn.configure(
                text="Filled" if self._edit_filled else "Hollow",
                bg="#0D9488" if self._edit_filled else "#2E3440",
                fg="white" if self._edit_filled else "#D1D5DB",
            )
        if self._edit_size_lbl is not None:
            self._edit_size_lbl.configure(text=f"{self._edit_width}px")
        for col, btn in self._edit_swatch_btns.items():
            btn.configure(highlightbackground="#38BDF8" if col.lower() == self._edit_color.lower() else "#374151")
        if self._edit_wheel_btn is not None:
            self._edit_wheel_btn.configure(highlightbackground=self._edit_color)

    def _set_edit_tool(self, tool_id: str) -> None:
        self._edit_tool = tool_id
        self._refresh_edit_bar_styles()

    def _toggle_edit_filled(self) -> None:
        self._edit_filled = not self._edit_filled
        self._refresh_edit_bar_styles()

    def _adjust_edit_width(self, delta: int) -> None:
        self._edit_width = max(2, min(40, self._edit_width + delta))
        self._refresh_edit_bar_styles()

    def _set_edit_color(self, color: str) -> None:
        self._edit_color = color
        self._refresh_edit_bar_styles()

    def _toggle_color_wheel(self, anchor_btn: tk.Widget) -> None:
        if getattr(self, "_color_wheel_win", None) is not None and self._color_wheel_win.winfo_exists():
            self._destroy_color_wheel()
            return
        self._destroy_ocr_dropdown()

        wheel_size = 144
        pop = tk.Frame(self.win, bg="#1F2430", highlightbackground="#38BDF8", highlightthickness=1, padx=8, pady=8)
        wheel_canvas = tk.Canvas(pop, width=wheel_size, height=wheel_size, bg="#1F2430", highlightthickness=0, cursor="crosshair")
        wheel_canvas.pack()

        val_var = tk.DoubleVar(master=self.win, value=1.0)
        preview = tk.Frame(pop, bg=self._edit_color, height=18, highlightbackground="#4B5563", highlightthickness=1)
        preview.pack(fill="x", pady=(6, 4))
        hex_lbl = tk.Label(pop, text=self._edit_color.upper(), bg="#1F2430", fg="#E5E7EB", font=("Consolas", 9, "bold"))
        hex_lbl.pack()

        def _render_wheel(*_args) -> None:
            img = build_color_wheel_image(wheel_size, val_var.get())
            self._tk_wheel = ImageTk.PhotoImage(img, master=self.win)
            wheel_canvas.delete("all")
            wheel_canvas.create_image(0, 0, anchor="nw", image=self._tk_wheel)

        def _pick(event) -> None:
            picked = color_at_wheel_point(event.x, event.y, wheel_size, val_var.get())
            if picked is not None:
                self._set_edit_color(picked)
                preview.configure(bg=picked)
                hex_lbl.configure(text=picked.upper())

        _render_wheel()
        wheel_canvas.bind("<ButtonPress-1>", _pick)
        wheel_canvas.bind("<B1-Motion>", _pick)

        tk.Scale(
            pop, from_=0.1, to=1.0, resolution=0.05, orient="horizontal", variable=val_var,
            showvalue=False, bg="#1F2430", fg="#E5E7EB", troughcolor="#374151", highlightthickness=0,
            command=lambda _v: _render_wheel(),
        ).pack(fill="x", pady=(2, 4))

        tk.Button(pop, text="Done", font=("Segoe UI", 8, "bold"), bg="#0284C7", fg="white",
                  bd=0, padx=10, pady=3, cursor="hand2", command=self._destroy_color_wheel).pack(fill="x")

        pop.update_idletasks()
        pw, ph = pop.winfo_reqwidth(), pop.winfo_reqheight()
        bar = self._action_bar
        bar_top = (bar.winfo_rooty() - self.vy) if bar is not None else 0
        bar_bottom = bar_top + (bar.winfo_height() if bar is not None else 0)
        bx = max(4, min(self.vw - pw - 4, anchor_btn.winfo_rootx() - self.vx))
        if bar_bottom + ph + 8 <= self.vh:
            by = bar_bottom + 4
            anchor = "nw"
        else:
            by = max(4, bar_top - 4)
            anchor = "sw"
        self._color_wheel_win = pop
        self.canvas.create_window(bx, by, anchor=anchor, window=pop, tags="color_wheel")
        self.canvas.tag_raise("color_wheel")

    def _edit_local_xy(self) -> Tuple[int, int]:
        assert self._sel_box is not None
        x1, y1, x2, y2 = self._sel_box
        cx, cy = self._canvas_cursor_xy()
        lx = max(0, min((x2 - x1) - 1, cx - x1))
        ly = max(0, min((y2 - y1) - 1, cy - y1))
        return lx, ly

    def _edit_on_press(self) -> None:
        if not self._editing or self._sel_box is None or self._edit_doc is None:
            return
        self._destroy_ocr_dropdown()
        self._destroy_color_wheel()
        lx, ly = self._edit_local_xy()
        self._edit_drawing = True
        self._edit_start = (lx, ly)
        self._edit_points = [(lx, ly)]
        x1, y1, _x2, _y2 = self._sel_box
        if self._edit_tool == "brush":
            r = self._edit_width / 2.0
            self.canvas.create_oval(
                x1 + lx - r, y1 + ly - r, x1 + lx + r, y1 + ly + r,
                fill=self._edit_color, outline=self._edit_color, tags="edit_preview",
            )

    def _edit_on_motion(self) -> None:
        if not self._editing or not self._edit_drawing or self._sel_box is None or self._edit_start is None:
            return
        lx, ly = self._edit_local_xy()
        x1, y1, _x2, _y2 = self._sel_box
        if self._edit_tool == "brush":
            px, py = self._edit_points[-1]
            self._edit_points.append((lx, ly))
            self.canvas.create_line(
                x1 + px, y1 + py, x1 + lx, y1 + ly,
                fill=self._edit_color, width=self._edit_width,
                capstyle=tk.ROUND, joinstyle=tk.ROUND, tags="edit_preview",
            )
        elif self._edit_tool == "eraser":
            self._edit_points.append((lx, ly))
            self.canvas.delete("edit_preview")
            r = self._edit_width / 2.0
            self.canvas.create_oval(
                x1 + lx - r, y1 + ly - r, x1 + lx + r, y1 + ly + r,
                outline="#38BDF8", width=1, tags="edit_preview",
            )
        else:
            sx, sy = self._edit_start
            self.canvas.delete("edit_preview")
            box = (x1 + min(sx, lx), y1 + min(sy, ly), x1 + max(sx, lx), y1 + max(sy, ly))
            fn = self.canvas.create_rectangle if self._edit_tool == "rect" else self.canvas.create_oval
            if self._edit_filled:
                fn(*box, fill=self._edit_color, outline=self._edit_color, tags="edit_preview")
            else:
                fn(*box, outline=self._edit_color, width=self._edit_width, tags="edit_preview")
        self.canvas.tag_raise("action_bar")

    def _edit_on_release(self) -> None:
        if not self._editing or not self._edit_drawing or self._edit_doc is None:
            return
        self._edit_drawing = False
        lx, ly = self._edit_local_xy()
        if self._edit_tool in ("brush", "eraser"):
            self._edit_points.append((lx, ly))
            self._edit_doc.add_stroke(self._edit_color, self._edit_width, self._edit_points, tool=self._edit_tool)
        elif self._edit_start is not None:
            self._edit_doc.add_shape(
                self._edit_tool, self._edit_color, self._edit_width,
                self._edit_start, (lx, ly), filled=self._edit_filled,
            )
        self._edit_points = []
        self._edit_start = None
        self._refresh_edit_crop()

    def _edit_undo(self) -> None:
        if self._editing and self._edit_doc is not None and self._edit_doc.undo():
            self._refresh_edit_crop()

    def _edit_redo(self) -> None:
        if self._editing and self._edit_doc is not None and self._edit_doc.redo():
            self._refresh_edit_crop()

    def _edit_clear(self) -> None:
        if self._editing and self._edit_doc is not None:
            self._edit_doc.clear()
            self._refresh_edit_crop()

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
        if getattr(self, "_editing", False) and getattr(self, "_edit_doc", None) is not None:
            cropped = self._edit_doc.render()
        else:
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
