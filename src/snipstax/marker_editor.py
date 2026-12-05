"""Simple, non-destructive marker editor for region captures."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from snipstax.deps import Image, ImageTk
from snipstax.marker import MarkerDocument, preview_to_image


class MarkerEditor:
    COLORS = (("Red", "#ef4444"), ("Orange", "#f97316"), ("Yellow", "#facc15"),
              ("Green", "#22c55e"), ("Blue", "#3b82f6"), ("Purple", "#a855f7"),
              ("Black", "#111827"), ("White", "#ffffff"))
    DESTINATIONS = {"Copy to clipboard": "clipboard", "Add to stack": "stack", "Save to folder": "folder", "Run OCR": "ocr"}

    def __init__(self, root: tk.Tk, image: Image.Image, initial_mode: str,
                 on_complete: Callable[[Image.Image, str], None], on_cancel: Optional[Callable[[], None]] = None):
        self.root, self.on_complete, self.on_cancel = root, on_complete, on_cancel
        self.document = MarkerDocument(image)
        self._source = image.copy()
        self._color = self.COLORS[0][1]
        self._active_points = None
        self._active_tag = None
        self._stroke_tags = []
        self._next_tag = 0
        self._finished = False
        self.win = tk.Toplevel(root)
        self.win.title("SnipStax · Mark up capture")
        self.win.configure(bg="#101d2e")
        self.win.protocol("WM_DELETE_WINDOW", self.cancel)
        self.win.bind("<Escape>", lambda _event: self.cancel())

        header = tk.Frame(self.win, bg="#101d2e", padx=16, pady=11)
        header.pack(fill="x")
        tk.Label(header, text="MARK UP CAPTURE", bg="#101d2e", fg="white", font=("Segoe UI", 11, "bold")).pack(side="left")
        tk.Label(header, text="Draw with the marker, then choose where to send your capture.",
                 bg="#101d2e", fg="#a9bdcd", font=("Segoe UI", 9)).pack(side="left", padx=14)

        toolbar = tk.Frame(self.win, bg="#1b2c40", padx=12, pady=7)
        toolbar.pack(fill="x")
        tk.Label(toolbar, text="MARKER", bg="#1b2c40", fg="#c7d6e4", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 9))
        self._color_buttons = {}
        for name, color in self.COLORS:
            button = tk.Button(toolbar, bg=color, activebackground=color, width=2, height=1, relief="flat",
                               highlightthickness=2, takefocus=True, command=lambda c=color: self._set_color(c))
            button.pack(side="left", padx=2)
            self._color_buttons[color] = button
        self._set_color(self._color)
        tk.Label(toolbar, text="Size", bg="#1b2c40", fg="#c7d6e4", font=("Segoe UI", 9)).pack(side="left", padx=(15, 5))
        self.width_var = tk.IntVar(master=self.win, value=6)
        ttk.Spinbox(toolbar, from_=2, to=50, textvariable=self.width_var, width=5).pack(side="left")
        ttk.Button(toolbar, text="Undo", command=self._undo).pack(side="right", padx=(5, 0))
        ttk.Button(toolbar, text="Clear marks", command=self._clear).pack(side="right")

        max_width = max(120, min(1200, self.win.winfo_screenwidth() - 80))
        max_height = max(120, min(720, self.win.winfo_screenheight() - 250))
        preview = self._source.copy()
        preview.thumbnail((max_width, max_height), Image.Resampling.LANCZOS)
        self.preview_size = preview.size
        self._photo = ImageTk.PhotoImage(preview, master=self.win)
        body = tk.Frame(self.win, bg="#101d2e", padx=16, pady=14)
        body.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(body, width=preview.width, height=preview.height, bg="#101d2e",
                                bd=0, highlightthickness=0, cursor="crosshair")
        self.canvas.pack()
        self.canvas.create_image(0, 0, anchor="nw", image=self._photo)
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_motion)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)

        footer = tk.Frame(self.win, bg="#1b2c40", padx=16, pady=11)
        footer.pack(fill="x")
        tk.Label(footer, text="SEND TO", bg="#1b2c40", fg="#c7d6e4", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 8))
        default = next((label for label, mode in self.DESTINATIONS.items() if mode == initial_mode), "Copy to clipboard")
        self.destination_var = tk.StringVar(master=self.win, value=default)
        ttk.Combobox(footer, textvariable=self.destination_var, values=list(self.DESTINATIONS), state="readonly", width=19).pack(side="left")
        ttk.Button(footer, text="Cancel", command=self.cancel).pack(side="right", padx=(6, 0))
        ttk.Button(footer, text="Apply & continue", command=self._apply).pack(side="right", padx=(6, 0))
        ttk.Button(footer, text="Use original", command=self._use_original).pack(side="right", padx=(6, 0))
        self.win.lift()
        self.win.focus_force()

    def _set_color(self, color: str) -> None:
        self._color = color
        for value, button in self._color_buttons.items():
            button.configure(highlightbackground="#5eead4" if value == color else "#33465b",
                             highlightcolor="#5eead4" if value == color else "#33465b")

    def _point(self, event):
        return preview_to_image(event.x, event.y, self.preview_size, self.document.size)

    def _preview_point(self, event):
        w, h = self.preview_size
        return max(0, min(w - 1, event.x)), max(0, min(h - 1, event.y))

    def _on_press(self, event) -> None:
        self._on_release(event)
        try:
            width = max(2, min(50, int(self.width_var.get())))
            self.width_var.set(width)
        except (ValueError, tk.TclError):
            width = 6
            self.width_var.set(width)
        self._active_width, self._active_color = width, self._color
        self._active_points = [self._point(event)]
        self._last_preview = self._preview_point(event)
        self._active_tag = f"stroke-{self._next_tag}"
        self._next_tag += 1
        preview_width = max(1, width * self.preview_size[0] / self.document.size[0])
        x, y = self._last_preview
        radius = preview_width / 2
        self.canvas.create_oval(x - radius, y - radius, x + radius, y + radius,
                                fill=self._active_color, outline=self._active_color, tags=self._active_tag)

    def _on_motion(self, event) -> None:
        if self._active_points is None:
            return
        point = self._point(event)
        current = self._preview_point(event)
        self._active_points.append(point)
        width = max(1, self._active_width * self.preview_size[0] / self.document.size[0])
        self.canvas.create_line(*self._last_preview, *current, fill=self._active_color, width=width,
                                capstyle=tk.ROUND, joinstyle=tk.ROUND, tags=self._active_tag)
        self._last_preview = current

    def _on_release(self, event=None) -> None:
        if self._active_points is None:
            return
        if event is not None:
            self._on_motion(event)
        self.document.add_stroke(self._active_color, self._active_width, self._active_points)
        self._stroke_tags.append(self._active_tag)
        self._active_points = None
        self._active_tag = None

    def _undo(self) -> None:
        self._on_release()
        if self.document.undo():
            self.canvas.delete(self._stroke_tags.pop())

    def _clear(self) -> None:
        self._on_release()
        self.document.clear()
        for tag in self._stroke_tags:
            self.canvas.delete(tag)
        self._stroke_tags.clear()

    def _apply(self) -> None:
        self._on_release()
        self._finish(self.document.render())

    def _use_original(self) -> None:
        self._finish(self._source.copy())

    def _finish(self, image: Image.Image) -> None:
        if self._finished:
            return
        self._finished = True
        mode = self.DESTINATIONS.get(self.destination_var.get(), "clipboard")
        self.win.destroy()
        self.on_complete(image, mode)

    def cancel(self) -> None:
        if self._finished:
            return
        self._finished = True
        self.win.destroy()
        if self.on_cancel is not None:
            self.on_cancel()
