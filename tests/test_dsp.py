from __future__ import annotations

import numpy as np
import pytest
from idle_engine.audio.dsp import AcousticDSP


def test_dsp_ambient_noise_rejection():
    dsp = AcousticDSP(sample_rate=44100, low_cutoff_hz=1200.0, high_cutoff_hz=4800.0)
    
    t = np.linspace(0, 0.05, int(44100 * 0.05), endpoint=False)
    sine_wave = 0.05 * np.sin(2 * np.pi * 300 * t)
    
    metrics = dsp.compute_metrics(
        sine_wave, peak_threshold=0.18, crest_threshold=3.0, rise_threshold=2.0
    )
    
    assert not metrics.is_transient
    assert metrics.peak < 0.18


def test_dsp_speech_vocal_rejection():
    dsp = AcousticDSP(sample_rate=44100, low_cutoff_hz=1200.0, high_cutoff_hz=4800.0)
    
    samples = int(44100 * 0.05)
    t = np.linspace(0, 0.05, samples, endpoint=False)
    # Loud spoken vowel/word with low-frequency formants (200Hz, 400Hz, 800Hz)
    speech_signal = (
        0.45 * np.sin(2 * np.pi * 200 * t)
        + 0.30 * np.sin(2 * np.pi * 400 * t)
        + 0.15 * np.sin(2 * np.pi * 800 * t)
    ).astype(np.float32)
    
    metrics = dsp.compute_metrics(
        speech_signal, peak_threshold=0.18, crest_threshold=3.0, rise_threshold=2.0
    )
    
    assert not metrics.is_transient
    assert metrics.speech_ratio > 1.0


def test_dsp_acoustic_clap_impulse_detection():
    dsp = AcousticDSP(sample_rate=44100, low_cutoff_hz=1200.0, high_cutoff_hz=4800.0)
    
    samples = int(44100 * 0.05)
    clap_signal = np.zeros(samples, dtype=np.float32)
    t = np.linspace(0, 0.015, int(44100 * 0.015), endpoint=False)
    impulse = 0.75 * (np.sin(2 * np.pi * 2400 * t) + 0.6 * np.sin(2 * np.pi * 3600 * t)) * np.exp(-t * 400)
    clap_signal[100 : 100 + len(impulse)] = impulse
    
    metrics = dsp.compute_metrics(
        clap_signal, peak_threshold=0.18, crest_threshold=3.0, rise_threshold=2.0
    )
    
    assert metrics.is_transient
    assert metrics.peak >= 0.18
    assert metrics.crest_factor >= 3.0
    assert metrics.speech_ratio < 0.90


def test_dsp_calibration():
    dsp = AcousticDSP(sample_rate=44100)
    frames = [np.random.normal(0, 0.008, 2048).astype(np.float32) for _ in range(5)]
    
    peak_thresh, crest_thresh, rise_thresh = dsp.calibrate(frames)
    
    assert peak_thresh >= 0.10
    assert crest_thresh >= 2.5
    assert rise_thresh >= 1.8
