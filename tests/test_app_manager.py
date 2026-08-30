from __future__ import annotations

from pathlib import Path
import pytest
from idle_engine.config import AppTargetConfig, IdleConfig
from idle_engine.core.state import AppType
from idle_engine.launcher.app_manager import (
    add_app_to_config,
    remove_app_from_config,
    toggle_app_state,
)
from idle_engine.launcher.discovery import AppScanner, DiscoveredApp


def test_app_scanner_basic():
    scanner = AppScanner()
    apps = scanner.scan_installed_apps()
    assert isinstance(apps, list)
    # On Windows, at least some start menu or standard apps should be found
    if apps:
        assert isinstance(apps[0], DiscoveredApp)
        assert len(apps[0].name) > 0
        assert len(apps[0].target) > 0


def test_app_manager_add_and_remove(tmp_path: Path):
    cfg_file = tmp_path / "test_apps_config.yaml"
    config = IdleConfig(apps=[])
    config.save_to_file(cfg_file)

    # Add custom app
    success, msg = add_app_to_config(config, "CustomApp", target=r"C:\Windows\notepad.exe", config_path=cfg_file)
    assert success is True
    assert len(config.apps) == 1
    assert config.apps[0].name == "CustomApp"
    assert config.apps[0].target == r"C:\Windows\notepad.exe"

    # Add URL app
    success2, msg2 = add_app_to_config(config, "SpotifyWeb", target="https://open.spotify.com", config_path=cfg_file)
    assert success2 is True
    assert len(config.apps) == 2

    # Toggle disable
    success3, msg3 = toggle_app_state(config, "1", enable=False, config_path=cfg_file)
    assert success3 is True
    assert config.apps[0].enabled is False

    # Toggle enable
    success4, msg4 = toggle_app_state(config, "CustomApp", enable=True, config_path=cfg_file)
    assert success4 is True
    assert config.apps[0].enabled is True

    # Remove app by index
    success5, msg5 = remove_app_from_config(config, "2", config_path=cfg_file)
    assert success5 is True
    assert len(config.apps) == 1
    assert config.apps[0].name == "CustomApp"

    # Remove app by name
    success6, msg6 = remove_app_from_config(config, "CustomApp", config_path=cfg_file)
    assert success6 is True
    assert len(config.apps) == 0
