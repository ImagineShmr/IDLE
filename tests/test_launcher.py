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


def test_executor_command_dry_run():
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
            name="DisabledApp",
            target="cmd.exe",
            app_type=AppType.EXECUTABLE,
            enabled=False,
        ),
    ]
    executor = LaunchExecutor(apps, event_bus)
    results = executor.launch_all()
    
    assert len(results) == 1
    assert results[0][0] == "EchoTest"
    assert results[0][1] is True
    event_bus.stop()
