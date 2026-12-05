"""Bounded, opt-in text clipboard history with persistent categorized pins."""
from __future__ import annotations

import copy
import json
import os
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from snipstax.paths import APP_DATA_DIR

HISTORY_PATH = APP_DATA_DIR / "clipboard-history.json"


class ClipboardHistory:
    def __init__(self, path: Path = HISTORY_PATH, enabled: bool = False, limit: int = 100):
        self.path = Path(path)
        self._lock = threading.RLock()
        self.enabled = bool(enabled)
        self.limit = max(1, min(5000, int(limit)))
        self._items: List[Dict[str, Any]] = []  # oldest first
        self._load()
        previous = copy.deepcopy(self._items)
        self._trim()
        if self._items != previous:
            self._save()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, list):
                raise ValueError("history must be a list")
            seen = set()
            for row in data:
                if not isinstance(row, dict) or not isinstance(row.get("text"), str) or not row["text"]:
                    continue
                item_id = row.get("id")
                if not isinstance(item_id, str) or not item_id or item_id in seen:
                    continue
                seen.add(item_id)
                self._items.append({"id": item_id, "text": row["text"],
                                    "created_at": str(row.get("created_at", "")),
                                    "pinned": row.get("pinned") is True,
                                    "folder": str(row.get("folder", "")) if row.get("pinned") is True else ""})
        except Exception as exc:
            # Refuse to overwrite unreadable history on the next copy.
            raise RuntimeError(f"Could not read clipboard history at {self.path}: {exc}") from exc

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=".clipboard-history-", suffix=".tmp", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self._items, f, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(name, self.path)
        finally:
            if os.path.exists(name):
                os.unlink(name)

    def _trim(self) -> None:
        # Pins are never evicted. If a persisted file has more pins than the
        # configured limit, retain them and reject new copies until resolved.
        while len(self._items) > self.limit:
            index = next((i for i, item in enumerate(self._items) if not item["pinned"]), None)
            if index is None:
                break
            self._items.pop(index)

    def validate_limit(self, limit: int) -> None:
        if not 1 <= limit <= 5000:
            raise ValueError("Clipboard history limit must be between 1 and 5000.")
        with self._lock:
            count = sum(item["pinned"] for item in self._items)
            if limit < count:
                raise ValueError(f"The limit cannot be smaller than the {count} pinned items. Unpin or delete some first.")

    def configure(self, enabled: bool, limit: int) -> None:
        with self._lock:
            self.validate_limit(limit)
            previous = copy.deepcopy(self._items)
            old_limit, old_enabled = self.limit, self.enabled
            self.limit, self.enabled = limit, bool(enabled)
            self._trim()
            if self._items != previous:
                try:
                    self._save()
                except Exception:
                    self._items, self.limit, self.enabled = previous, old_limit, old_enabled
                    raise

    def record(self, text: str) -> bool:
        if not isinstance(text, str) or not text or "\0" in text:
            return False
        with self._lock:
            if not self.enabled:
                return False
            if len(self._items) >= self.limit and all(item["pinned"] for item in self._items):
                return False
            previous = copy.deepcopy(self._items)
            self._items.append({"id": uuid.uuid4().hex, "text": text,
                                "created_at": datetime.now(timezone.utc).isoformat(),
                                "pinned": False, "folder": ""})
            self._trim()
            try:
                self._save()
            except Exception:
                self._items = previous
                raise
            return True

    def items(self, folder: Optional[str] = None) -> List[Dict[str, Any]]:
        """Pinned items first, then recent items, each newest first.

        A folder filters pins; recent unpinned copies remain accessible.
        """
        with self._lock:
            pins = [x for x in reversed(self._items) if x["pinned"] and (folder is None or x["folder"] == folder)]
            recent = [x for x in reversed(self._items) if not x["pinned"]]
            return copy.deepcopy(pins + recent)

    def folders(self) -> List[str]:
        with self._lock:
            return sorted({x["folder"] for x in self._items if x["pinned"] and x["folder"]}, key=str.casefold)

    def get(self, item_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            return next((copy.deepcopy(x) for x in self._items if x["id"] == item_id), None)

    def pin(self, item_id: str, folder: str = "") -> None:
        folder = folder.strip()
        if len(folder) > 100 or "\0" in folder:
            raise ValueError("Folder names must be at most 100 characters and cannot contain NUL.")
        self._update(item_id, pinned=True, folder=folder)

    def unpin(self, item_id: str) -> None:
        self._update(item_id, pinned=False, folder="")

    def _update(self, item_id: str, **changes: Any) -> None:
        with self._lock:
            item = next((x for x in self._items if x["id"] == item_id), None)
            if item is None:
                raise ValueError("Clipboard history item no longer exists.")
            previous = item.copy()
            item.update(changes)
            try:
                self._save()
            except Exception:
                item.clear(); item.update(previous)
                raise

    def delete(self, item_id: str) -> None:
        with self._lock:
            previous = self._items[:]
            self._items = [x for x in self._items if x["id"] != item_id]
            if len(previous) == len(self._items):
                raise ValueError("Clipboard history item no longer exists.")
            try:
                self._save()
            except Exception:
                self._items = previous
                raise

    def clear(self) -> None:
        with self._lock:
            previous, self._items = self._items, []
            try:
                self._save()
            except Exception:
                self._items = previous
                raise
