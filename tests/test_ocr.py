"""OCR engine: image prep, DocTags cleaning, device/dtype resolution, remote endpoints.

None of these tests import torch, rapidocr or transformers — CUDA stacks are
faked where the API needs them and remote endpoints are faked at the socket
layer, so the whole module is verifiable on CPU-only machines.
"""

from __future__ import annotations

import io
import json
import urllib.error

import pytest


def _make_engine(tmp_path):
    from snipstax.config import SettingsManager
    from snipstax.ocr import OCREngine

    return OCREngine(SettingsManager(path=tmp_path / "settings.json"))


def test_prepare_image_upscales_tiny(small_image):
    from snipstax.ocr import _prepare_ocr_image

    out = _prepare_ocr_image(small_image, min_side=48)
    assert min(out.size) >= 48
    assert out.mode == "RGB"


def test_prepare_image_caps_huge():
    from snipstax.deps import Image
    from snipstax.ocr import _prepare_ocr_image

    img = Image.new("RGB", (3000, 10), (255, 255, 255))
    out = _prepare_ocr_image(img, min_side=48, max_side=2048)
    # downscaled to max_side=2048 wide, then padded to >= min_side tall
    assert out.size == (2064, 48)


def test_prepare_image_leaves_normal(normal_image):
    from snipstax.ocr import _prepare_ocr_image

    out = _prepare_ocr_image(normal_image)
    assert out.size == normal_image.size
    assert out.mode == "RGB"


def test_prepare_image_pads_sliver():
    from snipstax.deps import Image
    from snipstax.ocr import _prepare_ocr_image

    img = Image.new("RGB", (3, 3), (0, 0, 0))
    out = _prepare_ocr_image(img, min_side=48)
    assert out.size == (48, 48)
    assert out.getpixel((0, 0)) == (255, 255, 255)
    assert out.getpixel((23, 23)) == (0, 0, 0)


def test_prepare_image_converts_rgba():
    from snipstax.deps import Image
    from snipstax.ocr import _prepare_ocr_image

    img = Image.new("RGBA", (60, 60), (1, 2, 3, 255))
    assert _prepare_ocr_image(img).mode == "RGB"


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("", ""),
        ("   ", ""),
        ("hello", "hello"),
        ("  spaced  ", "spaced"),
        ("<doctag><text>hi</text></doctag>", "hi"),
        ("<doctag><section_header_level_2>Title</section_header_level_2></doctag>", "## Title"),
        ("<doctag><list_item>one</list_item></doctag>", "- one"),
        ("<doctag><code>x=1</code></doctag>", "```\nx=1\n```"),
        ("<doctag><loc_42>kept</doctag>", "kept"),
        ("<doctag><unknown_tag>x</unknown_tag></doctag>", "x"),
    ],
)
def test_doctags_to_clean_text(raw, expected):
    from snipstax.ocr import _doctags_to_clean_text

    result = _doctags_to_clean_text(raw)
    assert result == expected


def test_doctags_multiline_collapses_blank_lines():
    from snipstax.ocr import _doctags_to_clean_text

    out = _doctags_to_clean_text("<doctag><text>a</text><text>b</text></doctag>")
    assert "\n\n" not in out
    assert "a" in out and "b" in out


def test_doctags_passthrough_without_markup():
    from snipstax.ocr import _doctags_to_clean_text

    assert _doctags_to_clean_text("plain text") == "plain text"


def test_resolve_device_auto_cpu(fake_torch_cls, tmp_path):
    from snipstax.ocr import OCREngine

    engine = _make_engine(tmp_path)
    device, dtype = engine._resolve_device_and_dtype(fake_torch_cls(False), "auto", "auto")
    assert device == "cpu"
    assert dtype == "fp32"


def test_resolve_device_auto_cuda(fake_torch_cls, tmp_path):
    from snipstax.ocr import OCREngine

    engine = _make_engine(tmp_path)
    device, dtype = engine._resolve_device_and_dtype(fake_torch_cls(True, bf16_supported=True), "auto", "auto")
    assert device == "cuda"
    assert dtype == "bf16"


