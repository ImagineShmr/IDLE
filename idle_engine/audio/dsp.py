from __future__ import annotations

import numpy as np

from idle_engine.core.state import AudioMetrics


class AcousticDSP:
    def __init__(
        self,
        sample_rate: int = 44100,
        low_cutoff_hz: float = 1200.0,
        high_cutoff_hz: float = 4800.0,
        baseline_noise_rms: float = 0.005,
    ) -> None:
        self.sample_rate = sample_rate
        self.low_cutoff_hz = low_cutoff_hz
        self.high_cutoff_hz = high_cutoff_hz
        self.baseline_noise_rms = baseline_noise_rms
        self._prev_filt_rms = baseline_noise_rms * 0.5

    def apply_bandpass(self, audio: np.ndarray) -> np.ndarray:
        if len(audio) == 0:
            return audio

        fft_data = np.fft.rfft(audio)
        freqs = np.fft.rfftfreq(len(audio), 1.0 / self.sample_rate)
        mask = (freqs >= self.low_cutoff_hz) & (freqs <= self.high_cutoff_hz)
        fft_filtered = fft_data * mask
        return np.fft.irfft(fft_filtered, n=len(audio)).astype(np.float32)

    def compute_metrics(
        self,
        raw_audio: np.ndarray,
        peak_threshold: float,
        crest_threshold: float,
        rise_threshold: float,
    ) -> AudioMetrics:
        if len(raw_audio) == 0:
            return AudioMetrics(
                rms=0.0,
                peak=0.0,
                filt_peak=0.0,
                crest_factor=1.0,
                in_band_ratio=0.0,
                speech_ratio=99.0,
                is_transient=False,
            )

        raw_peak = float(np.max(np.abs(raw_audio)))
        raw_rms = float(np.sqrt(np.mean(raw_audio**2))) + 1e-7

        # Spectral energy calculation
        fft_data = np.abs(np.fft.rfft(raw_audio))
        freqs = np.fft.rfftfreq(len(raw_audio), 1.0 / self.sample_rate)

        low_mask = (freqs >= 80) & (freqs <= 850)
        clap_mask = (freqs >= 1800) & (freqs <= 4800)

        low_energy = float(np.sum(fft_data[low_mask]**2)) + 1e-7
        clap_energy = float(np.sum(fft_data[clap_mask]**2)) + 1e-7
        speech_ratio = low_energy / clap_energy

        filtered = self.apply_bandpass(raw_audio)
        filt_peak = float(np.max(np.abs(filtered)))
        filt_rms = float(np.sqrt(np.mean(filtered**2))) + 1e-7

        raw_crest = raw_peak / raw_rms
        filt_crest = filt_peak / filt_rms
        crest_factor = max(raw_crest, filt_crest)

        in_band_ratio = filt_rms / raw_rms
        rise_ratio = filt_rms / (self._prev_filt_rms + 1e-7)

        effective_peak = max(raw_peak, filt_peak * 1.25)

        # Clap Transient Decision:
        # 1. Amplitude must exceed threshold (not quiet whispering)
        # 2. Crest factor must be sharp (not continuous speech)
        # 3. Energy must be concentrated in high clap band (in_band_ratio >= 0.20)
        # 4. Anti-Speech filter: speech_ratio must be <= 0.9 (rejects vocal formants)
        # 5. Energy onset must be an impulse jump
        is_transient = (
            effective_peak >= peak_threshold
            and crest_factor >= crest_threshold
            and in_band_ratio >= 0.20
            and speech_ratio <= 0.90
            and (rise_ratio >= rise_threshold or effective_peak >= 0.25)
        )

        alpha = 0.05
        if not is_transient:
            self._prev_filt_rms = (1.0 - alpha) * self._prev_filt_rms + alpha * filt_rms
            self.baseline_noise_rms = (1.0 - 0.01) * self.baseline_noise_rms + 0.01 * raw_rms

        return AudioMetrics(
            rms=raw_rms,
            peak=raw_peak,
            filt_peak=filt_peak,
            crest_factor=crest_factor,
            in_band_ratio=in_band_ratio,
            speech_ratio=speech_ratio,
            is_transient=is_transient,
        )

    def calibrate(self, frames: list[np.ndarray]) -> tuple[float, float, float]:
        if not frames:
            return 0.18, 3.0, 2.0

        all_audio = np.concatenate(frames)
        ambient_rms = float(np.sqrt(np.mean(all_audio**2)))
        ambient_peak = float(np.max(np.abs(all_audio)))

        self.baseline_noise_rms = max(0.003, ambient_rms)
        self._prev_filt_rms = self.baseline_noise_rms * 0.5

        suggested_peak = max(0.16, ambient_peak * 3.0)
        suggested_crest = 2.8
        suggested_rise = 2.0

        return suggested_peak, suggested_crest, suggested_rise
