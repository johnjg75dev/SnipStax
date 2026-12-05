"""Bounded clipboard history, pins, folders and durable storage."""
from __future__ import annotations

import json
import threading

import pytest

from snipstax.clipboard_history import ClipboardHistory


def test_disabled_does_not_record(tmp_path):
    path = tmp_path / "history.json"
    history = ClipboardHistory(path, enabled=False, limit=3)
    assert not history.record("secret")
    assert history.items() == []
    assert not path.exists()


def test_limit_evicts_oldest_and_pins_survive(tmp_path):
    history = ClipboardHistory(tmp_path / "history.json", enabled=True, limit=3)
    history.record("old pin")
    pin = history.items()[0]
    history.pin(pin["id"], "Work")
    history.record("old recent")
    history.record("new recent")
    history.record("latest")
    assert [x["text"] for x in history.items()] == ["old pin", "latest", "new recent"]
    assert history.folders() == ["Work"]
    assert [x["text"] for x in history.items("Work")] == ["old pin", "latest", "new recent"]
    assert [x["text"] for x in history.items("Other")] == ["latest", "new recent"]


def test_all_pins_full_does_not_evict_pins(tmp_path):
    history = ClipboardHistory(tmp_path / "history.json", enabled=True, limit=1)
    history.record("pin")
    history.pin(history.items()[0]["id"])
    assert not history.record("not saved")
    assert [x["text"] for x in history.items()] == ["pin"]


def test_repeated_copies_and_pins_persist_exact_unicode(tmp_path):
    path = tmp_path / "history.json"
    h = ClipboardHistory(path, enabled=True, limit=4)
    h.record("😀\r\nsecond")
    first = h.items()[0]
    h.pin(first["id"], "Personal")
    h.record("😀\r\nsecond")
    reloaded = ClipboardHistory(path, enabled=False, limit=4)
    assert len(reloaded.items()) == 2
    assert reloaded.items()[0]["pinned"] and reloaded.items()[0]["folder"] == "Personal"
    assert all(x["text"] == "😀\r\nsecond" for x in reloaded.items())
    assert not reloaded.record("disabled")


def test_configure_limit_and_pin_movement(tmp_path):
    h = ClipboardHistory(tmp_path / "history.json", enabled=True, limit=4)
    h.record("one"); h.record("two"); h.record("three")
    item = h.items()[1]
    h.pin(item["id"], "First")
    h.pin(item["id"], "Second")
    assert h.folders() == ["Second"]
    h.configure(True, 2)
    assert [x["text"] for x in h.items()] == ["two", "three"]
    h.unpin(item["id"])
    assert h.folders() == []
    h.delete(item["id"])
    assert [x["text"] for x in h.items()] == ["three"]
    h.clear()
    assert h.items() == []
    assert json.loads(h.path.read_text(encoding="utf-8")) == []


def test_cannot_shrink_below_pinned_count(tmp_path):
    h = ClipboardHistory(tmp_path / "history.json", enabled=True, limit=3)
    for text in ("one", "two"):
        h.record(text)
        h.pin(next(item for item in h.items() if item["text"] == text)["id"])
    with pytest.raises(ValueError, match="pinned"):
        h.configure(True, 1)
    assert len(h.items()) == 2 and h.limit == 3


def test_failed_disk_save_rolls_back(tmp_path, monkeypatch):
    h = ClipboardHistory(tmp_path / "history.json", enabled=True, limit=3)
    h.record("existing")
    before = h.path.read_bytes()
    def fail(*args): raise OSError("disk full")
    monkeypatch.setattr("snipstax.clipboard_history.os.replace", fail)
    with pytest.raises(OSError): h.record("lost")
    assert [x["text"] for x in h.items()] == ["existing"]
    assert h.path.read_bytes() == before
    assert not list(tmp_path.glob(".clipboard-history-*.tmp"))


def test_corrupt_file_is_not_overwritten(tmp_path):
    path = tmp_path / "history.json"
    path.write_text("invalid", encoding="utf-8")
    with pytest.raises(RuntimeError, match="Could not read"):
        ClipboardHistory(path, enabled=True)
    assert path.read_text() == "invalid"


def test_concurrent_records_are_bounded(tmp_path):
    h = ClipboardHistory(tmp_path / "history.json", enabled=True, limit=10)
    threads = [threading.Thread(target=h.record, args=(str(i),)) for i in range(25)]
    for thread in threads: thread.start()
    for thread in threads: thread.join()
    assert len(h.items()) == 10
    assert len(json.loads(h.path.read_text(encoding="utf-8"))) == 10


def test_monitor_capture_only_text_and_deduplicates_notifications(tmp_path, monkeypatch):
    import ctypes
    import importlib
    # On Windows WINFUNCTYPE is native; this alias permits testing the callback logic on Linux.
    if not hasattr(ctypes, "WINFUNCTYPE"):
        monkeypatch.setattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE, raising=False)
    module = importlib.import_module("snipstax.clipboard_monitor")
    history = ClipboardHistory(tmp_path / "history.json", enabled=True, limit=5)
    monitor = module.ClipboardMonitor(history)
    monkeypatch.setattr(module, "get_clipboard_seq", lambda: 22)
    monkeypatch.setattr(module, "get_clipboard_text", lambda: "copy")
    monitor._capture(); monitor._capture()
    assert [x["text"] for x in history.items()] == ["copy"]
    history.configure(False, 5)
    monkeypatch.setattr(module, "get_clipboard_seq", lambda: 23)
    monitor._capture()
    assert len(history.items()) == 1


def test_monitor_skips_changed_clipboard_during_read(tmp_path, monkeypatch):
    import ctypes
    import importlib
    if not hasattr(ctypes, "WINFUNCTYPE"):
        monkeypatch.setattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE, raising=False)
    module = importlib.import_module("snipstax.clipboard_monitor")
    history = ClipboardHistory(tmp_path / "history.json", enabled=True)
    monitor = module.ClipboardMonitor(history)
    values = iter((10, 11))
    monkeypatch.setattr(module, "get_clipboard_seq", lambda: next(values))
    monkeypatch.setattr(module, "get_clipboard_text", lambda: "stale")
    monitor._capture()
    assert history.items() == []
