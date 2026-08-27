from __future__ import annotations

import time
import numpy as np
import pytest
from idle_engine.audio.detector import AudioDetector
from idle_engine.config import AudioConfig
from idle_engine.core.events import EventBus, LaunchTriggeredEvent
from idle_engine.core.state import ClapPattern, EngineState


def test_detector_double_clap_sequence():
    config = AudioConfig(
        sample_rate=44100,
        pattern=ClapPattern.DOUBLE_CLAP,
        min_clap_interval_ms=100,
        max_clap_interval_ms=800,
        auto_calibrate=False,
        peak_threshold=0.15,
        crest_threshold=3.0,
    )
    event_bus = EventBus()
    detector = AudioDetector(config, event_bus)
    
    triggers = []
    event_bus.subscribe(LaunchTriggeredEvent, lambda ev: triggers.append(ev))
    
    detector.status.state = EngineState.LISTENING
    now = time.time()
    
    # Simulate first clap
    fake_metrics = type("Metrics", (), {"peak": 0.8, "crest_factor": 5.0, "is_transient": True})
    detector._handle_transient(fake_metrics, now)
    assert detector.status.state == EngineState.CLAP_PENDING
    assert len(triggers) == 0
    
    # Simulate second clap after 300ms
    detector._handle_transient(fake_metrics, now + 0.300)
    assert detector.status.state == EngineState.LAUNCHING
    
    time.sleep(0.05)
    assert len(triggers) == 1
    assert triggers[0].trigger_source == "DOUBLE_CLAP"
    event_bus.stop()


def test_detector_single_clap_mode():
    config = AudioConfig(
        sample_rate=44100,
        pattern=ClapPattern.SINGLE_CLAP,
        auto_calibrate=False,
        peak_threshold=0.15,
        crest_threshold=3.0,
    )
    event_bus = EventBus()
    detector = AudioDetector(config, event_bus)
    
    triggers = []
    event_bus.subscribe(LaunchTriggeredEvent, lambda ev: triggers.append(ev))
    
    detector.status.state = EngineState.LISTENING
    now = time.time()
    
    fake_metrics = type("Metrics", (), {"peak": 0.8, "crest_factor": 5.0, "is_transient": True})
    detector._handle_transient(fake_metrics, now)
    
    assert detector.status.state == EngineState.LAUNCHING
    time.sleep(0.05)
    assert len(triggers) == 1
    assert triggers[0].trigger_source == "SINGLE_CLAP"
    event_bus.stop()
