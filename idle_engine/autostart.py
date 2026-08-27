from __future__ import annotations

import os
import subprocess
from pathlib import Path


def get_startup_dir() -> Path:
    appdata = os.environ.get("APPDATA", "")
    if not appdata:
        appdata = str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def get_shortcut_path() -> Path:
    return get_startup_dir() / "IDLE.lnk"


def is_autostart_enabled() -> bool:
    return get_shortcut_path().exists()


def enable_autostart(target_script: str | None = None) -> bool:
    startup_dir = get_startup_dir()
    startup_dir.mkdir(parents=True, exist_ok=True)
    shortcut = get_shortcut_path()

    script_path = target_script or str(Path.cwd() / "start_idle.bat")
    working_dir = str(Path(script_path).parent)

    ps_cmd = (
        f"$ws = New-Object -ComObject WScript.Shell; "
        f"$s = $ws.CreateShortcut('{shortcut}'); "
        f"$s.TargetPath = '{script_path}'; "
        f"$s.WorkingDirectory = '{working_dir}'; "
        f"$s.Description = 'Intelligent Digital Launch Engine'; "
        f"$s.Save()"
    )

    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            check=True,
            capture_output=True,
        )
        return shortcut.exists()
    except Exception:
        return False


def disable_autostart() -> bool:
    shortcut = get_shortcut_path()
    if shortcut.exists():
        try:
            shortcut.unlink()
            return True
        except Exception:
            return False
    return True