def test_resolve_device_auto_cuda_no_bf16(fake_torch_cls, tmp_path):
    from snipstax.ocr import OCREngine

    engine = _make_engine(tmp_path)
    device, dtype = engine._resolve_device_and_dtype(fake_torch_cls(True, bf16_supported=False), "auto", "auto")
    assert device == "cuda"
    assert dtype == "fp16"


def test_resolve_device_requested_cuda_falls_back(fake_torch_cls, tmp_path):
    from snipstax.ocr import OCREngine

    engine = _make_engine(tmp_path)
    device, dtype = engine._resolve_device_and_dtype(fake_torch_cls(False), "cuda", "auto")
    assert device == "cpu"


def test_resolve_device_explicit_cpu(fake_torch_cls, tmp_path):
    from snipstax.ocr import OCREngine

    engine = _make_engine(tmp_path)
    device, dtype = engine._resolve_device_and_dtype(fake_torch_cls(False), "cpu", "auto")
    assert (device, dtype) == ("cpu", "fp32")


@pytest.mark.parametrize("req,expected", [("bfloat16", "bf16"), ("float16", "fp16"), ("float32", "fp32")])
def test_resolve_dtype_explicit(req, expected, fake_torch_cls, tmp_path):
    from snipstax.ocr import OCREngine

    engine = _make_engine(tmp_path)
    device, dtype = engine._resolve_device_and_dtype(fake_torch_cls(True), "cuda", req)
    assert dtype == expected


@pytest.mark.parametrize(
    "data,expected",
    [
        ({"choices": [{"message": {"content": "hello"}}]}, "hello"),
        ({"choices": [{"message": {"content": ""}}]}, ""),
        ({"choices": [{"message": None, "text": "fallback"}]}, "fallback"),
        ({"choices": [{"message": {"content": [{"type": "text", "text": "a"}, {"type": "text", "text": "b"}]}}]}, "a\nb"),
        ({"choices": [{"text": "legacy"}]}, "legacy"),
        ({"message": {"content": "ollama says"}}, "ollama says"),
        ({"text": "generic"}, "generic"),
        ({"ocr_text": "ocr"}, "ocr"),
        ({"result": "res"}, "res"),
        ({"output": "out"}, "out"),
        ({"response": "resp"}, "resp"),
        ("raw string", "raw string"),
    ],
)
def test_extract_text_from_remote_json(data, expected):
    from snipstax.ocr import OCREngine

    assert OCREngine._extract_text_from_remote_json(data) == expected


def test_extract_text_unknown_dict_falls_back_to_json():
    from snipstax.ocr import OCREngine

    out = OCREngine._extract_text_from_remote_json({"weird": [1, 2]})
    assert json.loads(out) == {"weird": [1, 2]}


class _FakeHTTPResponse:
    def __init__(self, body: str):
        self._body = body

    def read(self):
        return self._body.encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_run_remote_openai_payload(monkeypatch, tmp_path, normal_image):
    import snipstax.ocr as ocr

    captured = {}

    def fake_urlopen(req, timeout=None):
        captured["req"] = req
        captured["timeout"] = timeout
        return _FakeHTTPResponse(json.dumps({"choices": [{"message": {"content": "recognized"}}]}))

    monkeypatch.setattr(ocr, "_open_remote", fake_urlopen)
    engine = _make_engine(tmp_path)
    text, label = engine._run_remote(
        normal_image,
        {
            "remote_url": "https://vllm.local:8000/v1/chat/completions",
            "remote_preset": "openai_compat",
            "remote_model": "glm-ocr",
            "remote_api_key": "secret-key",
            "prompt": "extract it",
            "remote_timeout_s": 33,
            "max_new_tokens": 512,
        },
    )
    assert text == "recognized"
    assert label == "Remote (glm-ocr)"
    assert captured["req"].full_url == "https://vllm.local:8000/v1/chat/completions"
    assert captured["req"].get_header("Authorization") == "Bearer secret-key"
    payload = json.loads(captured["req"].data.decode("utf-8"))
    assert payload["model"] == "glm-ocr"
    assert payload["max_tokens"] == 512
    assert payload["temperature"] == 0.0
    content = payload["messages"][0]["content"]
    assert content[0] == {"type": "text", "text": "extract it"}
    assert content[1]["type"] == "image_url"
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert captured["timeout"] == 33


