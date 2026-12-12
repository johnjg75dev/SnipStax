"""OCR engine (6 open-weight local models + custom HF + remote endpoints).

Extracted verbatim from src/snipstax/main.py section 9/10 (original
lines 1403-1405 and 1407-1934). Heavy imports (torch, transformers,
rapidocr, numpy, docling_core) stay lazy inside methods so no-CUDA /
no-VLM installs keep working."""

from __future__ import annotations

import base64
import io
import json
import re
import os
import subprocess
import sys
import tempfile
from pathlib import Path
import threading
import time
import urllib.error
import urllib.request
import urllib.parse
import ipaddress
from typing import Any, Callable, Dict, List, Optional, Tuple

from snipstax.config import OCR_MODELS_BY_KEY, SettingsManager
from snipstax.deps import Image
from snipstax.logutil import log
# ==============================================================================
# 10. OCR ENGINE (6 OPEN-WEIGHT LOCAL MODELS + CUSTOM HF + REMOTE ENDPOINTS)
# ==============================================================================

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # Never forward a screenshot or bearer token to another URL.


def _open_remote(req, timeout):
    return urllib.request.build_opener(_NoRedirect()).open(req, timeout=timeout)


def _prepare_ocr_image(img: Image.Image, min_side: int = 48, max_side: int = 2048) -> Image.Image:
    """Keep tiny selections above patch thresholds and cap giant crops to prevent OOM."""
    rgb = img.convert("RGB")
    w, h = rgb.size
    if max(w, h) > max_side:
        scale = max_side / float(max(w, h))
        rgb = rgb.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)
        w, h = rgb.size
    if min(w, h) < min_side:
        scale = min_side / float(max(1, min(w, h)))
        if scale <= 3.0:
            rgb = rgb.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)
        else:
            # Pad small sliver cleanly onto white canvas so text isn't distorted
            cw, ch = max(w + 16, min_side), max(h + 16, min_side)
            canvas = Image.new("RGB", (cw, ch), (255, 255, 255))
            canvas.paste(rgb, ((cw - w) // 2, (ch - h) // 2))
            rgb = canvas
    return rgb


def _doctags_to_clean_text(raw: str) -> str:
    """Convert Granite-Docling DocTags markup cleanly (uses docling_core if installed, else regex)."""
    if "<doctag>" not in raw and "<loc_" not in raw:
        return raw.strip()
    try:
        from docling_core.types.doc import DoclingDocument
        from docling_core.types.doc.document import DocTagsDocument

        doctags_doc = DocTagsDocument.from_doctags_and_image_pairs([raw], [])
        doc = DoclingDocument.load_from_doctags(doctags_doc)
        md = doc.export_to_markdown()
        if md and md.strip():
            return md.strip()
    except Exception:
        pass

    text = re.sub(r"<loc_\d+>", "", raw)
    text = re.sub(r"</?(?:doctag|document|page_header|page_footer|text|caption|footnote)>", "\n", text)
    text = re.sub(r"<section_header_level_(\d+)>", lambda m: "\n" + "#" * int(m.group(1)) + " ", text)
    text = re.sub(r"</section_header_level_\d+>", "\n", text)
    text = re.sub(r"<list_item>", "\n- ", text)
    text = re.sub(r"</list_item>", "", text)
    text = re.sub(r"<code[^>]*>", "\n```\n", text)
    text = re.sub(r"</code>", "\n```\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    cleaned = "\n".join(ln for ln in lines if ln)
    return cleaned.strip() or raw.strip()


class _TokenCountStreamer:
    """Minimal transformers streamer that reports generated token counts."""

    def __init__(self, on_progress: Optional[Callable[[str, int], None]]):
        self._on_progress = on_progress
        self._seen_prompt = False
        self.count = 0

    def put(self, value: Any) -> None:
        if not self._seen_prompt:
            self._seen_prompt = True
            return
        n = int(value.shape[-1]) if hasattr(value, "shape") and getattr(value, "shape", ()) else 1
        self.count += max(1, n)
        if self._on_progress is not None:
            self._on_progress("Generating text...", self.count)

    def end(self) -> None:
        pass


class OCREngine:
    def __init__(self, settings_mgr: SettingsManager):
        self.settings_mgr = settings_mgr
        self._lock = threading.RLock()
        self._loaded_signature: Optional[Tuple[str, str, str, bool]] = None
        self._loaded_bundle: Any = None  # ("rapidocr", engine) or ("hf", backend, model, processor, device, dtype)
        self._llama_lock = threading.RLock()
        self._llama_proc: Optional[subprocess.Popen] = None
        self._llama_sig: Optional[Tuple[str, str, str, int, int]] = None
        self._llama_timer: Optional[threading.Timer] = None
        self._llama_timer_gen = 0

    def is_model_loaded(self) -> bool:
        with self._lock:
            if self._loaded_bundle is not None:
                return True
        with self._llama_lock:
            return self._llama_proc is not None and self._llama_proc.poll() is None

    def loaded_label(self) -> str:
        with self._lock:
            if self._loaded_signature:
                return self._loaded_signature[0]
        with self._llama_lock:
            if self._llama_proc is not None and self._llama_proc.poll() is None and self._llama_sig:
                return f"llama.cpp ({Path(self._llama_sig[1]).name})"
        return "None"

    def _cancel_llama_timer(self) -> None:
        if self._llama_timer is not None:
            try:
                self._llama_timer.cancel()
            except Exception:
                pass
            self._llama_timer = None

    def _unload_llama_locked(self) -> None:
        self._cancel_llama_timer()
        self._llama_timer_gen += 1
        proc = self._llama_proc
        self._llama_proc = None
        self._llama_sig = None
        if proc is not None and proc.poll() is None:
            try:
                if proc.stdin:
                    proc.stdin.write(json.dumps({"cmd": "quit"}) + "\n")
                    proc.stdin.flush()
                    proc.stdin.close()
            except Exception:
                pass
            try:
                proc.wait(timeout=2)
            except Exception:
                try:
                    proc.terminate()
                except Exception:
                    pass

    def _unload_llama_if_gen(self, gen: int) -> None:
        with self._llama_lock:
            if self._llama_timer_gen == gen:
                log("Unloading idle llama.cpp OCR worker after keep-alive timeout.")
                self._unload_llama_locked()

    def unload(self) -> None:
        with self._lock:
            if self._loaded_bundle is not None:
                self._loaded_bundle = None
                self._loaded_signature = None
                try:
                    import gc
                    gc.collect()
                    import torch
                    if torch.cuda.is_available():
                        torch.cuda.empty_cache()
                except Exception:
                    pass
        with self._llama_lock:
            self._unload_llama_locked()

    def run_ocr(
        self,
        image: Image.Image,
        override_backend: Optional[str] = None,
        override_local_key: Optional[str] = None,
        on_progress: Optional[Callable[[str, int], None]] = None,
    ) -> Tuple[str, str, float]:
        """Returns (extracted_text, model_display_name, elapsed_seconds)."""
        cfg = self.settings_mgr.get()
        ocr_cfg = cfg["ocr"]
        backend = override_backend or ocr_cfg.get("backend", "local")
        t0 = time.perf_counter()

        if backend == "remote":
            if on_progress is not None:
                text, label = self._run_remote(image, ocr_cfg, on_progress=on_progress)
            else:
                text, label = self._run_remote(image, ocr_cfg)
            return text, label, time.perf_counter() - t0

        if backend == "llama_cpp":
            if on_progress is not None:
                text, label = self._run_llama_cpp(image, ocr_cfg, on_progress=on_progress)
            else:
                text, label = self._run_llama_cpp(image, ocr_cfg)
            return text, label, time.perf_counter() - t0
        if backend != "local":
            raise ValueError(f"Unknown OCR backend: {backend}")

        model_key = override_local_key or ocr_cfg.get("local_model_key", "rapidocr")
        meta = OCR_MODELS_BY_KEY.get(model_key, OCR_MODELS_BY_KEY["rapidocr"])

        if meta["backend"] == "rapidocr":
            keep = ocr_cfg.get("keep_loaded", True)
            if on_progress is not None:
                text = self._run_rapidocr(image, keep, on_progress=on_progress)
            else:
                text = self._run_rapidocr(image, keep)
            return text, meta["name"], time.perf_counter() - t0

        if on_progress is not None:
            text, label = self._run_transformers_local(image, meta, ocr_cfg, on_progress=on_progress)
        else:
            text, label = self._run_transformers_local(image, meta, ocr_cfg)
        return text, label, time.perf_counter() - t0

    def _run_llama_cpp(
        self,
        image: Image.Image,
        cfg: Dict[str, Any],
        on_progress: Optional[Callable[[str, int], None]] = None,
    ) -> Tuple[str, str]:
        paths = {"dll_dir": cfg.get("llama_dll_folder", ""), "model_path": cfg.get("llama_model_path", ""),
                 "projector_path": cfg.get("llama_projector_path", "")}
        if not all(str(value).strip() for value in paths.values()):
            raise ValueError("Select the llama.cpp DLL folder, vision model GGUF, and matching projector GGUF in OCR settings.")
        gpu_layers = int(cfg.get("llama_gpu_layers", 0))
        context_size = int(cfg.get("llama_context_size", 8192))
        if not -1 <= gpu_layers <= 999 or not 1024 <= context_size <= 131072:
            raise ValueError("llama.cpp GPU layers must be -1 to 999 and context size must be 1024 to 131072.")

        keep_loaded = bool(cfg.get("llama_keep_loaded", False))
        keep_alive_s = max(0, int(cfg.get("llama_keep_alive_s", 0)))
        if keep_loaded:
            return self._run_llama_cpp_persistent(image, paths, cfg, gpu_layers, context_size, keep_alive_s, on_progress)

        with self._llama_lock:
            self._unload_llama_locked()

        if on_progress is not None:
            on_progress("Running llama.cpp OCR...", 0)
        with tempfile.TemporaryDirectory(prefix="snipstax-llama-") as folder:
            directory = Path(folder)
            image_path, request_path, response_path = (directory / n for n in ("image.png", "request.json", "response.json"))
            _prepare_ocr_image(image, min_side=24, max_side=2400).save(image_path, format="PNG")
            request = {**paths, "image_path": str(image_path),
                       "prompt": cfg.get("prompt") or "Extract all visible text accurately.",
                       "max_tokens": int(cfg.get("max_new_tokens", 2048)),
                       "gpu_layers": gpu_layers, "context_size": context_size}
            request_path.write_text(json.dumps(request), encoding="utf-8")
            if getattr(sys, "frozen", False):
                command = [sys.executable, "--llama-ocr-worker", str(request_path), str(response_path)]
            else:
                command = [sys.executable, str(Path(__file__).with_name("llama_worker.py")), str(request_path), str(response_path)]
            try:
                result = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, timeout=600,
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError("llama.cpp OCR timed out after 10 minutes.") from exc
            if not response_path.is_file():
                raise RuntimeError(f"llama.cpp worker exited unexpectedly (code {result.returncode}). Check DLL compatibility and model files.")
            try:
                response = json.loads(response_path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise RuntimeError("llama.cpp worker returned an invalid response.") from exc
            if result.returncode or "error" in response:
                raise RuntimeError(response.get("error", f"llama.cpp worker failed (code {result.returncode})."))
            return str(response.get("text", "")), f"llama.cpp ({Path(paths['model_path']).name})"

    def _run_llama_cpp_persistent(
        self,
        image: Image.Image,
        paths: Dict[str, Any],
        cfg: Dict[str, Any],
        gpu_layers: int,
        context_size: int,
        keep_alive_s: int,
        on_progress: Optional[Callable[[str, int], None]],
    ) -> Tuple[str, str]:
        sig = (str(paths["dll_dir"]), str(paths["model_path"]), str(paths["projector_path"]), gpu_layers, context_size)
        with self._llama_lock:
            self._cancel_llama_timer()
            self._llama_timer_gen += 1

            if self._llama_proc is not None and (self._llama_proc.poll() is not None or self._llama_sig != sig):
                self._unload_llama_locked()

            if self._llama_proc is None:
                if on_progress is not None:
                    on_progress("Starting llama.cpp worker...", 0)
                if getattr(sys, "frozen", False):
                    command = [sys.executable, "--llama-ocr-worker", "--serve"]
                else:
                    command = [sys.executable, str(Path(__file__).with_name("llama_worker.py")), "--serve"]
                self._llama_proc = subprocess.Popen(
                    command,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                self._llama_sig = sig

            proc = self._llama_proc
            assert proc.stdin is not None and proc.stdout is not None

            with tempfile.TemporaryDirectory(prefix="snipstax-llama-") as folder:
                image_path = Path(folder) / "image.png"
                _prepare_ocr_image(image, min_side=24, max_side=2400).save(image_path, format="PNG")
                request = {
                    **paths,
                    "image_path": str(image_path),
                    "prompt": cfg.get("prompt") or "Extract all visible text accurately.",
                    "max_tokens": int(cfg.get("max_new_tokens", 2048)),
                    "gpu_layers": gpu_layers,
                    "context_size": context_size,
                }

                timed_out = False

                def _kill_on_timeout():
                    nonlocal timed_out
                    timed_out = True
                    try:
                        proc.kill()
                    except Exception:
                        pass

                watchdog = threading.Timer(600.0, _kill_on_timeout)
                watchdog.daemon = True
                watchdog.start()
                try:
                    proc.stdin.write(json.dumps(request) + "\n")
                    proc.stdin.flush()
                    while True:
                        raw_line = proc.stdout.readline()
                        if not raw_line:
                            if timed_out:
                                self._unload_llama_locked()
                                raise RuntimeError("llama.cpp OCR timed out after 10 minutes.")
                            code = proc.poll()
                            self._unload_llama_locked()
                            raise RuntimeError(
                                f"llama.cpp worker exited unexpectedly (code {code}). Check DLL compatibility and model files."
                            )
                        try:
                            msg = json.loads(raw_line)
                        except ValueError:
                            continue
                        ev = msg.get("event")
                        if ev == "status" and on_progress is not None:
                            on_progress(str(msg.get("status", "Running llama.cpp...")), 0)
                        elif ev == "token" and on_progress is not None:
                            on_progress("Generating text...", int(msg.get("tokens", 0)))
                        elif ev == "error":
                            raise RuntimeError(str(msg.get("error", "llama.cpp worker failed.")))
                        elif ev == "done":
                            text = str(msg.get("text", ""))
                            break
                finally:
                    watchdog.cancel()

            if keep_alive_s > 0:
                gen = self._llama_timer_gen
                timer = threading.Timer(keep_alive_s, self._unload_llama_if_gen, args=(gen,))
                timer.daemon = True
                timer.start()
                self._llama_timer = timer

            return text, f"llama.cpp ({Path(paths['model_path']).name})"

    # --- RapidOCR (ONNX, Tiny CPU) ---
    def _run_rapidocr(
        self,
        image: Image.Image,
        keep_loaded: bool,
        on_progress: Optional[Callable[[str, int], None]] = None,
    ) -> str:
        if on_progress is not None:
            on_progress("Running RapidOCR...", 0)
        try:
            import numpy as np
        except ImportError as exc:
            raise RuntimeError(
                "Missing dependency 'numpy' for RapidOCR.\nRun: pip install rapidocr onnxruntime numpy"
            ) from exc

        with self._lock:
            sig = ("rapidocr", "cpu", "fp32", False)
            if self._loaded_signature == sig and self._loaded_bundle is not None:
                engine_kind, engine = self._loaded_bundle
            else:
                self.unload()
                engine = None
                engine_kind = "rapidocr"
                try:
                    from rapidocr import RapidOCR
                    engine = RapidOCR()
                except ImportError:
                    try:
                        from rapidocr_onnxruntime import RapidOCR as RapidOCRLegacy
                        engine = RapidOCRLegacy()
                        engine_kind = "rapidocr_legacy"
                    except ImportError as exc:
                        raise RuntimeError(
                            "RapidOCR is not installed.\nInstall it with:\n    pip install rapidocr onnxruntime numpy"
                        ) from exc
                if keep_loaded:
                    self._loaded_signature = sig
                    self._loaded_bundle = (engine_kind, engine)

            prep = _prepare_ocr_image(image, min_side=24, max_side=3200)
            arr = np.array(prep)
            # rapidocr_onnxruntime expects BGR or RGB, PIL RGB works well (convert RGB->BGR for legacy)
            if engine_kind == "rapidocr_legacy":
                arr = arr[:, :, ::-1]
                result, _ = engine(arr)
                if not result:
                    return ""
                lines = [str(item[1]) for item in result if len(item) >= 2 and item[1]]
            else:
                result = engine(arr)
                txts = getattr(result, "txts", None)
                if not txts:
                    return ""
                lines = [str(t) for t in txts if t]

            if not keep_loaded:
                self.unload()
            return "\n".join(lines).strip()

    # --- Hugging Face Transformers Open-Weight OCR Models ---
    def _resolve_device_and_dtype(self, torch_mod: Any, req_device: str, req_dtype: str):
        if req_device == "auto":
            device = "cuda" if torch_mod.cuda.is_available() else "cpu"
        elif req_device == "cuda" and not torch_mod.cuda.is_available():
            device = "cpu"
        else:
            device = req_device

        if req_dtype == "bfloat16":
            dtype = torch_mod.bfloat16
        elif req_dtype == "float16":
            dtype = torch_mod.float16
        elif req_dtype == "float32":
            dtype = torch_mod.float32
        else:
            if device == "cuda":
                dtype = torch_mod.bfloat16 if torch_mod.cuda.is_bf16_supported() else torch_mod.float16
            else:
                dtype = torch_mod.float32
        return device, dtype

    def _load_transformers_bundle(self, repo_id: str, backend_kind: str, ocr_cfg: Dict[str, Any]):
        try:
            import torch
            import transformers
        except ImportError as exc:
            raise RuntimeError(
                f"Local VLM '{repo_id}' requires PyTorch and Transformers.\n"
                f"Install with:\n    pip install torch torchvision \"transformers>=5.0.0\" accelerate"
            ) from exc

        req_dev = ocr_cfg.get("device", "auto")
        req_dt = ocr_cfg.get("dtype", "auto")
        trust_rc = bool(ocr_cfg.get("trust_remote_code", False))
        device, dtype = self._resolve_device_and_dtype(torch, req_dev, req_dt)
        sig = (repo_id, device, str(dtype), trust_rc)

        if self._loaded_signature == sig and self._loaded_bundle is not None:
            return self._loaded_bundle, torch

        self.unload()
        log(f"Loading OCR model '{repo_id}' on {device} ({dtype})...")

        try:
            from transformers import AutoProcessor
        except ImportError as exc:
            # transformers' lazy loader masks every root cause behind
            # "Could not import module 'AutoProcessor'". Unwrap the exception chain
            # so the real problem (e.g. torchvision native ops missing, torch/torchvision
            # out of sync) is actually visible in the log and user-facing error.
            root = exc
            for _ in range(5):
                nxt = root.__cause__ or root.__context__
                if nxt is None or nxt is root:
                    break
                root = nxt
            detail = f"{type(root).__name__}: {root}"
            log(f"Transformers import failed for '{repo_id}': {detail}")
            raise RuntimeError(
                f"Failed to initialize the Transformers OCR stack for '{repo_id}'.\n"
                f"Underlying import error: {detail}\n"
                "This usually means the Hugging Face stack is incomplete or broken — e.g. "
                "torch/torchvision native extensions were not bundled (packaged builds need "
                "'--collect-all torch torchvision'), or torch and torchvision are out "
                "of sync.\nFix with:\n    pip install -U torch torchvision "
                "\"transformers>=5.0.0\" accelerate"
            ) from exc

        proc_kwargs: Dict[str, Any] = {}
        if trust_rc:
            proc_kwargs["trust_remote_code"] = True
        processor = AutoProcessor.from_pretrained(repo_id, **proc_kwargs)

        # Pick appropriate model class across Transformers 4.x and 5.x
        model_cls = None
        if backend_kind == "transformers_glm_ocr":
            model_cls = getattr(transformers, "GlmOcrForConditionalGeneration", None)
        elif backend_kind == "transformers_lighton_ocr":
            model_cls = getattr(transformers, "LightOnOcrForConditionalGeneration", None)

        if model_cls is None:
            model_cls = getattr(transformers, "AutoModelForImageTextToText", None)
        if model_cls is None:
            model_cls = getattr(transformers, "AutoModelForVision2Seq", None)
        if model_cls is None:
            raise RuntimeError(
                f"Your installed transformers ({transformers.__version__}) lacks AutoModelForImageTextToText. "
                "Please upgrade: pip install -U \"transformers>=5.0.0\""
            )

        load_kwargs: Dict[str, Any] = {}
        # Transformers 5.x prefers dtype=..., 4.x uses torch_dtype=...
        tf_major = int(str(transformers.__version__).split(".")[0]) if transformers.__version__ else 4
        if tf_major >= 5:
            load_kwargs["dtype"] = dtype
        else:
            load_kwargs["torch_dtype"] = dtype

        if device == "cuda":
            load_kwargs["device_map"] = "auto"
        if trust_rc:
            load_kwargs["trust_remote_code"] = True

        try:
            model = model_cls.from_pretrained(repo_id, **load_kwargs)
        except KeyError as exc:
            raise RuntimeError(
                f"Model '{repo_id}' is not supported by transformers {transformers.__version__} ({exc}).\n"
                "Try upgrading: pip install -U \"transformers>=5.0.0\" accelerate"
            ) from exc
        except ValueError as exc:
            if not trust_rc and "trust_remote_code" in str(exc).lower():
                raise RuntimeError(
                    f"Model '{repo_id}' requires remote code. Enable trust_remote_code only if you trust its repository."
                ) from exc
            else:
                raise

        if device != "cuda":
            model = model.to(device)
        model.eval()

        bundle = ("hf", backend_kind, model, processor, device, dtype)
        if ocr_cfg.get("keep_loaded", True):
            self._loaded_signature = sig
            self._loaded_bundle = bundle
        return bundle, torch

    def _run_transformers_local(
        self,
        image: Image.Image,
        meta: Dict[str, str],
        ocr_cfg: Dict[str, Any],
        on_progress: Optional[Callable[[str, int], None]] = None,
    ) -> Tuple[str, str]:
        is_custom = meta["key"] == "custom_hf"
        repo_id = (ocr_cfg.get("custom_hf_model_id", "") if is_custom else meta["repo_id"]).strip()
        if not repo_id:
            raise ValueError("Custom Hugging Face Model ID is empty in OCR Settings.")

        backend_kind = meta["backend"]
        max_tokens = max(64, int(ocr_cfg.get("max_new_tokens", 2048)))
        prep = _prepare_ocr_image(image, min_side=48, max_side=2048)

        with self._lock:
            if on_progress is not None:
                on_progress(f"Loading {repo_id}...", 0)
            bundle, torch = self._load_transformers_bundle(repo_id, backend_kind, ocr_cfg)
            _, _, model, processor, device, dtype = bundle
            model_device = getattr(model, "device", device)
            model_dtype = getattr(model, "dtype", dtype)
            if on_progress is not None:
                on_progress("Generating text...", 0)
            gen_extra: Dict[str, Any] = {}
            if on_progress is not None:
                gen_extra["streamer"] = _TokenCountStreamer(on_progress)

            with torch.inference_mode():
                if backend_kind == "transformers_got_ocr":
                    inputs = processor(prep, return_tensors="pt")
                    inputs = self._move_inputs(inputs, model_device, model_dtype)
                    gen_ids = model.generate(
                        **inputs,
                        do_sample=False,
                        tokenizer=processor.tokenizer,
                        stop_strings="",
                        max_new_tokens=max_tokens,
                        **gen_extra,
                    )
                    prompt_len = inputs["input_ids"].shape[1]
                    text = processor.decode(gen_ids[0, prompt_len:], skip_special_tokens=True)

                elif backend_kind == "transformers_lighton_ocr":
                    messages = [{"role": "user", "content": [{"type": "image", "image": prep}]}]
                    inputs = self._apply_chat_inputs(processor, messages, prep)
                    inputs = self._move_inputs(inputs, model_device, model_dtype)
                    gen_ids = model.generate(**inputs, max_new_tokens=max_tokens, do_sample=False, **gen_extra)
                    prompt_len = inputs["input_ids"].shape[1]
                    text = processor.decode(gen_ids[0, prompt_len:], skip_special_tokens=True)

                elif backend_kind == "transformers_glm_ocr":
                    prompt_text = meta.get("prompt") or "Text Recognition:"
                    messages = [
                        {
                            "role": "user",
                            "content": [
                                {"type": "image", "image": prep},
                                {"type": "text", "text": prompt_text},
                            ],
                        }
                    ]
                    inputs = self._apply_chat_inputs(processor, messages, prep)
                    inputs.pop("token_type_ids", None)
                    inputs = self._move_inputs(inputs, model_device, model_dtype)
                    gen_ids = model.generate(**inputs, max_new_tokens=max_tokens, do_sample=False, **gen_extra)
                    prompt_len = inputs["input_ids"].shape[1]
                    text = processor.decode(gen_ids[0, prompt_len:], skip_special_tokens=True)

                elif backend_kind == "transformers_granite_docling":
                    prompt_text = meta.get("prompt") or "Convert this page to docling."
                    messages = [
                        {
                            "role": "user",
                            "content": [
                                {"type": "image"},
                                {"type": "text", "text": prompt_text},
                            ],
                        }
                    ]
                    prompt = processor.apply_chat_template(messages, add_generation_prompt=True)
                    inputs = processor(text=prompt, images=[prep], return_tensors="pt")
                    inputs = self._move_inputs(inputs, model_device, model_dtype)
                    gen_ids = model.generate(**inputs, max_new_tokens=max_tokens, do_sample=False, **gen_extra)
                    prompt_len = inputs["input_ids"].shape[1]
                    raw_doc = processor.batch_decode(gen_ids[:, prompt_len:], skip_special_tokens=False)[0]
                    raw_doc = raw_doc.replace("<end_of_utterance>", "").replace("<|end_of_text|>", "").strip()
                    text = _doctags_to_clean_text(raw_doc)

                else:
                    # Generalist VLM (Qwen3-VL-2B-Instruct or Custom HF VLM)
                    if is_custom:
                        prompt_text = (ocr_cfg.get("custom_hf_prompt") or ocr_cfg.get("prompt") or "").strip()
                    else:
                        prompt_text = (ocr_cfg.get("prompt") or meta.get("prompt") or "").strip()
                    if not prompt_text:
                        prompt_text = "Extract all visible text from this image accurately. Output only the extracted text."

                    messages = [
                        {
                            "role": "user",
                            "content": [
                                {"type": "image", "image": prep},
                                {"type": "text", "text": prompt_text},
                            ],
                        }
                    ]
                    inputs = self._apply_chat_inputs(processor, messages, prep)
                    inputs.pop("token_type_ids", None)
                    inputs = self._move_inputs(inputs, model_device, model_dtype)
                    gen_ids = model.generate(**inputs, max_new_tokens=max_tokens, do_sample=False, **gen_extra)
                    prompt_len = inputs["input_ids"].shape[1]
                    text = processor.batch_decode(
                        gen_ids[:, prompt_len:],
                        skip_special_tokens=True,
                        clean_up_tokenization_spaces=False,
                    )[0]

        if not ocr_cfg.get("keep_loaded", True):
            self.unload()

        label = repo_id if is_custom else meta["name"]
        return text.strip(), label

    @staticmethod
    def _apply_chat_inputs(processor: Any, messages: List[Dict[str, Any]], pil_img: Image.Image):
        try:
            return processor.apply_chat_template(
                messages,
                tokenize=True,
                add_generation_prompt=True,
                return_dict=True,
                return_tensors="pt",
            )
        except Exception:
            # Fallback for processors expecting tokenize=False + explicit images=
            clean_msgs = []
            for m in messages:
                new_content = []
                for item in m.get("content", []):
                    if item.get("type") == "image":
                        new_content.append({"type": "image"})
                    else:
                        new_content.append(item)
                clean_msgs.append({"role": m["role"], "content": new_content})
            prompt_str = processor.apply_chat_template(clean_msgs, tokenize=False, add_generation_prompt=True)
            return processor(text=[prompt_str], images=[pil_img], padding=True, return_tensors="pt")

    @staticmethod
    def _move_inputs(inputs: Any, device: Any, dtype: Any) -> Dict[str, Any]:
        moved: Dict[str, Any] = {}
        for k, v in dict(inputs).items():
            if hasattr(v, "is_floating_point") and v.is_floating_point():
                moved[k] = v.to(device=device, dtype=dtype)
            elif hasattr(v, "to"):
                moved[k] = v.to(device=device)
            else:
                moved[k] = v
        return moved

    # --- Remote Endpoint (Zero Extra Dependencies via stdlib urllib) ---
    def _run_remote(
        self,
        image: Image.Image,
        ocr_cfg: Dict[str, Any],
        on_progress: Optional[Callable[[str, int], None]] = None,
    ) -> Tuple[str, str]:
        url = (ocr_cfg.get("remote_url") or "").strip()
        if not url:
            raise ValueError("Remote OCR Endpoint URL is empty in OCR Settings.")

        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("Remote OCR endpoint must be an HTTP or HTTPS URL.")
        host = parsed.hostname.lower()
        try:
            loopback = ipaddress.ip_address(host).is_loopback
        except ValueError:
            loopback = host == "localhost"
        if parsed.scheme == "http" and not loopback and not ocr_cfg.get("allow_insecure_remote", False):
            raise ValueError("Insecure non-local HTTP OCR endpoint blocked. Use HTTPS or explicitly allow insecure HTTP in settings.")

        preset = ocr_cfg.get("remote_preset", "openai_compat")
        api_key = (ocr_cfg.get("remote_api_key") or "").strip()
        model_name = (ocr_cfg.get("remote_model") or "glm-ocr").strip()
        prompt = (ocr_cfg.get("prompt") or "Extract all visible text accurately.").strip()
        timeout_s = max(5, int(ocr_cfg.get("remote_timeout_s", 60)))
        max_tokens = max(64, int(ocr_cfg.get("max_new_tokens", 2048)))

        prep = _prepare_ocr_image(image, min_side=24, max_side=2400)
        buf = io.BytesIO()
        prep.save(buf, format="PNG")
        b64_png = base64.b64encode(buf.getvalue()).decode("ascii")

        if preset == "ollama":
            payload: Dict[str, Any] = {
                "model": model_name,
                "stream": False,
                "messages": [
                    {
                        "role": "user",
                        "content": prompt,
                        "images": [b64_png],
                    }
                ],
            }
        elif preset == "custom_json":
            payload = {
                "model": model_name,
                "prompt": prompt,
                "image_base64": b64_png,
                "mime_type": "image/png",
            }
        else:
            # Standard OpenAI-Compatible /v1/chat/completions (vLLM, Ollama, LM Studio, OpenRouter, llama-server)
            payload = {
                "model": model_name,
                "max_tokens": max_tokens,
                "temperature": 0.0,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:image/png;base64,{b64_png}"},
                            },
                        ],
                    }
                ],
            }

        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        if on_progress is not None:
            on_progress(f"Sending image to {model_name}...", 0)
        try:
            with _open_remote(req, timeout=timeout_s) as resp:
                raw_body = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")[:500]
            except Exception:
                pass
            raise RuntimeError(f"Remote OCR HTTP {exc.code}: {err_body or exc.reason}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Remote OCR connection failed: {exc.reason}") from exc

        try:
            data = json.loads(raw_body)
        except Exception:
            return raw_body.strip(), f"Remote ({model_name})"

        text = self._extract_text_from_remote_json(data)
        return text.strip(), f"Remote ({model_name})"

    @staticmethod
    def _extract_text_from_remote_json(data: Any) -> str:
        if isinstance(data, str):
            return data
        if isinstance(data, dict):
            # OpenAI chat completions
            if "choices" in data and isinstance(data["choices"], list) and data["choices"]:
                choice = data["choices"][0]
                msg = choice.get("message") or {}
                content = msg.get("content", "")
                if isinstance(content, list):
                    return "\n".join(
                        p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text"
                    )
                if isinstance(content, str) and (content or "text" not in choice):
                    return content
                if "text" in choice:
                    return str(choice["text"])
            # Ollama /api/chat
            if "message" in data and isinstance(data["message"], dict) and "content" in data["message"]:
                return str(data["message"]["content"])
            # Generic JSON keys
            for key in ("text", "ocr_text", "result", "output", "response"):
                if key in data and data[key] is not None:
                    return str(data[key])
        return json.dumps(data, indent=2)
