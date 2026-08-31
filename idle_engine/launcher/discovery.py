from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from idle_engine.core.state import AppType


@dataclass
class DiscoveredApp:
    name: str
    target: str
    category: str = "Application"
    app_type: AppType = AppType.EXECUTABLE
    args: Optional[List[str]] = None
    working_dir: Optional[str] = None
    source: str = "Start Menu"

    def __post_init__(self):
        if self.args is None:
            self.args = []


def resolve_process_match(target: str, args: Optional[List[str]] = None) -> Optional[str]:
    args = args or []
    target_lower = target.lower()

    # Squirrel updater launchers (e.g. Discord, Slack)
    if target_lower.endswith("update.exe"):
        for i, arg in enumerate(args):
            if arg.lower() == "--processstart" and i + 1 < len(args):
                cand = args[i + 1].strip()
                if cand.lower().endswith(".exe"):
                    return cand
            elif arg.lower().endswith(".exe") and not arg.lower().endswith("update.exe"):
                return Path(arg).name

    if target_lower.endswith(".exe"):
        target_name = Path(target).name
        # Browser PWAs rely on session tracking rather than browser-wide process matching
        if target_name.lower() in ("chrome.exe", "msedge.exe", "brave.exe"):
            return None
        return target_name

    return None


SYSTEM_EXCLUDE_PATHS = [
    "system32", "syswow64", "windows administrative tools", "administrative tools",
    "windows system", "windows accessories", "windows powershell", "ease of access",
    "accessibility", "maintenance", "microsoft office tools", "windows security",
    "windows security service", "windows defender"
]

EXCLUDE_NAME_KEYWORDS = [
    "uninstall", "unins", "remove", "help", "readme", "documentation", "manual",
    "release notes", "module docs", "odbc", "language preference", "configuration",
    "updater", "installer", "setup", "license", "cleanmgr", "dfrgui", "iscsicpl",
    "msconfig", "msinfo", "taskmgr", "narrator", "osk", "psr", "wfs", "regedit",
    "command line client", "command prompt", "powershell", "diagnostics", "stack builder",
    "linguist", "recoverydrive", "character map", "component services", "computer management",
    "about java", "msys2", "nvm", "private browsing", "legion accessory", "python",
    "check for updates", "git cmd", "git gui", "media player legacy", "xampp",
    "odbc data sources", "office language", "system configuration", "system information",
    "steps recorder", "windows fax and scan", "voiceaccess", "configure java"
]


def categorize_app(name: str) -> str:
    n = name.lower()
    if any(k in n for k in ["code", "zed", "antigravity", "studio", "pycharm", "intellij", "netbeans", "bluej", "dbeaver", "pgadmin", "postman", "burp", "git", "scenebuilder", "packet tracer", "docker"]):
        return "Developer / IDE"
    elif any(k in n for k in ["chrome", "firefox", "edge", "brave", "opera", "browser"]):
        return "Web Browser"
    elif any(k in n for k in ["discord", "telegram", "slack", "teams", "whatsapp", "zoom", "chat"]):
        return "Communication"
    elif any(k in n for k in ["ticktick", "notion", "obsidian", "keep", "onenote", "word", "excel", "powerpoint", "outlook", "access", "publisher", "office"]):
        return "Productivity & Office"
    elif any(k in n for k in ["figma", "affinity", "photoshop", "spotify", "music", "steam", "geforce", "vlc"]):
        return "Design & Media"
    return "Application"


