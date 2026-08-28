from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional
import time


class EngineState(str, Enum):
    IDLE = "IDLE"
    LISTENING = "LISTENING"
    CALIBRATING = "CALIBRATING"
    CLAP_PENDING = "CLAP_PENDING"
    LAUNCHING = "LAUNCHING"
    COOLDOWN = "COOLDOWN"
    PAUSED = "PAUSED"


class ClapPattern(str, Enum):
    DOUBLE_CLAP = "DOUBLE_CLAP"
    SINGLE_CLAP = "SINGLE_CLAP"


class TriggerMode(str, Enum):
    HYBRID = "HYBRID"
    VOICE_ONLY = "VOICE_ONLY"
    CLAP_ONLY = "CLAP_ONLY"


class AppType(str, Enum):
    EXECUTABLE = "EXECUTABLE"
    URL = "URL"
    COMMAND = "COMMAND"


@dataclass(frozen=True)
class AudioMetrics:
    rms: float
    peak: float
    filt_peak: float
    crest_factor: float
    in_band_ratio: float
    speech_ratio: float
    is_transient: bool
    timestamp: float = field(default_factory=time.time)


@dataclass
class EngineStatus:
    state: EngineState = EngineState.IDLE
    trigger_mode: TriggerMode = TriggerMode.HYBRID
    input_device_name: str = "Default"
    input_device_index: Optional[int] = None
    baseline_noise_rms: float = 0.008
    peak_threshold: float = 0.18
    crest_threshold: float = 3.0
    last_clap_time: float = 0.0
    clap_count_session: int = 0
    voice_trigger_count: int = 0
    launch_count_session: int = 0
    last_launch_time: Optional[float] = None
    last_launch_status: str = "Ready"
