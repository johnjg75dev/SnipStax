"""SnipStax application paths and data-directory side effects.

Extracted verbatim from src/snipstax/main.py section 2 (original lines
75-80). Importing this module creates %LOCALAPPDATA%\\SnipStax and the
settings parent directory at import time, exactly as the original
monolith did."""

from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "SnipStax"
APP_DATA_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "SnipStax"
APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
LOG_PATH = APP_DATA_DIR / "app.log"
CONFIG_PATH = Path(os.environ.get("APPDATA") or APP_DATA_DIR) / "SnipStax" / "settings.json"
CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
