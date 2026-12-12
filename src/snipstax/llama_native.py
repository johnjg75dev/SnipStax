"""Direct llama.cpp v1.1.1 C ABI bindings for multimodal OCR.

Native calls run in a disposable worker process: an incompatible DLL or native
crash must not take down the tray application. Keep these declarations in sync
with the v1.1.1 llama.h and mtmd.h headers; these structs are passed by value.
"""
from __future__ import annotations

import ctypes as C
import os
from pathlib import Path
from typing import Callable, Optional

P = C.c_void_p
I = C.c_int32
U = C.c_uint32
B = C.c_bool
S = C.c_size_t
F = C.c_float

class ModelParams(C.Structure):
    _fields_ = [("devices", P), ("tensor_buft_overrides", P), ("n_gpu_layers", I),
                ("split_mode", I), ("load_mode", I), ("lazy_mode", I), ("main_gpu", I),
                ("tensor_split", P), ("progress_callback", P), ("progress_callback_user_data", P),
                ("kv_overrides", P), ("vocab_only", B), ("check_tensors", B),
                ("use_extra_bufts", B), ("no_host", B), ("no_alloc", B), ("load_mtp", B)]

class ContextParams(C.Structure):
    _fields_ = [(name, U) for name in ("n_ctx", "n_batch", "n_ubatch", "n_seq_max", "n_rs_seq", "n_outputs_max", "n_outputs_max_per_seq")] + [
        (name, I) for name in ("n_threads", "n_threads_batch", "ctx_type", "rope_scaling_type", "pooling_type", "attention_type", "flash_attn_type")] + [
        (name, F) for name in ("rope_freq_base", "rope_freq_scale", "yarn_ext_factor", "yarn_attn_factor", "yarn_beta_fast", "yarn_beta_slow")] + [
        ("yarn_orig_ctx", U), ("cb_eval", P), ("cb_eval_user_data", P), ("type_k", I), ("type_v", I),
        ("moe_cache_size", S), ("moe_cache_cpu_share", F), ("abort_callback", P), ("abort_callback_data", P),
        ("embeddings", B), ("offload_kqv", B), ("no_perf", B), ("op_offload", B), ("swa_full", B), ("kv_unified", B),
        ("samplers", P), ("n_samplers", S), ("ctx_other", P)]

class MtmdParams(C.Structure):
    _fields_ = [("use_gpu", B), ("device", P), ("print_timings", B), ("n_threads", I),
                ("image_marker", C.c_char_p), ("media_marker", C.c_char_p), ("flash_attn_type", I),
                ("warmup", B), ("image_min_tokens", I), ("image_max_tokens", I), ("cb_eval", P),
                ("cb_eval_user_data", P), ("batch_max_tokens", I), ("progress_callback", P), ("progress_callback_user_data", P)]

class InputText(C.Structure):
    _fields_ = [("text", C.c_char_p), ("text_len", S), ("add_special", B), ("parse_special", B)]

class ChatMessage(C.Structure):
    _fields_ = [("role", C.c_char_p), ("content", C.c_char_p)]

class Batch(C.Structure):
    _fields_ = [("n_tokens", I), ("token", P), ("embd", P), ("pos", P), ("n_seq_id", P), ("seq_id", P), ("logits", P)]


def _bind(lib, name, result, args):
    try:
        fn = getattr(lib, name)
    except AttributeError as exc:
        raise RuntimeError(f"Incompatible llama.cpp DLL: missing export {name}. Use the v1.1.1 DLLs from the same build.") from exc
    fn.restype, fn.argtypes = result, args
    return fn


