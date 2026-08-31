from __future__ import annotations

import queue
import threading
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Type, TypeVar

from idle_engine.core.state import AudioMetrics, EngineState

T = TypeVar("T")


@dataclass(frozen=True)
class AudioFrameEvent:
    metrics: AudioMetrics
    raw_peak: float


@dataclass(frozen=True)
class ClapDetectedEvent:
    clap_index: int
    pattern: str
    peak: float
    crest_factor: float
    timestamp: float


@dataclass(frozen=True)
class VoiceKeywordDetectedEvent:
    keyword: str
    confidence: float
    timestamp: float


@dataclass(frozen=True)
class LaunchTriggeredEvent:
    trigger_source: str
    timestamp: float


@dataclass(frozen=True)
class StateChangedEvent:
    old_state: EngineState
    new_state: EngineState
    reason: str


@dataclass(frozen=True)
class LaunchProgressEvent:
    app_name: str
    status: str
    index: int
    total: int
    error: str | None = None


class EventBus:
    def __init__(self) -> None:
        self._subscribers: Dict[Type[Any], List[Callable[[Any], None]]] = {}
        self._lock = threading.Lock()
        self._queue: queue.Queue[Any] = queue.Queue(maxsize=1000)
        self._running = True
        self._worker_thread = threading.Thread(target=self._process_queue, daemon=True)
        self._worker_thread.start()

    def subscribe(self, event_type: Type[T], callback: Callable[[T], None]) -> None:
        with self._lock:
            if event_type not in self._subscribers:
                self._subscribers[event_type] = []
            self._subscribers[event_type].append(callback)

    def unsubscribe(self, event_type: Type[T], callback: Callable[[T], None]) -> None:
        with self._lock:
            if event_type in self._subscribers:
                self._subscribers[event_type] = [
                    cb for cb in self._subscribers[event_type] if cb != callback
                ]

    def publish(self, event: Any) -> None:
        if not self._running:
            return
        try:
            self._queue.put_nowait(event)
        except queue.Full:
            pass

    def publish_sync(self, event: Any) -> None:
        self._dispatch(event)

    def _process_queue(self) -> None:
        while self._running:
            try:
                event = self._queue.get(timeout=0.1)
                self._dispatch(event)
                self._queue.task_done()
            except queue.Empty:
                continue

    def _dispatch(self, event: Any) -> None:
        with self._lock:
            callbacks = list(self._subscribers.get(type(event), []))
        for cb in callbacks:
            try:
                cb(event)
            except Exception:
                pass

    def stop(self) -> None:
        self._running = False
