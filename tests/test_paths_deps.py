"""Application paths, dependency guard, logging and message-box helpers."""

from __future__ import annotations

import os


def test_app_name_is_snipstax():
    from snipstax.paths import APP_NAME

    assert APP_NAME == "SnipStax"


def test_app_data_dir_layout():
    from snipstax.paths import APP_DATA_DIR, CONFIG_PATH, LOG_PATH

    local = os.environ.get("LOCALAPPDATA")
    if local:
        assert str(APP_DATA_DIR).startswith(local)
    assert APP_DATA_DIR.name == "SnipStax"
    assert LOG_PATH.name == "app.log"
    assert LOG_PATH.parent == APP_DATA_DIR
    assert CONFIG_PATH.name == "settings.json"
    assert CONFIG_PATH.parent.name == "SnipStax"


def test_data_dirs_created_on_import():
    from snipstax.paths import APP_DATA_DIR, CONFIG_PATH

    assert APP_DATA_DIR.is_dir()
    assert CONFIG_PATH.parent.is_dir()


def test_log_writes_timestamped_line(tmp_path, monkeypatch):
    from snipstax import logutil

    log_file = tmp_path / "app.log"
    monkeypatch.setattr(logutil, "LOG_PATH", log_file)
    logutil.log("hello world")
    content = log_file.read_text(encoding="utf-8")
    assert "hello world" in content
    assert content.startswith("[")
    assert "]" in content


def test_log_never_raises_on_bad_path(monkeypatch):
    from snipstax import logutil
    from pathlib import Path

    monkeypatch.setattr(logutil, "LOG_PATH", Path("Z:/nonexistent-dir/nope/app.log"))
    logutil.log("still fine")
    assert True


def test_pythonw_rotation_of_oversized_log(tmp_path, monkeypatch):
    from snipstax import logutil

    log_file = tmp_path / "app.log"
    log_file.write_bytes(b"x" * (3 * 1024 * 1024))
    monkeypatch.setattr(logutil, "LOG_PATH", log_file)
    logutil._setup_pythonw_stdio()
    backup = log_file.with_suffix(".log.old")
    assert backup.exists()
    assert not log_file.exists()


def test_pythonw_keeps_small_log(tmp_path, monkeypatch):
    from snipstax import logutil

    log_file = tmp_path / "app.log"
    log_file.write_text("small\n", encoding="utf-8")
    monkeypatch.setattr(logutil, "LOG_PATH", log_file)
    logutil._setup_pythonw_stdio()
    assert log_file.exists()
    assert not log_file.with_suffix(".log.old").exists()


def test_enable_dpi_awareness_returns_quietly():
    from snipstax.logutil import _enable_dpi_awareness

    _enable_dpi_awareness()
    assert True


def test_deps_reexports():
    from snipstax import deps

    for name in ("mss", "Image", "ImageDraw", "ImageEnhance", "ImageFont", "ImageTk", "pystray", "pynput_kb"):
        assert hasattr(deps, name), f"deps no longer re-exports {name}"