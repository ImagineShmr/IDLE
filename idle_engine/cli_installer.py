from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import List, Tuple


CLI_START_MARKER = "# <IDLE_CLI_INTEGRATION_START>"
CLI_END_MARKER = "# <IDLE_CLI_INTEGRATION_END>"


def get_idle_root() -> Path:
    return Path(__file__).resolve().parent.parent


def get_bin_dir() -> Path:
    bin_dir = get_idle_root() / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    return bin_dir


def get_powershell_profile_paths() -> List[Path]:
    user_profile = Path(os.environ.get("USERPROFILE", str(Path.home())))
    docs_folders = [
        user_profile / "Documents",
        user_profile / "OneDrive" / "Documents",
    ]

    try:
        my_docs = Path(os.environ.get("MYDOCUMENTS", ""))
        if my_docs.exists() and my_docs not in docs_folders:
            docs_folders.append(my_docs)
    except Exception:
        pass

    profile_paths: List[Path] = []
    for doc in docs_folders:
        for ps_dir in ["WindowsPowerShell", "PowerShell"]:
            profile_paths.append(doc / ps_dir / "Microsoft.PowerShell_profile.ps1")

    return profile_paths


def generate_cmd_script(idle_root: Path) -> str:
    return f"""@echo off
setlocal
set "IDLE_ROOT={idle_root}"
cd /d "%IDLE_ROOT%"
if "%~1"=="" (
    "%IDLE_ROOT%\\.venv\\Scripts\\python.exe" -m idle_engine.main --hud
) else (
    "%IDLE_ROOT%\\.venv\\Scripts\\python.exe" -m idle_engine.main %*
)
"""


def generate_bash_script(idle_root: Path) -> str:
    idle_posix = str(idle_root).replace("\\", "/")
    return f"""#!/usr/bin/env bash
IDLE_ROOT="{idle_posix}"
cd "$IDLE_ROOT" || exit 1
if [ $# -eq 0 ]; then
    "$IDLE_ROOT/.venv/Scripts/python.exe" -m idle_engine.main --hud
else
    "$IDLE_ROOT/.venv/Scripts/python.exe" -m idle_engine.main "$@"
fi
"""


def generate_ps_profile_block(idle_root: Path) -> str:
    bat_path = idle_root / "start_idle.bat"
    py_path = idle_root / ".venv" / "Scripts" / "python.exe"
    return f"""{CLI_START_MARKER}
# I.D.L.E. - Intelligent Digital Launch Engine CLI Integration
function idle {{
    if ($args.Count -eq 0) {{
        & "{bat_path}"
    }} else {{
        & "{py_path}" -m idle_engine.main @args
    }}
}}
function start-idle {{
    if ($args.Count -eq 0) {{
        & "{bat_path}"
    }} else {{
        & "{py_path}" -m idle_engine.main @args
    }}
}}
function idlex {{
    if ($args.Count -eq 0) {{
        & "{bat_path}"
    }} else {{
        & "{py_path}" -m idle_engine.main @args
    }}
}}
function idle-engine {{
    if ($args.Count -eq 0) {{
        & "{bat_path}"
    }} else {{
        & "{py_path}" -m idle_engine.main @args
    }}
}}
{CLI_END_MARKER}
"""


