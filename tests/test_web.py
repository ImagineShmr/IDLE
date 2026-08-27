from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from idle_engine.audio.detector import AudioDetector
from idle_engine.audio.voice import VoiceEngine
from idle_engine.config import IdleConfig, VoiceConfig
from idle_engine.core.events import EventBus
from idle_engine.launcher.executor import LaunchExecutor
from idle_engine.ui.web import create_app


def test_web_status_and_trigger():
    config = IdleConfig(apps=IdleConfig.build_default_apps())
    event_bus = EventBus()
    detector = AudioDetector(config.audio, event_bus)
    executor = LaunchExecutor(config.apps, event_bus)
    voice = VoiceEngine(VoiceConfig(enabled=False, play_arc_reactor_sfx=False))

    app = create_app(config, detector, executor, voice, event_bus)
    client = TestClient(app)

    response = client.get("/")
    assert response.status_code == 200
    assert "I.D.L.E." in response.text

    status_resp = client.get("/api/status")
    assert status_resp.status_code == 200
    status_data = status_resp.json()
    assert "state" in status_data
    assert "apps" in status_data
    assert len(status_data["apps"]) >= 3

    event_bus.stop()
