from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any, List
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
import uvicorn

from idle_engine.audio.detector import AudioDetector
from idle_engine.audio.voice import VoiceEngine
from idle_engine.config import IdleConfig
from idle_engine.core.events import (
    AudioFrameEvent,
    ClapDetectedEvent,
    EventBus,
    LaunchProgressEvent,
    LaunchTriggeredEvent,
    StateChangedEvent,
)
from idle_engine.core.state import ClapPattern, EngineState
from idle_engine.launcher.executor import LaunchExecutor


def create_app(
    config: IdleConfig,
    detector: AudioDetector,
    executor: LaunchExecutor,
    voice: VoiceEngine,
    event_bus: EventBus,
) -> FastAPI:
    app = FastAPI(title="IDLE Mission Control")
    static_dir = Path(__file__).parent / "static"
    static_dir.mkdir(parents=True, exist_ok=True)

    active_websockets: List[WebSocket] = []
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

    def broadcast_event(data: dict[str, Any]) -> None:
        message = json.dumps(data)
        for ws in list(active_websockets):
            try:
                if loop.is_running():
                    asyncio.run_coroutine_threadsafe(ws.send_text(message), loop)
            except Exception:
                pass

    event_bus.subscribe(
        AudioFrameEvent,
        lambda ev: broadcast_event({
            "type": "audio_frame",
            "peak": ev.metrics.peak,
            "rms": ev.metrics.rms,
            "crest": ev.metrics.crest_factor,
            "is_transient": ev.metrics.is_transient,
        }),
    )

    event_bus.subscribe(
        ClapDetectedEvent,
        lambda ev: broadcast_event({
            "type": "clap_detected",
            "clap_index": ev.clap_index,
            "pattern": ev.pattern,
            "peak": ev.peak,
            "crest": ev.crest_factor,
        }),
    )

    event_bus.subscribe(
        LaunchTriggeredEvent,
        lambda ev: broadcast_event({
            "type": "launch_triggered",
            "source": ev.trigger_source,
        }),
    )

    event_bus.subscribe(
        StateChangedEvent,
        lambda ev: broadcast_event({
            "type": "state_changed",
            "old_state": ev.old_state.value,
            "new_state": ev.new_state.value,
            "reason": ev.reason,
        }),
    )

    event_bus.subscribe(
        LaunchProgressEvent,
        lambda ev: broadcast_event({
            "type": "launch_progress",
            "app_name": ev.app_name,
            "status": ev.status,
            "index": ev.index,
            "total": ev.total,
            "error": ev.error,
        }),
    )

    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    @app.get("/", response_class=HTMLResponse)
    async def index() -> str:
        html_file = static_dir / "index.html"
        if html_file.exists():
            return html_file.read_text(encoding="utf-8")
        return "<h1>IDLE Web UI Missing</h1>"

    @app.get("/api/status")
    async def get_status() -> dict[str, Any]:
        return {
            "state": detector.status.state.value,
            "device": detector.status.input_device_name,
            "peak_threshold": detector.status.peak_threshold,
            "crest_threshold": detector.status.crest_threshold,
            "baseline_noise": detector.status.baseline_noise_rms,
            "pattern": config.audio.pattern.value,
            "clap_count": detector.status.clap_count_session,
            "voice_enabled": config.voice.enabled,
            "voice_phrase": config.voice.phrase,
            "apps": [
                {
                    "name": a.name,
                    "target": a.target,
                    "enabled": a.enabled,
                    "app_type": a.app_type.value,
                    "args": a.args,
                }
                for a in config.apps
            ],
        }

    @app.post("/api/trigger")
    async def trigger_launch() -> dict[str, str]:
        event_bus.publish(
            LaunchTriggeredEvent(trigger_source="WEB_HUD", timestamp=time.time())
        )
        voice.play_activation_sequence()
        results = executor.launch_all()
        detector.trigger_cooldown()
        return {"status": "triggered", "results": str(results)}

    @app.post("/api/calibrate")
    async def calibrate_noise() -> dict[str, float]:
        detector._calibrate_sync()
        return {
            "peak_threshold": detector.status.peak_threshold,
            "crest_threshold": detector.status.crest_threshold,
            "baseline_noise": detector.status.baseline_noise_rms,
        }

    @app.post("/api/settings")
    async def update_settings(payload: dict[str, Any]) -> dict[str, str]:
        if "peak_threshold" in payload:
            detector.status.peak_threshold = float(payload["peak_threshold"])
            config.audio.peak_threshold = float(payload["peak_threshold"])
        if "crest_threshold" in payload:
            detector.status.crest_threshold = float(payload["crest_threshold"])
            config.audio.crest_threshold = float(payload["crest_threshold"])
        if "pattern" in payload:
            pattern_val = ClapPattern(payload["pattern"])
            config.audio.pattern = pattern_val
        if "voice_enabled" in payload:
            config.voice.enabled = bool(payload["voice_enabled"])
        if "voice_phrase" in payload:
            config.voice.phrase = str(payload["voice_phrase"])
        if "apps" in payload:
            app_map = {a["name"]: a["enabled"] for a in payload["apps"] if "name" in a and "enabled" in a}
            for app in config.apps:
                if app.name in app_map:
                    app.enabled = app_map[app.name]

        config.save_to_file()
        return {"status": "saved"}

    @app.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket) -> None:
        await websocket.accept()
        active_websockets.append(websocket)
        try:
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            if websocket in active_websockets:
                active_websockets.remove(websocket)

    return app
