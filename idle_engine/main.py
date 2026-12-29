from __future__ import annotations

import argparse
import sys
import time

import sounddevice as sd

from idle_engine.audio.detector import AudioDetector
from idle_engine.audio.voice import VoiceEngine
from idle_engine.autostart import disable_autostart, enable_autostart, is_autostart_enabled
from idle_engine.cli_installer import install_cli_tools, is_cli_installed, uninstall_cli_tools
from idle_engine.config import IdleConfig
from idle_engine.core.events import EventBus, LaunchTriggeredEvent
from idle_engine.core.state import TriggerMode
from idle_engine.launcher.app_manager import (
    add_app_to_config,
    print_configured_apps_table,
    print_discovered_apps_table,
    remove_app_from_config,
    run_interactive_app_config,
    toggle_app_state,
)
from idle_engine.launcher.discovery import AppScanner
from idle_engine.launcher.executor import LaunchExecutor
from idle_engine.launcher.registry import AppRegistry
from idle_engine.ui.cli import TerminalHUD


def print_devices() -> None:
    print("\nAvailable Audio Input Devices:")
    try:
        devices = sd.query_devices()
        default_dev = sd.default.device
        default_in = default_dev[0] if hasattr(default_dev, "__getitem__") else default_dev
    except Exception as e:
        print(f"  Unable to query audio devices: {e}\n")
        return

    found = False
    for idx, dev in enumerate(devices):
        if isinstance(dev, dict) and int(dev.get("max_input_channels", 0)) > 0:
            found = True
            default_marker = " (DEFAULT)" if idx == default_in else ""
            print(f"  [{idx:2d}] {dev['name']}{default_marker}")
    if not found:
        print("  (No active audio input devices found)")
    print()


def run_calibrate(config: IdleConfig) -> None:
    print("\n--- I.D.L.E. Room Noise Calibration ---")
    print("Measuring ambient background noise for 1.5 seconds. Please remain silent...")
    event_bus = EventBus()
    detector = AudioDetector(config.audio, event_bus, keywords_config=config.keywords)
    if not detector._calibrate_sync():
        print("[FAIL] No active audio input device detected. Calibration aborted.\n")
        event_bus.stop()
        return
    print("\nCalibration Results:")
    print(f"  Baseline Noise RMS : {detector.status.baseline_noise_rms:.4f}")
    print(f"  Peak Threshold      : {detector.status.peak_threshold:.3f}")
    print(f"  Crest Threshold     : {detector.status.crest_threshold:.1f}")
    config.audio.peak_threshold = detector.status.peak_threshold
    config.audio.crest_threshold = detector.status.crest_threshold
    config.save_to_file()
    event_bus.stop()
    print("Saved calibration to idle_config.yaml!\n")


def run_test_launch(config: IdleConfig) -> None:
    print("\n--- Testing I.D.L.E. Launch Sequence ---")
    event_bus = EventBus()
    registry = AppRegistry(config.apps)
    registry.resolve_missing_paths()
    executor = LaunchExecutor(config.apps, event_bus)

    print("Launching configured applications:")
    results = executor.launch_all(force=True)
    for name, success, msg in results:
        status_symbol = "OK" if success else "FAIL"
        print(f"  [{status_symbol:4s}] {name:15s} -> {msg}")
    print("\nLaunch sequence test completed.\n")