class LlamaVisionSession:
    """Keeps llama.cpp DLLs, model weights, and vision projector loaded across OCR calls."""

    def __init__(self, dll_dir: str, model_path: str, projector_path: str,
                 gpu_layers: int = 0, context_size: int = 8192):
        if os.name != "nt" or C.sizeof(P) != 8:
            raise RuntimeError("llama.cpp DLL OCR requires 64-bit Windows.")
        directory = Path(dll_dir).expanduser().resolve()
        model_file = Path(model_path).expanduser().resolve()
        projector = Path(projector_path).expanduser().resolve()
        for path, label in ((directory / "llama.dll", "llama.dll"), (directory / "mtmd.dll", "mtmd.dll"),
                            (directory / "ggml.dll", "ggml.dll"), (model_file, "model GGUF"), (projector, "projector GGUF")):
            if not path.is_file():
                raise ValueError(f"Missing {label}: {path}")
        if model_file.suffix.lower() != ".gguf" or projector.suffix.lower() != ".gguf":
            raise ValueError("Model and projector must both be .gguf files.")

        self.gpu_layers = int(gpu_layers)
        self.context_size = max(1024, int(context_size))
        self._dll_dir_handle = os.add_dll_directory(str(directory))
        self._closed = False
        self._model = None
        self._mt = None
        self._backend_inited = False
        try:
            ggml = C.CDLL(str(directory / "ggml.dll"))
            llama = C.CDLL(str(directory / "llama.dll"))
            mtmd = C.CDLL(str(directory / "mtmd.dll"))
        except OSError as exc:
            self._dll_dir_handle.close()
            raise RuntimeError(f"Could not load llama.cpp DLLs or their dependencies: {exc}") from exc

        _bind(llama, "llama_version", C.c_char_p, [])()
        backend_load = _bind(ggml, "ggml_backend_load_all_from_path", None, [C.c_char_p])
        backend_init = _bind(llama, "llama_backend_init", None, [])
        self._backend_free = _bind(llama, "llama_backend_free", None, [])
        model_defaults = _bind(llama, "llama_model_default_params", ModelParams, [])
        self._ctx_defaults = _bind(llama, "llama_context_default_params", ContextParams, [])
        mt_defaults = _bind(mtmd, "mtmd_context_params_default", MtmdParams, [])
        model_load = _bind(llama, "llama_model_load_from_file", P, [C.c_char_p, ModelParams])
        self._model_free = _bind(llama, "llama_model_free", None, [P])
        self._ctx_init = _bind(llama, "llama_init_from_model", P, [P, ContextParams])
        self._ctx_free = _bind(llama, "llama_free", None, [P])
        mt_init = _bind(mtmd, "mtmd_init_from_file", P, [C.c_char_p, P, MtmdParams])
        self._mt_free = _bind(mtmd, "mtmd_free", None, [P])
        vision = _bind(mtmd, "mtmd_support_vision", B, [P])
        self._bitmap_init = _bind(mtmd, "mtmd_bitmap_init", P, [U, U, P])
        self._bitmap_free = _bind(mtmd, "mtmd_bitmap_free", None, [P])
        self._chunks_init = _bind(mtmd, "mtmd_input_chunks_init", P, [])
        self._chunks_free = _bind(mtmd, "mtmd_input_chunks_free", None, [P])
        self._tokenize = _bind(mtmd, "mtmd_tokenize", I, [P, P, C.POINTER(InputText), C.POINTER(P), S])
        self._marker = _bind(mtmd, "mtmd_default_marker", C.c_char_p, [])
        self._evaluate = _bind(mtmd, "mtmd_helper_eval_chunks", I, [P, P, P, I, I, I, B, C.POINTER(I)])
        self._template_get = _bind(llama, "llama_model_chat_template", C.c_char_p, [P, C.c_char_p])
        self._chat = _bind(llama, "llama_chat_apply_template", I, [C.c_char_p, C.POINTER(ChatMessage), S, B, P, I])
        self._vocab_get = _bind(llama, "llama_model_get_vocab", P, [P])
        self._eog = _bind(llama, "llama_vocab_is_eog", B, [P, I])
        self._sampler_init = _bind(llama, "llama_sampler_init_greedy", P, [])
        self._sampler_free = _bind(llama, "llama_sampler_free", None, [P])
        self._sample = _bind(llama, "llama_sampler_sample", I, [P, P, I])
        self._piece = _bind(llama, "llama_token_to_piece", I, [P, I, P, I, I, B])
        self._batch_one = _bind(llama, "llama_batch_get_one", Batch, [C.POINTER(I), I])
        self._decode = _bind(llama, "llama_decode", I, [P, Batch])

        backend_load(os.fsencode(directory))
        backend_init()
        self._backend_inited = True
        try:
            mp = model_defaults()
            mp.n_gpu_layers = self.gpu_layers
            self._model = model_load(str(model_file).encode("utf-8"), mp)
            if not self._model:
                raise RuntimeError("llama.cpp could not load the model GGUF.")
            mtp = mt_defaults()
            mtp.use_gpu = self.gpu_layers != 0
            self._mt = mt_init(str(projector).encode("utf-8"), self._model, mtp)
            if not self._mt or not vision(self._mt):
                raise RuntimeError("Could not load a compatible vision projector GGUF.")
            self._vocab = self._vocab_get(self._model)
            self._tmpl = self._template_get(self._model, None)
            if not self._tmpl:
                raise RuntimeError("The GGUF model has no chat template; use a vision-instruct model with a supported template.")
        except Exception:
            self.close()
            raise

    def infer(self, image, prompt: str, max_tokens: int,
              on_token: Optional[Callable[[int], None]] = None) -> str:
        if self._closed:
            raise RuntimeError("LlamaVisionSession is closed.")
        ctx = bitmap = chunks = sampler = None
        try:
            cp = self._ctx_defaults()
            cp.n_ctx = self.context_size
            ctx = self._ctx_init(self._model, cp)
            if not ctx:
                raise RuntimeError("llama.cpp could not create a model context.")
            rgb = image.convert("RGB")
            pixels = C.create_string_buffer(rgb.tobytes())
            bitmap = self._bitmap_init(rgb.width, rgb.height, pixels)
            chunks = self._chunks_init()
            if not bitmap or not chunks:
                raise RuntimeError("Could not allocate image inputs.")
            message = ChatMessage(b"user", (self._marker().decode("utf-8") + "\n" + prompt).encode("utf-8"))
            capacity = max(4096, len(message.content) * 4)
            buf = C.create_string_buffer(capacity)
            n = self._chat(self._tmpl, C.byref(message), 1, True, buf, capacity)
            if n < 0:
                raise RuntimeError("The model chat template is not supported by llama.cpp.")
            if n >= capacity:
                capacity = n + 1
                buf = C.create_string_buffer(capacity)
                n = self._chat(self._tmpl, C.byref(message), 1, True, buf, capacity)
                if n < 0 or n >= capacity:
                    raise RuntimeError("Could not format the model chat template.")
            text = bytes(buf.raw[:n])
            text_input = InputText(text, len(text), True, True)
            images = (P * 1)(bitmap)
            if self._tokenize(self._mt, chunks, C.byref(text_input), images, 1):
                raise RuntimeError("llama.cpp failed to tokenize the image and prompt.")
            n_past = I(0)
            if self._evaluate(self._mt, ctx, chunks, 0, 0, cp.n_batch, True, C.byref(n_past)):
                raise RuntimeError("llama.cpp failed to evaluate the image; check model/projector compatibility and context size.")
            sampler = self._sampler_init()
            if not self._vocab or not sampler:
                raise RuntimeError("Could not initialize llama.cpp sampler.")
            output = bytearray()
            token_limit = max(1, min(int(max_tokens), 8192))
            for index in range(token_limit):
                token = self._sample(sampler, ctx, -1)
                if self._eog(self._vocab, token):
                    break
                buffer = C.create_string_buffer(256)
                length = self._piece(self._vocab, token, buffer, len(buffer), 0, False)
                if length < 0:
                    buffer = C.create_string_buffer(-length)
                    length = self._piece(self._vocab, token, buffer, len(buffer), 0, False)
                if length < 0:
                    raise RuntimeError("Could not decode an output token.")
                output.extend(buffer.raw[:length])
                if on_token is not None:
                    on_token(index + 1)
                if index + 1 == token_limit:
                    break
                t = I(token)
                if self._decode(ctx, self._batch_one(C.byref(t), 1)):
                    raise RuntimeError("llama.cpp generation failed (context may be full).")
            return output.decode("utf-8", errors="replace").strip()
        finally:
            if sampler:
                self._sampler_free(sampler)
            if chunks:
                self._chunks_free(chunks)
            if bitmap:
                self._bitmap_free(bitmap)
            if ctx:
                self._ctx_free(ctx)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            if self._mt:
                self._mt_free(self._mt)
        finally:
            self._mt = None
            try:
                if self._model:
                    self._model_free(self._model)
            finally:
                self._model = None
                if self._backend_inited:
                    try:
                        self._backend_free()
                    finally:
                        self._backend_inited = False
                try:
                    self._dll_dir_handle.close()
                except Exception:
                    pass


def run_ocr(dll_dir: str, model_path: str, projector_path: str, image, prompt: str,
            max_tokens: int, gpu_layers: int = 0, context_size: int = 8192,
            on_token: Optional[Callable[[int], None]] = None) -> str:
    session = LlamaVisionSession(dll_dir, model_path, projector_path, gpu_layers, context_size)
    try:
        return session.infer(image, prompt, max_tokens, on_token=on_token)
    finally:
        session.close()
