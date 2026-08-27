from __future__ import annotations

import numpy as np
import pytest
from idle_engine.audio.voice import VoiceEngine
from idle_engine.config import VoiceConfig


def test_voice_sfx_synthesis():
    config = VoiceConfig(enabled=False, play_arc_reactor_sfx=True)
    voice = VoiceEngine(config)
    
    assert voice._sfx_buffer is not None
    assert len(voice._sfx_buffer) > 0
    assert np.max(np.abs(voice._sfx_buffer)) <= 1.0
