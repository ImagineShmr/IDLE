from __future__ import annotations

import os
import shutil
import winreg
from typing import List, Optional

from idle_engine.config import AppTargetConfig
from idle_engine.core.state import AppType


class AppRegistry:
    def __init__(self, apps: List[AppTargetConfig]) -> None:
        self.apps = apps

    def resolve_missing_paths(self) -> None:
        for app in self.apps:
            if app.app_type == AppType.EXECUTABLE and not os.path.exists(app.target):
                resolved = self._find_executable(app.name, app.target)
                if resolved:
                    app.target = resolved

    def _find_executable(self, name: str, fallback_path: str) -> Optional[str]:
        direct = shutil.which(fallback_path) or shutil.which(name)
        if direct and os.path.exists(direct):
            return direct

        reg_path = self._query_registry_app_paths(name)
        if reg_path and os.path.exists(reg_path):
            return reg_path

        local_app = os.environ.get("LOCALAPPDATA", "")
        prog_files = os.environ.get("ProgramFiles", r"C:\Program Files")
        prog_files_x86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")

        candidate_dirs = [
            os.path.join(local_app, "Programs"),
            prog_files,
            prog_files_x86,
        ]

        for base_dir in candidate_dirs:
            if not os.path.exists(base_dir):
                continue
            for root, dirs, files in os.walk(base_dir):
                for file in files:
                    if file.lower() == f"{name.lower()}.exe" or file.lower() == os.path.basename(fallback_path).lower():
                        return os.path.join(root, file)
                if root.count(os.sep) - base_dir.count(os.sep) >= 2:
                    dirs.clear()
        return None

    def _query_registry_app_paths(self, name: str) -> Optional[str]:
        keys = [
            (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\App Paths"),
            (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\App Paths"),
        ]
        subkeys_to_try = [name, f"{name}.exe"]
        for root_key, key_path in keys:
            for sub in subkeys_to_try:
                try:
                    with winreg.OpenKey(root_key, f"{key_path}\\{sub}") as k:
                        val, _ = winreg.QueryValueEx(k, "")
                        clean = val.strip('"')
                        if os.path.exists(clean):
                            return clean
                except OSError:
                    continue
        return None
