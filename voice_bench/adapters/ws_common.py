from __future__ import annotations

import asyncio
import base64
import json
import string
import time
import wave
from pathlib import Path
from typing import Any

import websockets

from ..domain import EventName, Sample
from ..timeline import TimelineRecorder
from .base import AdapterError


_STRIP_CHARACTERS = (
    string.whitespace
    + string.punctuation
    + "，。！？；：“”‘’（）【】《》、"
)


def normalize_state(value: str, states: tuple[str, ...]) -> str:
    normalized = value.strip(_STRIP_CHARACTERS)
    for state in states:
        if normalized == state:
            return state
    return normalized


def is_state_prefix(value: str, states: tuple[str, ...]) -> bool:
    candidate = value.strip()
    return bool(candidate) and any(
        state.startswith(candidate) for state in states
    )


async def send_json(ws, payload: dict[str, Any]) -> None:
    await ws.send(json.dumps(payload, ensure_ascii=False))


async def receive_message(ws) -> dict[str, Any] | bytes:
    message = await ws.recv()
    if isinstance(message, bytes):
        return message
    decoded = json.loads(message)
    if not isinstance(decoded, dict):
        raise ValueError("WebSocket JSON message must be an object")
    return decoded


async def cancel_and_retrieve(task: asyncio.Task) -> None:
    if not task.done():
        task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def open_initialized_socket(
    connector,
    url: str,
    init_event: dict[str, Any],
    ready_event: str | None,
    timeout_s: float,
    headers: dict[str, str] | None = None,
):
    async with asyncio.timeout(timeout_s):
        ws = await connector(
            url,
            additional_headers=headers or {},
            open_timeout=timeout_s,
            close_timeout=1.0,
        )
        await send_json(ws, init_event)
        if ready_event:
            while True:
                message = await receive_message(ws)
                if isinstance(message, bytes):
                    continue
                if message.get("type") == ready_event:
                    break
                if message.get("type") == "error":
                    error = message.get("error", {})
                    await ws.close()
                    raise AdapterError(
                        "initialize",
                        str(error.get("code", "server_error")),
                        str(error.get("message", "server error")),
                    )
        return ws


def default_connector():
    return websockets.connect


def bailian_realtime_url(config, task_key: str) -> str:
    if task_key == "tts":
        domain = (
            "dashscope.aliyuncs.com"
            if config.region == "cn-beijing"
            else "dashscope-intl.aliyuncs.com"
        )
        return (
            f"wss://{domain}/api-ws/v1/realtime"
            f"?model={config.models[task_key]}"
        )
    region_domain = (
        "cn-beijing.maas.aliyuncs.com"
        if config.region == "cn-beijing"
        else "ap-southeast-1.maas.aliyuncs.com"
    )
    model = config.models[task_key]
    return (
        f"wss://{config.workspace_id}.{region_domain}"
        f"/api-ws/v1/realtime?model={model}"
    )


def load_pcm16_wav(path: Path) -> tuple[bytes, int]:
    with wave.open(str(path), "rb") as handle:
        if handle.getnchannels() != 1:
            raise ValueError(f"{path}: audio must be mono")
        if handle.getsampwidth() != 2:
            raise ValueError(f"{path}: audio must be PCM16")
        if handle.getframerate() != 16000:
            raise ValueError(f"{path}: audio must be 16 kHz")
        return handle.readframes(handle.getnframes()), handle.getframerate()


async def sleep_until_ns(deadline_ns: int) -> None:
    while True:
        remaining = (
            deadline_ns - time.perf_counter_ns()
        ) / 1_000_000_000
        if remaining <= 0:
            return
        await asyncio.sleep(remaining)


async def stream_audio_input(
    ws,
    sample: Sample,
    recorder: TimelineRecorder,
    chunk_ms: int,
    finish_event: str | None,
) -> tuple[float, ...]:
    if sample.audio_path is None:
        raise ValueError(f"{sample.id}: missing audio_path")
    pcm, sample_rate = load_pcm16_wav(sample.audio_path)
    bytes_per_ms = sample_rate * 2 / 1000
    chunk_bytes = max(2, int(bytes_per_ms * chunk_ms))
    started_ns: int | None = None
    drift_ms: list[float] = []
    speech_end_task: asyncio.Task[None] | None = None

    async def mark_speech_end(deadline_ns: int) -> None:
        await sleep_until_ns(deadline_ns)
        recorder.mark_ordered(
            EventName.USER_SPEECH_END,
            timestamp_ns=deadline_ns,
        )

    for index, offset in enumerate(range(0, len(pcm), chunk_bytes)):
        if started_ns is not None:
            deadline_ns = started_ns + index * chunk_ms * 1_000_000
            await sleep_until_ns(deadline_ns)
        else:
            deadline_ns = time.perf_counter_ns()
        chunk = pcm[offset : offset + chunk_bytes]
        await send_json(
            ws,
            {
                "type": "input_audio_buffer.append",
                "audio": base64.b64encode(chunk).decode("ascii"),
            },
        )
        actual_ns = time.perf_counter_ns()
        if started_ns is None:
            started_ns = actual_ns
            deadline_ns = started_ns
            recorder.mark(
                EventName.INPUT_FIRST_FRAME_SENT,
                timestamp_ns=actual_ns,
            )
            speech_end_ms = sample.speech_end_ms or 0
            speech_end_ns = started_ns + speech_end_ms * 1_000_000
            if speech_end_ms == 0:
                recorder.mark(
                    EventName.USER_SPEECH_END,
                    timestamp_ns=speech_end_ns,
                )
            else:
                speech_end_task = asyncio.create_task(
                    mark_speech_end(speech_end_ns)
                )
        drift_ms.append((actual_ns - deadline_ns) / 1_000_000)
    if speech_end_task is not None:
        await speech_end_task
    if finish_event:
        await send_json(ws, {"type": finish_event})
    return tuple(drift_ms)


async def stream_text_input(
    ws,
    text: str,
    recorder: TimelineRecorder,
    chunk_chars: int,
    interval_ms: int,
    event_type: str,
    text_field: str,
    done_type: str,
) -> None:
    started_ns: int | None = None
    for index, offset in enumerate(range(0, len(text), chunk_chars)):
        if started_ns is not None:
            await sleep_until_ns(
                started_ns + index * interval_ms * 1_000_000
            )
        chunk = text[offset : offset + chunk_chars]
        await send_json(ws, {"type": event_type, text_field: chunk})
        if started_ns is None:
            started_ns = time.perf_counter_ns()
            recorder.mark(
                EventName.INPUT_FIRST_TEXT_CHUNK_SENT,
                timestamp_ns=started_ns,
            )
    recorder.mark(EventName.INPUT_TEXT_DONE)
    await send_json(ws, {"type": done_type})
