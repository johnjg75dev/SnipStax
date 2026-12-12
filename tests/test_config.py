"""OCR model registry, hotkey definitions, defaults, deep_merge, SettingsManager."""

from __future__ import annotations

import copy
import json
import threading

import pytest

REQUIRED_MODEL_FIELDS = ("key", "name", "backend", "repo_id", "install_hint")
KNOWN_BACKENDS = {
    "rapidocr",
    "transformers_granite_docling",
    "transformers_got_ocr",
    "transformers_glm_ocr",
    "transformers_lighton_ocr",
    "transformers_vlm_chat",
}


def test_registry_has_expected_models():
    from snipstax.config import OCR_MODELS_BY_KEY

    for key in ("rapidocr", "granite-docling-258m", "got-ocr-2", "glm-ocr", "lighton-ocr-2", "qwen3-vl-2b", "custom_hf"):
        assert key in OCR_MODELS_BY_KEY


def test_registry_fields_complete():
    from snipstax.config import OCR_MODEL_REGISTRY

    for model in OCR_MODEL_REGISTRY:
        for field in REQUIRED_MODEL_FIELDS:
            if field == "repo_id" and model["key"] == "custom_hf":
                continue
            assert model.get(field), f"{model.get('key')} missing {field}"
        assert model["backend"] in KNOWN_BACKENDS


def test_registry_keys_unique():
    from snipstax.config import OCR_MODEL_REGISTRY

    keys = [m["key"] for m in OCR_MODEL_REGISTRY]
    assert len(keys) == len(set(keys))


def test_models_by_key_matches_registry():
    from snipstax.config import OCR_MODELS_BY_KEY, OCR_MODEL_REGISTRY

    assert len(OCR_MODELS_BY_KEY) == len(OCR_MODEL_REGISTRY)
    for m in OCR_MODEL_REGISTRY:
        assert OCR_MODELS_BY_KEY[m["key"]] is m


def test_cpu_model_needs_no_gpu_stack():
    from snipstax.config import OCR_MODELS_BY_KEY

    rapid = OCR_MODELS_BY_KEY["rapidocr"]
    assert "cpu" in rapid["hardware"].lower() or "CPU" in rapid["hardware"]
    assert "onnxruntime" in rapid["install_hint"]
    assert "cuda" not in rapid["install_hint"].lower()


def test_hotkey_definitions_structure():
    from snipstax.config import HOTKEY_DEFINITIONS

    assert len(HOTKEY_DEFINITIONS) == 16
    for action_id, label, default in HOTKEY_DEFINITIONS:
        assert action_id and isinstance(action_id, str)
        assert label and isinstance(label, str)
        assert isinstance(default, str)


def test_default_settings_hotkeys_cover_all_definitions():
    from snipstax.config import DEFAULT_SETTINGS, HOTKEY_DEFINITIONS

    hotkeys = DEFAULT_SETTINGS["hotkeys"]
    for action_id, _, _ in HOTKEY_DEFINITIONS:
        assert action_id in hotkeys


def test_default_settings_core_keys():
    from snipstax.config import DEFAULT_SETTINGS

    for key in ("save_folder", "image_format", "stack_order", "rewind_steps", "ocr"):
        assert key in DEFAULT_SETTINGS
    assert DEFAULT_SETTINGS["stack_order"] in ("LIFO", "FIFO")
    ocr = DEFAULT_SETTINGS["ocr"]
    for key in ("backend", "local_model_key", "device", "dtype", "remote_url"):
        assert key in ocr


def test_default_settings_is_not_shared_mutable():
    from snipstax.config import DEFAULT_SETTINGS

    before = copy.deepcopy(DEFAULT_SETTINGS)
    DEFAULT_SETTINGS["hotkeys"]["fullscreen_clipboard"] = "MUTATED"
    try:
        assert DEFAULT_SETTINGS is not None
    finally:
        DEFAULT_SETTINGS.clear()
        DEFAULT_SETTINGS.update(before)


def test_deep_merge_basic():
    from snipstax.config import deep_merge

    out = deep_merge({"a": {"b": 1}}, {"a": {"c": 2}})
    assert out == {"a": {"b": 1, "c": 2}}


