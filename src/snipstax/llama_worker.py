"""Isolated entry point for llama.cpp's native, version-specific DLL ABI."""
from __future__ import annotations

import json
import sys
from pathlib import Path

# Also works when invoked as a source-tree script instead of an installed module.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _emit(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload) + "\n")
    sys.stdout.flush()


def serve() -> int:
    """Persistent stdin/stdout JSONL worker loop keeping model weights loaded across requests."""
    from PIL import Image
    from snipstax.llama_native import LlamaVisionSession

    session = None
    session_sig = None
    try:
        for raw_line in sys.stdin:
            line = raw_line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except Exception as exc:
                _emit({"event": "error", "error": f"Invalid JSON request: {exc}"})
                continue

            if req.get("cmd") == "quit":
                break

            try:
                sig = (
                    str(req["dll_dir"]),
                    str(req["model_path"]),
                    str(req["projector_path"]),
                    int(req.get("gpu_layers", 0)),
                    int(req.get("context_size", 8192)),
                )
                if session is None or session_sig != sig:
                    if session is not None:
                        session.close()
                        session = None
                    _emit({"event": "status", "status": "Loading llama.cpp model & projector..."})
                    session = LlamaVisionSession(*sig)
                    session_sig = sig
                _emit({"event": "status", "status": "Evaluating image & generating text..."})
                with Image.open(req["image_path"]) as image:
                    text = session.infer(
                        image=image,
                        prompt=str(req.get("prompt", "")),
                        max_tokens=int(req.get("max_tokens", 2048)),
                        on_token=lambda n: _emit({"event": "token", "tokens": n}),
                    )
                _emit({"event": "done", "text": text})
            except Exception as exc:
                _emit({"event": "error", "error": f"{type(exc).__name__}: {exc}"})
    finally:
        if session is not None:
            session.close()
    return 0


def main(request_path: str, response_path: str) -> int:
    if request_path == "--serve":
        return serve()
    try:
        from PIL import Image
        from snipstax.llama_native import run_ocr
        request = json.loads(Path(request_path).read_text(encoding="utf-8"))
        with Image.open(request.pop("image_path")) as image:
            text = run_ocr(image=image, **request)
        result = {"text": text}
        code = 0
    except Exception as exc:
        result = {"error": f"{type(exc).__name__}: {exc}"}
        code = 1
    Path(response_path).write_text(json.dumps(result), encoding="utf-8")
    return code


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "--serve":
        sys.exit(serve())
    sys.exit(main(sys.argv[1], sys.argv[2]))
