from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

import yaml

from .domain import BackendKind


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class BenchmarkConfig:
    backend: BackendKind
    api_key: str = ""
    workspace_id: str = ""
    region: str = "cn-beijing"
    models: Mapping[str, str] = field(default_factory=dict)
    endpoints: Mapping[str, str] = field(default_factory=dict)
    concurrency: tuple[int, ...] = (1, 2, 4, 8, 16, 32, 64, 128)
    audio_chunk_ms: int = 40
    tts_text_chunk_chars: int = 5
    tts_text_chunk_interval_ms: int = 50
    connect_timeout_s: float = 10.0
    first_output_timeout_s: float = 20.0
    complete_timeout_s: float = 60.0
    cpu_limit: float = 80.0
    frame_drift_p95_limit_ms: float = 10.0
    start_skew_limit_ms: float = 10.0
    seed: int = 20260729
    omni_states: tuple[str, ...] = ("拒识", "已说完", "继续等待")
    omni_system_prompt: str = (
        "当前助手正在播放语音，用户可能在播放过程中插话。"
        "判断用户插话状态，只输出一个标签。"
        "拒识：用户表示让助手继续播放，例如‘请继续’或‘你接着说’，"
        "当前插话不应打断助手。"
        "已说完：用户提出了完整的新意图，应停止播放并处理。"
        "继续等待：用户的新意图尚未表达完整，应继续等待。"
        "只能输出：拒识、已说完、继续等待。"
    )
    tts_voice: str = "Cherry"
    tts_sample_rate: int = 24000
    local_asr: Mapping[str, Any] = field(default_factory=dict)

    def redacted_dict(self) -> dict[str, Any]:
        masked_endpoints = {
            key: _mask_workspace(value, self.workspace_id)
            for key, value in self.endpoints.items()
        }
        return {
            "backend": self.backend.value,
            "api_key": "***" if self.api_key else "",
            "workspace_id": "***" if self.workspace_id else "",
            "region": self.region,
            "models": dict(self.models),
            "endpoints": masked_endpoints,
            "concurrency": list(self.concurrency),
            "audio_chunk_ms": self.audio_chunk_ms,
            "tts_text_chunk_chars": self.tts_text_chunk_chars,
            "tts_text_chunk_interval_ms": self.tts_text_chunk_interval_ms,
            "timeouts": {
                "connect_s": self.connect_timeout_s,
                "first_output_s": self.first_output_timeout_s,
                "complete_s": self.complete_timeout_s,
            },
            "seed": self.seed,
        }


def _mask_workspace(value: str, workspace_id: str) -> str:
    if workspace_id:
        value = value.replace(workspace_id, "***")
    return re.sub(r"wss://[^./]+(?=\\.)", "wss://***", value)


def load_config(
    path: Path,
    env: Mapping[str, str] = os.environ,
    require_secrets: bool = True,
) -> BenchmarkConfig:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ConfigError("configuration root must be a mapping")
    if "api_key" in raw:
        raise ConfigError("literal api_key is forbidden; use api_key_env")
    if "workspace_id" in raw:
        raise ConfigError("literal workspace_id is forbidden; use workspace_id_env")

    try:
        backend = BackendKind(str(raw.get("backend", "")))
    except ValueError as exc:
        raise ConfigError("backend must be bailian or local") from exc

    api_key_env = str(raw.get("api_key_env", ""))
    workspace_id_env = str(raw.get("workspace_id_env", ""))
    api_key = env.get(api_key_env, "") if api_key_env else ""
    workspace_id = env.get(workspace_id_env, "") if workspace_id_env else ""
    if require_secrets and backend is BackendKind.BAILIAN and not api_key:
        raise ConfigError(f"missing environment variable: {api_key_env}")

    timeouts = raw.get("timeouts", {}) or {}
    models = raw.get("models", {}) or {}
    endpoints = raw.get("endpoints", {}) or {}
    concurrency = tuple(int(value) for value in raw.get(
        "concurrency", (1, 2, 4, 8, 16, 32, 64, 128)
    ))
    if not concurrency or any(value < 1 for value in concurrency):
        raise ConfigError("concurrency values must be positive integers")

    return BenchmarkConfig(
        backend=backend,
        api_key=api_key,
        workspace_id=workspace_id,
        region=str(raw.get("region", "cn-beijing")),
        models={str(k): str(v) for k, v in models.items()},
        endpoints={str(k): str(v) for k, v in endpoints.items()},
        concurrency=concurrency,
        audio_chunk_ms=int(raw.get("audio_chunk_ms", 40)),
        tts_text_chunk_chars=int(raw.get("tts_text_chunk_chars", 5)),
        tts_text_chunk_interval_ms=int(raw.get("tts_text_chunk_interval_ms", 50)),
        connect_timeout_s=float(timeouts.get("connect_s", 10)),
        first_output_timeout_s=float(timeouts.get("first_output_s", 20)),
        complete_timeout_s=float(timeouts.get("complete_s", 60)),
        cpu_limit=float(raw.get("cpu_limit", 80)),
        frame_drift_p95_limit_ms=float(raw.get("frame_drift_p95_limit_ms", 10)),
        start_skew_limit_ms=float(raw.get("start_skew_limit_ms", 10)),
        seed=int(raw.get("seed", 20260729)),
        omni_states=tuple(raw.get("omni_states", ("拒识", "已说完", "继续等待"))),
        omni_system_prompt=str(raw.get(
            "omni_system_prompt",
            (
                "当前助手正在播放语音，用户可能在播放过程中插话。"
                "判断用户插话状态，只输出一个标签。"
                "拒识：用户表示让助手继续播放，例如‘请继续’或"
                "‘你接着说’，当前插话不应打断助手。"
                "已说完：用户提出了完整的新意图，应停止播放并处理。"
                "继续等待：用户的新意图尚未表达完整，应继续等待。"
                "只能输出：拒识、已说完、继续等待。"
            ),
        )),
        tts_voice=str(raw.get("tts_voice", "Cherry")),
        tts_sample_rate=int(raw.get("tts_sample_rate", 24000)),
        local_asr=dict(raw.get("local_asr", {}) or {}),
    )