class AppScanner:
    def __init__(self) -> None:
        self._shell: Any = None
        self._shell_initialized: bool = False

    def _get_wscript_shell(self) -> Any:
        if not self._shell_initialized:
            self._shell_initialized = True
            try:
                import win32com.client
                self._shell = win32com.client.Dispatch("WScript.Shell")
            except Exception:
                self._shell = None
        return self._shell

    def _resolve_shortcut(self, lnk_path: Path) -> tuple[Optional[str], List[str], Optional[str]]:
        shell: Any = self._get_wscript_shell()
        if shell is None:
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
        seen_targets = set()

        # 1. Scan Start Menu Shortcuts
        dirs = [
            Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
            Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        ]

        for d in dirs:
            if not d.exists():
                continue
            for lnk in d.rglob("*.lnk"):
                rel_path = str(lnk.relative_to(d)).lower()
                name = lnk.stem
                name_lower = name.lower()

                # Exclude Windows system and administrative folders
                if any(sys_dir in rel_path for sys_dir in SYSTEM_EXCLUDE_PATHS):
                    continue

                # Exclude internal utilities and background services
                if any(kw in name_lower for kw in EXCLUDE_NAME_KEYWORDS):
                    continue

                target, args, cwd = self._resolve_shortcut(lnk)
                if not target or not target.lower().endswith(".exe") or not os.path.exists(target):
                    continue

                target_lower = target.lower()
                # Exclude Windows system32/syswow64 executables
                if any(sys_path in target_lower for sys_path in ["\\windows\\system32\\", "\\windows\\syswow64\\"]):
                    continue

                # Prevent duplicate shortcuts pointing to identical binaries
                if target_lower in seen_targets:
                    continue

                norm_name = name.strip()
                seen_targets.add(target_lower)
                discovered[norm_name] = DiscoveredApp(
                    name=norm_name,
                    target=target,
                    category=categorize_app(norm_name),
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
                    if any(kw in app_name.lower() for kw in EXCLUDE_NAME_KEYWORDS):
                        continue

                    exe_candidates = []
                    for exe in p.rglob("*.exe"):
                        if not any(skip in exe.name.lower() for skip in ["unins", "update", "crash", "helper", "elevate", "installer", "python"]):
                            exe_candidates.append(exe)

                    if exe_candidates:
                        best_exe = exe_candidates[0]
                        for cand in exe_candidates:
                            if cand.stem.lower() == app_name.lower():
                                best_exe = cand
                                break

                        t_lower = str(best_exe).lower()
                        if t_lower not in seen_targets and app_name not in discovered:
                            seen_targets.add(t_lower)
                            discovered[app_name] = DiscoveredApp(
                                name=app_name,
                                target=str(best_exe),
                                category=categorize_app(app_name),
                                app_type=AppType.EXECUTABLE,
                                args=[],
                                working_dir=str(best_exe.parent),
                                source="User Programs",
                            )

        # 3. Known Popular Developer Tools & Apps fallback
        known_tools = [
            ("Antigravity", os.path.expandvars(r"%LOCALAPPDATA%\Programs\Antigravity\Antigravity.exe")),
            ("Zed", os.path.expandvars(r"%LOCALAPPDATA%\Programs\Zed\Zed.exe")),
            ("VS Code", os.path.expandvars(r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe")),
            ("Cursor", os.path.expandvars(r"%LOCALAPPDATA%\Programs\cursor\Cursor.exe")),
            ("Firefox", os.path.expandvars(r"%ProgramFiles%\Mozilla Firefox\firefox.exe")),
            ("Google Chrome", os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe")),
            ("Microsoft Edge", os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe")),
            ("Discord", os.path.expandvars(r"%LOCALAPPDATA%\Discord\app-1.0.9253\Discord.exe")),
            ("Slack", os.path.expandvars(r"%LOCALAPPDATA%\slack\slack.exe")),
            ("Spotify", os.path.expandvars(r"%APPDATA%\Spotify\Spotify.exe")),
            ("Notion", os.path.expandvars(r"%LOCALAPPDATA%\Programs\Notion\Notion.exe")),
            ("Obsidian", os.path.expandvars(r"%LOCALAPPDATA%\Obsidian\Obsidian.exe")),
            ("Android Studio", os.path.expandvars(r"%ProgramFiles%\Android\Android Studio\bin\studio64.exe")),
            ("Docker Desktop", os.path.expandvars(r"%ProgramFiles%\Docker\Docker\Docker Desktop.exe")),
            ("Postman", os.path.expandvars(r"%LOCALAPPDATA%\Postman\Postman.exe")),
        ]

        for name, path in known_tools:
            if os.path.exists(path):
                t_lower = path.lower()
                if t_lower not in seen_targets and name not in discovered:
                    seen_targets.add(t_lower)
                    discovered[name] = DiscoveredApp(
                        name=name,
                        target=path,
                        category=categorize_app(name),
                        app_type=AppType.EXECUTABLE,
                        args=[],
                        working_dir=str(Path(path).parent),
                        source="Detected App",
                    )

        # Sort by Category, then Name
        return sorted(list(discovered.values()), key=lambda a: (a.category, a.name.lower()))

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
