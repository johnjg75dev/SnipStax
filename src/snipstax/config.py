"""Settings, hotkey definitions & open-weight OCR model registry.

Extracted verbatim from src/snipstax/main.py section 6 (original lines
596-598 and 600-778)."""

from __future__ import annotations

import copy
import json
import os
import shutil
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from snipstax.logutil import log
from snipstax.paths import CONFIG_PATH
from snipstax.secrets import protect_secret, unprotect_secret
# ==============================================================================
# 6. SETTINGS, HOTKEY DEFINITIONS & OPEN-WEIGHT OCR MODEL REGISTRY
# ==============================================================================

OCR_MODEL_REGISTRY: List[Dict[str, str]] = [
    {
        "key": "rapidocr",
        "name": "RapidOCR (PP-OCR ONNX)",
        "size": "~18 MB",
        "hardware": "CPU (Instant <0.3s, Zero VRAM)",
        "license": "Apache-2.0",
        "backend": "rapidocr",
        "repo_id": "rapidocr",
        "prompt": "",
        "install_hint": "pip install rapidocr onnxruntime numpy",
        "notes": "Ultra-lightweight CPU OCR engine. Best for clean screenshots, UI, code, and quick snippets.",
    },
    {
        "key": "granite-docling-258m",
        "name": "IBM Granite-Docling (258M)",
        "size": "~0.55 GB",
        "hardware": "CPU or 2 GB VRAM",
        "license": "Apache-2.0",
        "backend": "transformers_granite_docling",
        "repo_id": "ibm-granite/granite-docling-258M",
        "prompt": "Convert this page to docling.",
        "install_hint": "pip install torch transformers accelerate (optional: docling-core)",
        "notes": "Compact document VLM. Handles formatted pages, equations, tables, and code blocks cleanly.",
    },
    {
        "key": "got-ocr-2",
        "name": "GOT-OCR 2.0 (580M)",
        "size": "~1.2 GB",
        "hardware": "2–4 GB VRAM (or CPU)",
        "license": "Apache-2.0",
        "backend": "transformers_got_ocr",
        "repo_id": "stepfun-ai/GOT-OCR-2.0-hf",
        "prompt": "",
        "install_hint": "pip install torch transformers accelerate",
        "notes": "Unified OCR specialist great at dense multi-line text, math formulas, and plain documents.",
    },
    {
        "key": "glm-ocr",
        "name": "GLM-OCR (0.9B)",
        "size": "~1.8 GB",
        "hardware": "4 GB VRAM",
        "license": "MIT",
        "backend": "transformers_glm_ocr",
        "repo_id": "zai-org/GLM-OCR",
        "prompt": "Text Recognition:",
        "install_hint": 'pip install torch "transformers>=5.0.0" accelerate',
        "notes": "SOTA compact 0.9B OCR VLM. Top-tier accuracy on tables, complex layouts, and formulas.",
    },
    {
        "key": "lighton-ocr-2",
        "name": "LightOnOCR-2 (1B)",
        "size": "~2.0 GB",
        "hardware": "4–6 GB VRAM",
        "license": "Apache-2.0",
        "backend": "transformers_lighton_ocr",
        "repo_id": "lightonai/LightOnOCR-2-1B",
        "prompt": "",
        "install_hint": 'pip install torch "transformers>=5.0.0" accelerate',
        "notes": "High-speed end-to-end OCR VLM. Clean Markdown & LaTeX transcription from complex pages.",
    },
    {
        "key": "qwen3-vl-2b",
        "name": "Qwen3-VL-2B-Instruct (2B)",
        "size": "~4.5 GB",
        "hardware": "6–8 GB VRAM",
        "license": "Apache-2.0",
        "backend": "transformers_vlm_chat",
        "repo_id": "Qwen/Qwen3-VL-2B-Instruct",
        "prompt": "Extract all visible text from this image accurately, preserving line breaks and structure. Output only the extracted text.",
        "install_hint": 'pip install torch "transformers>=5.0.0" accelerate',
        "notes": "Generalist multilingual VLM (32+ languages). Excels on blurry, low-contrast, tilted, or stylized text.",
    },
    {
        "key": "custom_hf",
        "name": "Custom Hugging Face Model ID",
        "size": "Varies",
        "hardware": "Depends on model",
        "license": "Custom",
        "backend": "transformers_vlm_chat",
        "repo_id": "",
        "prompt": "Extract all visible text from this image accurately. Output only the extracted text.",
        "install_hint": 'pip install torch "transformers>=5.0.0" accelerate',
        "notes": "Run any HF VLM/OCR repo (e.g. PaddlePaddle/PaddleOCR-VL-1.6, Qwen/Qwen2.5-VL-3B-Instruct, lightonai/LightOnOCR-3-4B).",
    },
]

