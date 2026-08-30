from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional
import winreg

from idle_engine.core.state import AppType


@dataclass
class DiscoveredApp:
    name: str
    target: str
    app_type: AppType = AppType.EXECUTABLE
    args: List[str] = None
    working_dir: Optional[str] = None
    source: str = "Start Menu"

    def __post_init__(self):
        if self.args is None:
            self.args = []


class AppScanner:
    def __init__(self) -> None:
        self._shell = None

    def _get_wscript_shell(self):
        if self._shell is None:
            try:
                import win32com.client
                self._shell = win32com.client.Dispatch("WScript.Shell")
            except Exception:
                self._shell = False
        return self._shell

    def _resolve_shortcut(self, lnk_path: Path) -> tuple[Optional[str], List[str], Optional[str]]:
        shell = self._get_wscript_shell()
        if not shell:
            return None, [], None
        try:
            sc = shell.CreateShortcut(str(lnk_path))
            target = sc.TargetPath
            args_str = sc.Arguments or ""
            args = [a.strip() for a in args_str.split(" ") if a.strip()]
            cwd = sc.WorkingDirectory or None
            return target, args, cwd
        except Exception:
            return None, [], None

    def scan_installed_apps(self) -> List[DiscoveredApp]:
        discovered: Dict[str, DiscoveredApp] = {}

        # 1. Scan Start Menu Shortcuts
        dirs = [
            Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
            Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        ]

        for d in dirs:
            if not d.exists():
                continue
            for lnk in d.rglob("*.lnk"):
                name = lnk.stem
                if any(skip in name.lower() for skip in ["uninstall", "remove", "help", "readme", "documentation", "manual", "release notes"]):
                    continue

                target, args, cwd = self._resolve_shortcut(lnk)
                if target and target.lower().endswith(".exe") and os.path.exists(target):
                    norm_name = name.strip()
                    if norm_name not in discovered:
                        discovered[norm_name] = DiscoveredApp(
                            name=norm_name,
                            target=target,
                            app_type=AppType.EXECUTABLE,
                            args=args,
                            working_dir=cwd,
                            source="Start Menu",
                        )

        # 2. Scan LocalAppData Programs directory
        local_programs = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs"
        if local_programs.exists():
            for p in local_programs.iterdir():
                if p.is_dir():
                    app_name = p.name
                    # Find main executable in app folder
                    exe_candidates = []
                    for exe in p.rglob("*.exe"):
                        if not any(skip in exe.name.lower() for skip in ["unins", "update", "crash", "helper", "elevate", "installer"]):
                            exe_candidates.append(exe)

                    if exe_candidates:
                        # Prefer exe whose name matches folder name
                        best_exe = exe_candidates[0]
                        for cand in exe_candidates:
                            if cand.stem.lower() == app_name.lower():
                                best_exe = cand
                                break

                        if app_name not in discovered:
                            discovered[app_name] = DiscoveredApp(
                                name=app_name,
                                target=str(best_exe),
                                app_type=AppType.EXECUTABLE,
                                args=[],
                                working_dir=str(best_exe.parent),
                                source="User Programs",
                            )

        # 3. Known Popular Developer Tools & Productivity Apps
        known_tools = [
            ("Antigravity", os.path.expandvars(r"%LOCALAPPDATA%\Programs\Antigravity\Antigravity.exe")),
            ("Zed", os.path.expandvars(r"%LOCALAPPDATA%\Programs\Zed\bin\Zed.exe")),
            ("VS Code", os.path.expandvars(r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe")),
            ("Cursor", os.path.expandvars(r"%LOCALAPPDATA%\Programs\cursor\Cursor.exe")),
            ("Firefox", os.path.expandvars(r"%ProgramFiles%\Mozilla Firefox\firefox.exe")),
            ("Google Chrome", os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe")),
            ("Microsoft Edge", os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe")),
            ("Discord", os.path.expandvars(r"%LOCALAPPDATA%\Discord\Update.exe")),
            ("Slack", os.path.expandvars(r"%LOCALAPPDATA%\slack\slack.exe")),
            ("Spotify", os.path.expandvars(r"%APPDATA%\Spotify\Spotify.exe")),
            ("Notion", os.path.expandvars(r"%LOCALAPPDATA%\Programs\Notion\Notion.exe")),
            ("Obsidian", os.path.expandvars(r"%LOCALAPPDATA%\Obsidian\Obsidian.exe")),
            ("Android Studio", os.path.expandvars(r"%ProgramFiles%\Android\Android Studio\bin\studio64.exe")),
            ("Docker Desktop", os.path.expandvars(r"%ProgramFiles%\Docker\Docker\Docker Desktop.exe")),
            ("Postman", os.path.expandvars(r"%LOCALAPPDATA%\Postman\Postman.exe")),
        ]

        for name, path in known_tools:
            if os.path.exists(path) and name not in discovered:
                discovered[name] = DiscoveredApp(
                    name=name,
                    target=path,
                    app_type=AppType.EXECUTABLE,
                    args=[],
                    working_dir=str(Path(path).parent),
                    source="Detected App",
                )

        # Sort alphabetically by name
        return sorted(list(discovered.values()), key=lambda a: a.name.lower())

    def find_app_by_name(self, query: str) -> Optional[DiscoveredApp]:
        q_lower = query.lower().strip()
        all_apps = self.scan_installed_apps()

        # 1. Exact match
        for app in all_apps:
            if app.name.lower() == q_lower:
                return app

        # 2. Starts with query
        for app in all_apps:
            if app.name.lower().startswith(q_lower):
                return app

        # 3. Contains query
        for app in all_apps:
            if q_lower in app.name.lower():
                return app

        return None
