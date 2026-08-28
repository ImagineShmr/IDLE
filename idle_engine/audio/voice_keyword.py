from __future__ import annotations

import os
import subprocess
import threading
import time
from typing import List, Optional

from idle_engine.core.events import EventBus, LaunchTriggeredEvent, VoiceKeywordDetectedEvent
from idle_engine.core.state import TriggerMode


class VoiceKeywordDetector:
    def __init__(
        self,
        keywords: List[str],
        event_bus: EventBus,
        min_confidence: float = 0.50,
        enabled: bool = True,
    ) -> None:
        self.keywords = keywords or ["wake up", "les gro", "lets go", "let's go"]
        self.event_bus = event_bus
        self.min_confidence = min_confidence
        self.enabled = enabled

        self._process: Optional[subprocess.Popen] = None
        self._reader_thread: Optional[threading.Thread] = None
        self._running = False
        self._lock = threading.Lock()

    def start(self) -> None:
        if self._running or not self.enabled:
            return

        self._running = True
        keyword_array_str = "@(" + ", ".join([f'"{kw.replace("`", "``").replace("\"", "`\"")}"' for kw in self.keywords]) + ")"

        ps_script = (
            "Add-Type -AssemblyName System.Speech; "
            "$culture = New-Object System.Globalization.CultureInfo('en-US'); "
            "$engine = New-Object System.Speech.Recognition.SpeechRecognitionEngine($culture); "
            "$choices = New-Object System.Speech.Recognition.Choices; "
            f"$choices.Add([string[]]{keyword_array_str}); "
            "$gb = New-Object System.Speech.Recognition.GrammarBuilder($choices); "
            "$grammar = New-Object System.Speech.Recognition.Grammar($gb); "
            "$engine.LoadGrammar($grammar); "
            "$engine.SetInputToDefaultAudioDevice(); "
            "Register-ObjectEvent -InputObject $engine -EventName SpeechRecognized -Action { "
            "    $r = $Event.SourceEventArgs.Result; "
            "    [Console]::WriteLine('KEYWORD|' + $r.Text + '|' + $r.Confidence) "
            "} | Out-Null; "
            "$engine.RecognizeAsync([System.Speech.Recognition.RecognizeMode]::Multiple); "
            "[Console]::WriteLine('READY'); "
            "while ($true) { Start-Sleep -Milliseconds 200 }"
        )

        creation_flags = 0
        if os.name == "nt":
            creation_flags = subprocess.CREATE_NO_WINDOW

        try:
            self._process = subprocess.Popen(
                ["powershell", "-NoProfile", "-Command", ps_script],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                creationflags=creation_flags,
                bufsize=1,
            )
            self._reader_thread = threading.Thread(target=self._read_output, daemon=True)
            self._reader_thread.start()
        except Exception:
            self._running = False

    def stop(self) -> None:
        self._running = False
        if self._process:
            try:
                self._process.terminate()
                self._process.wait(timeout=1.0)
            except Exception:
                try:
                    self._process.kill()
                except Exception:
                    pass
            self._process = None

    def _read_output(self) -> None:
        while self._running and self._process and self._process.stdout:
            try:
                line = self._process.stdout.readline()
                if not line:
                    break
                line = line.strip()
                if line.startswith("KEYWORD|"):
                    parts = line.split("|")
                    if len(parts) >= 3:
                        text = parts[1].strip()
                        try:
                            conf = float(parts[2].strip())
                        except ValueError:
                            conf = 1.0

                        if conf >= self.min_confidence:
                            now = time.time()
                            self.event_bus.publish(
                                VoiceKeywordDetectedEvent(
                                    keyword=text, confidence=conf, timestamp=now
                                )
                            )
                            self.event_bus.publish(
                                LaunchTriggeredEvent(
                                    trigger_source=f'VOICE_KEYWORD: "{text}"',
                                    timestamp=now,
                                )
                            )
            except Exception:
                break
