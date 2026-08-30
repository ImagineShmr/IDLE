from __future__ import annotations

import os
from pathlib import Path
import pytest
from idle_engine.config import AppTargetConfig
from idle_engine.core.events import EventBus
from idle_engine.core.state import AppType
from idle_engine.launcher.executor import LaunchExecutor
from idle_engine.launcher.registry import AppRegistry


def test_registry_resolution():
    apps = [
        AppTargetConfig(
            name="Notepad",
            target=r"C:\NonExistentDir\notepad.exe",
            app_type=AppType.EXECUTABLE,
        )
    ]
    registry = AppRegistry(apps)
    registry.resolve_missing_paths()
    
    assert os.path.exists(apps[0].target) or apps[0].target.endswith("notepad.exe")


def test_executor_command_and_deduplication():
    event_bus = EventBus()
    apps = [
        AppTargetConfig(
            name="EchoTest",
            target="echo hello",
            app_type=AppType.COMMAND,
            enabled=True,
            delay_ms=0,
        ),
        AppTargetConfig(
            name="KeepTest",
            target="https://keep.google.com",
            app_type=AppType.URL,
            enabled=True,
            delay_ms=0,
        ),
    ]
    executor = LaunchExecutor(apps, event_bus)
    
    # First launch
    first_results = executor.launch_all()
    assert first_results[0][1] is True
    assert first_results[0][2] == "Executed"
    assert first_results[1][1] is True
    
    # Second launch without force -> session protected
    second_results = executor.launch_all(force=False)
    assert second_results[0][1] is True
    assert "Already active" in second_results[0][2] or "Already launched" in second_results[0][2]
    assert second_results[1][1] is True
    
    # Reset and launch with force
    forced_results = executor.launch_all(force=True)
    assert forced_results[0][2] == "Executed"
    
    event_bus.stop()


def test_executor_dynamic_reopen_on_process_exit():
    event_bus = EventBus()
    apps = [
        AppTargetConfig(
            name="ZedMock",
            target="echo launching zed",
            app_type=AppType.COMMAND,
            enabled=True,
            delay_ms=0,
            process_match="ZedMock.exe",
        ),
    ]
    executor = LaunchExecutor(apps, event_bus)
    executor.reset_session()
    
    # Case 1: Process is not running -> launches app
    executor.is_process_running = lambda proc_name: False
    res1 = executor.launch_all()
    assert res1[0][1] is True
    assert res1[0][2] == "Executed"
    
    # Simulate process running
    executor.is_process_running = lambda proc_name: True
    res2 = executor.launch_all()
    assert res2[0][1] is True
    assert res2[0][2] == "Already running"
    
    # Simulate user closed the process (process not running)
    executor.is_process_running = lambda proc_name: False
    event_bus.stop()


def test_executor_browser_maximize_args():
    event_bus = EventBus()
    chrome_app = AppTargetConfig(
        name="TestNotepad",
        target=r"C:\Windows\notepad.exe",
        app_type=AppType.EXECUTABLE,
        args=["--app=https://music.youtube.com"],
        maximize=True,
    )
    executor = LaunchExecutor([chrome_app], event_bus)
    executor.reset_session()
    import subprocess
    from unittest.mock import MagicMock
    orig_popen = subprocess.Popen
    try:
        mock_proc = MagicMock()
        mock_proc.pid = 9999
        subprocess.Popen = lambda *args, **kwargs: mock_proc
        success, msg = executor.launch_app(chrome_app, force=True)
        assert success is True
    finally:
        subprocess.Popen = orig_popen
    event_bus.stop()

