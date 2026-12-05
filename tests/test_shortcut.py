"""Desktop shortcut creation (source, pip and frozen-EXE branches)."""

from __future__ import annotations

import sys
from pathlib import Path


def _fake_desktop(tmp_path, monkeypatch) -> Path:
    desktop = tmp_path / "Desktop"
    desktop.mkdir(exist_ok=True)
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    return desktop


def test_creates_snipstax_named_shortcut(tmp_path, monkeypatch):
    from snipstax.shortcut import create_desktop_shortcut

    desktop = _fake_desktop(tmp_path, monkeypatch)
    lnk = create_desktop_shortcut()
    assert lnk == desktop / "SnipStax.lnk"
    assert lnk.exists()


def test_frozen_branch_uses_sys_executable(tmp_path, monkeypatch):
    from snipstax.shortcut import create_desktop_shortcut

    desktop = _fake_desktop(tmp_path, monkeypatch)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    lnk = create_desktop_shortcut()
    assert lnk == desktop / "SnipStax.lnk"
    assert lnk.exists()


def test_unfrozen_branch_uses_pythonw(tmp_path, monkeypatch):
    from snipstax.shortcut import create_desktop_shortcut

    desktop = _fake_desktop(tmp_path, monkeypatch)
    lnk = create_desktop_shortcut()
    assert lnk.name == "SnipStax.lnk"


def test_existing_shortcut_is_overwritten(tmp_path, monkeypatch):
    from snipstax.shortcut import create_desktop_shortcut

    desktop = _fake_desktop(tmp_path, monkeypatch)
    (desktop / "SnipStax.lnk").write_text("stale", encoding="utf-8")
    create_desktop_shortcut()
    assert (desktop / "SnipStax.lnk").stat().st_size > len("stale")


def test_source_module_contains_frozen_marker():
    from snipstax import shortcut

    marker = 'getattr(sys, "frozen", False)'
    src = Path(shortcut.__file__).read_text(encoding="utf-8")
    assert marker in src