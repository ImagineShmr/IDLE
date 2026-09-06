from __future__ import annotations

import json
import os
import subprocess
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

import psutil

from idle_engine.config import AppTargetConfig
from idle_engine.core.events import EventBus, LaunchProgressEvent
from idle_engine.core.state import AppType

SESSION_FILE = Path.home() / ".idle_session.json"


def _async_maximize_process_windows(pid: int, retries: int = 8, delay: float = 0.25) -> None:
    if os.name != "nt":
        return

    def _worker() -> None:
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.WinDLL("user32", use_last_error=True)
            SW_MAXIMIZE = 3
            WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, ctypes.c_void_p)

            # Collect child PIDs as well (for Electron / multi-process apps)
            pids = {pid}
            try:
                parent = psutil.Process(pid)
                for child in parent.children(recursive=True):
                    pids.add(child.pid)
            except Exception:
                pass

            for _ in range(retries):
                time.sleep(delay)
                found = False

                def enum_cb(hwnd: int, _: Any) -> bool:
                    nonlocal found
                    if user32.IsWindowVisible(hwnd):
                        win_pid = wintypes.DWORD()
                        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(win_pid))
                        if win_pid.value in pids:
                            user32.ShowWindow(hwnd, SW_MAXIMIZE)
                            found = True
                    return True

                cb = WNDENUMPROC(enum_cb)
                user32.EnumWindows(cb, 0)
                if found:
                    break
        except Exception:
            pass

    t = threading.Thread(target=_worker, daemon=True)
    t.start()


