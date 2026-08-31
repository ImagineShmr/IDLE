from __future__ import annotations

import os
from pathlib import Path
from typing import List, Optional

from rich.console import Console
from rich.prompt import Prompt
from rich.table import Table

from idle_engine.config import AppTargetConfig, IdleConfig
from idle_engine.core.state import AppType
from idle_engine.launcher.discovery import AppScanner, DiscoveredApp, resolve_process_match

console = Console()


def print_configured_apps_table(config: IdleConfig) -> None:
    table = Table(title="[bold cyan]I.D.L.E. Configured Workspace Applications[/]", border_style="cyan")
    table.add_column("#", style="bold yellow", width=4, justify="center")
    table.add_column("App Name", style="bold white", width=18)
    table.add_column("Type", style="dim cyan", width=12)
    table.add_column("Status", width=10, justify="center")
    table.add_column("Delay", style="dim", width=8, justify="right")
    table.add_column("Maximized", style="dim", width=10, justify="center")
    table.add_column("Target Executable / URL", style="green")

    for idx, app in enumerate(config.apps, start=1):
        status_badge = "[bold green]ENABLED[/]" if app.enabled else "[dim red]DISABLED[/]"
        max_badge = "[cyan]YES[/]" if app.maximize else "[dim]NO[/]"
        args_preview = f" ({' '.join(app.args[:2])})" if app.args else ""
        target_disp = f"{app.target}{args_preview}"
        table.add_row(
            str(idx),
            app.name,
            app.app_type.value,
            status_badge,
            f"{app.delay_ms}ms",
            max_badge,
            target_disp,
        )

    console.print()
    console.print(table)
    console.print()


def print_discovered_apps_table(apps: List[DiscoveredApp], title: str = "Discovered User Applications on PC") -> None:
    table = Table(title=f"[bold green]{title} ({len(apps)} found)[/]", border_style="green")
    table.add_column("#", style="bold yellow", width=4, justify="center")
    table.add_column("Application Name", style="bold white", width=28)
    table.add_column("Category", style="bold cyan", width=22)
    table.add_column("Executable Path", style="dim green")

    for idx, app in enumerate(apps, start=1):
        table.add_row(
            str(idx),
            app.name,
            app.category,
            app.target,
        )

    console.print()
    console.print(table)
    console.print()


def add_app_to_config(
    config: IdleConfig,
    query_or_name: str,
    target: Optional[str] = None,
    args: Optional[List[str]] = None,
    app_type: Optional[AppType] = None,
    delay_ms: int = 250,
    maximize: bool = True,
    config_path: Optional[Path] = None,
) -> tuple[bool, str]:
    scanner = AppScanner()

    # If target is provided explicitly
    if target:
        is_url = target.startswith("http://") or target.startswith("https://")
        final_type = app_type or (AppType.URL if is_url else AppType.EXECUTABLE)
        final_args = args or []
        # Check if URL can be launched via Chrome / Edge PWA
        if is_url:
            prog_files = os.environ.get("ProgramFiles", r"C:\Program Files")
            chrome_path = os.path.join(prog_files, "Google", "Chrome", "Application", "chrome.exe")
            if os.path.exists(chrome_path):
                final_type = AppType.EXECUTABLE
                app_target = chrome_path
                final_args = [f"--app={target}"]
                if maximize:
                    final_args.append("--start-maximized")
            else:
                app_target = target
        else:
            app_target = target

        proc_match = resolve_process_match(app_target, final_args)

        new_app = AppTargetConfig(
            name=query_or_name,
            target=app_target,
            app_type=final_type,
            args=final_args,
            enabled=True,
            delay_ms=delay_ms,
            process_match=proc_match,
            working_directory=str(Path(app_target).parent) if not is_url else None,
            maximize=maximize,
        )
        config.apps.append(new_app)
        config.save_to_file(config_path)
        return True, f"Added \"{query_or_name}\" -> {app_target}"

    # Auto-discover by name query
    discovered = scanner.find_app_by_name(query_or_name)
    if not discovered:
        return False, f"Could not find any installed application matching \"{query_or_name}\". Please specify full executable path."

    proc_match = resolve_process_match(discovered.target, args or discovered.args)
    new_app = AppTargetConfig(
        name=discovered.name,
        target=discovered.target,
        app_type=discovered.app_type,
        args=list(args or discovered.args or []),
        enabled=True,
        delay_ms=delay_ms,
        process_match=proc_match,
        working_directory=discovered.working_dir or str(Path(discovered.target).parent),
        maximize=maximize,
    )

    # Check if app is already configured
    for existing in config.apps:
        if existing.name.lower() == discovered.name.lower():
            return False, f"Application \"{discovered.name}\" is already in your workspace config."

    config.apps.append(new_app)
    config.save_to_file(config_path)
    return True, f"Found and added \"{discovered.name}\" ({discovered.target})"


