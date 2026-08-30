from __future__ import annotations

import os
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional
import yaml
from idle_engine.core.state import AppType, ClapPattern, TriggerMode


@dataclass
class AppTargetConfig:
    name: str
    target: str
    app_type: AppType = AppType.EXECUTABLE
    args: List[str] = field(default_factory=list)
    enabled: bool = True
    delay_ms: int = 250
    process_match: Optional[str] = None
    working_directory: Optional[str] = None
    maximize: bool = True


@dataclass
class VoiceKeywordConfig:
    enabled: bool = True
    trigger_mode: TriggerMode = TriggerMode.HYBRID
    keywords: List[str] = field(
        default_factory=lambda: ["wake up", "les gro", "lets go", "let's go"]
    )
    min_confidence: float = 0.50


@dataclass
class AudioConfig:
    device_index: Optional[int] = None
    sample_rate: int = 44100
    chunk_size: int = 1024
    low_cutoff_hz: float = 1200.0
    high_cutoff_hz: float = 4800.0
    peak_threshold: float = 0.18
    crest_threshold: float = 3.0
    energy_rise_threshold: float = 2.0
    pattern: ClapPattern = ClapPattern.DOUBLE_CLAP
    min_clap_interval_ms: int = 150
    max_clap_interval_ms: int = 750
    cooldown_ms: int = 2500
    auto_calibrate: bool = False
    calibration_duration_sec: float = 1.5


@dataclass
class VoiceConfig:
    enabled: bool = False
    phrase: str = ""
    voice_index: int = 0
    speech_rate: int = 175
    volume: float = 1.0
    play_arc_reactor_sfx: bool = False


