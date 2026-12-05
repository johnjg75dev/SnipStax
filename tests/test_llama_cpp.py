"""llama.cpp worker protocol and backend selection (no native libraries required)."""
from __future__ import annotations

import json
import subprocess
from types import SimpleNamespace

import pytest


def test_llama_backend_dispatch(settings_mgr, normal_image, monkeypatch):
    from snipstax.ocr import OCREngine
    settings_mgr.data["ocr"]["backend"] = "llama_cpp"
    engine = OCREngine(settings_mgr)
    monkeypatch.setattr(engine, "_run_llama_cpp", lambda image, cfg: ("recognized", "llama.cpp"))
    text, label, duration = engine.run_ocr(normal_image)
    assert (text, label) == ("recognized", "llama.cpp")
    assert duration >= 0


def test_llama_settings_required(settings_mgr, normal_image):
    from snipstax.ocr import OCREngine
    with pytest.raises(ValueError, match="DLL folder"):
        OCREngine(settings_mgr)._run_llama_cpp(normal_image, {})


def test_llama_worker_protocol(settings_mgr, normal_image, monkeypatch):
    from pathlib import Path
    from snipstax.ocr import OCREngine
    import snipstax.ocr as ocr
    captured = {}
    def run(command, **kwargs):
        request_path, output_path = map(Path, command[-2:])
        request = json.loads(request_path.read_text(encoding="utf-8"))
        captured.update(request)
        captured["dir"] = request_path.parent
        assert Path(request["image_path"]).is_file()
        assert kwargs["timeout"] == 600
        output_path.write_text(json.dumps({"text": "hello"}), encoding="utf-8")
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(ocr.subprocess, "run", run)
    cfg = {"llama_dll_folder": "C:/dlls", "llama_model_path": "C:/vision.gguf", "llama_projector_path": "C:/mmproj.gguf", "llama_gpu_layers": -1, "prompt": "read"}
    text, label = OCREngine(settings_mgr)._run_llama_cpp(normal_image, cfg)
    assert text == "hello" and "vision.gguf" in label
    assert captured["gpu_layers"] == -1 and captured["prompt"] == "read"
    assert not captured["dir"].exists()


def test_llama_worker_failure_and_timeout(settings_mgr, normal_image, monkeypatch):
    import snipstax.ocr as ocr
    engine = ocr.OCREngine(settings_mgr)
    cfg = {"llama_dll_folder": "d", "llama_model_path": "m", "llama_projector_path": "p"}
    def crash(*args, **kwargs): return SimpleNamespace(returncode=42)
    monkeypatch.setattr(ocr.subprocess, "run", crash)
    with pytest.raises(RuntimeError, match="42"):
        engine._run_llama_cpp(normal_image, cfg)
    def timeout(*args, **kwargs): raise subprocess.TimeoutExpired("worker", 600)
    monkeypatch.setattr(ocr.subprocess, "run", timeout)
    with pytest.raises(RuntimeError, match="timed out"):
        engine._run_llama_cpp(normal_image, cfg)


def test_llama_worker_entrypoint(tmp_path, normal_image, monkeypatch):
    from snipstax import llama_native, llama_worker
    image = tmp_path / "image.png"
    normal_image.save(image)
    request = tmp_path / "request.json"
    response = tmp_path / "response.json"
    request.write_text(json.dumps({"image_path": str(image), "dll_dir": "a", "model_path": "b", "projector_path": "c", "prompt": "ocr", "max_tokens": 20}), encoding="utf-8")
    monkeypatch.setattr(llama_native, "run_ocr", lambda **kwargs: "OCR text")
    assert llama_worker.main(str(request), str(response)) == 0
    assert json.loads(response.read_text()) == {"text": "OCR text"}
    def fail(**kwargs): raise RuntimeError("bad DLL")
    monkeypatch.setattr(llama_native, "run_ocr", fail)
    assert llama_worker.main(str(request), str(response)) == 1
    assert "bad DLL" in json.loads(response.read_text())["error"]


def test_llama_native_requires_windows(normal_image, monkeypatch):
    import os
    from snipstax.llama_native import run_ocr
    # The "requires 64-bit Windows" guard is unreachable on a 64-bit Windows host,
    # so simulate an unsupported platform instead of skipping the guard entirely.
    monkeypatch.setattr(os, "name", "posix")
    with pytest.raises(RuntimeError, match="64-bit Windows"):
        run_ocr("", "", "", normal_image, "read", 10)


def test_llama_rejects_invalid_limits(settings_mgr, normal_image):
    from snipstax.ocr import OCREngine
    cfg = {"llama_dll_folder": "d", "llama_model_path": "m", "llama_projector_path": "p", "llama_context_size": 1}
    with pytest.raises(ValueError, match="context size"):
        OCREngine(settings_mgr)._run_llama_cpp(normal_image, cfg)


def test_llama_native_opt_in_end_to_end(settings_mgr, normal_image):
    """Provide all three environment variables on Windows to run real inference."""
    import os
    from snipstax.ocr import OCREngine
    names = ("SNIPSTAX_LLAMA_DLL_DIR", "SNIPSTAX_LLAMA_MODEL", "SNIPSTAX_LLAMA_MMPROJ")
    if not all(os.environ.get(name) for name in names):
        pytest.skip("requires Windows, llama.cpp DLLs and compatible GGUF model/projector")
    cfg = dict(zip(("llama_dll_folder", "llama_model_path", "llama_projector_path"), (os.environ[name] for name in names)))
    cfg.update({"prompt": "Describe the image briefly.", "max_new_tokens": 32})
    text, label = OCREngine(settings_mgr)._run_llama_cpp(normal_image, cfg)
    assert text and "llama.cpp" in label