def remove_app_from_config(config: IdleConfig, identifier: str, config_path: Optional[Path] = None) -> tuple[bool, str]:
    if not config.apps:
        return False, "No applications currently configured."

    # Try matching index
    if identifier.isdigit():
        idx = int(identifier) - 1
        if 0 <= idx < len(config.apps):
            removed = config.apps.pop(idx)
            config.save_to_file(config_path)
            return True, f"Removed [{idx + 1}] \"{removed.name}\""
        return False, f"Index {identifier} out of range (1 to {len(config.apps)})."

    # Try matching name
    target_lower = identifier.lower().strip()
    for idx, app in enumerate(config.apps):
        if app.name.lower() == target_lower or target_lower in app.name.lower():
            removed = config.apps.pop(idx)
            config.save_to_file(config_path)
            return True, f"Removed \"{removed.name}\""

    return False, f"No configured app matching \"{identifier}\"."


def toggle_app_state(config: IdleConfig, identifier: str, enable: Optional[bool] = None, config_path: Optional[Path] = None) -> tuple[bool, str]:
    target_app: Optional[AppTargetConfig] = None

    if identifier.isdigit():
        idx = int(identifier) - 1
        if 0 <= idx < len(config.apps):
            target_app = config.apps[idx]
        else:
            return False, f"Index {identifier} out of range."
    else:
        target_lower = identifier.lower().strip()
        for app in config.apps:
            if app.name.lower() == target_lower or target_lower in app.name.lower():
                target_app = app
                break

    if not target_app:
        return False, f"No configured app matching \"{identifier}\"."

    if enable is None:
        target_app.enabled = not target_app.enabled
    else:
        target_app.enabled = enable

    config.save_to_file(config_path)
    state_str = "ENABLED" if target_app.enabled else "DISABLED"
    return True, f"App \"{target_app.name}\" is now {state_str}."


def run_interactive_app_config(config: IdleConfig) -> None:
    scanner = AppScanner()
    console.print("\n[bold cyan]══════════════════════════════════════════════════════[/]")
    console.print("[bold cyan]       I.D.L.E. WORKSPACE APP CONFIGURATION           [/]")
    console.print("[bold cyan]══════════════════════════════════════════════════════[/]")

    while True:
        print_configured_apps_table(config)
        console.print("[bold]Options:[/]")
        console.print("  [bold yellow][1-9][/]   : Toggle Enable/Disable an app by index")
        console.print("  [bold green][A][/]     : Add a new app (Search installed PC apps or enter path/URL)")
        console.print("  [bold red][D][/]     : Delete/Remove an app from config")
        console.print("  [bold cyan][S][/]     : Scan & Browse all installed apps on PC")
        console.print("  [bold white][Q][/]     : Save & Return\n")

        try:
            choice = Prompt.ask("Select an option", default="Q").strip()
        except (KeyboardInterrupt, EOFError):
            break

        if choice.upper() == "Q":
            break

        elif choice.isdigit():
            success, msg = toggle_app_state(config, choice)
            console.print(f"[{'green' if success else 'red'}]{msg}[/]")

        elif choice.upper() == "A":
            try:
                query = Prompt.ask("\nEnter App Name, Search Query, Executable Path, or Web URL").strip()
                if query:
                    success, msg = add_app_to_config(config, query)
                    console.print(f"[{'green' if success else 'red'}]{msg}[/]")
            except (KeyboardInterrupt, EOFError):
                pass

        elif choice.upper() == "D":
            try:
                target = Prompt.ask("\nEnter App Index # or Name to remove").strip()
                if target:
                    success, msg = remove_app_from_config(config, target)
                    console.print(f"[{'green' if success else 'red'}]{msg}[/]")
            except (KeyboardInterrupt, EOFError):
                pass

        elif choice.upper() == "S":
            console.print("\n[cyan]Scanning PC for installed applications...[/]")
            discovered = scanner.scan_installed_apps()
            print_discovered_apps_table(discovered)
            try:
                pick = Prompt.ask("Enter # of app to add to workspace (or press Enter to cancel)", default="").strip()
                if pick.isdigit():
                    idx = int(pick) - 1
                    if 0 <= idx < len(discovered):
                        app = discovered[idx]
                        success, msg = add_app_to_config(config, app.name, target=app.target)
                        console.print(f"[{'green' if success else 'red'}]{msg}[/]")
            except (KeyboardInterrupt, EOFError):
                pass
