from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Mapping


class TaskKind(str, Enum):
    ASR = "asr"
    OMNI = "omni"
    TTS = "tts"


class BackendKind(str, Enum):
    BAILIAN = "bailian"
    LOCAL = "local"


class EventName(str, Enum):
    READY = "ready"
    INPUT_FIRST_FRAME_SENT = "input_first_frame_sent"
    USER_SPEECH_END = "user_speech_end"
    INPUT_FIRST_TEXT_CHUNK_SENT = "input_first_text_chunk_sent"
    INPUT_TEXT_DONE = "input_text_done"
    OUTPUT_FIRST_PROVISIONAL_TEXT = "output_first_provisional_text"
    OUTPUT_FIRST_NONEMPTY_TEXT = "output_first_nonempty_text"
    OUTPUT_FINAL_TEXT = "output_final_text"
    OUTPUT_FIRST_VALID_STATE_TOKEN = "output_first_valid_state_token"
    OUTPUT_STATE_DONE = "output_state_done"
    OUTPUT_FIRST_PLAYABLE_PCM = "output_first_playable_pcm"
    OUTPUT_AUDIO_DONE = "output_audio_done"
    REQUEST_DONE = "request_done"


@dataclass(frozen=True)
class EventRecord:
    request_id: str
    name: EventName
    timestamp_ns: int
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Sample:
    id: str
    task: TaskKind
    audio_path: Path | None = None
    text: str | None = None
    transcript: str | None = None
    omni_label: str | None = None
    duration_ms: int | None = None
    speech_end_ms: int | None = None
    length_bucket: str = "unknown"
    tags: tuple[str, ...] = ()
    source: str = ""
    generation_params: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class AdapterOutput:
    text: str | None = None
    state: str | None = None
    pcm_bytes: int = 0
    sample_rate: int = 0
    sample_width_bytes: int = 2
    channels: int = 1


@dataclass(frozen=True)
class RequestError:
    stage: str
    code: str
    message: str


@dataclass(frozen=True)
class RequestResult:
    request_id: str
    sample_id: str
    task: TaskKind
    status: str
    events: tuple[EventRecord, ...]
    metrics: Mapping[str, float]
    output: AdapterOutput = field(default_factory=AdapterOutput)
    error: RequestError | None = None
    frame_drift_ms: tuple[float, ...] = ()


@dataclass(frozen=True)
class MetricSummary:
    count: int
    mean: float
    p95: float


@dataclass(frozen=True)
class PointSummary:
    task: TaskKind
    backend: BackendKind
    concurrency: int
    metrics: Mapping[str, MetricSummary]
    success_count: int
    failure_count: int
    error_rate: float
    timeout_rate: float
    cer: float | None = None
    omni_accuracy: float | None = None
    throughput_rps: float = 0.0
    client_valid: bool = True
    invalid_reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class RunResult:
    metadata: Mapping[str, Any]
    events: tuple[EventRecord, ...]
    requests: tuple[RequestResult, ...]
    summaries: tuple[PointSummary, ...]
