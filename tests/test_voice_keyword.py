from __future__ import annotations

import time
import pytest
from idle_engine.config import IdleConfig, VoiceKeywordConfig
from idle_engine.core.events import EventBus, LaunchTriggeredEvent, VoiceKeywordDetectedEvent
from idle_engine.core.state import TriggerMode
from idle_engine.audio.voice_keyword import VoiceKeywordDetector
from idle_engine.audio.detector import AudioDetector


def test_keyword_config_defaults():
    config = IdleConfig()
    assert config.keywords.enabled is True
    assert config.keywords.trigger_mode == TriggerMode.HYBRID
    assert "wake up" in config.keywords.keywords
    assert "les gro" in config.keywords.keywords
    assert config.keywords.min_confidence >= 0.40


def test_keyword_detector_lifecycle():
    event_bus = EventBus()
    detector = VoiceKeywordDetector(
        keywords=["wake up", "les gro"],
        event_bus=event_bus,
        enabled=True,
    )
    detector.start()
    assert detector._running is True
    time.sleep(0.5)
    detector.stop()
    assert detector._running is False
    event_bus.stop()


def test_audio_detector_trigger_mode_switch():
    event_bus = EventBus()
    config = IdleConfig()
    detector = AudioDetector(config.audio, event_bus, keywords_config=config.keywords)
    
    assert detector.status.trigger_mode == TriggerMode.HYBRID
    
    detector.set_trigger_mode(TriggerMode.VOICE_ONLY)
    assert detector.status.trigger_mode == TriggerMode.VOICE_ONLY
    
    detector.set_trigger_mode(TriggerMode.CLAP_ONLY)
    assert detector.status.trigger_mode == TriggerMode.CLAP_ONLY
    
    event_bus.stop()
