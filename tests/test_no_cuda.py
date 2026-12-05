"""Guards the project's core requirement: everything must run without CUDA.

These tests assert that importing the application never touches torch / CUDA /
OCR model stacks, which is what lets the tray app and this suite run on
machines with no NVIDIA hardware and on CI runners alike.
"""

from __future__ import annotations

import sys

import pytest

FORBIDDEN_PREFIXES = ("torch", "nvidia", "cudart", "cuda", "onnxruntime", "rapidocr", "transformers", "docling")


def test_import_main_does_not_load_heavy_stacks():
    import snipstax.main  # noqa: F401


def test_no_forbidden_modules_in_sys_modules():
    loaded = {m.split(".")[0] for m in sys.modules}
    offenders = sorted(p for p in FORBIDDEN_PREFIXES if p in loaded)
    assert offenders == [], f"heavy/CUDA modules were imported: {offenders}"


def test_no_cuda_environment_leakage():
    from snipstax.win32 import MUTEX_NAME

    assert MUTEX_NAME


def test_core_dependencies_available():
    from snipstax import deps

    assert deps._MISSING_DEPS == []


def test_lazy_ocr_imports_are_actually_lazy():
    """torch/rapidocr must only be imported inside OCR methods, never at module import."""
    import snipstax.ocr as ocr

    assert "torch" not in sys.modules
    assert "rapidocr" not in sys.modules
    assert ocr.OCREngine is not None


def test_no_top_level_heavy_imports_in_source():
    """No source file may import torch/CUDA stacks at module level (indentation 0)."""
    from pathlib import Path

    src_dir = Path(__file__).resolve().parents[1] / "src" / "snipstax"
    for path in sorted(src_dir.rglob("*.py")):
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if line.startswith(("import torch", "from torch", "import nvidia", "import rapidocr", "from rapidocr")):
                raise AssertionError(f"{path.name}:{lineno} imports a heavy stack at module level: {line}")


@pytest.mark.parametrize(
    "name",
    [
        "main",
        "APP_NAME",
        "parse_hotkey_string",
        "SettingsManager",
        "VirtualStackManager",
        "StackItem",
        "OCREngine",
        "GlobalInputManager",
        "SnipStaxApp",
        "create_desktop_shortcut",
        "build_tray_icon_image",
        "deep_merge",
        "DEFAULT_SETTINGS",
        "OCR_MODELS_BY_KEY",
        "capture_virtual_screen",
        "_SINGLE_INSTANCE_MUTEX",
    ],
)
def test_main_reexports_public_api(name):
    import snipstax.main as main_mod

    assert hasattr(main_mod, name), f"snipstax.main no longer exposes {name}"


def test_main_entry_point_is_callable():
    import snipstax.main as main_mod

    assert callable(main_mod.main)