def install_cli_tools() -> Tuple[bool, List[str]]:
    actions: List[str] = []
    idle_root = get_idle_root()
    bin_dir = get_bin_dir()

    cmd_content = generate_cmd_script(idle_root)
    bash_content = generate_bash_script(idle_root)

    # 1. Create scripts in bin_dir
    command_names = ["idle", "start-idle", "idlex", "idle-engine"]
    for cmd_name in command_names:
        cmd_file = bin_dir / f"{cmd_name}.cmd"
        cmd_file.write_text(cmd_content, encoding="utf-8")
        
        bat_file = bin_dir / f"{cmd_name}.bat"
        bat_file.write_text(cmd_content, encoding="utf-8")

        sh_file = bin_dir / cmd_name
        sh_file.write_text(bash_content, encoding="utf-8")

    actions.append(f"Created command wrappers in {bin_dir} ({', '.join(command_names)})")

    # 2. Copy wrappers to user's AppData/Local/agy/bin if it exists (top priority in PATH)
    agy_bin = Path(os.environ.get("LOCALAPPDATA", "")) / "agy" / "bin"
    if agy_bin.exists():
        for cmd_name in command_names:
            shutil.copy2(bin_dir / f"{cmd_name}.cmd", agy_bin / f"{cmd_name}.cmd")
            shutil.copy2(bin_dir / f"{cmd_name}.bat", agy_bin / f"{cmd_name}.bat")
            shutil.copy2(bin_dir / cmd_name, agy_bin / cmd_name)
        actions.append(f"Copied CLI commands directly to {agy_bin}")

    # 3. Add bin_dir to User PATH
    try:
        ps_add_path = (
            f"$bin = '{bin_dir}'; "
            f"$old = [Environment]::GetEnvironmentVariable('Path', 'User'); "
            f"if ($old -notlike \"*$bin*\") {{ "
            f"    [Environment]::SetEnvironmentVariable('Path', \"$bin;$old\", 'User'); "
            f"}}"
        )
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_add_path],
            check=True,
            capture_output=True,
        )
        actions.append(f"Added {bin_dir} to User PATH")
    except Exception as e:
        actions.append(f"Note on User PATH update: {e}")

    # 4. Configure PowerShell profiles
    ps_block = generate_ps_profile_block(idle_root)
    profile_paths = get_powershell_profile_paths()
    configured_profiles = 0

    for prof in profile_paths:
        try:
            prof.parent.mkdir(parents=True, exist_ok=True)
            existing = ""
            if prof.exists():
                existing = prof.read_text(encoding="utf-8")

            if CLI_START_MARKER in existing:
                start_idx = existing.find(CLI_START_MARKER)
                end_idx = existing.find(CLI_END_MARKER) + len(CLI_END_MARKER)
                new_content = existing[:start_idx].rstrip() + "\n\n" + ps_block + "\n" + existing[end_idx:].lstrip()
            else:
                new_content = existing.rstrip() + "\n\n" + ps_block if existing else ps_block

            prof.write_text(new_content.strip() + "\n", encoding="utf-8")
            configured_profiles += 1
        except Exception:
            continue

    actions.append(f"Configured PowerShell profiles in {configured_profiles} locations")
    return True, actions


def uninstall_cli_tools() -> Tuple[bool, List[str]]:
    actions: List[str] = []
    bin_dir = get_bin_dir()
    command_names = ["idle", "start-idle", "idlex", "idle-engine"]

    # 1. Remove from bin_dir
    for cmd_name in command_names:
        for ext in [".cmd", ".bat", ""]:
            target = bin_dir / f"{cmd_name}{ext}"
            if target.exists():
                try:
                    target.unlink()
                except Exception:
                    pass

    # 2. Remove from agy_bin
    agy_bin = Path(os.environ.get("LOCALAPPDATA", "")) / "agy" / "bin"
    if agy_bin.exists():
        for cmd_name in command_names:
            for ext in [".cmd", ".bat", ""]:
                target = agy_bin / f"{cmd_name}{ext}"
                if target.exists():
                    try:
                        target.unlink()
                    except Exception:
                        pass

    # 3. Clean User PATH
    try:
        ps_clean_path = (
            f"$bin = '{bin_dir}'; "
            f"$old = [Environment]::GetEnvironmentVariable('Path', 'User'); "
            f"$parts = $old -split ';' | Where-Object {{ $_ -and $_ -ne $bin }}; "
            f"[Environment]::SetEnvironmentVariable('Path', ($parts -join ';'), 'User')"
        )
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_clean_path],
            check=True,
            capture_output=True,
        )
        actions.append("Removed bin directory from User PATH")
    except Exception as e:
        actions.append(f"Note on PATH clean: {e}")

    # 4. Remove from PowerShell profiles
    profile_paths = get_powershell_profile_paths()
    for prof in profile_paths:
        if prof.exists():
            try:
                content = prof.read_text(encoding="utf-8")
                if CLI_START_MARKER in content:
                    start_idx = content.find(CLI_START_MARKER)
                    end_idx = content.find(CLI_END_MARKER) + len(CLI_END_MARKER)
                    cleaned = content[:start_idx].rstrip() + "\n" + content[end_idx:].lstrip()
                    prof.write_text(cleaned.strip() + "\n", encoding="utf-8")
            except Exception:
                pass

    actions.append("Removed PowerShell profile function aliases")
    return True, actions


def is_cli_installed() -> bool:
    bin_dir = get_bin_dir()
    return (bin_dir / "idle.cmd").exists() and (bin_dir / "start-idle.cmd").exists()
