from __future__ import annotations

import msvcrt
import os
import sys
import time
from typing import Any, List, Optional
from rich.align import Align
from rich.console import Console, Group
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.progress import BarColumn, Progress, TextColumn
from rich.table import Table
from rich.text import Text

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


class TerminalHUD:
    def __init__(
        self,
        config: IdleConfig,
        detector: AudioDetector,
        executor: LaunchExecutor,
        voice: VoiceEngine,
        event_bus: EventBus,
    ) -> None:
        self.config = config
        self.detector = detector
        self.executor = executor
        self.voice = voice
        self.event_bus = event_bus
        self.console = Console()
        self.running = True

        self.current_peak = 0.0
        self.current_rms = 0.0
        self.current_crest = 0.0
        self.log_messages: List[str] = []

        self.event_bus.subscribe(AudioFrameEvent, self._on_audio_frame)
        self.event_bus.subscribe(ClapDetectedEvent, self._on_clap_detected)
        self.event_bus.subscribe(LaunchTriggeredEvent, self._on_launch_triggered)
        self.event_bus.subscribe(StateChangedEvent, self._on_state_changed)
        self.event_bus.subscribe(LaunchProgressEvent, self._on_launch_progress)

    def _on_audio_frame(self, event: AudioFrameEvent) -> None:
        self.current_peak = event.metrics.peak
        self.current_rms = event.metrics.rms
        self.current_crest = event.metrics.crest_factor

    def _on_clap_detected(self, event: ClapDetectedEvent) -> None:
        self._add_log(
            f"[bold yellow]⚡ CLAP #{event.clap_index}[/] registered (Peak: {event.peak:.2f}, Crest: {event.crest_factor:.1f})"
        )

    def _on_launch_triggered(self, event: LaunchTriggeredEvent) -> None:
        self._add_log(f"[bold cyan]🚀 PROTOCOL FIRED[/] via {event.trigger_source}!")
        self.voice.play_activation_sequence()
        self.executor.launch_all()
        self.detector.trigger_cooldown()

    def _on_state_changed(self, event: StateChangedEvent) -> None:
        self._add_log(f"[dim]State:[/] {event.old_state.value} -> [bold]{event.new_state.value}[/] ({event.reason})")

    def _on_launch_progress(self, event: LaunchProgressEvent) -> None:
        color = "green" if not event.error else "red"
        self._add_log(f"  [{color}]•[/] {event.app_name} [{event.index}/{event.total}]: {event.status}")

    def _add_log(self, msg: str) -> None:
        timestamp = time.strftime("%H:%M:%S")
        self.log_messages.append(f"[dim]{timestamp}[/] {msg}")
        if len(self.log_messages) > 10:
            self.log_messages.pop(0)

    def _generate_vu_meter(self, level: float, threshold: float, width: int = 28) -> str:
        clamped = max(0.0, min(1.0, level))
        fill_count = int(clamped * width)
        thresh_pos = int(max(0.0, min(1.0, threshold)) * width)

        chars = []
        for i in range(width):
            if i == thresh_pos:
                chars.append("[bold red]|[/]")
            elif i < fill_count:
                if i > width * 0.75:
                    chars.append("[red]█[/]")
                elif i > width * 0.5:
                    chars.append("[yellow]█[/]")
                else:
                    chars.append("[green]█[/]")
            else:
                chars.append("[dim]░[/]")
        return "".join(chars)

    def _build_layout(self) -> Layout:
        layout = Layout()
        layout.split_column(
            Layout(name="header", size=3),
            Layout(name="body", size=14),
            Layout(name="footer", size=8),
        )
        layout["body"].split_row(
            Layout(name="vu_panel", ratio=1),
            Layout(name="status_panel", ratio=1),
        )

        header_text = Text()
        header_text.append("⚡ I.D.L.E. - INTELLIGENT DIGITAL LAUNCH ENGINE", style="bold cyan")
        header_text.append(" | ", style="dim")
        header_text.append('"Wake up, daddy is home"', style="italic gold1")
        layout["header"].update(Panel(Align.center(header_text), border_style="cyan"))

        thresh = self.detector.status.peak_threshold
        vu_bar = self._generate_vu_meter(self.current_peak, thresh, width=26)
        vu_text = Text.from_markup(
            f"\n  [bold cyan]Input Level :[/] [{vu_bar}]\n"
            f"  [dim]Peak Level  :[/] {self.current_peak:5.2f} (Threshold: {thresh:4.2f})\n"
            f"  [dim]RMS Energy  :[/] {self.current_rms:5.3f} (Noise: {self.detector.status.baseline_noise_rms:5.3f})\n"
            f"  [dim]Crest Factor:[/] {self.current_crest:5.1f} (Threshold: {self.detector.status.crest_threshold:4.1f})\n\n"
            f"  [dim]Mode        :[/] [bold green]{self.config.audio.pattern.value}[/]"
        )
        layout["vu_panel"].update(Panel(vu_text, title="[bold]Acoustic Signal[/]", border_style="green"))

        state_colors = {
            EngineState.IDLE: "dim white",
            EngineState.LISTENING: "bold green",
            EngineState.CLAP_PENDING: "bold yellow",
            EngineState.LAUNCHING: "bold cyan",
            EngineState.COOLDOWN: "bold magenta",
            EngineState.CALIBRATING: "bold blue",
            EngineState.PAUSED: "dim yellow",
        }
        state_color = state_colors.get(self.detector.status.state, "white")
        state_str = self.detector.status.state.value

        status_text = Text.from_markup(
            f"\n  [bold]Engine State :[/] [{state_color}]{state_str}[/]\n"
            f"  [bold]Input Device :[/] {self.detector.status.input_device_name[:24]}\n"
            f"  [bold]Clap Count   :[/] {self.detector.status.clap_count_session}\n"
            f"  [bold]Target Apps  :[/] {len([a for a in self.config.apps if a.enabled])} Enabled\n"
            f"  [bold]Voice Engine :[/] {'[green]ON[/]' if self.config.voice.enabled else '[dim]OFF[/]'}\n"
        )
        layout["status_panel"].update(Panel(status_text, title="[bold]System Status[/]", border_style="cyan"))

        log_content = "\n".join(self.log_messages[-5:]) if self.log_messages else "[dim]Awaiting acoustic trigger...[/]"
        footer_text = Text.from_markup(
            f"{log_content}\n\n"
            f"[bold cyan]Hotkeys:[/] [bold][T][/] Test Launch  |  [bold][C][/] Calibrate Noise  |  [bold][P][/] Toggle 1/2 Clap  |  [bold][Q][/] Quit"
        )
        layout["footer"].update(Panel(footer_text, title="[bold]Live Event Stream & Controls[/]", border_style="blue"))

        return layout

    def _handle_keys(self) -> None:
        if msvcrt.kbhit():
            key = msvcrt.getch()
            if key in (b"q", b"Q", b"\x03"):
                self.running = False
            elif key in (b"t", b"T"):
                self._add_log("[bold green]Manual Trigger Triggered by User[/]")
                self.event_bus.publish(
                    LaunchTriggeredEvent(trigger_source="KEYBOARD_TEST", timestamp=time.time())
                )
            elif key in (b"c", b"C"):
                self._add_log("[bold blue]Running room noise calibration...[/]")
                self.detector._calibrate_sync()
                self._add_log(f"[bold blue]Calibration done:[/] Peak={self.detector.status.peak_threshold:.2f}")
            elif key in (b"p", b"P"):
                if self.config.audio.pattern == ClapPattern.DOUBLE_CLAP:
                    self.config.audio.pattern = ClapPattern.SINGLE_CLAP
                else:
                    self.config.audio.pattern = ClapPattern.DOUBLE_CLAP
                self._add_log(f"Pattern switched to [bold]{self.config.audio.pattern.value}[/]")

    def run(self) -> None:
        self.detector.start()
        self._add_log("[bold green]I.D.L.E. Online and Listening[/]")

        with Live(self._build_layout(), refresh_per_second=15, console=self.console, screen=True) as live:
            while self.running:
                self._handle_keys()
                live.update(self._build_layout())
                time.sleep(0.06)

        self.detector.stop()