OCR_MODELS_BY_KEY = {m["key"]: m for m in OCR_MODEL_REGISTRY}


def all_ocr_menu_choices() -> List[Tuple[str, str, str, Optional[str]]]:
    """Return all selectable OCR entries as (choice_id, label, backend, local_key)."""
    items: List[Tuple[str, str, str, Optional[str]]] = [
        (f"local:{m['key']}", m["name"], "local", m["key"])
        for m in OCR_MODEL_REGISTRY
        if m["key"] != "custom_hf"
    ]
    items.append(("local:custom_hf", "Custom HF Model", "local", "custom_hf"))
    items.append(("llama_cpp", "llama.cpp GGUF", "llama_cpp", None))
    items.append(("remote", "Remote Endpoint", "remote", None))
    return items


def get_active_ocr_choice(ocr_cfg: Dict[str, Any]) -> Tuple[str, str, Optional[str]]:
    """Return (label, backend, local_key) for the currently configured OCR backend/model."""
    backend = ocr_cfg.get("backend", "local")
    if backend == "llama_cpp":
        return ("llama.cpp GGUF", "llama_cpp", None)
    if backend == "remote":
        return ("Remote Endpoint", "remote", None)
    key = ocr_cfg.get("local_model_key", "rapidocr")
    if key == "custom_hf":
        return ("Custom HF Model", "local", "custom_hf")
    meta = OCR_MODELS_BY_KEY.get(key, OCR_MODELS_BY_KEY["rapidocr"])
    return (meta["name"], "local", meta["key"])


def get_drag_menu_ocr_choices(ocr_cfg: Dict[str, Any]) -> List[Tuple[str, str, Optional[str]]]:
    """Return [(label, backend, local_key), ...] enabled in settings for the drag menu."""
    all_items = all_ocr_menu_choices()
    configured = ocr_cfg.get("drag_menu_models") or []
    active = get_active_ocr_choice(ocr_cfg)
    if not configured:
        return [(label, backend, local_key) for _cid, label, backend, local_key in all_items]
    allowed = set(configured)
    selected = [
        (label, backend, local_key)
        for cid, label, backend, local_key in all_items
        if cid in allowed
    ]
    if active not in selected:
        selected.insert(0, active)
    return selected

HOTKEY_DEFINITIONS: List[Tuple[str, str, str]] = [
    ("fullscreen_clipboard", "Fullscreen -> Clipboard (Direct)", "ctrl+alt+1"),
    ("fullscreen_stack", "Fullscreen -> Virtual Stack", "ctrl+alt+shift+1"),
    ("fullscreen_folder", "Fullscreen -> Save Folder", ""),
    ("window_clipboard", "Active App Window -> Clipboard (Direct)", "ctrl+alt+2"),
    ("window_stack", "Active App Window -> Virtual Stack", "ctrl+alt+shift+2"),
    ("window_folder", "Active App Window -> Save Folder", ""),
    ("region_clipboard", "Drag Region -> Clipboard (Direct)", "ctrl+alt+3"),
    ("region_stack", "Drag Region -> Virtual Stack", "ctrl+alt+shift+3"),
    ("region_folder", "Drag Region -> Save Folder", "ctrl+alt+4"),
    ("region_menu", "Drag Region -> Choose Action (Snip Menu)", "ctrl+alt+s"),
    ("region_edit", "Drag Region -> Marker Editor", "ctrl+alt+e"),
    ("region_ocr", "Drag Region -> OCR", "ctrl+alt+o"),
    ("stack_add_clipboard_text", "Add Clipboard Text to Stack", ""),
    ("clipboard_history_menu", "Open Clipboard History", "ctrl+alt+h"),
    ("stack_rewind", "Rewind Stack (Configured Spots)", "ctrl+alt+z"),
    ("stack_advance", "Pop / Advance Stack Manually", "ctrl+alt+x"),
]