def test_run_remote_openai_without_key(monkeypatch, tmp_path, normal_image):
    import snipstax.ocr as ocr

    captured = {}

    def fake_urlopen(req, timeout=None):
        captured["req"] = req
        return _FakeHTTPResponse(json.dumps({"choices": [{"message": {"content": "x"}}]}))

    monkeypatch.setattr(ocr, "_open_remote", fake_urlopen)
    engine = _make_engine(tmp_path)
    engine._run_remote(normal_image, {"remote_url": "https://x/v1", "remote_preset": "openai_compat"})
    assert captured["req"].get_header("Authorization") is None


def test_run_remote_ollama_payload(monkeypatch, tmp_path, normal_image):
    import snipstax.ocr as ocr

    captured = {}

    def fake_urlopen(req, timeout=None):
        captured["req"] = req
        return _FakeHTTPResponse(json.dumps({"message": {"content": "ollama text"}}))

    monkeypatch.setattr(ocr, "_open_remote", fake_urlopen)
    engine = _make_engine(tmp_path)
    text, _ = engine._run_remote(
        normal_image,
        {"remote_url": "http://localhost:11434/api/chat", "remote_preset": "ollama", "remote_model": "llava", "prompt": "p"},
    )
    assert text == "ollama text"
    payload = json.loads(captured["req"].data.decode("utf-8"))
    assert payload["stream"] is False
    assert payload["model"] == "llava"
    assert payload["messages"][0]["images"][0]


def test_run_remote_custom_json_payload(monkeypatch, tmp_path, normal_image):
    import snipstax.ocr as ocr

    captured = {}

    def fake_urlopen(req, timeout=None):
        captured["req"] = req
        return _FakeHTTPResponse("plain text response")

    monkeypatch.setattr(ocr, "_open_remote", fake_urlopen)
    engine = _make_engine(tmp_path)
    text, _ = engine._run_remote(
        normal_image,
        {"remote_url": "https://x/api", "remote_preset": "custom_json", "remote_model": "m", "prompt": "p"},
    )
    assert text == "plain text response"
    payload = json.loads(captured["req"].data.decode("utf-8"))
    assert payload["image_base64"]
    assert payload["mime_type"] == "image/png"


def test_run_remote_empty_url_raises(tmp_path, normal_image):
    engine = _make_engine(tmp_path)
    with pytest.raises(ValueError):
        engine._run_remote(normal_image, {"remote_url": "   ", "remote_preset": "ollama"})


def test_run_remote_http_error_mapped(monkeypatch, tmp_path, normal_image):
    import snipstax.ocr as ocr

    def fake_urlopen(req, timeout=None):
        raise urllib.error.HTTPError("http://x", 500, "boom", None, io.BytesIO(b"upstream detail"))

    monkeypatch.setattr(ocr, "_open_remote", fake_urlopen)
    engine = _make_engine(tmp_path)
    with pytest.raises(RuntimeError, match="500"):
        engine._run_remote(normal_image, {"remote_url": "https://x/v1", "remote_preset": "openai_compat"})


def test_run_remote_url_error_mapped(monkeypatch, tmp_path, normal_image):
    import snipstax.ocr as ocr

    def fake_urlopen(req, timeout=None):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(ocr, "_open_remote", fake_urlopen)
    engine = _make_engine(tmp_path)
    with pytest.raises(RuntimeError, match="connection failed"):
        engine._run_remote(normal_image, {"remote_url": "https://x/v1", "remote_preset": "openai_compat"})


def test_run_remote_timeout_floor(monkeypatch, tmp_path, normal_image):
    import snipstax.ocr as ocr

    captured = {}

    def fake_urlopen(req, timeout=None):
        captured["timeout"] = timeout
        return _FakeHTTPResponse("{}")

    monkeypatch.setattr(ocr, "_open_remote", fake_urlopen)
    engine = _make_engine(tmp_path)
    engine._run_remote(normal_image, {"remote_url": "https://x/v1", "remote_preset": "openai_compat", "remote_timeout_s": 1})
    assert captured["timeout"] == 5


