"""Desktop shortcut creation (updated for pip installs).

Extracted verbatim from src/snipstax/main.py section 5 (original lines
531-533 and 535-593). Keeps the frozen-EXE marker
`getattr(sys, "frozen", False)` and the __package__ usage."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from snipstax.paths import APP_NAME
# ==============================================================================
# 5. DESKTOP SHORTCUT CREATION (updated for pip installs)
# ==============================================================================

def create_desktop_shortcut() -> Path:
    """Create a Windows desktop .lnk shortcut pointing to EXE, pip gui-script, or pythonw."""
    pip_exe = Path(sys.executable).with_name("snipstax.exe")
    if getattr(sys, "frozen", False):
        target_exe = sys.executable
        args_str = ""
        work_dir = str(Path(sys.executable).parent)
    elif pip_exe.exists() and "site-packages" in str(Path(__file__).resolve()):
        target_exe = str(pip_exe)
        args_str = ""
        work_dir = str(Path.home())
    else:
        py_exe = Path(sys.executable)
        pythonw_exe = py_exe.with_name("pythonw.exe")
        target_exe = str(pythonw_exe if pythonw_exe.exists() else py_exe)
        if __package__:
            args_str = f"-m {__package__}"
            work_dir = str(Path.home())
        else:
            script_path = Path(__file__).resolve().with_name("main.py")
            args_str = f'"{script_path}"'
            work_dir = str(script_path.parent)

    desktop_dir = Path(os.environ.get("USERPROFILE") or Path.home()) / "Desktop"
    # Check OneDrive Desktop if standard Desktop doesn't exist
    if not desktop_dir.exists():
        onedrive_desktop = Path(os.environ.get("USERPROFILE") or Path.home()) / "OneDrive" / "Desktop"
        if onedrive_desktop.exists():
            desktop_dir = onedrive_desktop

    shortcut_path = desktop_dir / f"{APP_NAME}.lnk"

    icon_loc_line = ""
    if not getattr(sys, "frozen", False):
        icon_src = Path(__file__).resolve().parent / "assets" / "layers.ico"
        if icon_src.exists():
            il = str(icon_src).replace("'", "''")
            icon_loc_line = f"$Shortcut.IconLocation = '{il},0'; "

    # Escape single quotes for PowerShell
    sp = str(shortcut_path).replace("'", "''")
    te = target_exe.replace("'", "''")
    ar = args_str.replace("'", "''")
    wd = work_dir.replace("'", "''")

    ps_cmd = (
        "$WshShell = New-Object -comObject WScript.Shell; "
        f"$Shortcut = $WshShell.CreateShortcut('{sp}'); "
        f"$Shortcut.TargetPath = '{te}'; "
        f"$Shortcut.Arguments = '{ar}'; "
        f"$Shortcut.WorkingDirectory = '{wd}'; "
        f"$Shortcut.Description = '{APP_NAME} - Background Screenshot, Stack & OCR'; "
        + icon_loc_line +
        "$Shortcut.Save()"
    )

    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    res = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_cmd],
        capture_output=True,
        text=True,
        startupinfo=startupinfo,
        timeout=15,
    )
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or "PowerShell failed to create shortcut.")
    return shortcut_path
