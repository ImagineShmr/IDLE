from __future__ import annotations

import io
import os
import threading
from typing import Optional
import numpy as np
import sounddevice as sd
import soundfile as sf
import pyttsx3

from idle_engine.config import VoiceConfig


class VoiceEngine:
    def __init__(self, config: VoiceConfig) -> None:
        self.config = config
        self._sfx_buffer: Optional[np.ndarray] = None
        self._sfx_sr = 44100
        if config.play_arc_reactor_sfx:
            self._sfx_buffer = self._synthesize_arc_reactor_sfx()

    def _synthesize_arc_reactor_sfx(self, duration: float = 1.0) -> np.ndarray:
        sr = self._sfx_sr
        t = np.linspace(0, duration, int(sr * duration), endpoint=False)
        freq = np.geomspace(180, 960, len(t))
        phase = 2 * np.pi * np.cumsum(freq) / sr
        sweep = 0.45 * np.sin(phase)
        harmonics = 0.20 * np.sin(phase * 2.0) + 0.10 * np.sin(phase * 3.5)

        chime_t = np.maximum(0, t - 0.6)
        chime = (
            np.sin(2 * np.pi * 920 * chime_t) + 0.5 * np.sin(2 * np.pi * 1380 * chime_t)
        ) * np.exp(-chime_t * 7)

        audio = sweep + harmonics + chime

        fade_in = int(sr * 0.04)
        env = np.ones_like(t)
        env[:fade_in] = np.linspace(0, 1, fade_in)
        fade_out = int(sr * 0.08)
        env[-fade_out:] = np.linspace(1, 0, fade_out)

        audio = audio * env
        max_val = np.max(np.abs(audio))
        if max_val > 0:
            audio = audio / max_val * 0.75
        return audio.astype(np.float32)

    def play_sfx(self) -> None:
        if self._sfx_buffer is not None and self.config.play_arc_reactor_sfx:
            try:
                sd.play(self._sfx_buffer, self._sfx_sr)
            except Exception:
                pass

    def speak(self, text: Optional[str] = None) -> None:
        if not self.config.enabled:
            return

        phrase = text or self.config.phrase

        def _run_tts() -> None:
            try:
                engine = pyttsx3.init()
                engine.setProperty("rate", self.config.speech_rate)
                engine.setProperty("volume", self.config.volume)
                voices = engine.getProperty("voices")
                if voices and 0 <= self.config.voice_index < len(voices):
                    engine.setProperty("voice", voices[self.config.voice_index].id)
                engine.say(phrase)
                engine.runAndWait()
            except Exception:
                self._fallback_windows_speech(phrase)

        threading.Thread(target=_run_tts, daemon=True).start()

    def play_activation_sequence(self, custom_phrase: Optional[str] = None) -> None:
        if self.config.play_arc_reactor_sfx:
            self.play_sfx()
        if self.config.enabled:
            self.speak(custom_phrase)

    def _fallback_windows_speech(self, text: str) -> None:
        try:
            import subprocess
            escaped = text.replace('"', '`"')
            cmd = f"Add-Type -AssemblyName System.Speech; (New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak('{escaped}')"
            subprocess.run(["powershell", "-NoProfile", "-Command", cmd], check=False)
        except Exception:
            pass
