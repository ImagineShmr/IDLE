from __future__ import annotations

from pathlib import Path
import pytest
from idle_engine.config import IdleConfig
from idle_engine.core.state import ClapPattern


def test_config_defaults_and_serialization(tmp_path: Path):
    cfg_file = tmp_path / "test_idle_config.yaml"
    config = IdleConfig(apps=IdleConfig.build_default_apps())
    
    config.audio.pattern = ClapPattern.SINGLE_CLAP
    config.save_to_file(cfg_file)
    
    assert cfg_file.exists()
    loaded = IdleConfig.load_from_file(cfg_file)
    
    assert loaded.audio.pattern == ClapPattern.SINGLE_CLAP
    assert len(loaded.apps) >= 3
    app_names = [a.name for a in loaded.apps]
    assert "Antigravity" in app_names
    assert "Zed" in app_names
    assert "Firefox" in app_names
    for app in loaded.apps:
        assert app.maximize is True
