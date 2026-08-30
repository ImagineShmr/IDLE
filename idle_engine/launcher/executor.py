from __future__ import annotations

import json
import os
import subprocess
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any, List, Optional, Set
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

    def launch_app(self, app: AppTargetConfig, force: bool = False) -> tuple[bool, str]:
        if not app.enabled:
            return False, "Disabled"

        # 1. Real-time process liveness check:
        if app.process_match:
            running = self.is_process_running(app.process_match)
            if running:
                if not force:
                    self._launched_apps.add(app.name)
                    self._save_session_apps()
                    return True, "Already running"
            else:
                # App was closed by user -> clear session record so it reopens!
                self._launched_apps.discard(app.name)
                self._save_session_apps()

        # 2. For browser apps (target contains chrome or msedge):
        # If the browser process itself is completely closed, auto-rearm them.
        target_lower = app.target.lower()
        if ("chrome.exe" in target_lower or "msedge.exe" in target_lower) and not app.process_match:
            browser_proc = "chrome.exe" if "chrome.exe" in target_lower else "msedge.exe"
            if not self.is_process_running(browser_proc):
                self._launched_apps.discard(app.name)
                self._save_session_apps()

        # 3. Session deduplication check:
        if not force and app.name in self._launched_apps:
            return True, "Already active (session protected)"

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
                creation_flags = 0
                startupinfo = None

                if os.name == "nt":
                    creation_flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
                    if app.maximize:
                        startupinfo = subprocess.STARTUPINFO()
                        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                        startupinfo.wShowWindow = 3  # SW_MAXIMIZE

                proc = subprocess.Popen(
                    cmd,
                    cwd=cwd,
                    creationflags=creation_flags,
                    startupinfo=startupinfo,
                    close_fds=True,
                )

                if app.maximize and proc.pid:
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
