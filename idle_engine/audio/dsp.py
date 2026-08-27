from __future__ import annotations

import numpy as np
from idle_engine.core.state import AudioMetrics


class AcousticDSP:
    def __init__(
        self,
        sample_rate: int = 44100,
        low_cutoff_hz: float = 1000.0,
        high_cutoff_hz: float = 4500.0,
        baseline_noise_rms: float = 0.005,
    ) -> None:
        self.sample_rate = sample_rate
        self.low_cutoff_hz = low_cutoff_hz
        self.high_cutoff_hz = high_cutoff_hz
        self.baseline_noise_rms = baseline_noise_rms
        self._prev_rms = baseline_noise_rms
        self._filter_state = np.zeros(4, dtype=np.float32)

    def apply_bandpass(self, audio: np.ndarray) -> np.ndarray:
        if len(audio) == 0:
            return audio

        nyquist = self.sample_rate / 2.0
        low = max(0.01, min(0.95, self.low_cutoff_hz / nyquist))
        high = max(low + 0.05, min(0.99, self.high_cutoff_hz / nyquist))

        fft_data = np.fft.rfft(audio)
        freqs = np.fft.rfftfreq(len(audio), 1.0 / self.sample_rate)
        mask = (freqs >= self.low_cutoff_hz) & (freqs <= self.high_cutoff_hz)
        fft_filtered = fft_data * mask
        return np.fft.irfft(fft_filtered, n=len(audio)).astype(np.float32)

    def compute_metrics(self, raw_audio: np.ndarray, peak_threshold: float, crest_threshold: float, rise_threshold: float) -> AudioMetrics:
        if len(raw_audio) == 0:
            return AudioMetrics(rms=0.0, peak=0.0, crest_factor=1.0, is_transient=False)

        raw_peak = float(np.max(np.abs(raw_audio)))
        raw_rms = float(np.sqrt(np.mean(raw_audio**2))) + 1e-7

        filtered = self.apply_bandpass(raw_audio)
        filt_peak = float(np.max(np.abs(filtered)))
        filt_rms = float(np.sqrt(np.mean(filtered**2))) + 1e-7

        crest_factor = filt_peak / filt_rms
        rise_ratio = filt_rms / (self._prev_rms + 1e-7)

        is_transient = (
            filt_peak >= peak_threshold
            and crest_factor >= crest_threshold
            and rise_ratio >= rise_threshold
        )

        alpha = 0.05
        if not is_transient:
            self._prev_rms = (1.0 - alpha) * self._prev_rms + alpha * raw_rms
            self.baseline_noise_rms = (1.0 - 0.01) * self.baseline_noise_rms + 0.01 * raw_rms

        return AudioMetrics(
            rms=raw_rms,
            peak=raw_peak,
            crest_factor=crest_factor,
            is_transient=is_transient,
        )

    def calibrate(self, frames: list[np.ndarray]) -> tuple[float, float, float]:
        if not frames:
            return 0.15, 3.2, 2.5

        all_audio = np.concatenate(frames)
        ambient_rms = float(np.sqrt(np.mean(all_audio**2)))
        ambient_peak = float(np.max(np.abs(all_audio)))

        self.baseline_noise_rms = max(0.002, ambient_rms)
        self._prev_rms = self.baseline_noise_rms

        suggested_peak = max(0.12, ambient_peak * 2.8)
        suggested_crest = 3.0
        suggested_rise = 2.2

        return suggested_peak, suggested_crest, suggested_rise
