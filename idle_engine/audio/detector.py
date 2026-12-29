from __future__ import annotations

import threading
import time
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
        self._last_reconnect_attempt: float = 0.0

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

    def _refresh_audio_backend(self) -> None:
        """Re-initialize PortAudio so newly connected or late-starting audio devices become visible."""
        try:
            terminate = getattr(sd, "_terminate", None)
            initialize = getattr(sd, "_initialize", None)
            if callable(terminate) and callable(initialize):
                terminate()
                initialize()
        except Exception:
            pass

    def _resolve_input_device(self) -> Optional[tuple[int, dict[str, Any]]]:
        """Resolve a valid input device index and metadata, falling back if default is -1."""
        candidates: list[int] = []

        if self.config.device_index is not None and self.config.device_index >= 0:
            candidates.append(self.config.device_index)

        try:
            default_dev = sd.default.device
            default_in = default_dev[0] if hasattr(default_dev, "__getitem__") else default_dev
            if isinstance(default_in, int) and default_in >= 0 and default_in not in candidates:
                candidates.append(default_in)
        except Exception:
            pass

        for dev_idx in candidates:
            try:
                info = sd.query_devices(dev_idx, "input")
                if isinstance(info, dict) and int(info.get("max_input_channels", 0)) > 0:
                    return dev_idx, dict(info)
            except Exception:
                continue

        # Fallback: scan all devices for any available input microphone
        try:
            all_devices = sd.query_devices()
            for idx, dev in enumerate(all_devices):
                if isinstance(dev, dict) and int(dev.get("max_input_channels", 0)) > 0:
                    return idx, dict(dev)
        except Exception:
            pass

        return None

    def _create_input_stream(
        self, dev_idx: int, dev_info: dict[str, Any], callback: Any
    ) -> Optional[tuple[sd.InputStream, int]]:
        """Open and start a PortAudio InputStream, falling back to the device's default sample rate."""
        sample_rates = [self.config.sample_rate]
        default_sr = int(dev_info.get("default_samplerate", 0) or 0)
        if default_sr > 0 and default_sr not in sample_rates:
            sample_rates.append(default_sr)

        for sr in sample_rates:
            opened_stream: Optional[sd.InputStream] = None
            try:
                candidate = sd.InputStream(
                    device=dev_idx,
                    channels=1,
                    samplerate=sr,
                    blocksize=self.config.chunk_size,
                    dtype="float32",
                    callback=callback,
                )
                opened_stream = candidate
                candidate.start()
                return candidate, sr
            except Exception:
                if opened_stream is not None:
                    try:
                        opened_stream.close()
                    except Exception:
                        pass

        return None

    def _open_input_stream(self) -> bool:
        """Attempt to resolve an audio input device and open/start the PortAudio InputStream."""
        resolved = self._resolve_input_device()
        if resolved is None:
            return False

        dev_idx, dev_info = resolved
        created = self._create_input_stream(dev_idx, dev_info, self._audio_callback)
        if created is None:
            self._stream = None
            return False

        stream, sr = created
        self._stream = stream
        self.dsp.sample_rate = sr
        self.status.input_device_name = str(dev_info.get("name", f"Device {dev_idx}"))
        self.status.input_device_index = dev_idx
        return True

    def start(self) -> None:
        if self._running:
            return

        self._running = True
        resolved = self._resolve_input_device()
        if resolved is None:
            self._refresh_audio_backend()
            resolved = self._resolve_input_device()

        if resolved is not None:
            dev_idx, dev_info = resolved
            self.status.input_device_name = str(dev_info.get("name", f"Device {dev_idx}"))
            self.status.input_device_index = dev_idx
            if self.config.auto_calibrate:
                self._calibrate_sync()

        opened = self._open_input_stream()
        if not opened:
            self._refresh_audio_backend()
            opened = self._open_input_stream()

        if opened:
            if self._keyword_detector and self.status.trigger_mode != TriggerMode.CLAP_ONLY:
                self._keyword_detector.start()
            self._set_state(EngineState.LISTENING, "Audio stream started")
        else:
            self.status.input_device_name = "No Microphone"
            self.status.input_device_index = None
            self._last_reconnect_attempt = time.time()
            self._set_state(EngineState.PAUSED, "No audio input device available; waiting for microphone")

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
            should_reconnect = False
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
                elif self._stream is None and now - self._last_reconnect_attempt >= 2.0:
                    self._last_reconnect_attempt = now
                    should_reconnect = True

            if should_reconnect:
                self._refresh_audio_backend()
                if self._open_input_stream():
                    if self._keyword_detector and self.status.trigger_mode != TriggerMode.CLAP_ONLY:
                        self._keyword_detector.start()
                    with self._lock:
                        self._set_state(
                            EngineState.LISTENING,
                            f"Microphone connected: {self.status.input_device_name}",
                        )

    def trigger_cooldown(self) -> None:
        with self._lock:
            self._last_trigger_time = time.time()
            self._set_state(EngineState.COOLDOWN, "Launch protocol triggered; cooldown active")

    def _calibrate_sync(self, duration_sec: Optional[float] = None) -> bool:
        dur = duration_sec or self.config.calibration_duration_sec
        prev_state = self.status.state
        resolved = self._resolve_input_device()
        if resolved is None:
            self._refresh_audio_backend()
            resolved = self._resolve_input_device()
        if resolved is None:
            return False

        dev_idx, dev_info = resolved
        self._set_state(EngineState.CALIBRATING, f"Calibrating room noise for {dur:.1f}s")
        frames = []

        def temp_callback(indata, frames_count, time_info, status):
            frames.append(indata[:, 0].copy())

        created = self._create_input_stream(dev_idx, dev_info, temp_callback)
        if created is None:
            restore_state = prev_state if self._stream is not None else EngineState.PAUSED
            self._set_state(restore_state, "Calibration aborted: unable to open audio stream")
            return False

        stream, _ = created
        try:
            time.sleep(dur)
        finally:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass

        if frames:
            suggested_peak, suggested_crest, _ = self.dsp.calibrate(frames)
            self.status.baseline_noise_rms = self.dsp.baseline_noise_rms
            self.status.peak_threshold = suggested_peak
            self.status.crest_threshold = suggested_crest
            self.config.peak_threshold = suggested_peak
            self.config.crest_threshold = suggested_crest

        next_state = EngineState.LISTENING if self._stream is not None else prev_state
        if next_state == EngineState.CALIBRATING:
            next_state = EngineState.LISTENING
        self._set_state(next_state, "Calibration completed")
        return True
