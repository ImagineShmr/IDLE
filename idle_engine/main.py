from __future__ import annotations

import argparse
import sys
import time
import webbrowser
import sounddevice as sd
import uvicorn

from idle_engine.audio.detector import AudioDetector
from idle_engine.audio.voice import VoiceEngine
from idle_engine.config import IdleConfig
from idle_engine.core.events import EventBus, LaunchTriggeredEvent
from idle_engine.launcher.executor import LaunchExecutor
from idle_engine.launcher.registry import AppRegistry
from idle_engine.ui.cli import TerminalHUD
from idle_engine.ui.web import create_app


def print_devices() -> None:
    print("\nAvailable Audio Input Devices:")
    devices = sd.query_devices()
    for idx, dev in enumerate(devices):
        if dev["max_input_channels"] > 0:
            default_marker = " (DEFAULT)" if idx == sd.default.device[0] else ""
            print(f"  [{idx:2d}] {dev['name']}{default_marker}")
    print()


def run_calibrate(config: IdleConfig) -> None:
    print("\n--- I.D.L.E. Room Noise Calibration ---")
    print("Measuring ambient background noise for 2 seconds. Please remain silent...")
    event_bus = EventBus()
    detector = AudioDetector(config.audio, event_bus)
    detector._calibrate_sync()
    print("\nCalibration Results:")
    print(f"  Baseline Noise RMS : {detector.status.baseline_noise_rms:.4f}")
    print(f"  Peak Threshold      : {detector.status.peak_threshold:.3f}")
    print(f"  Crest Threshold     : {detector.status.crest_threshold:.1f}")
    config.audio.peak_threshold = detector.status.peak_threshold
    config.audio.crest_threshold = detector.status.crest_threshold
    config.save_to_file()
    print("Saved calibration to idle_config.yaml!\n")


def run_test_launch(config: IdleConfig) -> None:
    print("\n--- Testing I.D.L.E. Launch Sequence ---")
    event_bus = EventBus()
    registry = AppRegistry(config.apps)
    registry.resolve_missing_paths()
    executor = LaunchExecutor(config.apps, event_bus)
    voice = VoiceEngine(config.voice)

    print(f"Voice Feedback: \"{config.voice.phrase}\"")
    voice.play_activation_sequence()

    print("\nLaunching configured applications:")
    results = executor.launch_all(force=True)
    for name, success, msg in results:
        status_symbol = "OK" if success else "FAIL"
        print(f"  [{status_symbol:4s}] {name:15s} -> {msg}")
    print("\nLaunch sequence test completed.\n")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(
        prog="idle-engine",
        description="Intelligent Digital Launch Engine (I.D.L.E.) - Tony Stark Clap-Activated Workspace",
    )
    parser.add_argument("--hud", action="store_true", help="Launch interactive Terminal HUD")
    parser.add_argument("--web", action="store_true", help="Launch Web Mission Control interface")
    parser.add_argument("--daemon", action="store_true", help="Run headlessly in the background")
    parser.add_argument("--test-launch", action="store_true", help="Trigger launch protocol immediately")
    parser.add_argument("--calibrate", action="store_true", help="Calibrate microphone for room noise")
    parser.add_argument("--list-devices", action="store_true", help="List audio input devices")
    parser.add_argument("--device", type=int, default=None, help="Microphone input device index")
    parser.add_argument("--port", type=int, default=8765, help="Web server port (default: 8765)")

    args = parser.parse_args()

    if args.list_devices:
        print_devices()
        sys.exit(0)

    config = IdleConfig.load_from_file()
    if args.device is not None:
        config.audio.device_index = args.device

    registry = AppRegistry(config.apps)
    registry.resolve_missing_paths()

    if args.calibrate:
        run_calibrate(config)
        sys.exit(0)

    if args.test_launch:
        run_test_launch(config)
        sys.exit(0)

    event_bus = EventBus()
    detector = AudioDetector(config.audio, event_bus)
    executor = LaunchExecutor(config.apps, event_bus)
    voice = VoiceEngine(config.voice)

    if args.web:
        port = args.port or config.server.port
        host = config.server.host
        detector.start()

        def _on_trigger(ev: LaunchTriggeredEvent) -> None:
            voice.play_activation_sequence()
            executor.launch_all()
            detector.trigger_cooldown()

        event_bus.subscribe(LaunchTriggeredEvent, _on_trigger)

        print(f"\n=======================================================")
        print(f"  ⚡ I.D.L.E. Web Mission Control Online")
        print(f"  📍 http://{host}:{port}")
        print(f"  🎙️ Microphone: {detector.status.input_device_name}")
        print(f"  ⚡ Ready for acoustic clap triggers!")
        print(f"=======================================================\n")
        
        webbrowser.open(f"http://{host}:{port}")
        app = create_app(config, detector, executor, voice, event_bus)
        try:
            uvicorn.run(app, host=host, port=port, log_level="warning")
        finally:
            detector.stop()
            event_bus.stop()
        sys.exit(0)

    if args.daemon:
        detector.start()

        def _on_trigger_daemon(ev: LaunchTriggeredEvent) -> None:
            print(f"[I.D.L.E.] Trigger received via {ev.trigger_source}! Initializing protocol...")
            voice.play_activation_sequence()
            executor.launch_all()
            detector.trigger_cooldown()

        event_bus.subscribe(LaunchTriggeredEvent, _on_trigger_daemon)
        print(f"[I.D.L.E.] Daemon active on {detector.status.input_device_name}. Press Ctrl+C to terminate.")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            detector.stop()
            event_bus.stop()
        sys.exit(0)

    # Default to Terminal HUD
    hud = TerminalHUD(config, detector, executor, voice, event_bus)
    hud.run()
    event_bus.stop()


if __name__ == "__main__":
    main()