def main() -> None:
    getattr(sys.stdout, "reconfigure", lambda **kw: None)(encoding="utf-8")
    getattr(sys.stderr, "reconfigure", lambda **kw: None)(encoding="utf-8")

    parser = argparse.ArgumentParser(
        prog="idle-engine",
        description="Intelligent Digital Launch Engine (I.D.L.E.) - Acoustic & Voice Workspace Orchestrator",
    )
    parser.add_argument("--hud", action="store_true", help="Launch interactive Terminal HUD (default)")
    parser.add_argument("--daemon", action="store_true", help="Run headlessly in the background")
    parser.add_argument("--test-launch", action="store_true", help="Trigger launch protocol immediately")
    parser.add_argument("--calibrate", action="store_true", help="Calibrate microphone for room noise")
    parser.add_argument("--list-devices", action="store_true", help="List audio input devices")
    parser.add_argument("--device", type=int, default=None, help="Microphone input device index")
    parser.add_argument("--mode", choices=["HYBRID", "VOICE_ONLY", "CLAP_ONLY"], help="Set trigger mode")
    parser.add_argument("--autostart", action="store_true", help="Enable automatic startup with Windows")
    parser.add_argument("--remove-autostart", action="store_true", help="Disable automatic startup with Windows")
    parser.add_argument("--install-cli", action="store_true", help="Register global terminal commands (idle, start-idle, idlex, idle-engine)")
    parser.add_argument("--uninstall-cli", action="store_true", help="Remove global terminal commands")
    parser.add_argument("--status", action="store_true", help="Check system status and configuration")

    # App management arguments
    parser.add_argument("--list-apps", action="store_true", help="List all configured workspace target apps")
    parser.add_argument("--scan-apps", action="store_true", help="Scan and list all installed applications on PC")
    parser.add_argument("--add-app", nargs="+", metavar=("NAME_OR_PATH", "TARGET_URL"), help="Add an app by name, path, or URL to workspace config")
    parser.add_argument("--remove-app", type=str, metavar="NAME_OR_INDEX", help="Remove an app from workspace config")
    parser.add_argument("--enable-app", type=str, metavar="NAME_OR_INDEX", help="Enable a configured app")
    parser.add_argument("--disable-app", type=str, metavar="NAME_OR_INDEX", help="Disable a configured app")
    parser.add_argument("--config-apps", action="store_true", help="Open interactive terminal workspace app manager")

    args = parser.parse_args()

    config = IdleConfig.load_from_file()

    # CLI App Management Commands
    if args.list_apps:
        print_configured_apps_table(config)
        sys.exit(0)

    if args.scan_apps:
        scanner = AppScanner()
        discovered = scanner.scan_installed_apps()
        print_discovered_apps_table(discovered)
        sys.exit(0)

    if args.add_app:
        query_or_name = args.add_app[0]
        explicit_target = args.add_app[1] if len(args.add_app) > 1 else None
        success, msg = add_app_to_config(config, query_or_name, target=explicit_target)
        print(f"[{'OK' if success else 'FAIL'}] {msg}")
        sys.exit(0 if success else 1)

    if args.remove_app:
        success, msg = remove_app_from_config(config, args.remove_app)
        print(f"[{'OK' if success else 'FAIL'}] {msg}")
        sys.exit(0 if success else 1)

    if args.enable_app:
        success, msg = toggle_app_state(config, args.enable_app, enable=True)
        print(f"[{'OK' if success else 'FAIL'}] {msg}")
        sys.exit(0 if success else 1)

    if args.disable_app:
        success, msg = toggle_app_state(config, args.disable_app, enable=False)
        print(f"[{'OK' if success else 'FAIL'}] {msg}")
        sys.exit(0 if success else 1)

    if args.config_apps:
        run_interactive_app_config(config)
        sys.exit(0)

    if args.install_cli:
        success, actions = install_cli_tools()
        if success:
            print("[OK] I.D.L.E. CLI tools installed successfully!")
            for act in actions:
                print(f"  - {act}")
            print("\nYou can now open any Terminal, PowerShell, or CMD window and type:")
            print("  idle          -> Launch interactive Terminal HUD")
            print("  start-idle    -> Launch interactive Terminal HUD")
            print("  idlex         -> Quick launcher")
            print("  idle-engine   -> Full CLI interface\n")
        else:
            print("[FAIL] Could not install CLI tools.")
        sys.exit(0 if success else 1)

    if args.uninstall_cli:
        success, actions = uninstall_cli_tools()
        if success:
            print("[OK] I.D.L.E. CLI tools uninstalled.")
            for act in actions:
                print(f"  - {act}")
        else:
            print("[FAIL] Could not uninstall CLI tools.")
        sys.exit(0 if success else 1)

    if args.autostart:
        success = enable_autostart()
        if success:
            print("[OK] I.D.L.E. added to Windows Startup folder. It will launch automatically on boot.")
        else:
            print("[FAIL] Could not register shortcut in Windows Startup folder.")
        sys.exit(0 if success else 1)

    if args.remove_autostart:
        success = disable_autostart()
        if success:
            print("[OK] I.D.L.E. removed from Windows Startup folder.")
        else:
            print("[FAIL] Could not remove shortcut from Windows Startup folder.")
        sys.exit(0 if success else 1)

    if args.status:
        autostart_state = "ENABLED" if is_autostart_enabled() else "DISABLED"
        cli_state = "INSTALLED" if is_cli_installed() else "NOT INSTALLED"
        print(f"I.D.L.E. Autostart on Windows Boot: {autostart_state}")
        print(f"I.D.L.E. Terminal CLI Commands   : {cli_state}")
        print(f"Configured Workspace Apps       : {len(config.apps)} ({sum(1 for a in config.apps if a.enabled)} active)")
        sys.exit(0)

    if args.list_devices:
        print_devices()
        sys.exit(0)

    # Ensure CLI tools are installed in background
    if not is_cli_installed():
        try:
            install_cli_tools()
        except Exception:
            pass

    if args.device is not None:
        config.audio.device_index = args.device

    if args.mode:
        config.keywords.trigger_mode = TriggerMode(args.mode)

    registry = AppRegistry(config.apps)
    registry.resolve_missing_paths()

    if args.calibrate:
        run_calibrate(config)
        sys.exit(0)

    if args.test_launch:
        run_test_launch(config)
        sys.exit(0)

    event_bus = EventBus()
    detector = AudioDetector(config.audio, event_bus, keywords_config=config.keywords)
    executor = LaunchExecutor(config.apps, event_bus)
    voice = VoiceEngine(config.voice)

    if args.daemon:
        detector.start()

        def _on_trigger_daemon(ev: LaunchTriggeredEvent) -> None:
            print(f"[I.D.L.E.] Trigger confirmed ({ev.trigger_source})! Launching workspace...")
            executor.launch_all()
            detector.trigger_cooldown()

        event_bus.subscribe(LaunchTriggeredEvent, _on_trigger_daemon)
        print(f"[I.D.L.E.] Daemon active ({config.keywords.trigger_mode.value}) on {detector.status.input_device_name}. Press Ctrl+C to terminate.")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            detector.stop()
            event_bus.stop()
        sys.exit(0)

    hud = TerminalHUD(config, detector, executor, voice, event_bus)
    hud.run()
    event_bus.stop()


if __name__ == "__main__":
    main()