def test_run_remote_token_floor(monkeypatch, tmp_path, normal_image):
    import snipstax.ocr as ocr

    captured = {}

    def fake_urlopen(req, timeout=None):
        captured["payload"] = json.loads(req.data.decode("utf-8"))
        return _FakeHTTPResponse("{}")

    monkeypatch.setattr(ocr, "_open_remote", fake_urlopen)
    engine = _make_engine(tmp_path)
    engine._run_remote(normal_image, {"remote_url": "https://x/v1", "remote_preset": "openai_compat", "max_new_tokens": 1})
    assert captured["payload"]["max_tokens"] == 64


def test_run_ocr_routes_remote(monkeypatch, tmp_path, normal_image):
    engine = _make_engine(tmp_path)
    engine.settings_mgr.data["ocr"]["backend"] = "remote"
    engine.settings_mgr.save()
    monkeypatch.setattr(engine, "_run_remote", lambda image, cfg: ("remote text", "Remote (x)"))
    text, label, elapsed = engine.run_ocr(normal_image)
    assert text == "remote text"
    assert label == "Remote (x)"
    assert elapsed >= 0


def test_run_ocr_unknown_model_falls_back_to_rapidocr(monkeypatch, tmp_path, normal_image):
    from snipstax.config import OCR_MODELS_BY_KEY

    engine = _make_engine(tmp_path)
    monkeypatch.setattr(engine, "_run_rapidocr", lambda image, keep: "engine text")
    text, label, _ = engine.run_ocr(normal_image, override_local_key="does-not-exist")
    assert text == "engine text"
    assert label == OCR_MODELS_BY_KEY["rapidocr"]["name"]


def test_engine_lifecycle(tmp_path):
    engine = _make_engine(tmp_path)
    assert engine.is_model_loaded() is False
    assert engine.loaded_label() == "None"
    engine.unload()
    assert engine.is_model_loaded() is False


def test_token_count_streamer_reports_tokens():
    from snipstax.ocr import _TokenCountStreamer

    events = []
    streamer = _TokenCountStreamer(lambda s, n: events.append((s, n)))
    streamer.put("prompt_tokens")
    assert events == []
    streamer.put("tok1")
    streamer.put("tok2")
    assert events == [("Generating text...", 1), ("Generating text...", 2)]

def test_remote_blocks_insecure_non_loopback(tmp_path, normal_image):
    engine = _make_engine(tmp_path)
    with pytest.raises(ValueError, match="Insecure"):
        engine._run_remote(normal_image, {"remote_url": "http://example.com/ocr"})


def test_model_does_not_enable_remote_code_without_consent(tmp_path, monkeypatch):
    import sys
    import types
    engine = _make_engine(tmp_path)
    calls = []
    class Model:
        @staticmethod
        def from_pretrained(repo, **kwargs):
            calls.append(kwargs)
            raise ValueError("requires trust_remote_code")
    class Processor:
        @staticmethod
        def from_pretrained(*args, **kwargs): return object()
    torch = types.ModuleType("torch")
    torch.float32 = "float32"
    torch.cuda = types.SimpleNamespace(is_available=lambda: False)
    transformers = types.ModuleType("transformers")
    transformers.__version__ = "5.0.0"
    transformers.AutoProcessor = Processor
    transformers.AutoModelForImageTextToText = Model
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(sys.modules, "transformers", transformers)
    with pytest.raises(RuntimeError, match="requires remote code"):
        engine._load_transformers_bundle("example/model", "transformers_vlm_chat", {"device": "cpu", "trust_remote_code": False})
    assert len(calls) == 1
    assert not calls[0].get("trust_remote_code")


def test_remote_redirects_are_not_followed():
    from snipstax.ocr import _NoRedirect
    assert _NoRedirect().redirect_request(None, None, 302, "", {}, "http://example.com") is None