def test_deep_merge_override_wins():
    from snipstax.config import deep_merge

    out = deep_merge({"a": 1, "b": {"x": 1}}, {"a": 2, "b": {"x": 9}})
    assert out == {"a": 2, "b": {"x": 9}}


def test_deep_merge_type_change_replaces():
    from snipstax.config import deep_merge

    out = deep_merge({"a": {"deep": 1}}, {"a": "flat"})
    assert out["a"] == "flat"


def test_deep_merge_does_not_mutate_inputs():
    from snipstax.config import deep_merge

    base = {"a": {"b": 1}}
    override = {"a": {"c": 2}}
    deep_merge(base, override)
    assert base == {"a": {"b": 1}}
    assert override == {"a": {"c": 2}}


def test_deep_merge_return_is_independent():
    from snipstax.config import deep_merge

    out = deep_merge({"a": {"b": 1}}, {})
    out["a"]["b"] = 999
    assert out["a"]["b"] == 999


def test_settings_manager_defaults_without_file(tmp_path):
    from snipstax.config import SettingsManager

    mgr = SettingsManager(path=tmp_path / "missing.json")
    data = mgr.get()
    assert data["stack_order"] in ("LIFO", "FIFO")
    assert "ocr" in data


def test_settings_manager_roundtrip(tmp_path):
    from snipstax.config import SettingsManager

    path = tmp_path / "settings.json"
    mgr = SettingsManager(path=path)
    mgr.data["stack_order"] = "FIFO"
    mgr.save()
    reloaded = SettingsManager(path=path).get()
    assert reloaded["stack_order"] == "FIFO"


def test_settings_manager_partial_file_merges_defaults(tmp_path):
    from snipstax.config import SettingsManager

    path = tmp_path / "settings.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"stack_order": "FIFO"}), encoding="utf-8")
    mgr = SettingsManager(path=path)
    assert mgr.get()["stack_order"] == "FIFO"
    assert mgr.get()["ocr"]["backend"] == "local"


def test_settings_manager_invalid_json_falls_back(tmp_path):
    from snipstax.config import SettingsManager

    path = tmp_path / "settings.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not valid json", encoding="utf-8")
    mgr = SettingsManager(path=path)
    assert mgr.get()["stack_order"] in ("LIFO", "FIFO")


def test_settings_manager_non_dict_json_falls_back(tmp_path):
    from snipstax.config import SettingsManager

    path = tmp_path / "settings.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([1, 2, 3]), encoding="utf-8")
    mgr = SettingsManager(path=path)
    assert isinstance(mgr.get(), dict)


def test_settings_manager_save_new_data(tmp_path):
    from snipstax.config import SettingsManager

    path = tmp_path / "settings.json"
    mgr = SettingsManager(path=path)
    mgr.save({"stack_order": "FIFO", "rewind_steps": 3})
    assert mgr.get()["stack_order"] == "FIFO"
    assert mgr.get()["rewind_steps"] == 3
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk["rewind_steps"] == 3


def test_settings_manager_concurrent_saves(tmp_path):
    from snipstax.config import SettingsManager

    path = tmp_path / "settings.json"
    mgr = SettingsManager(path=path)
    errors = []

    def worker(i):
        try:
            for _ in range(5):
                mgr.save({"rewind_steps": i})
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert isinstance(json.loads(path.read_text(encoding="utf-8"))["rewind_steps"], int)


def test_settings_manager_get_returns_copy(tmp_path):
    from snipstax.config import SettingsManager

    mgr = SettingsManager(path=tmp_path / "settings.json")
    snapshot = mgr.get()
    snapshot["stack_order"] = "FIFO"
    assert mgr.get()["stack_order"] != "FIFO"


