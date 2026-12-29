from __future__ import annotations

import msvcrt
import time
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

from rich.align import Align
from rich.console import Console
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from idle_engine.audio.detector import AudioDetector
from idle_engine.audio.voice import VoiceEngine
from idle_engine.config import AppTargetConfig, IdleConfig
from idle_engine.core.events import (
    AudioFrameEvent,
    ClapDetectedEvent,
    EventBus,
    LaunchProgressEvent,
    LaunchTriggeredEvent,
    StateChangedEvent,
    VoiceKeywordDetectedEvent,
)
from idle_engine.core.state import AppType, ClapPattern, EngineState, TriggerMode
from idle_engine.launcher.discovery import AppScanner, resolve_process_match
from idle_engine.launcher.executor import LaunchExecutor


def _truncate_text(text: str, max_len: int) -> str:
    if len(text) <= max_len:
        return text
    if max_len <= 3:
        return text[:max_len]
    return text[: max_len - 3] + "..."


@dataclass
class SelectableAppItem:
    name: str
    target: str
    category: str
    app_type: AppType = AppType.EXECUTABLE
    args: Optional[List[str]] = None
    is_configured: bool = False
    is_enabled: bool = False
    process_match: Optional[str] = None
    working_directory: Optional[str] = None
    delay_ms: int = 250
    maximize: bool = True

    def __post_init__(self):
        if self.args is None:
            self.args = []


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
        self.view_mode: str = "DASHBOARD"  # "DASHBOARD", "APPS", "CONFIRM_CHANGES"

        self.current_peak = 0.0
        self.current_filt_peak = 0.0
        self.current_rms = 0.0
        self.current_crest = 1.0
        self.current_in_band = 0.0
        self.current_speech_ratio = 0.0
        self.last_impulse_flash = 0.0

        self.log_messages: List[str] = []
        self.scroll_offset: int = 0

        # Application Selector State
        self.scanner = AppScanner()
        self.catalog_items: List[SelectableAppItem] = []
        self.app_cursor_index: int = 0
        self.app_category_filter: str = "ALL"
        self.app_feedback_msg: str = ""
        self.has_unsaved_changes: bool = False
        self.staged_diff: Tuple[List[str], List[str], int] = ([], [], 0)

        self.event_bus.subscribe(AudioFrameEvent, self._on_audio_frame)
        self.event_bus.subscribe(ClapDetectedEvent, self._on_clap_detected)
        self.event_bus.subscribe(VoiceKeywordDetectedEvent, self._on_voice_keyword)
        self.event_bus.subscribe(LaunchTriggeredEvent, self._on_launch_triggered)
        self.event_bus.subscribe(StateChangedEvent, self._on_state_changed)
        self.event_bus.subscribe(LaunchProgressEvent, self._on_launch_progress)

    def _refresh_app_catalog(self) -> None:
        scanned = self.scanner.scan_installed_apps()
        catalog: List[SelectableAppItem] = []
        seen_names = set()
        seen_targets = set()

        # 1. Configured apps currently in workspace
        for app in self.config.apps:
            name_key = app.name.lower().strip()
            t_key = app.target.lower().strip()
            if name_key in seen_names:
                continue
            seen_names.add(name_key)
            # Only track standalone binaries in seen_targets so PWAs don't block standard browsers (e.g. Google Chrome)
            if not any(str(arg).startswith("--app=") for arg in app.args):
                seen_targets.add(t_key)

            cat = "Configured"
            for s in scanned:
                if s.target.lower() == t_key or s.name.lower() == name_key:
                    cat = s.category
                    break
            if app.app_type == AppType.URL or any("--app=" in arg for arg in app.args):
                if cat == "Configured":
                    cat = "Web Browser"

            proc_match = resolve_process_match(app.target, app.args) or app.process_match

            catalog.append(
                SelectableAppItem(
                    name=app.name,
                    target=app.target,
                    category=cat,
                    app_type=app.app_type,
                    args=list(app.args),
                    is_configured=True,
                    is_enabled=app.enabled,
                    process_match=proc_match,
                    working_directory=app.working_directory,
                    delay_ms=app.delay_ms,
                    maximize=app.maximize,
                )
            )

        # 2. Add all remaining installed PC apps
        for s in scanned:
            name_key = s.name.lower().strip()
            t_key = s.target.lower().strip()
            if name_key not in seen_names and (t_key not in seen_targets or name_key in ("google chrome", "microsoft edge", "firefox")):
                seen_names.add(name_key)
                seen_targets.add(t_key)
                catalog.append(
                    SelectableAppItem(
                        name=s.name,
                        target=s.target,
                        category=s.category,
                        app_type=s.app_type,
                        args=list(s.args or []),
                        is_configured=False,
                        is_enabled=False,
                        process_match=resolve_process_match(s.target, s.args),
                        working_directory=s.working_dir or str(Path(s.target).parent),
                        delay_ms=250,
                        maximize=True,
                    )
                )

        self.catalog_items = catalog
        self.has_unsaved_changes = False

    def _get_filtered_catalog(self) -> List[SelectableAppItem]:
        if self.app_category_filter == "ALL":
            return self.catalog_items
        if self.app_category_filter == "CHECKED ONLY":
            return [a for a in self.catalog_items if a.is_enabled]
        return [a for a in self.catalog_items if a.category.upper() == self.app_category_filter.upper()]

    def _toggle_app_selection(self) -> None:
        filtered = self._get_filtered_catalog()
        if not filtered or self.app_cursor_index >= len(filtered):
            return

        item = filtered[self.app_cursor_index]
        item.is_enabled = not item.is_enabled
        self.has_unsaved_changes = True

        state_badge = "[bold green]CHECKED[/]" if item.is_enabled else "[dim]UNCHECKED[/]"
        self.app_feedback_msg = f"Staged: {item.name} -> {state_badge}  [bold yellow](Press ENTER to confirm)[/]"

    def _prepare_save_confirmation(self) -> None:
        prev_enabled = {a.name for a in self.config.apps if a.enabled}
        staged_enabled = {item.name for item in self.catalog_items if item.is_enabled}

        added_names = sorted(list(staged_enabled - prev_enabled))
        removed_names = sorted(list(prev_enabled - staged_enabled))

        if not added_names and not removed_names:
            self.view_mode = "DASHBOARD"
            self.app_feedback_msg = ""
            self._add_log("[dim]No workspace changes to apply. Returned to Dashboard.[/]")
            return

        self.staged_diff = (added_names, removed_names, len(staged_enabled))
        self.view_mode = "CONFIRM_CHANGES"

    def _confirm_and_save_selection(self) -> None:
        active_items = [item for item in self.catalog_items if item.is_enabled]
        new_apps: List[AppTargetConfig] = []
        saved_names = set()

        for item in active_items:
            name_key = item.name.lower().strip()
            if name_key in saved_names:
                continue
            saved_names.add(name_key)

            existing = next(
                (a for a in self.config.apps if a.name.lower().strip() == name_key),
                None,
            )
            proc_match = resolve_process_match(item.target, item.args) or item.process_match
            if existing:
                existing.enabled = True
                existing.process_match = proc_match
                new_apps.append(existing)
            else:
                new_apps.append(
                    AppTargetConfig(
                        name=item.name,
                        target=item.target,
                        app_type=item.app_type,
                        args=list(item.args or []),
                        enabled=True,
                        delay_ms=item.delay_ms,
                        process_match=proc_match,
                        working_directory=item.working_directory or str(Path(item.target).parent),
                        maximize=item.maximize,
                    )
                )

        self.config.apps = new_apps
        self.config.save_to_file()
        self.executor.apps = self.config.apps
        self.has_unsaved_changes = False

        added, removed, total = self.staged_diff
        summary_parts = []
        if added:
            summary_parts.append(f"+Added: {', '.join(added)}")
        if removed:
            summary_parts.append(f"-Removed: {', '.join(removed)}")
        diff_str = " | ".join(summary_parts) if summary_parts else "Updated"

        self._add_log(f"[bold green]✓ Saved workspace ({total} apps active): {diff_str}[/]")
        self.view_mode = "DASHBOARD"

    def _cycle_category_filter(self) -> None:
        filters = [
            "ALL",
            "CHECKED ONLY",
            "DEVELOPER / IDE",
            "WEB BROWSER",
            "COMMUNICATION",
            "PRODUCTIVITY & OFFICE",
            "DESIGN & MEDIA",
            "APPLICATION",
        ]
        try:
            curr_idx = filters.index(self.app_category_filter)
            self.app_category_filter = filters[(curr_idx + 1) % len(filters)]
        except ValueError:
            self.app_category_filter = "ALL"
        self.app_cursor_index = 0

    def _on_audio_frame(self, event: AudioFrameEvent) -> None:
        self.current_peak = event.metrics.peak
        self.current_filt_peak = event.metrics.filt_peak
        self.current_rms = event.metrics.rms
        self.current_crest = event.metrics.crest_factor
        self.current_in_band = event.metrics.in_band_ratio
        self.current_speech_ratio = event.metrics.speech_ratio
        if event.metrics.is_transient:
            self.last_impulse_flash = time.time()

    def _on_clap_detected(self, event: ClapDetectedEvent) -> None:
        pattern_desc = "Double Clap 1/2" if event.clap_index == 1 else "Double Clap 2/2 CONFIRMED"
        if event.pattern == "SINGLE_CLAP":
            pattern_desc = "Single Clap TRIGGERED"
        self._add_log(
            f"[bold yellow]⚡ CLAP #{event.clap_index}[/] ({pattern_desc}) [dim]Peak: {event.peak:.2f}, Crest: {event.crest_factor:.1f}[/]"
        )

    def _on_voice_keyword(self, event: VoiceKeywordDetectedEvent) -> None:
        self._add_log(
            f"[bold cyan]🗣️ KEYWORD MATCH:[/] \"[bold white]{event.keyword}[/]\" [dim](Confidence: {int(event.confidence * 100)}%)[/]"
        )

    def _on_launch_triggered(self, event: LaunchTriggeredEvent) -> None:
        self._add_log(f"[bold cyan]🚀 PROTOCOL FIRED[/] via {event.trigger_source}! Launching workspace apps...")
        self.executor.launch_all()
        self.detector.trigger_cooldown()

    def _on_state_changed(self, event: StateChangedEvent) -> None:
        self._add_log(f"[dim]State:[/] {event.old_state.value} -> [bold]{event.new_state.value}[/] ({event.reason})")

    def _on_launch_progress(self, event: LaunchProgressEvent) -> None:
        color = "green" if not event.error else "red"
        status_text = event.status if not event.error else f"Error: {event.error}"
        self._add_log(f"  [{color}]•[/] {event.app_name} [{event.index}/{event.total}]: {status_text}")

    def _add_log(self, msg: str) -> None:
        timestamp = time.strftime("%H:%M:%S")
        self.log_messages.append(f"[dim]{timestamp}[/] {msg}")
        if self.scroll_offset > 0:
            self.scroll_offset += 1
        if len(self.log_messages) > 300:
            self.log_messages.pop(0)

    def _generate_vu_meter(self, level: float, threshold: float, width: int = 24) -> str:
        clamped = max(0.0, min(1.0, level))
        fill_count = int(clamped * width)
        thresh_pos = int(max(0.0, min(1.0, threshold)) * width)

        chars = []
        for i in range(width):
            if i == thresh_pos:
                chars.append("[bold red]|[/]")
            elif i < fill_count:
                if i > width * 0.7:
                    chars.append("[red]█[/]")
                elif i > width * 0.4:
                    chars.append("[yellow]█[/]")
                else:
                    chars.append("[green]█[/]")
            else:
                chars.append("[dim]░[/]")
        return "".join(chars)

    def _get_app_summary(self) -> str:
        active_apps = []
        inactive_apps = []
        for app in self.config.apps:
            if not app.enabled:
                continue
            if self.executor.is_app_running(app):
                active_apps.append(app.name)
            else:
                inactive_apps.append(app.name)

        active_count = len(active_apps)
        inactive_count = len(inactive_apps)

        if inactive_count == 0:
            return f"[bold green]{active_count} Running (All Active)[/]"

        names_str = ", ".join(inactive_apps)
        if len(names_str) > 26:
            names_str = names_str[:23] + "..."

        return f"[bold green]{active_count} Running[/], [dim yellow]{inactive_count} Inactive[/] [dim red]({names_str})[/]"

    def _build_confirm_layout(self) -> Layout:
        added, removed, total_active = self.staged_diff
        layout = Layout()
        layout.split_column(
            Layout(name="header", size=3),
            Layout(name="body", ratio=1),
            Layout(name="controls", size=3),
        )

        header_text = Text.from_markup(
            "[bold cyan]⚡ I.D.L.E. - CONFIRM WORKSPACE CHANGES[/]  |  [bold yellow]Review & Save to idle_config.yaml[/]"
        )
        layout["header"].update(Panel(Align.center(header_text), border_style="cyan", padding=(0, 1)))

        lines: List[str] = [
            "\n[bold white]Review the applications to be updated in your workspace trigger:[/]\n"
        ]

        if added:
            lines.append(f"[bold green]＋ ADD TO WORKSPACE ({len(added)}):[/]")
            for name in added:
                lines.append(f"   [bold green]•[/] [bold white]{name}[/]")
            lines.append("")

        if removed:
            lines.append(f"[bold red]－ REMOVE FROM WORKSPACE ({len(removed)}):[/]")
            for name in removed:
                lines.append(f"   [bold red]•[/] [dim white]{name}[/]")
            lines.append("")

        lines.append(f"[bold cyan]Total Active Workspace Apps:[/] [bold green]{total_active} applications[/]\n")

        content = Text.from_markup("\n".join(lines))
        layout["body"].update(
            Panel(
                Align.center(content),
                title="[bold yellow]Pending Workspace Changes[/]",
                border_style="yellow",
                padding=(1, 2),
            )
        )

        controls_markup = (
            "[bold green][ENTER][/] Confirm & Apply (Return to Dashboard)  |  "
            "[bold red][ESC][/] Cancel / Keep Editing  |  "
            "[bold red][Q][/] Quit"
        )
        layout["controls"].update(
            Panel(Align.center(Text.from_markup(controls_markup)), border_style="dim white", padding=(0, 1))
        )

        return layout

    def _build_apps_layout(self) -> Layout:
        height = max(16, self.console.size.height)
        width = max(70, self.console.size.width)
        max_visible_rows = max(4, height - 11)

        layout = Layout()
        layout.split_column(
            Layout(name="header", size=3),
            Layout(name="app_table", ratio=1),
            Layout(name="controls", size=3),
        )

        # Header with styling
        staged_count = sum(1 for a in self.catalog_items if a.is_enabled)
        if self.has_unsaved_changes:
            status_badge = f"[bold yellow]{staged_count} Selected [bold red]*UNSAVED (Press ENTER)*[/][/]"
        else:
            status_badge = f"[bold green]{len(self.config.apps)} Active in Workspace (Saved)[/]"

        header_markup = (
            f"[bold cyan]⚡ I.D.L.E. - APPLICATION SELECTOR[/]  |  "
            f"[bold yellow]Filter: [{self.app_category_filter}][/]  |  "
            f"{status_badge}"
        )
        layout["header"].update(Panel(Align.center(Text.from_markup(header_markup)), border_style="cyan", padding=(0, 1)))

        # Filtered Items & Strict Scrolling Window
        filtered = self._get_filtered_catalog()
        total_items = len(filtered)

        if total_items > 0:
            self.app_cursor_index = max(0, min(self.app_cursor_index, total_items - 1))
            start_idx = max(0, min(self.app_cursor_index - (max_visible_rows // 2), total_items - max_visible_rows))
            end_idx = min(total_items, start_idx + max_visible_rows)
            visible_items = filtered[start_idx:end_idx]
        else:
            visible_items = []
            start_idx = 0
            end_idx = 0

        # Fixed column widths so table NEVER shifts when scrolling
        col_state_w = 10
        col_name_w = 24
        col_cat_w = 20
        col_path_w = max(18, width - 2 - col_state_w - col_name_w - col_cat_w - 10)

        table = Table(box=None, expand=True, pad_edge=False)
        table.add_column(" ", width=2, justify="center", no_wrap=True)
        table.add_column("State", width=col_state_w, justify="center", no_wrap=True)
        table.add_column("Application Name", style="bold white", width=col_name_w, no_wrap=True)
        table.add_column("Category", style="cyan", width=col_cat_w, no_wrap=True)
        table.add_column("Executable / Target Path", style="dim green", width=col_path_w, no_wrap=True)

        for rel_idx, app in enumerate(visible_items):
            abs_idx = start_idx + rel_idx
            is_cursor = (abs_idx == self.app_cursor_index)
            cursor_symbol = "[bold yellow]►[/]" if is_cursor else " "

            if app.is_enabled:
                state_str = "[bold green][X] ON [/]"
            else:
                state_str = "[dim][ ] OFF[/]"

            trunc_name = _truncate_text(app.name, col_name_w - 2)
            trunc_cat = _truncate_text(app.category, col_cat_w - 2)
            trunc_path = _truncate_text(app.target, col_path_w - 2)

            name_style = "bold yellow" if is_cursor else ("bold white" if app.is_enabled else "white")
            table.add_row(
                cursor_symbol,
                state_str,
                f"[{name_style}]{trunc_name}[/]",
                trunc_cat,
                trunc_path,
            )

        pos_str = f"({self.app_cursor_index + 1}/{total_items})" if total_items > 0 else "(0 apps)"
        feedback_str = f"  •  {self.app_feedback_msg}" if self.app_feedback_msg else ""
        layout["app_table"].update(
            Panel(
                table,
                title=f"[bold cyan]Selectable Applications {pos_str}[/] [dim]Filter: {self.app_category_filter}[/]{feedback_str}",
                border_style="cyan",
                padding=(0, 1),
            )
        )

        controls_markup = (
            "[bold cyan][↑][/]/[bold cyan][↓][/] Navigate  |  "
            "[bold yellow][SPACE][/] Select/Unselect  |  "
            "[bold green][ENTER][/] Confirm Changes  |  "
            "[bold yellow][TAB][/] Filter  |  "
            "[bold magenta][R][/] Reset Session  |  "
            "[bold cyan][ESC][/]/[bold cyan][A][/] Back  |  "
            "[bold red][Q][/] Quit"
        )
        layout["controls"].update(
            Panel(Align.center(Text.from_markup(controls_markup)), border_style="dim white", padding=(0, 1))
        )

        return layout

    def _build_dashboard_layout(self) -> Layout:
        height = max(18, self.console.size.height)
        
        middle_size = 9
        header_size = 3
        footer_controls_size = 3
        log_panel_size = max(5, height - header_size - middle_size - footer_controls_size)

        layout = Layout()
        layout.split_column(
            Layout(name="header", size=header_size),
            Layout(name="middle", size=middle_size),
            Layout(name="logs", size=log_panel_size),
            Layout(name="controls", size=footer_controls_size),
        )

        layout["middle"].split_row(
            Layout(name="vu_panel", ratio=1),
            Layout(name="status_panel", ratio=1),
        )

        # Header
        header_text = Text()
        header_text.append("⚡ I.D.L.E. - INTELLIGENT DIGITAL LAUNCH ENGINE", style="bold cyan")
        header_text.append(" | ", style="dim")
        header_text.append("Acoustic & Voice Workspace Orchestrator", style="italic gold1")
        layout["header"].update(Panel(Align.center(header_text), border_style="cyan", padding=(0, 1)))

        # Audio Signal Panel
        thresh = self.detector.status.peak_threshold
        vu_bar = self._generate_vu_meter(self.current_peak, thresh, width=22)
        flash_active = (time.time() - self.last_impulse_flash) < 0.25
        flash_indicator = " [bold red blink]⚡ CLAP IMPULSE![/]" if flash_active else ""

        is_voice = self.current_peak > 0.05 and self.current_speech_ratio > 1.0
        filter_status = "[bold yellow]🗣️ Voice Listening[/]" if is_voice else "[green]Ready[/]"

        vu_text = Text.from_markup(
            f"  [bold cyan]Input Level :[/] [{vu_bar}]{flash_indicator}\n"
            f"  [dim]Peak Level  :[/] {self.current_peak:5.2f}  (Threshold: [bold red]{thresh:4.2f}[/])\n"
            f"  [dim]RMS Energy  :[/] {self.current_rms:5.3f}  (Noise: {self.detector.status.baseline_noise_rms:5.3f})\n"
            f"  [dim]Crest Ratio :[/] {self.current_crest:5.1f}  (Threshold: {self.detector.status.crest_threshold:4.1f})\n"
            f"  [dim]Anti-Speech :[/] {filter_status} [dim](Ratio: {self.current_speech_ratio:4.1f})[/]"
        )
        layout["vu_panel"].update(Panel(vu_text, title="[bold green]Acoustic Signal & Anti-Voice[/]", border_style="green", padding=(0, 1)))

        # Live Status Panel
        state = self.detector.status.state
        paused_label = (
            "[bold yellow]⏸ WAITING FOR MIC[/]"
            if self.detector.status.input_device_index is None
            else "[dim yellow]⏸ PAUSED[/]"
        )
        state_displays = {
            EngineState.IDLE: ("[dim]IDLE (Paused)[/]", "dim"),
            EngineState.LISTENING: ("[bold green]● LISTENING[/]", "green"),
            EngineState.CLAP_PENDING: ("[bold yellow blink]⚡ CLAP 1 (Clap again!)[/]", "yellow"),
            EngineState.LAUNCHING: ("[bold cyan blink]🚀 LAUNCHING WORKSPACE[/]", "cyan"),
            EngineState.COOLDOWN: ("[bold magenta]⏳ COOLDOWN (Safety guard)[/]", "magenta"),
            EngineState.CALIBRATING: ("[bold blue]⚙ CALIBRATING (Measuring room)[/]", "blue"),
            EngineState.PAUSED: (paused_label, "yellow"),
        }
        state_text, border_color = state_displays.get(state, (str(state.value), "white"))
        app_summary = self._get_app_summary()

        mode_displays = {
            TriggerMode.HYBRID: "[bold green]HYBRID (Clap & Voice)[/]",
            TriggerMode.VOICE_ONLY: "[bold yellow]VOICE ONLY (Coffee Shop)[/]",
            TriggerMode.CLAP_ONLY: "[bold cyan]CLAP ONLY[/]",
        }
        mode_text = mode_displays.get(self.detector.status.trigger_mode, str(self.detector.status.trigger_mode.value))
        kw_previews = [f'"{kw}"' for kw in self.config.keywords.keywords[:2]]
        keywords_preview = ", ".join(kw_previews)

        status_text = Text.from_markup(
            f"  [bold]State      :[/] {state_text}\n"
            f"  [bold]Mode       :[/] {mode_text}\n"
            f"  [bold]Keywords   :[/] [italic cyan]{keywords_preview}[/]\n"
            f"  [bold]Triggers   :[/] [bold yellow]{self.detector.status.clap_count_session}[/] claps, [bold cyan]{self.detector.status.voice_trigger_count}[/] voice\n"
            f"  [bold]Apps Status:[/] {app_summary}"
        )
        layout["status_panel"].update(Panel(status_text, title="[bold cyan]Live System Status[/]", border_style=border_color, padding=(0, 1)))

        # Event Log with Scroll Support
        available_log_lines = max(2, log_panel_size - 2)
        total_logs = len(self.log_messages)

        if total_logs == 0:
            log_display = "[dim]Awaiting impulses or keywords... (Clap or say \"wake up\" / \"les gro\")[/]"
            scroll_status = "[dim]• Live[/]"
        else:
            max_offset = max(0, total_logs - available_log_lines)
            self.scroll_offset = max(0, min(self.scroll_offset, max_offset))

            end_idx = total_logs - self.scroll_offset
            start_idx = max(0, end_idx - available_log_lines)
            visible_slice = self.log_messages[start_idx:end_idx]
            log_display = "\n".join(visible_slice)

            if self.scroll_offset > 0:
                scroll_status = f"[bold yellow]• Scrolled ({start_idx + 1}-{end_idx} of {total_logs}, use ↑/↓)[/]"
            else:
                scroll_status = f"[dim]• Live ({total_logs} events)[/]"

        layout["logs"].update(
            Panel(
                Text.from_markup(log_display),
                title=f"[bold]Event Stream & Telemetry[/] {scroll_status}",
                border_style="blue",
                padding=(0, 1),
            )
        )

        controls_markup = (
            "[bold cyan][T][/] Test  |  "
            "[bold cyan][C][/] Calib  |  "
            "[bold cyan][M][/] Mode  |  "
            "[bold cyan][A][/] Apps  |  "
            "[bold cyan][P][/] Pattern  |  "
            "[bold cyan][R][/] Reset  |  "
            "[bold cyan][+][/]/[bold cyan][-][/] Sens  |  "
            "[bold cyan][↑][/]/[bold cyan][↓][/] Scroll  |  "
            "[bold cyan][Q][/] Quit"
        )
        layout["controls"].update(
            Panel(Align.center(Text.from_markup(controls_markup)), border_style="dim white", padding=(0, 1))
        )

        return layout

    def _build_layout(self) -> Layout:
        if self.view_mode == "CONFIRM_CHANGES":
            return self._build_confirm_layout()
        if self.view_mode == "APPS":
            return self._build_apps_layout()
        return self._build_dashboard_layout()

    def _handle_keys(self) -> None:
        while msvcrt.kbhit():
            ch = msvcrt.getch()

            # Handle keys in CONFIRM_CHANGES mode
            if self.view_mode == "CONFIRM_CHANGES":
                if ch in (b"\r", b"\n"):  # ENTER to confirm & auto return to Dashboard
                    self._confirm_and_save_selection()
                elif ch in (b"\x1b", b"a", b"A"):  # ESC to cancel and go back to editing
                    self.view_mode = "APPS"
                    self.app_feedback_msg = "Changes not saved. Continue editing."
                elif ch in (b"q", b"Q", b"\x03"):
                    self.running = False
                continue

            # Handle keys in APPS mode
            if self.view_mode == "APPS":
                if ch in (b"\x00", b"\xe0"):
                    ext = msvcrt.getch()
                    filtered = self._get_filtered_catalog()
                    max_idx = max(0, len(filtered) - 1)
                    if ext == b"H":  # Up arrow
                        self.app_cursor_index = max(0, self.app_cursor_index - 1)
                    elif ext == b"P":  # Down arrow
                        self.app_cursor_index = min(max_idx, self.app_cursor_index + 1)
                    elif ext == b"I":  # Page Up
                        self.app_cursor_index = max(0, self.app_cursor_index - 8)
                    elif ext == b"Q":  # Page Down
                        self.app_cursor_index = min(max_idx, self.app_cursor_index + 8)
                    elif ext == b"G":  # Home
                        self.app_cursor_index = 0
                    elif ext == b"O":  # End
                        self.app_cursor_index = max_idx
                elif ch in (b"\x1b", b"a", b"A"):  # ESC or A to return to Dashboard
                    self.view_mode = "DASHBOARD"
                    self.app_feedback_msg = ""
                    self._add_log("[bold green]Returned to Live Telemetry Dashboard.[/]")
                elif ch == b" ":  # Spacebar to toggle selection checkmark
                    self._toggle_app_selection()
                elif ch in (b"\r", b"\n"):  # ENTER to preview and confirm changes
                    self._prepare_save_confirmation()
                elif ch == b"\t":  # Tab to cycle category filter
                    self._cycle_category_filter()
                elif ch in (b"k", b"K", b"w", b"W"):
                    self.app_cursor_index = max(0, self.app_cursor_index - 1)
                elif ch in (b"j", b"J", b"s", b"S"):
                    filtered = self._get_filtered_catalog()
                    self.app_cursor_index = min(max(0, len(filtered) - 1), self.app_cursor_index + 1)
                elif ch in (b"r", b"R"):
                    self.executor.reset_session()
                    self.app_feedback_msg = "App session guard reset."
                    self._add_log("[bold green]App session guard reset. All apps re-armed.[/]")
                elif ch in (b"q", b"Q", b"\x03"):
                    self.running = False
                continue

            # Handle keys in DASHBOARD mode
            if ch in (b"\x00", b"\xe0"):
                ext = msvcrt.getch()
                if ext == b"H":  # Up arrow
                    self.scroll_offset += 3
                elif ext == b"P":  # Down arrow
                    self.scroll_offset = max(0, self.scroll_offset - 3)
                elif ext == b"I":  # Page Up
                    self.scroll_offset += 10
                elif ext == b"Q":  # Page Down
                    self.scroll_offset = max(0, self.scroll_offset - 10)
                elif ext == b"G":  # Home
                    self.scroll_offset = max(0, len(self.log_messages) - 5)
                elif ext == b"O":  # End
                    self.scroll_offset = 0
            elif ch in (b"q", b"Q", b"\x03"):
                self.running = False
            elif ch in (b"a", b"A"):
                self._refresh_app_catalog()
                self.view_mode = "APPS"
                self.app_cursor_index = 0
                self.app_feedback_msg = ""
            elif ch in (b"t", b"T"):
                self._add_log("[bold green]Manual Launch Triggered via Keyboard [T][/]")
                self.event_bus.publish(
                    LaunchTriggeredEvent(trigger_source="KEYBOARD_TEST", timestamp=time.time())
                )
            elif ch in (b"m", b"M"):
                current_mode = self.detector.status.trigger_mode
                mode_cycle = {
                    TriggerMode.HYBRID: TriggerMode.VOICE_ONLY,
                    TriggerMode.VOICE_ONLY: TriggerMode.CLAP_ONLY,
                    TriggerMode.CLAP_ONLY: TriggerMode.HYBRID,
                }
                new_mode = mode_cycle[current_mode]
                self.detector.set_trigger_mode(new_mode)
                self.config.keywords.trigger_mode = new_mode
                self._add_log(f"Trigger Mode switched to [bold yellow]{new_mode.value}[/]")
                self.config.save_to_file()
            elif ch in (b"r", b"R"):
                self.executor.reset_session()
                self._add_log("[bold green]App session guard reset. All apps re-armed for next trigger.[/]")
            elif ch in (b"c", b"C"):
                self._add_log("[bold blue]Starting room noise calibration (remain quiet for 1.5s)...[/]")
                if self.detector._calibrate_sync():
                    self._add_log(
                        f"[bold blue]Calibration completed:[/] Peak={self.detector.status.peak_threshold:.2f}, Crest={self.detector.status.crest_threshold:.1f}"
                    )
                else:
                    self._add_log("[bold red]Calibration skipped: No active microphone detected.[/]")
            elif ch in (b"p", b"P"):
                if self.config.audio.pattern == ClapPattern.DOUBLE_CLAP:
                    self.config.audio.pattern = ClapPattern.SINGLE_CLAP
                else:
                    self.config.audio.pattern = ClapPattern.DOUBLE_CLAP
                self._add_log(f"Trigger pattern switched to [bold cyan]{self.config.audio.pattern.value}[/]")
                self.config.save_to_file()
            elif ch in (b"+", b"="):
                new_thresh = max(0.04, round(self.detector.status.peak_threshold - 0.02, 3))
                self.detector.status.peak_threshold = new_thresh
                self.config.audio.peak_threshold = new_thresh
                self._add_log(f"Sensitivity increased: Peak threshold = [bold red]{new_thresh:.2f}[/]")
                self.config.save_to_file()
            elif ch in (b"-", b"_"):
                new_thresh = round(self.detector.status.peak_threshold + 0.02, 3)
                self.detector.status.peak_threshold = new_thresh
                self.config.audio.peak_threshold = new_thresh
                self._add_log(f"Sensitivity decreased: Peak threshold = [bold red]{new_thresh:.2f}[/]")
                self.config.save_to_file()
            elif ch in (b"k", b"K", b"w", b"W"):
                self.scroll_offset += 1
            elif ch in (b"j", b"J", b"s", b"S"):
                self.scroll_offset = max(0, self.scroll_offset - 1)

    def run(self) -> None:
        self.detector.start()
        if self.detector.status.state == EngineState.LISTENING:
            self._add_log("[bold green]I.D.L.E. Engine Online & Listening[/]")
        else:
            self._add_log(
                "[bold yellow]I.D.L.E. Online (No Microphone Detected - waiting for mic; [T] Test still active)[/]"
            )
        self._add_log(
            f"Mode: [bold yellow]{self.detector.status.trigger_mode.value}[/] | Pattern: [bold cyan]{self.config.audio.pattern.value}[/] | Mic: {self.detector.status.input_device_name}"
        )
        all_kws = [f'"{kw}"' for kw in self.config.keywords.keywords]
        self._add_log(f"Voice Keywords Active: {', '.join(all_kws)}")

        try:
            with Live(self._build_layout(), refresh_per_second=20, console=self.console, screen=True) as live:
                while self.running:
                    self._handle_keys()
                    live.update(self._build_layout())
                    time.sleep(0.05)
        except (KeyboardInterrupt, SystemExit):
            pass
        finally:
            self.detector.stop()
