"""Isolated entry point for llama.cpp's native, version-specific DLL ABI."""
from __future__ import annotations

import json
import sys
from pathlib import Path

# Also works when invoked as a source-tree script instead of an installed module.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main(request_path: str, response_path: str) -> int:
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
    sys.exit(main(sys.argv[1], sys.argv[2]))