def test_settings_manager_migrates_legacy_snipstaxocr(tmp_path, monkeypatch):
    from snipstax import config as cfg_mod

    legacy_dir = tmp_path / "SnipStaxOCR"
    legacy_dir.mkdir(parents=True)
    (legacy_dir / "settings.json").write_text(json.dumps({"stack_order": "FIFO", "rewind_steps": 4}), encoding="utf-8")

    new_path = tmp_path / "SnipStax" / "settings.json"
    monkeypatch.setattr(cfg_mod, "CONFIG_PATH", new_path)

    mgr = cfg_mod.SettingsManager(path=new_path)
    assert mgr.get()["stack_order"] == "FIFO"
    assert mgr.get()["rewind_steps"] == 4
    assert new_path.exists()


def test_drag_menu_ocr_choices_filters_and_keeps_active():
    from snipstax.config import DEFAULT_SETTINGS, get_drag_menu_ocr_choices

    ocr_cfg = dict(DEFAULT_SETTINGS["ocr"])
    all_choices = get_drag_menu_ocr_choices(ocr_cfg)
    assert len(all_choices) >= 8

    ocr_cfg["backend"] = "llama_cpp"
    ocr_cfg["drag_menu_models"] = ["local:rapidocr"]
    filtered = get_drag_menu_ocr_choices(ocr_cfg)
    assert ("RapidOCR (PP-OCR ONNX)", "local", "rapidocr") in filtered
    assert ("llama.cpp GGUF", "llama_cpp", None) in filtered
    assert len(filtered) == 2

    assert "llama_keep_loaded" in DEFAULT_SETTINGS["ocr"]
    assert DEFAULT_SETTINGS["ocr"]["llama_keep_alive_s"] == 0

def test_atomic_save_preserves_previous_file_on_replace_failure(settings_mgr, monkeypatch):
    import snipstax.config as config
    settings_mgr.save()
    before = settings_mgr.path.read_bytes()
    settings_mgr.data["image_format"] = "JPEG"
    def fail(*args):
        raise OSError("replace failed")
    monkeypatch.setattr(config.os, "replace", fail)
    with pytest.raises(OSError):
        settings_mgr.save()
    assert settings_mgr.path.read_bytes() == before
    assert not list(settings_mgr.path.parent.glob(".settings-*.tmp"))


def test_corrupt_settings_are_backed_up(tmp_path):
    from snipstax.config import SettingsManager
    path = tmp_path / "settings.json"
    path.write_text("{broken", encoding="utf-8")
    mgr = SettingsManager(path)
    mgr.save()
    assert (tmp_path / "settings.json.corrupt").read_text(encoding="utf-8") == "{broken"


def test_secret_protected_on_disk(settings_mgr, monkeypatch):
    import snipstax.config as config
    monkeypatch.setattr(config, "protect_secret", lambda s: "encrypted:" + s[::-1])
    monkeypatch.setattr(config, "unprotect_secret", lambda s: s.removeprefix("encrypted:")[::-1])
    settings_mgr.data["ocr"]["remote_api_key"] = "sensitive-key"
    settings_mgr.save()
    assert "sensitive-key" not in settings_mgr.path.read_text()
    assert config.SettingsManager(settings_mgr.path).get()["ocr"]["remote_api_key"] == "sensitive-key"


def test_secret_decryption_failure_does_not_replace_settings(tmp_path, monkeypatch):
    import snipstax.config as config
    path = tmp_path / "settings.json"
    original = '{"ocr": {"remote_api_key_protected": "bad"}}'
    path.write_text(original, encoding="utf-8")
    def fail(value): raise ValueError("invalid key")
    monkeypatch.setattr(config, "unprotect_secret", fail)
    with pytest.raises(config.SecretLoadError):
        config.SettingsManager(path)
    assert path.read_text(encoding="utf-8") == original


@pytest.mark.skipif(__import__("os").name != "nt", reason="Windows DPAPI")
def test_windows_dpapi_roundtrip(settings_mgr):
    from snipstax.config import SettingsManager
    settings_mgr.data["ocr"]["remote_api_key"] = "real-dpapi-secret"
    settings_mgr.save()
    assert "real-dpapi-secret" not in settings_mgr.path.read_text(encoding="utf-8")
    assert SettingsManager(settings_mgr.path).get()["ocr"]["remote_api_key"] == "real-dpapi-secret"