@dataclass
class IdleConfig:
    audio: AudioConfig = field(default_factory=AudioConfig)
    keywords: VoiceKeywordConfig = field(default_factory=VoiceKeywordConfig)
    voice: VoiceConfig = field(default_factory=VoiceConfig)
    apps: List[AppTargetConfig] = field(default_factory=list)

    @classmethod
    def get_default_config_path(cls) -> Path:
        return Path.cwd() / "idle_config.yaml"

    @classmethod
    def build_default_apps(cls) -> List[AppTargetConfig]:
        cwd = str(Path.cwd())
        user_profile = os.environ.get("USERPROFILE", "")
        local_app_data = os.environ.get("LOCALAPPDATA", os.path.join(user_profile, "AppData", "Local"))
        prog_files = os.environ.get("ProgramFiles", r"C:\Program Files")

        antigravity_path = os.path.join(local_app_data, "Programs", "Antigravity", "Antigravity.exe")
        if not os.path.exists(antigravity_path):
            found = shutil.which("antigravity") or shutil.which("agy")
            if found:
                antigravity_path = found

        zed_path = os.path.join(local_app_data, "Programs", "Zed", "bin", "Zed.exe")
        if not os.path.exists(zed_path):
            found = shutil.which("zed")
            if found:
                zed_path = found

        firefox_path = os.path.join(prog_files, "Mozilla Firefox", "firefox.exe")
        if not os.path.exists(firefox_path):
            found = shutil.which("firefox")
            if found:
                firefox_path = found

        chrome_path = os.path.join(prog_files, "Google", "Chrome", "Application", "chrome.exe")
        edge_path = os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), "Microsoft", "Edge", "Application", "msedge.exe")

        browser_app_runner = None
        if os.path.exists(chrome_path):
            browser_app_runner = chrome_path
        elif os.path.exists(edge_path):
            browser_app_runner = edge_path
        elif os.path.exists(firefox_path):
            browser_app_runner = firefox_path

        apps = [
            AppTargetConfig(
                name="Antigravity",
                target=antigravity_path,
                app_type=AppType.EXECUTABLE,
                args=[cwd],
                enabled=True,
                delay_ms=200,
                process_match="Antigravity.exe",
                working_directory=cwd,
                maximize=True,
            ),
            AppTargetConfig(
                name="Zed",
                target=zed_path,
                app_type=AppType.EXECUTABLE,
                args=[cwd],
                enabled=True,
                delay_ms=200,
                process_match="Zed.exe",
                working_directory=cwd,
                maximize=True,
            ),
            AppTargetConfig(
                name="Firefox",
                target=firefox_path,
                app_type=AppType.EXECUTABLE,
                args=["-maximized"],
                enabled=True,
                delay_ms=300,
                process_match="firefox.exe",
                maximize=True,
            ),
        ]

        if browser_app_runner and ("chrome.exe" in browser_app_runner.lower() or "msedge.exe" in browser_app_runner.lower()):
            apps.append(
                AppTargetConfig(
                    name="YT Music",
                    target=browser_app_runner,
                    app_type=AppType.EXECUTABLE,
                    args=["--app=https://music.youtube.com", "--start-maximized"],
                    enabled=True,
                    delay_ms=300,
                    process_match=None,
                    maximize=True,
                )
            )
            apps.append(
                AppTargetConfig(
                    name="Google Keep",
                    target=browser_app_runner,
                    app_type=AppType.EXECUTABLE,
                    args=["--app=https://keep.google.com", "--start-maximized"],
                    enabled=True,
                    delay_ms=300,
                    process_match=None,
                    maximize=True,
                )
            )
        else:
            apps.append(
                AppTargetConfig(
                    name="YT Music",
                    target="https://music.youtube.com",
                    app_type=AppType.URL,
                    args=[],
                    enabled=True,
                    delay_ms=300,
                    process_match=None,
                    maximize=True,
                )
            )
            apps.append(
                AppTargetConfig(
                    name="Google Keep",
                    target="https://keep.google.com",
                    app_type=AppType.URL,
                    args=[],
                    enabled=True,
                    delay_ms=300,
                    process_match=None,
                    maximize=True,
                )
            )

        return apps

    @classmethod
    def load_from_file(cls, path: Optional[Path] = None) -> IdleConfig:
        config_path = path or cls.get_default_config_path()
        if not config_path.exists():
            default_config = cls(apps=cls.build_default_apps())
            default_config.save_to_file(config_path)
            return default_config

        with open(config_path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}

        audio_data = data.get("audio", {})
        if "pattern" in audio_data and isinstance(audio_data["pattern"], str):
            audio_data["pattern"] = ClapPattern(audio_data["pattern"])
        audio_cfg = AudioConfig(**audio_data)

        keywords_data = data.get("keywords", {})
        if "trigger_mode" in keywords_data and isinstance(keywords_data["trigger_mode"], str):
            keywords_data["trigger_mode"] = TriggerMode(keywords_data["trigger_mode"])
        keywords_cfg = VoiceKeywordConfig(**keywords_data)

        voice_data = data.get("voice", {})
        voice_cfg = VoiceConfig(**voice_data)

        apps_data = data.get("apps", [])
        apps_list = []
        for a in apps_data:
            if "app_type" in a and isinstance(a["app_type"], str):
                a["app_type"] = AppType(a["app_type"])
            apps_list.append(AppTargetConfig(**a))

        if not apps_list:
            apps_list = cls.build_default_apps()

        return cls(
            audio=audio_cfg,
            keywords=keywords_cfg,
            voice=voice_cfg,
            apps=apps_list,
        )

    def save_to_file(self, path: Optional[Path] = None) -> None:
        config_path = path or self.get_default_config_path()
        raw_dict = asdict(self)
        raw_dict["audio"]["pattern"] = self.audio.pattern.value
        raw_dict["keywords"]["trigger_mode"] = self.keywords.trigger_mode.value
        for app in raw_dict["apps"]:
            app["app_type"] = app["app_type"].value

        with open(config_path, "w", encoding="utf-8") as f:
            yaml.dump(raw_dict, f, default_flow_style=False, sort_keys=False)