DEFAULT_SETTINGS: Dict[str, Any] = {
    "save_folder": str(Path.home() / "Pictures" / "SnipStax"),
    "save_stack_session_to_folder": True,
    "save_direct_clipboard_captures": False,
    "image_format": "PNG",
    "jpeg_quality": 95,
    "fullscreen_scope": "current_monitor",  # current_monitor | primary_monitor | all_monitors
    "notification_style": "toast",  # toast | tray | none
    "region_always_show_action_bar": False,
    "region_edit_after_capture": False,
    "stack_order": "LIFO",  # LIFO | FIFO
    "multimodal_stack": False,  # permit both text and image items
    "clipboard_history_enabled": False,
    "clipboard_history_limit": 100,
    "auto_pop_on_paste": True,
    "paste_pop_delay_ms": 250,
    "clear_clipboard_when_empty": True,
    "rewind_steps": 1,
    "hotkeys": {k: default for k, _, default in HOTKEY_DEFINITIONS},
    "ocr": {
        "backend": "local",  # local | remote | llama_cpp
        "local_model_key": "rapidocr",
        "custom_hf_model_id": "PaddlePaddle/PaddleOCR-VL-1.6",
        "custom_hf_prompt": "OCR:",
        "trust_remote_code": False,
        "device": "auto",  # auto | cuda | cpu
        "dtype": "auto",  # auto | bfloat16 | float16 | float32
        "keep_loaded": True,
        "prompt": "Extract all visible text accurately, preserving layout and line breaks. Output only the extracted text.",
        "max_new_tokens": 2048,
        "copy_to_clipboard": True,
        "show_result_popup": True,
        "llama_dll_folder": "",
        "llama_model_path": "",
        "llama_projector_path": "",
        "llama_gpu_layers": 0,
        "llama_context_size": 8192,
        "llama_keep_loaded": True,
        "llama_keep_alive_s": 0,  # 0 = indefinite
        "drag_menu_models": [],  # empty = all available OCR options
        "remote_preset": "openai_compat",  # openai_compat | ollama | custom_json
        "remote_url": "http://localhost:11434/v1/chat/completions",
        "remote_api_key": "",
        "allow_insecure_remote": False,
        "remote_model": "glm-ocr",
        "remote_timeout_s": 60,
    },
}


def deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


class SecretLoadError(RuntimeError):
    """The key belongs to another Windows user or cannot be decrypted."""


class SettingsManager:
    def __init__(self, path: Path = CONFIG_PATH):
        self.path = path
        self._lock = threading.RLock()
        self.data: Dict[str, Any] = self.load()

    def load(self) -> Dict[str, Any]:
        with self._lock:
            if not self.path.exists() and self.path == CONFIG_PATH:
                legacy_path = self.path.parent.parent / "SnipStaxOCR" / "settings.json"
                if legacy_path.exists():
                    try:
                        raw = json.loads(legacy_path.read_text(encoding="utf-8"))
                        if isinstance(raw, dict):
                            migrated = deep_merge(DEFAULT_SETTINGS, raw)
                            self.path.parent.mkdir(parents=True, exist_ok=True)
                            self.save(migrated)
                            log(f"Migrated legacy settings from {legacy_path} to {self.path}")
                            return migrated
                    except Exception as exc:
                        log(f"Failed to migrate legacy settings from {legacy_path}: {exc}")

            if self.path.exists():
                try:
                    raw = json.loads(self.path.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        settings = deep_merge(DEFAULT_SETTINGS, raw)
                        encrypted = settings["ocr"].pop("remote_api_key_protected", "")
                        if encrypted:
                            try:
                                settings["ocr"]["remote_api_key"] = unprotect_secret(encrypted)
                            except Exception as exc:
                                raise SecretLoadError("Cannot decrypt saved API key; settings were not overwritten") from exc
                        return settings
                except SecretLoadError:
                    raise
                except Exception as exc:
                    log(f"Failed to load settings.json: {exc}")
                    # Preserve the original before a later save can overwrite it.
                    backup = self.path.with_name(self.path.name + ".corrupt")
                    if not backup.exists():
                        try:
                            shutil.copy2(self.path, backup)
                        except OSError as backup_exc:
                            log(f"Failed to back up settings: {backup_exc}")
            return copy.deepcopy(DEFAULT_SETTINGS)

    def save(self, new_data: Optional[Dict[str, Any]] = None) -> None:
        with self._lock:
            if new_data is not None:
                self.data = deep_merge(DEFAULT_SETTINGS, new_data)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            persisted = copy.deepcopy(self.data)
            ocr = persisted.get("ocr", {})
            key = ocr.pop("remote_api_key", "")
            ocr.pop("remote_api_key_protected", None)
            if key:
                ocr["remote_api_key_protected"] = protect_secret(key)
            fd, temp_name = tempfile.mkstemp(prefix=".settings-", suffix=".tmp", dir=self.path.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(persisted, f, indent=2)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(temp_name, self.path)
            finally:
                if os.path.exists(temp_name):
                    os.unlink(temp_name)

    def get(self) -> Dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self.data)
