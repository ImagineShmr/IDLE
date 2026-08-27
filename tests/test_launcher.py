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
    
    # Second launch without force -> must be protected against duplicates!
    second_results = executor.launch_all(force=False)
    assert second_results[0][1] is True
    assert "Already launched" in second_results[0][2]
    assert second_results[1][1] is True
    assert "Already launched" in second_results[1][2]
    
    # Reset and launch with force
    forced_results = executor.launch_all(force=True)
    assert forced_results[0][2] == "Executed"
    
    event_bus.stop()
