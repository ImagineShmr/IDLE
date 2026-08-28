from __future__ import annotations

import time
import threading
from typing import Any, Optional
import numpy as np
import sounddevice as sd

from idle_engine.audio.dsp import AcousticDSP
from idle_engine.audio.voice_keyword import VoiceKeywordDetector
from idle_engine.config import AudioConfig, VoiceKeywordConfig
from idle_engine.core.events import (
    AudioFrameEvent,
    ClapDetectedEvent,
    EventBus,
    LaunchTriggeredEvent,
    StateChangedEvent,
    VoiceKeywordDetectedEvent,
)
from idle_engine.core.state import ClapPattern, EngineState, EngineStatus, TriggerMode


class AudioDetector:
    def __init__(
        self,
        config: AudioConfig,
        event_bus: EventBus,
        keywords_config: Optional[VoiceKeywordConfig] = None,
    ) -> None:
        self.config = config
        self.keywords_config = keywords_config or VoiceKeywordConfig()
        self.event_bus = event_bus
        self.dsp = AcousticDSP(
            sample_rate=config.sample_rate,
            low_cutoff_hz=config.low_cutoff_hz,
            high_cutoff_hz=config.high_cutoff_hz,
        )

        self.status = EngineStatus(
            state=EngineState.IDLE,
            trigger_mode=self.keywords_config.trigger_mode,
            peak_threshold=config.peak_threshold,
            crest_threshold=config.crest_threshold,
        )

        self._keyword_detector: Optional[VoiceKeywordDetector] = None
        if self.keywords_config.enabled:
            self._keyword_detector = VoiceKeywordDetector(
                keywords=self.keywords_config.keywords,
                event_bus=self.event_bus,
                min_confidence=self.keywords_config.min_confidence,
                enabled=(self.keywords_config.trigger_mode != TriggerMode.CLAP_ONLY),
            )

        self.event_bus.subscribe(VoiceKeywordDetectedEvent, self._on_voice_keyword)

        self._stream: Optional[sd.InputStream] = None
        self._running = False
        self._lock = threading.Lock()
        self._first_clap_time: float = 0.0
        self._last_trigger_time: float = 0.0
        self._monitor_thread: Optional[threading.Thread] = None

    def _on_voice_keyword(self, event: VoiceKeywordDetectedEvent) -> None:
        if self.status.trigger_mode == TriggerMode.CLAP_ONLY:
            return
        with self._lock:
            self.status.voice_trigger_count += 1
            now = event.timestamp
            self._last_trigger_time = now
            self._set_state(EngineState.LAUNCHING, f'Keyword "{event.keyword}" detected')

    def set_trigger_mode(self, mode: TriggerMode) -> None:
        self.status.trigger_mode = mode
        self.keywords_config.trigger_mode = mode
        if self._keyword_detector:
            if mode == TriggerMode.CLAP_ONLY:
                self._keyword_detector.stop()
            else:
                if self._running:
                    self._keyword_detector.start()

    def _set_state(self, new_state: EngineState, reason: str = "") -> None:
        old_state = self.status.state
        if old_state != new_state:
            self.status.state = new_state
            self.event_bus.publish(
                StateChangedEvent(old_state=old_state, new_state=new_state, reason=reason)
            )

    def start(self) -> None:
        if self._running:
            return

        self._running = True
        device_idx = self.config.device_index
        try:
            device_info = sd.query_devices(device_idx, "input")
            self.status.input_device_name = str(device_info.get("name", "Unknown"))
            self.status.input_device_index = device_idx
        except Exception:
            self.status.input_device_name = "Default Microphone"

        if self.config.auto_calibrate:
            self._calibrate_sync()

        self._stream = sd.InputStream(
            device=self.config.device_index,
            channels=1,
            samplerate=self.config.sample_rate,
            blocksize=self.config.chunk_size,
            dtype="float32",
            callback=self._audio_callback,
        )
        self._stream.start()

        if self._keyword_detector and self.status.trigger_mode != TriggerMode.CLAP_ONLY:
            self._keyword_detector.start()

        self._set_state(EngineState.LISTENING, "Audio stream started")

        self._monitor_thread = threading.Thread(target=self._timeout_monitor, daemon=True)
        self._monitor_thread.start()

    def stop(self) -> None:
        self._running = False
        if self._keyword_detector:
            self._keyword_detector.stop()

        if self._stream:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        self._set_state(EngineState.IDLE, "Audio stream stopped")

    def _audio_callback(self, indata: np.ndarray, frames: int, time_info: Any, status: sd.CallbackFlags) -> None:
        if not self._running:
            return

        audio_chunk = indata[:, 0].copy()
        metrics = self.dsp.compute_metrics(
            audio_chunk,
            peak_threshold=self.status.peak_threshold,
            crest_threshold=self.status.crest_threshold,
            rise_threshold=self.config.energy_rise_threshold,
        )

        self.event_bus.publish(
            AudioFrameEvent(metrics=metrics, raw_peak=metrics.peak)
        )

        if self.status.trigger_mode == TriggerMode.VOICE_ONLY:
            return

        now = time.time()
        with self._lock:
            if self.status.state == EngineState.COOLDOWN:
                cooldown_sec = self.config.cooldown_ms / 1000.0
                if now - self._last_trigger_time >= cooldown_sec:
                    self._set_state(EngineState.LISTENING, "Cooldown complete")
                return

            if self.status.state in (EngineState.IDLE, EngineState.PAUSED, EngineState.CALIBRATING):
                return

            if metrics.is_transient:
                self._handle_transient(metrics, now)

    def _handle_transient(self, metrics: Any, now: float) -> None:
        min_interval = self.config.min_clap_interval_ms / 1000.0
        max_interval = self.config.max_clap_interval_ms / 1000.0

        if self.config.pattern == ClapPattern.SINGLE_CLAP:
            self.status.clap_count_session += 1
            self.status.last_clap_time = now
            self._last_trigger_time = now
            self._set_state(EngineState.LAUNCHING, "Single clap detected")
            self.event_bus.publish(
                ClapDetectedEvent(
                    clap_index=1,
                    pattern="SINGLE_CLAP",
                    peak=metrics.peak,
                    crest_factor=metrics.crest_factor,
                    timestamp=now,
                )
            )
            self.event_bus.publish(
                LaunchTriggeredEvent(trigger_source="SINGLE_CLAP", timestamp=now)
            )
            return

        if self.status.state == EngineState.LISTENING:
            self._first_clap_time = now
            self.status.clap_count_session += 1
            self.status.last_clap_time = now
            self._set_state(EngineState.CLAP_PENDING, "First clap registered")
            self.event_bus.publish(
                ClapDetectedEvent(
                    clap_index=1,
                    pattern="DOUBLE_CLAP",
                    peak=metrics.peak,
                    crest_factor=metrics.crest_factor,
                    timestamp=now,
                )
            )
            return

        if self.status.state == EngineState.CLAP_PENDING:
            dt = now - self._first_clap_time
            if dt < min_interval:
                return

            if min_interval <= dt <= max_interval:
                self.status.clap_count_session += 1
                self.status.last_clap_time = now
                self._last_trigger_time = now
                self._set_state(EngineState.LAUNCHING, f"Double clap confirmed ({dt * 1000:.0f}ms)")
                self.event_bus.publish(
                    ClapDetectedEvent(
                        clap_index=2,
                        pattern="DOUBLE_CLAP",
                        peak=metrics.peak,
                        crest_factor=metrics.crest_factor,
                        timestamp=now,
                    )
                )
                self.event_bus.publish(
                    LaunchTriggeredEvent(
                        trigger_source=f"DOUBLE_CLAP ({dt * 1000:.0f}ms)", timestamp=now
                    )
                )
            elif dt > max_interval:
                self._first_clap_time = now
                self.status.clap_count_session += 1
                self.status.last_clap_time = now
                self._set_state(EngineState.CLAP_PENDING, "Clap interval exceeded; resetting clap 1")
                self.event_bus.publish(
                    ClapDetectedEvent(
                        clap_index=1,
                        pattern="DOUBLE_CLAP",
                        peak=metrics.peak,
                        crest_factor=metrics.crest_factor,
                        timestamp=now,
                    )
                )

    def _timeout_monitor(self) -> None:
        max_interval = self.config.max_clap_interval_ms / 1000.0
        while self._running:
            time.sleep(0.02)
            now = time.time()
            with self._lock:
                if self.status.state == EngineState.CLAP_PENDING:
                    if now - self._first_clap_time > max_interval:
                        self._set_state(
                            EngineState.LISTENING, "Second clap timed out; returning to LISTENING"
                        )
                elif self.status.state == EngineState.COOLDOWN:
                    cooldown_sec = self.config.cooldown_ms / 1000.0
                    if now - self._last_trigger_time >= cooldown_sec:
                        self._set_state(EngineState.LISTENING, "Cooldown period ended")

    def trigger_cooldown(self) -> None:
        with self._lock:
            self._last_trigger_time = time.time()
            self._set_state(EngineState.COOLDOWN, "Launch protocol triggered; cooldown active")

    def _calibrate_sync(self, duration_sec: Optional[float] = None) -> None:
        dur = duration_sec or self.config.calibration_duration_sec
        self._set_state(EngineState.CALIBRATING, f"Calibrating room noise for {dur:.1f}s")
        frames = []
        num_chunks = int(dur * self.config.sample_rate / self.config.chunk_size)

        def temp_callback(indata, frames_count, time_info, status):
            frames.append(indata[:, 0].copy())

        stream = sd.InputStream(
            device=self.config.device_index,
            channels=1,
            samplerate=self.config.sample_rate,
            blocksize=self.config.chunk_size,
            dtype="float32",
            callback=temp_callback,
        )
        stream.start()
        time.sleep(dur)
        stream.stop()
        stream.close()

        if frames:
            suggested_peak, suggested_crest, suggested_rise = self.dsp.calibrate(frames)
            self.status.baseline_noise_rms = self.dsp.baseline_noise_rms
            self.status.peak_threshold = suggested_peak
            self.status.crest_threshold = suggested_crest
            self.config.peak_threshold = suggested_peak
            self.config.crest_threshold = suggested_crest

        self._set_state(EngineState.LISTENING, "Calibration completed")
