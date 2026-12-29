from __future__ import annotations

import time

import sounddevice as sd

from idle_engine.audio.detector import AudioDetector
from idle_engine.config import AudioConfig, VoiceKeywordConfig
from idle_engine.core.events import EventBus, LaunchTriggeredEvent
from idle_engine.core.state import ClapPattern, EngineState, TriggerMode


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
    assert "DOUBLE_CLAP" in triggers[0].trigger_source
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


def test_detector_handles_missing_audio_device_gracefully(monkeypatch):
    def fake_query_devices(*args, **kwargs):
        if args:
            raise sd.PortAudioError(f"Error querying device {args[0]}")
        return []

    def fake_input_stream(*args, **kwargs):
        raise sd.PortAudioError("Error querying device -1")

    monkeypatch.setattr(sd, "query_devices", fake_query_devices)
    monkeypatch.setattr(sd, "InputStream", fake_input_stream)
    monkeypatch.setattr(sd.default, "device", [-1, -1])

    config = AudioConfig(device_index=None, auto_calibrate=False)
    kw_config = VoiceKeywordConfig(enabled=False, trigger_mode=TriggerMode.CLAP_ONLY)
    event_bus = EventBus()
    detector = AudioDetector(config, event_bus, keywords_config=kw_config)

    detector.start()
    try:
        assert detector.status.state == EngineState.PAUSED
        assert detector.status.input_device_name == "No Microphone"
        assert detector.status.input_device_index is None
        assert detector._calibrate_sync() is False
    finally:
        detector.stop()
        event_bus.stop()


def test_detector_falls_back_when_default_device_is_minus_one(monkeypatch):
    created_devices = []

    class FakeStream:
        def __init__(self, **kwargs):
            created_devices.append(kwargs.get("device"))
        def start(self):
            pass
        def stop(self):
            pass
        def close(self):
            pass

    devices = [
        {"name": "Speakers", "max_input_channels": 0, "default_samplerate": 48000.0},
        {"name": "USB Mic", "max_input_channels": 1, "default_samplerate": 48000.0},
    ]

    def fake_query_devices(device=None, kind=None):
        if device is None:
            return devices
        if isinstance(device, int) and 0 <= device < len(devices):
            return devices[device]
        raise sd.PortAudioError(f"Error querying device {device}")

    monkeypatch.setattr(sd, "query_devices", fake_query_devices)
    monkeypatch.setattr(sd, "InputStream", FakeStream)
    monkeypatch.setattr(sd.default, "device", [-1, 0])

    config = AudioConfig(device_index=None, auto_calibrate=False)
    kw_config = VoiceKeywordConfig(enabled=False, trigger_mode=TriggerMode.CLAP_ONLY)
    event_bus = EventBus()
    detector = AudioDetector(config, event_bus, keywords_config=kw_config)

    detector.start()
    try:
        assert created_devices == [1]
        assert detector.status.state == EngineState.LISTENING
        assert detector.status.input_device_index == 1
        assert detector.status.input_device_name == "USB Mic"
    finally:
        detector.stop()
        event_bus.stop()
