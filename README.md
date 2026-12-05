# SnipStack OCR

A lightweight, background Windows system tray screenshot, **virtual paste-stack**, and **open-weight OCR** utility built for `pythonw.exe` or standalone `.exe` execution.

Capture directly to the clipboard with zero disk writes, queue multiple screenshots onto a smart stack that advances automatically on `Ctrl+V`, rewind pasted captures, or drag-select any screen region for instant local or remote AI OCR.

> **Platform:** Windows 10 / Windows 11 (x64, Per-Monitor V2 DPI aware)

---

## Features

- **Console-Free Tray Application:** Runs silently via `pythonw.exe` or compiled `.exe` with single-instance protection, dynamic tray stack counter badge, and focus-safe corner toast notifications (`WS_EX_NOACTIVATE`).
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

## Repository Structure

```text
.
├── .github/
│   └── workflows/
│       ├── ci.yml          # Fast PR/commit compile check & core/rapidocr preview EXEs
│       └── release.yml     # Builds all 4 variants & publishes GitHub Release on *-v#.#.# / v#.#.# tags
├── src/
│   └── main.py             # Main tray application, snip overlay, stack manager & OCR engine
├── build_exe.py            # Interactive numbered-menu EXE builder with auto-venv management
├── requirements.txt
├── requirements-rapidocr.txt
├── requirements-vlm.txt
├── .gitignore
├── LICENSE
└── README.md
```

---

## Getting Started

### Option 1: Download a Prebuilt Release (Windows x64)

Grab the build matching your needs from the **[Releases](../../releases)** page:

| Release Asset | Packaging | Included OCR Support | Best For |
|---|---|---|---|
| `...-core-remote-win64.exe` | Single `.exe` (~28–38 MB) | **Remote Endpoints only** (Ollama, vLLM, LM Studio, OpenRouter, OpenAI) | Fastest launch, zero local ML bloat |
| `...-rapidocr-cpu-win64.exe` | Single `.exe` (~125–175 MB) | **Offline RapidOCR (CPU ONNX)** + Remote Endpoints | Best standalone single-file offline OCR |
| `...-vlm-cpu-win64.zip` | Folder + `.exe` | **PyTorch CPU + All Local VLMs** + RapidOCR + Remote | Running HF OCR models without an NVIDIA GPU |
| `...-vlm-cuda-cu128-win64.7z*` | Folder + `.exe` | **PyTorch CUDA 12.8 + All Local VLMs** + RapidOCR + Remote | Full GPU acceleration *(extract `.7z.001` with 7-Zip if split)* |

> **Note:** Local Hugging Face VLM builds download model weights on first use into `%USERPROFILE%\.cache\huggingface\`.

---

### Option 2: Run from Source (`pythonw.exe`)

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

### Option 3: Build Your Own `.exe` Locally

Run the interactive builder from the repository root:

```powershell
python build_exe.py
```

The menu lets you:
1. Choose your OCR tier (`Core + Remote`, `RapidOCR CPU`, `Local VLM CPU`, `Local VLM CUDA`, or `Custom Mix`) with **estimated output sizes and build times**.
2. Toggle `--onefile` vs `--onedir`, customize the `.exe` name/icon, and auto-patch `src/main.py` if needed.
3. Automatically create an isolated per-tier virtual environment under `.build_venvs/` and compile cleanly into `dist/`.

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

## Automated GitHub Releases

Pushing a version tag matching `*-v#.#.#` or `v#.#.#` automatically runs `.github/workflows/release.yml` to build all 4 Windows variations, compute `SHA256SUMS.txt`, and publish a GitHub Release:

```bash
git tag snipstack-v1.0.0
git push origin snipstack-v1.0.0
```

Tags containing `-alpha`, `-beta`, `-rc`, `-dev`, or `-pre` (e.g. `snipstack-v1.0.0-rc1`) are automatically marked as **Pre-release** on GitHub. You can also trigger builds manually from the **Actions** tab via **workflow_dispatch**.

---

## Configuration, Logs & Troubleshooting

- **Settings File:** `%APPDATA%\SnipStackOCR\settings.json`
- **Log File:** `%LOCALAPPDATA%\SnipStackOCR\app.log` *(always inspect this if running via `pythonw.exe` or `.exe`)*
- **Windows Defender False Positives:** Unsigned PyInstaller `--onefile` executables that install global keyboard hooks (`pynput`) can occasionally trigger heuristic warnings in Windows Defender. If quarantined, build from source using `build_exe.py`, use `--onedir`, or add an exclusion for your install folder.
- **`PrintScreen` Hotkey:** Windows 11 reserves `PrintScreen` for the built-in Snipping Tool by default. Either use the default `Ctrl+Alt+...` bindings or disable *"Use the Print screen key to open screen capture"* in **Windows Settings → Accessibility → Keyboard**.