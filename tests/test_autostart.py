from __future__ import annotations

from pathlib import Path
import pytest
from idle_engine.autostart import disable_autostart, enable_autostart, get_shortcut_path, is_autostart_enabled


def test_autostart_toggle():
    shortcut = get_shortcut_path()
    was_enabled = is_autostart_enabled()

    success = enable_autostart()
    assert success is True
    assert is_autostart_enabled() is True
    assert shortcut.exists()

    disabled = disable_autostart()
    assert disabled is True
    assert not shortcut.exists()
    assert is_autostart_enabled() is False

    # Restore initial state if it was enabled
    if was_enabled:
        enable_autostart()
