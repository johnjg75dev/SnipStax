# SnipStax (SnipStack OCR)

[![CI Build](https://github.com/johnjg75dev/SnipStax/actions/workflows/ci.yml/badge.svg)](https://github.com/johnjg75dev/SnipStax/actions/workflows/ci.yml)
[![Release Build](https://github.com/johnjg75dev/SnipStax/actions/workflows/release.yml/badge.svg)](https://github.com/johnjg75dev/SnipStax/actions/workflows/release.yml)
[![Latest Release](https://img.shields.io/github/v/release/johnjg75dev/SnipStax?label=Latest%20Release&color=0284c7)](https://github.com/johnjg75dev/SnipStax/releases/latest)
[![Pre-releases](https://img.shields.io/github/v/release/johnjg75dev/SnipStax?include_prereleases&label=Latest%20Pre-release&color=7c3aed)](https://github.com/johnjg75dev/SnipStax/releases)
[![Total Downloads](https://img.shields.io/github/downloads/johnjg75dev/SnipStax/total?label=Downloads&color=16a34a)](https://github.com/johnjg75dev/SnipStax/releases)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11%20x64-0078D4)
[![License](https://img.shields.io/github/license/johnjg75dev/SnipStax)](LICENSE)

**[Latest Stable Release](https://github.com/johnjg75dev/SnipStax/releases/latest)** • **[All Releases & Alpha/Beta Builds](https://github.com/johnjg75dev/SnipStax/releases)** • **[Release Pipeline Runs](https://github.com/johnjg75dev/SnipStax/actions/workflows/release.yml)** • **[CI Preview Builds](https://github.com/johnjg75dev/SnipStax/actions/workflows/ci.yml)**

A lightweight, background Windows system tray screenshot, **virtual paste-stack**, and **open-weight OCR** utility designed for `pythonw.exe`, portable `.exe`, or Windows `.msi` installation.

Capture directly to the clipboard with zero disk writes, queue multiple screenshots onto a smart stack that advances automatically on `Ctrl+V`, rewind pasted captures, or drag-select any screen region for instant local or remote AI OCR.

---

## Features

- **Console-Free Tray Application:** Runs silently via `pythonw.exe`, portable `.exe`, or installed via `.msi` with single-instance protection, dynamic tray stack counter badge, and focus-safe corner toast notifications (`WS_EX_NOACTIVATE`).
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
  - Includes a built-in **Create Desktop Shortcut** button.

---

## Downloads & Release Variants

Download the latest version from **[Releases](https://github.com/johnjg75dev/SnipStax/releases/latest)** *(or view Alpha/Beta builds on **[All Releases](https://github.com/johnjg75dev/SnipStax/releases)**)*. All release packages strip debug symbols (`*.pdb`), C++ headers, and non-runtime files and use maximum compression:

| Variant | Packages Provided | Included OCR Support | Best For |
|---|---|---|---|
| **`core-remote`** | Portable `.exe` + **`.msi` Installer** | **Remote Endpoints only** (Ollama, vLLM, LM Studio, OpenRouter, OpenAI) | Fastest startup, smallest footprint |
| **`rapidocr-cpu`** | Portable `.exe` + **`.msi` Installer** | **Offline RapidOCR (CPU ONNX)** + Remote Endpoints | Best all-around offline CPU OCR (no GPU needed) |
| **`vlm-cpu`** | Ultra-compressed `.7z` + **`.msi` Installer** *(if <2 GiB)* | **PyTorch CPU + All Local VLMs** + RapidOCR + Remote | Local HF OCR models without an NVIDIA GPU |
| **`vlm-cuda-cu128`** | Ultra-compressed `.7z` *(split `.7z.001` if >2 GiB)* | **PyTorch CUDA 12.8 + All Local VLMs** + RapidOCR + Remote | Full NVIDIA GPU acceleration *(extract with 7-Zip)* |

> **Notes:**
> - **`.msi` Installers** install to `C:\Program Files\SnipStack OCR\`, add Start Menu & Desktop shortcuts, and support in-place upgrades.
> - **Local Hugging Face VLM weights** download on first use to `%USERPROFILE%\.cache\huggingface\`.
> - **Checksums:** Every release includes `SHA256SUMS.txt` to verify downloads.

---

## Repository Structure

```text
.
├── .github/
│   └── workflows/
│       ├── ci.yml                # Fast PR/commit compile check & preview EXEs
│       └── release.yml           # Bitwise multi-variant builds, WiX MSI & GitHub Release
├── src/
│   └── main.py                   # Main tray app, snip overlay, virtual stack & OCR engine
├── build_exe.py                  # Interactive local EXE builder with auto-venv management
├── release_manager.py            # Interactive versioning, bitwise tag selector & git release GUI
├── requirements.txt
├── requirements-rapidocr.txt
├── requirements-vlm.txt
├── .gitignore
├── LICENSE
└── README.md
```

---

## Running from Source (`pythonw.exe`)

1. **Install dependencies** (Python 3.10–3.13 recommended):
   ```powershell
   # Core + Remote OCR only:
   pip install -r requirements.txt

   # OR Core + Fast Offline CPU OCR (RapidOCR):
   pip install -r requirements-rapidocr.txt

   # OR Core + Local Hugging Face VLMs:
   pip install -r requirements-vlm.txt
   ```
   *(For NVIDIA GPU acceleration with local VLMs, install the CUDA-enabled PyTorch wheel matching your driver from [pytorch.org](https://pytorch.org/get-started/locally/).)*

2. **Launch silently in the background:**
   ```powershell
   pythonw src\main.py
   ```
3. **Create a Desktop Shortcut:** Right-click the tray icon → **Settings → General & Folders → Create Desktop Shortcut (pythonw)**.

---

## Building Locally & Cutting Releases

### Local Executable Builder
```powershell
python build_exe.py
```
Creates isolated per-tier virtual environments in `.build_venvs/` and outputs compiled binaries to `dist/`.

### Interactive Release & Bitwise Workflow Manager
```powershell
python release_manager.py        # GUI with checkboxes
python release_manager.py --cli  # Terminal mode
```
- **Version Stage Digit:** `0` = Alpha (Pre-release), `1` = Beta (Pre-release), `2` = Release (Stable, default).
- **Bitwise Build Suffix (`-b<mask>`):** Select any subset of the 4 GitHub Actions builds (`0` = none, `1` = `core-remote`, `2` = `rapidocr-cpu`, `4` = `vlm-cpu`, `8` = `vlm-cuda-cu128`, `15` or omitted = all 4 builds).
  - Example: `SnipStax-v1.2.2-b3` builds only `core-remote` + `rapidocr-cpu` (`1 + 2 = 3`).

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

## Configuration, Logs & Troubleshooting

- **Settings File:** `%APPDATA%\SnipStackOCR\settings.json`
- **Log File:** `%LOCALAPPDATA%\SnipStackOCR\app.log` *(check here if running silently via `pythonw.exe` or `.exe`)*
- **Windows Defender False Positives:** Unsigned PyInstaller `--onefile` executables using global keyboard hooks (`pynput`) can occasionally trigger heuristic warnings. Use the `.msi` installer, add a folder exclusion, or run from source.
- **`PrintScreen` Hotkey:** Windows 11 reserves `PrintScreen` for the built-in Snipping Tool by default. Either keep the default `Ctrl+Alt+...` hotkeys or disable *"Use the Print screen key to open screen capture"* in **Windows Settings → Accessibility → Keyboard**.