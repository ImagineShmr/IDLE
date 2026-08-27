from __future__ import annotations

import time
import threading
from typing import Optional
import numpy as np
import sounddevice as sd

from idle_engine.config import AudioConfig
from idle_engine.core.events import (
    AudioFrameEvent,
    ClapDetectedEvent,
    EventBus,
    LaunchTriggeredEvent,
    StateChangedEvent,
)
from idle_engine.core.state import ClapPattern, EngineState, EngineStatus
from idle_engine.audio.dsp import AcousticDSP


class AudioDetector:
    def __init__(self, config: AudioConfig, event_bus: EventBus) -> None:
        self.config = config
        self.event_bus = event_bus
        self.dsp = AcousticDSP(
            sample_rate=config.sample_rate,
            low_cutoff_hz=config.low_cutoff_hz,
            high_cutoff_hz=config.high_cutoff_hz,
        )

        self.status = EngineStatus(
            state=EngineState.IDLE,
            peak_threshold=config.peak_threshold,
            crest_threshold=config.crest_threshold,
        )

        self._stream: Optional[sd.InputStream] = None
        self._running = False
        self._lock = threading.Lock()
        self._first_clap_time: float = 0.0
        self._last_trigger_time: float = 0.0
        self._monitor_thread: Optional[threading.Thread] = None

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
        self._set_state(EngineState.LISTENING, "Audio stream started")

        self._monitor_thread = threading.Thread(target=self._timeout_monitor, daemon=True)
        self._monitor_thread.start()

    def stop(self) -> None:
        self._running = False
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
                    LaunchTriggeredEvent(trigger_source="DOUBLE_CLAP", timestamp=now)
                )

    def _timeout_monitor(self) -> None:
        max_interval = self.config.max_clap_interval_ms / 1000.0
        while self._running:
            time.sleep(0.04)
            now = time.time()
            with self._lock:
                if self.status.state == EngineState.CLAP_PENDING:
                    if now - self._first_clap_time > max_interval:
                        self._set_state(EngineState.LISTENING, "Second clap timed out")

    def _calibrate_sync(self) -> None:
        self._set_state(EngineState.CALIBRATING, "Measuring ambient room noise")
        duration = self.config.calibration_duration_sec
        samples_needed = int(self.config.sample_rate * duration)

        try:
            audio_data = sd.rec(
                samples_needed,
                samplerate=self.config.sample_rate,
                channels=1,
                device=self.config.device_index,
                dtype="float32",
            )
            sd.wait()
            peak, crest, rise = self.dsp.calibrate([audio_data[:, 0]])
            self.status.peak_threshold = max(0.06, peak)
            self.status.crest_threshold = max(2.4, crest)
            self.status.baseline_noise_rms = self.dsp.baseline_noise_rms
            self.config.peak_threshold = self.status.peak_threshold
            self.config.crest_threshold = self.status.crest_threshold
        except Exception:
            self.status.peak_threshold = self.config.peak_threshold
            self.status.crest_threshold = self.config.crest_threshold

    def trigger_cooldown(self) -> None:
        with self._lock:
            self._last_trigger_time = time.time()
            self._set_state(EngineState.COOLDOWN, "Post-launch cooldown active")
