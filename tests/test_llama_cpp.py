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


def test_llama_persistent_worker_keep_alive_and_progress(settings_mgr, normal_image, monkeypatch):
    import io
    import time as time_mod
    import snipstax.ocr as ocr

    spawned = []

    class FakeProc:
        def __init__(self, *args, **kwargs):
            self.alive = True
            self.terminated = False
            self.out_lines = []
            self.stdin = self
            self.stdout = self
            spawned.append(self)

        def write(self, data):
            req = json.loads(data)
            if req.get("cmd") == "quit":
                self.alive = False
                return
            self.out_lines.extend([
                json.dumps({"event": "status", "status": "Loading..."}) + "\n",
                json.dumps({"event": "token", "tokens": 1}) + "\n",
                json.dumps({"event": "token", "tokens": 2}) + "\n",
                json.dumps({"event": "done", "text": "persistent ok"}) + "\n",
            ])

        def flush(self):
            pass

        def close(self):
            self.alive = False

        def readline(self):
            return self.out_lines.pop(0) if self.out_lines else ""

        def poll(self):
            return None if self.alive else 0

        def wait(self, timeout=None):
            self.alive = False
            return 0

        def terminate(self):
            self.terminated = True
            self.alive = False

    monkeypatch.setattr(ocr.subprocess, "Popen", FakeProc)
    engine = ocr.OCREngine(settings_mgr)
    progress = []
    cfg = {
        "llama_dll_folder": "C:/dlls",
        "llama_model_path": "C:/vision.gguf",
        "llama_projector_path": "C:/mmproj.gguf",
        "llama_keep_loaded": True,
        "llama_keep_alive_s": 0,
    }
    text1, _ = engine._run_llama_cpp(normal_image, cfg, on_progress=lambda s, n: progress.append((s, n)))
    text2, _ = engine._run_llama_cpp(normal_image, cfg)
    assert text1 == "persistent ok" and text2 == "persistent ok"
    assert len(spawned) == 1  # reused across calls
    assert engine.is_model_loaded() is True
    assert ("Generating text...", 2) in progress
    engine.unload()
    assert engine.is_model_loaded() is False

    # Timed keep-alive unloads automatically after expiration
    timers = []
    orig_timer = ocr.threading.Timer

    class FakeTimer:
        def __init__(self, interval, fn, args=()):
            self.interval = interval
            self.fn = fn
            self.args = args
            self.cancelled = False
            timers.append(self)

        def start(self):
            pass

        def cancel(self):
            self.cancelled = True

    monkeypatch.setattr(ocr.threading, "Timer", lambda interval, fn, args=(): FakeTimer(interval, fn, args))
    cfg["llama_keep_alive_s"] = 120
    engine._run_llama_cpp(normal_image, cfg)
    assert any(t.interval == 120 for t in timers)
    keep_timer = [t for t in timers if t.interval == 120][-1]
    keep_timer.fn(*keep_timer.args)
    assert engine.is_model_loaded() is False


def test_llama_worker_serve_mode(tmp_path, normal_image, monkeypatch):
    import io
    import sys
    from snipstax import llama_native, llama_worker

    img_path = tmp_path / "shot.png"
    normal_image.save(img_path)

    closed = []

    class FakeSession:
        def __init__(self, *args):
            pass

        def infer(self, image, prompt, max_tokens, on_token=None):
            if on_token:
                on_token(1)
                on_token(2)
            return "served text"

        def close(self):
            closed.append(True)

    monkeypatch.setattr(llama_native, "LlamaVisionSession", FakeSession)
    req_line = json.dumps({"dll_dir": "d", "model_path": "m", "projector_path": "p", "image_path": str(img_path)})
    quit_line = json.dumps({"cmd": "quit"})
    monkeypatch.setattr(sys, "stdin", io.StringIO(req_line + "\n" + quit_line + "\n"))
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)

    assert llama_worker.serve() == 0
    events = [json.loads(ln) for ln in out.getvalue().strip().splitlines()]
    assert any(e.get("event") == "token" and e.get("tokens") == 2 for e in events)
    assert any(e.get("event") == "done" and e.get("text") == "served text" for e in events)
    assert closed == [True]
