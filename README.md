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
To create a Windows Desktop shortcut: right-click the tray icon → **Settings → General & Folders → Create Desktop Shortcut**.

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

All shortcuts are customizable in **Tray Icon → Settings → Hotkeys** (or cleared if unused).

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
| Rewind Stack *(configured N spots)* | `Ctrl + Alt + Z` |
| Pop / Advance Stack Manually | `Ctrl + Alt + X` |

### Inside the Drag-Region Overlay
- **Switch modes on the fly:** Press `1` (Clipboard), `2` (+Stack), `3` (Save Folder), `4` (OCR), or click the top-center floating HUD.
- **Cancel:** Press `Esc` or **Right-Click**.
- **Confirm selection (when action bar is visible):** Press `Enter` or click **Copy / +Stack / Save / OCR**.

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

---

## Supported Open-Weight OCR Models & Endpoints

Configure your backend in **Settings → OCR & Open-Weight Models**:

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