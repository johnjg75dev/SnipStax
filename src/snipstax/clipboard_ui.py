"""Small, keyboard-accessible clipboard-history picker."""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, simpledialog, ttk
from typing import Callable, Optional

from snipstax.clipboard_history import ClipboardHistory
from snipstax.paths import APP_NAME


class ClipboardHistoryWindow:
    PAGE_SIZE = 8
    ALL = "All folders"
    UNFILED = "Unfiled pins"
    PREFIX = "Folder: "

    def __init__(self, root: tk.Tk, history: ClipboardHistory, target: tuple[int, int],
                 on_paste: Callable[[tuple[int, int], str], None]):
        self.root, self.history, self.target, self.on_paste = root, history, target, on_paste
        self.page = 0
        self.visible = []
        self.win = tk.Toplevel(root)
        self.win.title("Clipboard History")
        self.win.geometry("560x390")
        self.win.minsize(430, 300)
        self.win.attributes("-topmost", True)
        self.win.protocol("WM_DELETE_WINDOW", self.win.destroy)

        top = ttk.Frame(self.win, padding=(10, 8))
        top.pack(fill="x")
        ttk.Label(top, text="Pin folder:").pack(side="left")
        self.folder_var = tk.StringVar(value=self.ALL)
        self.folder_combo = ttk.Combobox(top, textvariable=self.folder_var, state="readonly", width=25)
        self.folder_combo.pack(side="left", padx=8)
        self.folder_combo.bind("<<ComboboxSelected>>", self._change_folder)
        ttk.Label(top, text="Recent copies appear below pins", font=("Segoe UI", 8)).pack(side="left")

        body = ttk.Frame(self.win, padding=(10, 0))
        body.pack(fill="both", expand=True)
        self.listbox = tk.Listbox(body, exportselection=False, activestyle="dotbox", font=("Segoe UI", 10), height=8)
        self.listbox.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(body, orient="vertical", command=self.listbox.yview)
        scroll.pack(side="right", fill="y")
        self.listbox.configure(yscrollcommand=scroll.set)
        self.listbox.bind("<Double-Button-1>", self._paste_selected)
        self.listbox.bind("<Return>", self._paste_selected)
        self.win.bind("<Escape>", lambda _e: self.win.destroy())

        nav = ttk.Frame(self.win, padding=(10, 6))
        nav.pack(fill="x")
        self.prev_btn = ttk.Button(nav, text="← Previous", command=lambda: self._page(-1))
        self.prev_btn.pack(side="left")
        self.page_var = tk.StringVar()
        ttk.Label(nav, textvariable=self.page_var).pack(side="left", padx=10)
        self.next_btn = ttk.Button(nav, text="Next →", command=lambda: self._page(1))
        self.next_btn.pack(side="left")
        ttk.Button(nav, text="Paste selected", command=self._paste_selected).pack(side="right")

        controls = ttk.Frame(self.win, padding=(10, 0, 10, 10))
        controls.pack(fill="x")
        ttk.Button(controls, text="Pin / Move…", command=self._pin).pack(side="left", padx=(0, 4))
        ttk.Button(controls, text="Unpin", command=self._unpin).pack(side="left", padx=(0, 4))
        ttk.Button(controls, text="Delete", command=self._delete).pack(side="left", padx=(0, 4))
        ttk.Button(controls, text="Clear all…", command=self._clear).pack(side="right")
        self.refresh()
        self.win.lift()
        self.listbox.focus_set()

    def _folder(self) -> Optional[str]:
        value = self.folder_var.get()
        if value == self.ALL:
            return None
        if value == self.UNFILED:
            return ""
        return value[len(self.PREFIX):] if value.startswith(self.PREFIX) else None

    def _change_folder(self, _event=None) -> None:
        self.page = 0
        self.refresh()

    def _page(self, delta: int) -> None:
        self.page += delta
        self.refresh()

    def refresh(self) -> None:
        choices = [self.ALL, self.UNFILED] + [self.PREFIX + name for name in self.history.folders()]
        self.folder_combo.configure(values=choices)
        if self.folder_var.get() not in choices:
            self.folder_var.set(self.ALL)
        items = self.history.items(self._folder())
        pages = max(1, (len(items) + self.PAGE_SIZE - 1) // self.PAGE_SIZE)
        self.page = max(0, min(self.page, pages - 1))
        self.visible = items[self.page * self.PAGE_SIZE:(self.page + 1) * self.PAGE_SIZE]
        self.listbox.delete(0, tk.END)
        for item in self.visible:
            prefix = f"📌 [{item['folder'] or 'Unfiled'}] " if item["pinned"] else "     "
            preview = " ".join(item["text"].split())
            self.listbox.insert(tk.END, prefix + (preview[:130] + "…" if len(preview) > 130 else preview))
        if self.visible:
            self.listbox.selection_set(0)
            self.listbox.activate(0)
        self.page_var.set(f"Page {self.page + 1} / {pages}  ·  {len(items)} items")
        self.prev_btn.state(["!disabled"] if self.page else ["disabled"])
        self.next_btn.state(["!disabled"] if self.page + 1 < pages else ["disabled"])

    def _selected(self):
        selected = self.listbox.curselection()
        return self.visible[selected[0]] if selected and selected[0] < len(self.visible) else None

    def _paste_selected(self, _event=None) -> None:
        item = self._selected()
        if item is None:
            return
        # Recheck the item in case a background capture evicted it while the menu was open.
        item = self.history.get(item["id"])
        if item is None:
            self.refresh()
            messagebox.showwarning(APP_NAME, "That history item is no longer available.", parent=self.win)
            return
        self.win.destroy()
        def paste():
            try:
                self.on_paste(self.target, item["text"])
            except Exception as exc:
                messagebox.showerror(APP_NAME, str(exc), parent=self.root)
        self.root.after(60, paste)

    def _pin(self) -> None:
        item = self._selected()
        if not item:
            return
        name = simpledialog.askstring(APP_NAME, "Folder name (leave empty for unfiled):", initialvalue=item["folder"], parent=self.win)
        if name is None:
            return
        self._act(lambda: self.history.pin(item["id"], name))

    def _unpin(self) -> None:
        item = self._selected()
        if item and item["pinned"]:
            self._act(lambda: self.history.unpin(item["id"]))

    def _delete(self) -> None:
        item = self._selected()
        if item:
            self._act(lambda: self.history.delete(item["id"]))

    def _clear(self) -> None:
        if messagebox.askyesno(APP_NAME, "Delete all clipboard history, including pinned items?", parent=self.win):
            self._act(self.history.clear)

    def _act(self, action) -> None:
        try:
            action()
        except Exception as exc:
            messagebox.showerror(APP_NAME, str(exc), parent=self.win)
        self.refresh()