class LaunchExecutor:
    def __init__(self, apps: List[AppTargetConfig], event_bus: EventBus) -> None:
        self.apps = apps
        self.event_bus = event_bus
        self._launched_apps: Set[str] = self._load_session_apps()

    def _load_session_apps(self) -> Set[str]:
        if not SESSION_FILE.exists():
            return set()
        try:
            data = json.loads(SESSION_FILE.read_text(encoding="utf-8"))
            if data.get("boot_time") == psutil.boot_time():
                return set(data.get("launched_apps", []))
        except Exception:
            pass
        return set()

    def _save_session_apps(self) -> None:
        try:
            data = {
                "boot_time": psutil.boot_time(),
                "updated_at": time.time(),
                "launched_apps": list(self._launched_apps),
            }
            SESSION_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception:
            pass

    def reset_session(self) -> None:
        self._launched_apps.clear()
        self._save_session_apps()

    def is_launched_in_session(self, app_name: str) -> bool:
        return app_name in self._launched_apps

    def is_process_running(self, process_match: str) -> bool:
        if not process_match:
            return False
        match_lower = process_match.lower().strip()
        if not match_lower.endswith(".exe"):
            match_lower += ".exe"

        for proc in psutil.process_iter(["name", "exe", "cmdline"]):
            try:
                name = (proc.info.get("name") or "").lower()
                if name == match_lower:
                    return True

                exe = proc.info.get("exe") or ""
                if exe and Path(exe).name.lower() == match_lower:
                    return True

                cmdline = proc.info.get("cmdline") or []
                for arg in cmdline:
                    arg_str = str(arg).lower().strip()
                    if arg_str == match_lower or Path(arg_str).name.lower() == match_lower:
                        return True
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return False

    def _get_dynamic_pwa_ids(self) -> Dict[str, str]:
        """Dynamically scans installed Chrome / Edge PWA shortcuts for app IDs."""
        pwa_map: Dict[str, str] = {}
        if os.name != "nt":
            return pwa_map

        app_data = Path(os.environ.get("APPDATA", ""))
        search_dirs = [
            app_data / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Chrome Apps",
            app_data / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Edge Apps",
            app_data / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        ]
        try:
            import win32com.client
            shell = win32com.client.Dispatch("WScript.Shell")
            for d in search_dirs:
                if d.exists():
                    for lnk in d.rglob("*.lnk"):
                        try:
                            sc = shell.CreateShortcut(str(lnk))
                            args = sc.Arguments or ""
                            for part in args.split(" "):
                                if part.startswith("--app-id="):
                                    app_id = part.split("=")[1].strip()
                                    pwa_map[lnk.stem.lower().strip()] = app_id
                        except Exception:
                            pass
        except Exception:
            pass
        return pwa_map

    def _is_pwa_window_open(self, app_name: str, target_url: str = "") -> bool:
        """Checks if a visible desktop window matching the PWA name or URL is open."""
        if os.name != "nt":
            return False

        keywords = set()
        if app_name:
            n_lower = app_name.lower().strip()
            keywords.add(n_lower)
            if "yt " in n_lower:
                keywords.add(n_lower.replace("yt ", "youtube "))
            if "youtube" in n_lower:
                keywords.add("youtube music")
                keywords.add("youtube")

        if target_url:
            clean = target_url.lower().replace("https://", "").replace("http://", "").rstrip("/")
            domain = clean.split("/")[0].replace("www.", "")
            parts = domain.split(".")
            if len(parts) >= 2:
                keywords.add(parts[-2])

        if not keywords:
            return False

        found = False
        try:
            import ctypes
            from ctypes import wintypes
            user32 = ctypes.windll.user32
            WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, ctypes.c_void_p)

            def cb(hwnd, _):
                nonlocal found
                if user32.IsWindowVisible(hwnd):
                    buf = ctypes.create_unicode_buffer(512)
                    length = user32.GetWindowTextW(hwnd, buf, 512)
                    if length > 0:
                        title = buf.value.lower().strip()
                        if title:
                            pid = wintypes.DWORD()
                            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                            try:
                                pname = psutil.Process(pid.value).name().lower()
                                if pname in ("chrome.exe", "msedge.exe", "brave.exe", "firefox.exe", "chrome_proxy.exe"):
                                    if any(kw in title for kw in keywords):
                                        found = True
                                        return False
                            except Exception:
                                pass
                return True

            user32.EnumWindows(WNDENUMPROC(cb), 0)
        except Exception:
            pass
        return found

    def _is_regular_browser_window_open(self, browser_name: str = "chrome") -> bool:
        """Checks if a standard/regular browser window (with tabs/URL bar) is open."""
        if os.name != "nt":
            return False

        found = False
        target_procs = ("chrome.exe",) if "chrome" in browser_name.lower() else ("msedge.exe", "brave.exe")
        try:
            import ctypes
            from ctypes import wintypes
            user32 = ctypes.windll.user32
            WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, ctypes.c_void_p)

            def cb(hwnd, _):
                nonlocal found
                if user32.IsWindowVisible(hwnd):
                    buf = ctypes.create_unicode_buffer(512)
                    length = user32.GetWindowTextW(hwnd, buf, 512)
                    if length > 0:
                        title = buf.value.strip()
                        if title:
                            pid = wintypes.DWORD()
                            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                            try:
                                pname = psutil.Process(pid.value).name().lower()
                                if pname in target_procs:
                                    t_lower = title.lower()
                                    if "chrome" in browser_name.lower():
                                        if t_lower.endswith(" - google chrome") or t_lower == "google chrome":
                                            found = True
                                            return False
                                    elif "edge" in browser_name.lower():
                                        if "microsoft edge" in t_lower:
                                            found = True
                                            return False
                            except Exception:
                                pass
                return True

            user32.EnumWindows(WNDENUMPROC(cb), 0)
        except Exception:
            pass
        return found

    def is_pwa_running(self, target_url: str, app_name: Optional[str] = None) -> bool:
        if not target_url and not app_name:
            return False

        # 1. Check live window titles on desktop
        if self._is_pwa_window_open(app_name or "", target_url or ""):
            return True

        # 2. Check dynamically discovered PWA app IDs from system shortcuts
        pwa_map = self._get_dynamic_pwa_ids()
        target_app_id = None
        if app_name:
            n_clean = app_name.lower().strip()
            target_app_id = pwa_map.get(n_clean)
            if not target_app_id:
                for k, v in pwa_map.items():
                    if k in n_clean or n_clean in k:
                        target_app_id = v
                        break

        target_clean = target_url.lower().replace("https://", "").replace("http://", "").rstrip("/") if target_url else ""

        for proc in psutil.process_iter(["name", "cmdline"]):
            try:
                name = (proc.info.get("name") or "").lower()
                if name in ("chrome.exe", "msedge.exe", "brave.exe", "chrome_proxy.exe"):
                    cmd = proc.info.get("cmdline") or []
                    for arg in cmd:
                        arg_str = str(arg).lower()
                        if target_clean and ("--app=" in arg_str or target_clean in arg_str):
                            return True
                        if target_app_id and (f"--app-id={target_app_id.lower()}" in arg_str or target_app_id.lower() in arg_str):
                            return True
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return False

    def is_app_running(self, app: AppTargetConfig) -> bool:
        if not app.enabled:
            return False

        # 1. Process matching for standalone executables (e.g. Antigravity.exe, Zed.exe, firefox.exe, Discord.exe)
        if app.process_match:
            return self.is_process_running(app.process_match)

        # 2. Browser PWA detection (for Chrome / Edge PWAs with --app=)
        pwa_url = next((str(arg)[6:] for arg in app.args if str(arg).startswith("--app=")), None)
        target_lower = app.target.lower()
        if pwa_url:
            if self.is_pwa_running(pwa_url, app.name):
                return True
            browser_proc = "chrome.exe" if "chrome.exe" in target_lower else ("msedge.exe" if "msedge.exe" in target_lower else None)
            if browser_proc and not self.is_process_running(browser_proc):
                self._launched_apps.discard(app.name)
                self._save_session_apps()
                return False
            return self.is_launched_in_session(app.name)

        # 3. Standalone Browser detection (e.g. Google Chrome, Microsoft Edge)
        if "chrome.exe" in target_lower or "msedge.exe" in target_lower or "brave.exe" in target_lower:
            browser_name = "chrome" if "chrome.exe" in target_lower else ("msedge" if "msedge.exe" in target_lower else "brave")
            browser_proc = f"{browser_name}.exe"
            if not self.is_process_running(browser_proc):
                self._launched_apps.discard(app.name)
                self._save_session_apps()
                return False
            if self._is_regular_browser_window_open(browser_name):
                return True
            return self.is_launched_in_session(app.name)

        # 4. Session tracking fallback
        return self.is_launched_in_session(app.name)

    def launch_app(self, app: AppTargetConfig, force: bool = False) -> tuple[bool, str]:
        if not app.enabled:
            return False, "Disabled"

        if not force and self.is_app_running(app):
            self._launched_apps.add(app.name)
            self._save_session_apps()
            if app.process_match and self.is_process_running(app.process_match):
                return True, "Already running"
            return True, "Already active (session protected)"

        self._launched_apps.discard(app.name)

        if app.app_type == AppType.URL:
            try:
                webbrowser.open(app.target, new=2)
                self._launched_apps.add(app.name)
                self._save_session_apps()
                return True, "Opened URL"
            except Exception as e:
                return False, f"URL Error: {e}"

        if app.app_type == AppType.EXECUTABLE:
            if not os.path.exists(app.target):
                return False, f"Target not found: {app.target}"

            try:
                args = list(app.args)
                target_lower = app.target.lower()

                # Add fullscreen/maximized flags if enabled
                if app.maximize:
                    if "chrome.exe" in target_lower or "msedge.exe" in target_lower:
                        if "--start-maximized" not in args and "--start-fullscreen" not in args:
                            args.append("--start-maximized")
                    elif "firefox.exe" in target_lower:
                        if "-maximized" not in args and "-start-maximized" not in args:
                            args.append("-maximized")

                cmd = [app.target] + args
                cwd = app.working_directory if app.working_directory and os.path.exists(app.working_directory) else None

                proc = None
                if os.name == "nt":
                    startupinfo = None
                    if app.maximize:
                        startupinfo = subprocess.STARTUPINFO()
                        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                        startupinfo.wShowWindow = 3  # SW_MAXIMIZE

                    # 0x01000000 = CREATE_BREAKAWAY_FROM_JOB, ensures closing terminal doesn't kill child processes
                    flags_to_try = [
                        0x01000000 | subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
                        subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
                        0,
                    ]
                    for flags in flags_to_try:
                        try:
                            proc = subprocess.Popen(
                                cmd,
                                cwd=cwd,
                                creationflags=flags,
                                startupinfo=startupinfo,
                                stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,
                                close_fds=True,
                            )
                            break
                        except OSError:
                            continue
                else:
                    proc = subprocess.Popen(
                        cmd,
                        cwd=cwd,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        close_fds=True,
                    )

                if app.maximize and proc and proc.pid:
                    _async_maximize_process_windows(proc.pid)

                self._launched_apps.add(app.name)
                self._save_session_apps()
                return True, "Launched"
            except Exception as e:
                return False, f"Launch Error: {e}"

        if app.app_type == AppType.COMMAND:
            try:
                creation_flags = 0
                if os.name == "nt":
                    creation_flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
                subprocess.Popen(
                    app.target,
                    shell=True,
                    cwd=app.working_directory,
                    creationflags=creation_flags,
                )
                self._launched_apps.add(app.name)
                self._save_session_apps()
                return True, "Executed"
            except Exception as e:
                return False, f"Command Error: {e}"

        return False, "Unknown app type"

    def launch_all(self, force: bool = False) -> List[tuple[str, bool, str]]:
        if force:
            self.reset_session()

        results: List[tuple[str, bool, str]] = []
        enabled_apps = [a for a in self.apps if a.enabled]
        total = len(enabled_apps)

        for idx, app in enumerate(enabled_apps, start=1):
            success, msg = self.launch_app(app, force=force)
            results.append((app.name, success, msg))
            self.event_bus.publish(
                LaunchProgressEvent(
                    app_name=app.name,
                    status=msg,
                    index=idx,
                    total=total,
                    error=None if success else msg,
                )
            )
            if app.delay_ms > 0 and idx < total and msg == "Launched":
                time.sleep(app.delay_ms / 1000.0)

        return results
