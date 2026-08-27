from __future__ import annotations

import numpy as np
import pytest
from idle_engine.audio.dsp import AcousticDSP


def test_dsp_ambient_noise_rejection():
    dsp = AcousticDSP(sample_rate=44100, low_cutoff_hz=1000.0, high_cutoff_hz=4500.0)
    
    t = np.linspace(0, 0.05, int(44100 * 0.05), endpoint=False)
    sine_wave = 0.04 * np.sin(2 * np.pi * 300 * t)
    
    metrics = dsp.compute_metrics(
        sine_wave, peak_threshold=0.10, crest_threshold=2.5, rise_threshold=1.8
    )
    
    assert not metrics.is_transient
    assert metrics.peak < 0.10


def test_dsp_acoustic_clap_impulse_detection():
    dsp = AcousticDSP(sample_rate=44100, low_cutoff_hz=1000.0, high_cutoff_hz=4500.0)
    
    samples = int(44100 * 0.05)
    clap_signal = np.zeros(samples, dtype=np.float32)
    t = np.linspace(0, 0.015, int(44100 * 0.015), endpoint=False)
    impulse = 0.7 * (np.sin(2 * np.pi * 2200 * t) + 0.5 * np.sin(2 * np.pi * 3400 * t)) * np.exp(-t * 350)
    clap_signal[100 : 100 + len(impulse)] = impulse
    
    metrics = dsp.compute_metrics(
        clap_signal, peak_threshold=0.08, crest_threshold=2.5, rise_threshold=1.8
    )
    
    assert metrics.is_transient
    assert metrics.peak >= 0.08
    assert metrics.crest_factor >= 2.5
    assert metrics.in_band_ratio >= 0.15


def test_dsp_calibration():
    dsp = AcousticDSP(sample_rate=44100)
    frames = [np.random.normal(0, 0.008, 2048).astype(np.float32) for _ in range(5)]
    
    peak_thresh, crest_thresh, rise_thresh = dsp.calibrate(frames)
    
    assert peak_thresh > 0.03
    assert crest_thresh >= 2.0
    assert rise_thresh >= 1.5
