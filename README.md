# SnipStax

[![PyPI version](https://img.shields.io/pypi/v/snipstax?label=PyPI&color=3775A9)](https://pypi.org/project/snipstax/)
[![Python Versions](https://img.shields.io/pypi/pyversions/snipstax)](https://pypi.org/project/snipstax/)
[![CI Build](https://github.com/johnjg75dev/SnipStax/actions/workflows/ci.yml/badge.svg)](https://github.com/johnjg75dev/SnipStax/actions/workflows/ci.yml)
[![Release Build](https://github.com/johnjg75dev/SnipStax/actions/workflows/release.yml/badge.svg)](https://github.com/johnjg75dev/SnipStax/actions/workflows/release.yml)
[![Latest Release](https://img.shields.io/github/v/release/johnjg75dev/SnipStax?label=GitHub%20Release&color=0284c7)](https://github.com/johnjg75dev/SnipStax/releases/latest)
[![Pre-releases](https://img.shields.io/github/v/release/johnjg75dev/SnipStax?include_prereleases&label=Pre-release&color=7c3aed)](https://github.com/johnjg75dev/SnipStax/releases)
[![GitHub Downloads](https://img.shields.io/github/downloads/johnjg75dev/SnipStax/total?label=GitHub%20Downloads&color=16a34a)](https://github.com/johnjg75dev/SnipStax/releases)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11%20x64-0078D4)
[![License](https://img.shields.io/github/license/johnjg75dev/SnipStax)](https://github.com/johnjg75dev/SnipStax/blob/main/LICENSE)

**[PyPI Project](https://pypi.org/project/snipstax/)** • **[Latest Stable Release](https://github.com/johnjg75dev/SnipStax/releases/latest)** • **[All Releases & Alpha/Beta Builds](https://github.com/johnjg75dev/SnipStax/releases)** • **[Release Pipeline Runs](https://github.com/johnjg75dev/SnipStax/actions/workflows/release.yml)** • **[CI Preview Builds](https://github.com/johnjg75dev/SnipStax/actions/workflows/ci.yml)**

A lightweight, background Windows system tray screenshot, **virtual paste-stack**, and **open-weight OCR** utility—installable directly from **PyPI** (`pip install snipstax`) or via standalone Windows `.msi` / `.exe` packages.

Capture directly to the clipboard with zero disk writes, queue multiple screenshots onto a smart stack that advances automatically on `Ctrl+V`, rewind pasted captures, or drag-select any screen region for instant local or remote AI OCR.

---

## Quick Start (Install via PyPI)

Requires **Windows 10 / 11** and **Python 3.10–3.13**:

```powershell
# 1. Core Tray App + Remote OCR Endpoints (smallest install):
pip install snipstax

# 2. OR Core + Fast Offline CPU OCR (RapidOCR ONNX, no GPU needed):
pip install "snipstax[rapidocr]"

# 3. OR Core + Local Open-Weight Hugging Face OCR VLMs:
pip install "snipstax[vlm]"
```
*(Optional: For NVIDIA GPU acceleration with `snipstax[vlm]`, install the CUDA-enabled PyTorch wheel matching your driver from [pytorch.org](https://pytorch.org/get-started/locally/). Or use `pipx install "snipstax[rapidocr]"` to isolate it globally.)*

### Launching
```powershell
snipstax             # Launches silently in the system tray (no console window)
snipstax-console     # Launches with a console window attached for debugging
pythonw -m snipstax  # Module invocation
```
To create a Windows Desktop shortcut: right-click the tray icon → **Settings → Capture → Create desktop shortcut**.

---

## Standalone Windows Downloads (No Python Required)

Download prebuilt binaries from **[GitHub Releases](https://github.com/johnjg75dev/SnipStax/releases/latest)** *(or view Alpha/Beta builds on **[All Releases](https://github.com/johnjg75dev/SnipStax/releases)**)*. All release packages strip debug symbols (`*.pdb`), C++ headers, and non-runtime files and use maximum compression:

| Variant | Packages Provided | Included OCR Support | Best For |
|---|---|---|---|
| **`core-remote`** | Portable `.exe` + **`.msi` Installer** | **Remote Endpoints only** (Ollama, vLLM, LM Studio, OpenRouter, OpenAI) | Fastest startup, smallest footprint |
| **`rapidocr-cpu`** | Portable `.exe` + **`.msi` Installer** | **Offline RapidOCR (CPU ONNX)** + Remote Endpoints | Best standalone offline CPU OCR (no GPU needed) |
| **`vlm-cpu`** | Ultra-compressed `.7z` + **`.msi` Installer** *(if <2 GiB)* | **PyTorch CPU + All Local VLMs** + RapidOCR + Remote | Local HF OCR models without an NVIDIA GPU |
| **`vlm-cuda-cu128`** | Ultra-compressed `.7z` *(split `.7z.001` if >2 GiB)* | **PyTorch CUDA 12.8 + All Local VLMs** + RapidOCR + Remote | Full NVIDIA GPU acceleration *(extract with 7-Zip)* |

> **Notes:**
> - **`.msi` Installers** install to `C:\Program Files\SnipStax\`, add Start Menu & Desktop shortcuts, and support in-place upgrades.
> - **Local Hugging Face VLM weights** download on first use to `%USERPROFILE%\.cache\huggingface\`.
> - **Checksums:** Every release includes `SHA256SUMS.txt` to verify downloads.

---

## Features

- **Console-Free Tray Application:** Runs silently via `snipstax`, `pythonw -m snipstax`, portable `.exe`, or `.msi` with single-instance protection, dynamic tray stack counter badge, and focus-safe corner toast notifications (`WS_EX_NOACTIVATE`).
- **Direct-to-Clipboard Captures (No Disk Write):**
  - **Fullscreen:** Capture the monitor under your cursor, primary monitor, or full virtual multi-monitor desktop straight to `CF_DIB`.
  - **Active Application Window:** Captures clean DWM visible window bounds (without invisible Windows drop-shadow margins).
  - **Drag Region Overlay:** Windows 11 Snipping Tool–style multi-monitor overlay with dimmed backdrop, live pixel dimensions, floating mode HUD (`1`–`4`), and optional post-drag action bar.
- **Virtual Screenshot Stack & Rewind:**
  - Queue multiple Fullscreen, Window, or Region captures onto a stack (**LIFO** or **FIFO**).
  - Automatically detects `Ctrl+V` / `Shift+Insert`, waits cleanly for the target app to finish reading, pops the pasted image, and loads the next screenshot onto the clipboard until the stack reaches `0`.
  - Uses Windows `GetClipboardSequenceNumber()` so normal `Ctrl+C` / `Ctrl+V` text workflows won't accidentally pop your queued screenshots.
  - Optionally saves every shot in the session into a timestamped `Session_YYYY-MM-DD_HH-MM-SS` folder until the stack hits `0`.
  - **Rewind** popped screenshots back onto the stack/clipboard by hotkey, tray menu (`1`, `2`, `3`, `5`, `All`), or via the built-in **Stack & Session Viewer** with thumbnails.
- **Drag-to-OCR (6 Open-Weight Local Tiers + Custom HF + Remote APIs):**
  - Supports CPU-instant ONNX OCR (`RapidOCR`), compact document/math VLMs (`Granite-Docling 258M`, `GOT-OCR 2.0`, `GLM-OCR 0.9B`, `LightOnOCR-2 1B`), generalist multilingual VLMs (`Qwen3-VL 2B`), any **Custom Hugging Face Repo ID**, and **Remote Endpoints** (Ollama, vLLM, LM Studio, OpenRouter, OpenAI, or custom JSON HTTP).
  - Editable OCR Result popup with preview thumbnail, `.txt` export, clipboard sync, and one-click **Re-run with another model** on the same snip.
- **Live Settings & Hotkey Recorder:**
  - Configure folders, formats (`PNG`/`JPEG`), stack order, paste delay, OCR models, and bind custom hotkeys with a point-and-press recorder.

---

## Default Hotkeys

All shortcuts are customizable in **Tray Icon → Settings → Keyboard shortcuts** (or cleared if unused).

| Action | Default Hotkey |
|---|---|
| Fullscreen → Clipboard *(RAM only)* | `Ctrl + Alt + 1` |
| Fullscreen → Virtual Stack | `Ctrl + Alt + Shift + 1` |
| Active App Window → Clipboard *(RAM only)* | `Ctrl + Alt + 2` |
| Active App Window → Virtual Stack | `Ctrl + Alt + Shift + 2` |
| Drag Region → Clipboard *(RAM only)* | `Ctrl + Alt + 3` |
| Drag Region → Virtual Stack | `Ctrl + Alt + Shift + 3` |
| Drag Region → Save Folder | `Ctrl + Alt + 4` |
| Drag Region → Snip Action Menu | `Ctrl + Alt + S` |
| Drag Region → OCR | `Ctrl + Alt + O` |
| Drag Region → Marker Editor | `Ctrl + Alt + E` |
| Open Clipboard History | `Ctrl + Alt + H` |
| Rewind Stack *(configured N spots)* | `Ctrl + Alt + Z` |
| Pop / Advance Stack Manually | `Ctrl + Alt + X` |

### Inside the Drag-Region Overlay
- **Switch modes on the fly:** Press `1` (Clipboard), `2` (+Stack), `3` (Save Folder), `4` (OCR), or click the top-center floating HUD.
- **Cancel:** Press `Esc` or **Right-Click**.
- **Confirm selection (when action bar is visible):** Press `Enter` or click **Copy / +Stack / Save / OCR**. Choose **Edit…** to mark up the selection first.

### Mark up a region capture

Press **Ctrl+Alt+E** or choose **Tray → Edit Region Capture**, then drag a region.
The editor offers one freehand marker with color and size choices, plus Undo and
Clear. Choose **Copy to clipboard**, **Add to stack**, **Save to folder**, or
**Run OCR**, then select **Apply & continue**. **Use original** continues without
marks; **Cancel** discards the capture. The original captured pixels are not
modified until you apply the marks, and output retains the capture's full resolution.

You can also choose **Edit…** in the region action bar (Ctrl+Alt+S). To open the
editor automatically for every region capture, enable **Settings → Capture →
Open the marker editor after every region capture**. This overrides the action
bar until it is disabled; direct captures are otherwise unchanged.

---

## How the Virtual Stack Works

1. Capture multiple screenshots using any **`... -> Stack`** hotkey (`Fullscreen`, `Active Window`, or `Drag Region`).
2. If **Save stack screenshots into a timestamped Session folder** is enabled, every shot is saved to:
   ```text
   <Base Save Folder>\Session_YYYY-MM-DD_HH-MM-SS\
   ```
3. The next screenshot in the stack (**top** in `LIFO`, **front** in `FIFO`) is automatically placed on your Windows clipboard.
4. Paste normally with `Ctrl+V` (or `Shift+Insert`). After a brief configurable delay (`250 ms` default), the pasted item moves to **Pasted History** and the next screenshot is loaded onto the clipboard.
5. When the stack reaches `0`, the clipboard is optionally cleared (and the next stack capture begins a fresh session).
6. **Need to re-paste something?** Press `Ctrl+Alt+Z` (or use **Tray → Rewind** / **View Stack & History...**) to push popped items back onto the active stack and clipboard.
7. **Copied normal text mid-session?** Because the stack tracks `GetClipboardSequenceNumber()`, pasting unrelated copied text will **not** pop your stack. Use **Tray → Restore Current Top to Clipboard** when you're ready to resume pasting screenshots.

### Optional mixed text and image stack

In **Settings → Virtual Stack**, enable **Allow both text and images in the stack**. The existing stack stays image-only by default. Once enabled:

- Copy text in any application, then choose **Tray → Add Clipboard Text to Stack**.
  You can assign an optional hotkey for that action in **Settings → Keyboard shortcuts**.
- In the OCR result window, edit the recognized text if desired and choose
  **Add Text to Stack**. If OCR result windows are disabled, use the clipboard
  action instead.
- Images and text share the same FIFO/LIFO order, paste delay, manual advance,
  rewind, and clipboard ownership checks. The viewer shows a text preview.

When session autosaving is enabled, text items are saved as **plaintext UTF-8
`.txt` files** alongside images; **Save Session Now** also writes text to disk.
Turn off stack session autosaving if sensitive text should stay in memory and on
the clipboard. Disabling mixed mode prevents new text items but does not discard
text already in the current session.

### Clipboard text history

Clipboard history is **off by default**. Enable **Settings → Clipboard History →
Record clipboard text history**, set the maximum number of items (1–5,000), and
use **Ctrl+Alt+H** to open the picker. The shortcut can be changed in the Hotkeys
tab. Double-click an entry or press Enter to restore the previously focused window
and paste with Ctrl+V; use Previous/Next for older entries. Pin or move entries
into named folders, filter pins by folder, and unpin or delete them from the picker.
Recent unpinned copies remain visible under the selected folder's pins.

Pins count toward the maximum and are never automatically evicted: the oldest
unpinned entry is removed first. If all available slots are pinned, new copies
are not saved until a pin is removed or the limit is raised. Reducing the limit
below the number of pins is rejected. Disabling recording stops collecting new
items but leaves the picker available to manage or clear existing history.

**Privacy:** text history and pins are saved as plaintext in
`%LOCALAPPDATA%\SnipStax\clipboard-history.json`, including text placed on the
clipboard by SnipStax. Passwords, tokens, and other sensitive copied text may be
recorded. Use **Clear all** in the picker to remove stored entries; disabling the
feature does not erase them. Only Unicode text is captured. Windows may coalesce
very rapid clipboard changes or deny access while another application holds the
clipboard, so individual copies cannot be guaranteed. Pasting requires the original
window to remain available, accept Ctrl+V, and allow Windows input injection;
if focus cannot be restored, SnipStax refuses to paste into a different window.

---

## Supported Open-Weight OCR Models & Endpoints

Configure your backend in **Settings → OCR & models**:

| Tier / Model | Approx. Size | Hardware | Best For |
|---|---|---|---|
| **RapidOCR (PP-OCR ONNX)** | ~18 MB | CPU (<0.3s, Zero VRAM) | Clean UI text, code, quick everyday snippets |
| **`ibm-granite/granite-docling-258M`** | ~0.55 GB | CPU or 2 GB VRAM | Compact document layouts, tables, equations, code |
| **`stepfun-ai/GOT-OCR-2.0-hf`** | ~1.2 GB | 2–4 GB VRAM / CPU | Dense multi-line text, math formulas, documents |
| **`zai-org/GLM-OCR`** | ~1.8 GB | 4 GB VRAM | SOTA compact 0.9B OCR (tables, formulas, mixed layouts) |
| **`lightonai/LightOnOCR-2-1B`** | ~2.0 GB | 4–6 GB VRAM | Fast end-to-end Markdown & LaTeX transcription |
| **`Qwen/Qwen3-VL-2B-Instruct`** | ~4.5 GB | 6–8 GB VRAM | 32+ languages, blurry/tilted/noisy screenshots |
| **Custom Hugging Face Repo** | Varies | Varies | Any HF VLM (e.g., `PaddlePaddle/PaddleOCR-VL-1.6`, `Qwen/Qwen2.5-VL-3B-Instruct`) |
| **Remote Endpoint** | 0 MB local | Server / API | **OpenAI-compatible** (`/v1/chat/completions`), **Ollama** (`/api/chat`), **vLLM**, **LM Studio**, **OpenRouter**, or custom JSON |

---

## Repository Structure

```text
.
├── .github/
│   └── workflows/
│       ├── ci.yml                # Fast PR/commit compile check & preview EXEs
│       └── release.yml           # Bitwise multi-variant builds, WiX MSI & GitHub Release
├── src/
│   └── snipstax/
│       ├── __init__.py           # Package version (__version__)
│       ├── __main__.py           # Module entry point (pythonw -m snipstax)
│       ├── main.py               # Composition root & entry point (main())
│       ├── paths.py              # App paths & data-directory creation side effects
│       ├── logutil.py            # pythonw stdio redirect, logging, DPI awareness, message box
│       ├── deps.py               # Dependency guard (re-exports mss/PIL/pystray/pynput)
│       ├── appicon.py            # App icon loader + Tk window icon helper
│       ├── win32.py              # Win32 ctypes wrappers (clipboard, windows, cursor)
│       ├── shortcut.py           # Desktop shortcut creation (frozen-EXE aware)
│       ├── config.py             # Settings, hotkey definitions & OCR model registry
│       ├── hotkeys.py            # Hotkey parsing & global input listener (pynput)
│       ├── capture.py            # Screen capture engine (mss)
│       ├── stack.py              # Virtual stack engine (LIFO/FIFO, rewind, clipboard sync)
│       ├── ocr.py                # OCR engine (RapidOCR, local VLMs, remote endpoints)
│       ├── toast.py              # Non-activating toast notifications
│       ├── overlay.py            # Drag-to-snip multi-monitor overlay
│       ├── dialogs.py            # OCR result viewer & stack/session viewer windows
│       ├── settings_ui.py        # Tabbed settings window
│       ├── assets/layers.ico     # Bundled application icon (tray, windows, shortcut, EXE)
│       ├── tray_icon.py          # Dynamic tray icon renderer
│       └── app.py                # SnipStaxApp controller (tray, hotkeys & dispatch)
├── pyproject.toml                # PEP 621 / PEP 639 package config & gui-scripts entry points
├── requirements.txt
├── requirements-rapidocr.txt
├── requirements-vlm.txt
├── .gitignore
├── LICENSE
└── README.md
```

---

## Development, Local Builds & Cutting Releases

### Develop from Source
```powershell
git clone https://github.com/johnjg75dev/SnipStax.git
cd SnipStax
pip install -e ".[rapidocr]"
snipstax
```

---

## Configuration, Logs & Troubleshooting

- **Settings File:** `%APPDATA%\SnipStax\settings.json`
- **Log File:** `%LOCALAPPDATA%\SnipStax\app.log` *(check here if running silently via `snipstax`, `pythonw.exe`, or `.exe`)*
- **Windows Defender False Positives:** Unsigned PyInstaller `--onefile` executables using global keyboard hooks (`pynput`) can occasionally trigger heuristic warnings. Use `pip install snipstax`, the `.msi` installer, or add a folder exclusion.
- **`PrintScreen` Hotkey:** Windows 11 reserves `PrintScreen` for the built-in Snipping Tool by default. Either keep the default `Ctrl+Alt+...` hotkeys or disable *"Use the Print screen key to open screen capture"* in **Windows Settings → Accessibility → Keyboard**.
### Tests and privacy

On Windows, create a virtual environment, run `python -m pip install -e ".[test]"`,
then run `python -m pytest tests -v`. The core suite does not download OCR models
or require CUDA; graphical tests may skip when a desktop is unavailable. CI also
smoke-tests the packaged executables. Optional OCR backends require their respective
extras and a Windows desktop for manual end-to-end testing.

Remote OCR sends the captured image and prompt to the configured endpoint. Use
HTTPS for non-local servers; insecure non-local HTTP requires an explicit opt-in
and exposes both images and API keys to the network. Redirects are not followed.
API keys saved on Windows are encrypted with DPAPI for the current Windows user;
this does not protect them from other software running as that user. Existing
plaintext keys are migrated the next time settings are saved. Corrupt settings are
backed up as `settings.json.corrupt` before defaults are used; check the log for
load errors. Model repositories can execute code if remote code is explicitly
trusted, so enable that option only for repositories you trust.

### llama.cpp GGUF OCR (Windows x64)

In **Settings → OCR & models**, select **llama.cpp GGUF**. Choose the folder containing matching `llama.dll`, `mtmd.dll`,
`ggml.dll`, and their dependent/backend DLLs, plus a multimodal vision-instruct
GGUF model and its matching `mmproj` GGUF. A text-only GGUF cannot process images.
The Output section controls the OCR prompt and token limit; set GPU layers to `0` for
CPU or `-1` to offload all layers using a compatible GPU build. Context size must
be large enough for image tokens and the generated response.

The direct C ABI bindings target **llama.cpp v1.1.1** exclusively; DLLs from
other versions or mixed builds are not supported. For a source build, use that
exact tag and build shared libraries with `LLAMA_BUILD_MTMD=ON` and
`LLAMA_BUILD_IS_DEV=OFF`, retaining all dependent DLLs in the same folder. Only
use libraries and models from sources you trust: loading DLLs executes native
code. The model's embedded chat template must be supported by llama.cpp's C chat
template function. The native work runs in a separate process and reloads the
model for each request; no server executable is required. Temporary image and
request files are removed after processing, and requests time out after ten
minutes. This integration has not been validated with every vision architecture
or GPU build.

For an opt-in native integration check, set `SNIPSTAX_LLAMA_DLL_DIR`,
`SNIPSTAX_LLAMA_MODEL`, and `SNIPSTAX_LLAMA_MMPROJ` to those paths before
running `python -m pytest tests/test_llama_cpp.py -v` on Windows. Without all
three paths, the real-inference test is skipped.
