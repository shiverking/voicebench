from __future__ import annotations

import json
import sys
import wave
from array import array
from pathlib import Path


SOURCE_URL = "https://gitee.com/Zeroive/audio-latency-eval"
SOURCE_COMMIT = "39b9c663941585e1f5fa3374a3e8f108e1b85485"
TARGET_SAMPLE_RATE = 16000


def import_audio_latency_eval(dataset_root: Path, output_dir: Path) -> Path:
    asr_root = dataset_root / "asr_tts"
    omni_root = dataset_root / "omni"
    asr_items = _load_eval(asr_root / "eval.json")
    omni_items = _load_eval(omni_root / "eval.json")
    output_dir.mkdir(parents=True, exist_ok=True)

    records: list[dict[str, object]] = []
    for index, item in enumerate(asr_items):
        source = asr_root / item["path"]
        derived = output_dir / "audio" / "asr" / (
            f"{index:04d}-{source.name}"
        )
        duration_ms, input_rate = _convert_wav(source, derived)
        provenance = _provenance(item["path"], input_rate)
        records.append(
            {
                "id": f"audio-latency-asr-{index:04d}",
                "task": "asr",
                "audio_path": derived.relative_to(output_dir).as_posix(),
                "transcript": item["text"],
                "duration_ms": duration_ms,
                "speech_end_ms": duration_ms,
                "length_bucket": _duration_bucket(duration_ms),
                "tags": ["audio-latency-eval"],
                "source": SOURCE_URL,
                "generation_params": provenance,
            }
        )
        records.append(
            {
                "id": f"audio-latency-tts-{index:04d}",
                "task": "tts",
                "text": item["text"],
                "length_bucket": _text_bucket(item["text"]),
                "tags": ["audio-latency-eval"],
                "source": SOURCE_URL,
                "generation_params": provenance,
            }
        )

    for index, item in enumerate(omni_items):
        source = omni_root / item["path"]
        scenario, question = _omni_metadata(item["path"])
        derived = output_dir / "audio" / "omni" / (
            f"{index:04d}-{source.name}"
        )
        duration_ms, input_rate = _convert_wav(source, derived)
        records.append(
            {
                "id": f"audio-latency-omni-{index:04d}",
                "task": "omni",
                "audio_path": derived.relative_to(output_dir).as_posix(),
                "text": item["text"],
                "duration_ms": duration_ms,
                "speech_end_ms": duration_ms,
                "length_bucket": _duration_bucket(duration_ms),
                "tags": ["audio-latency-eval", scenario, question],
                "source": SOURCE_URL,
                "generation_params": _provenance(item["path"], input_rate),
            }
        )

    manifest = output_dir / "manifest.jsonl"
    manifest.write_text(
        "".join(
            json.dumps(record, ensure_ascii=False) + "\n"
            for record in records
        ),
        encoding="utf-8",
    )
    return manifest


def _load_eval(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        raise ValueError(f"missing evaluation file: {path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid evaluation JSON: {path}") from exc
    if not isinstance(raw, list):
        raise ValueError(f"evaluation JSON must contain a list: {path}")
    items: list[dict[str, str]] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise ValueError(f"{path}:{index}: evaluation item must be an object")
        text = item.get("text")
        audio_path = item.get("path")
        if not isinstance(text, str) or not isinstance(audio_path, str):
            raise ValueError(f"{path}:{index}: text and path must be strings")
        items.append({"text": text, "path": audio_path})
    return items


def _convert_wav(source: Path, destination: Path) -> tuple[int, int]:
    if not source.is_file():
        raise ValueError(f"missing referenced WAV: {source}")
    with wave.open(str(source), "rb") as handle:
        channels = handle.getnchannels()
        sample_width = handle.getsampwidth()
        input_rate = handle.getframerate()
        frames = handle.readframes(handle.getnframes())
    if channels != 1:
        raise ValueError(f"{source}: audio must be mono")
    if sample_width != 2:
        raise ValueError(f"{source}: audio must be PCM16")
    samples = array("h")
    samples.frombytes(frames)
    if sys.byteorder != "little":
        samples.byteswap()
    converted = _resample_linear(samples, input_rate, TARGET_SAMPLE_RATE)
    if sys.byteorder != "little":
        converted.byteswap()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(destination), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(TARGET_SAMPLE_RATE)
        handle.writeframes(converted.tobytes())
    duration_ms = round(len(converted) / TARGET_SAMPLE_RATE * 1000)
    return duration_ms, input_rate


def _resample_linear(
    samples: array,
    input_rate: int,
    output_rate: int,
) -> array:
    if input_rate <= 0 or output_rate <= 0:
        raise ValueError("sample rates must be positive")
    if not samples:
        return array("h")
    output_frames = round(len(samples) * output_rate / input_rate)
    converted = array("h")
    for output_index in range(output_frames):
        numerator = output_index * input_rate
        lower = min(numerator // output_rate, len(samples) - 1)
        upper = min(lower + 1, len(samples) - 1)
        remainder = numerator % output_rate
        value = (
            samples[lower] * (output_rate - remainder)
            + samples[upper] * remainder
        ) / output_rate
        converted.append(round(value))
    return converted


def _omni_metadata(path: str) -> tuple[str, str]:
    fields = Path(path).stem.rsplit("_", 2)
    if len(fields) != 3 or fields[2] not in {"q1", "q2"}:
        raise ValueError(f"invalid Omni filename: {path}")
    return fields[1], fields[2]


def _provenance(path: str, input_rate: int) -> dict[str, object]:
    return {
        "source_commit": SOURCE_COMMIT,
        "upstream_path": path,
        "input_sample_rate": input_rate,
        "output_sample_rate": TARGET_SAMPLE_RATE,
        "endpoint_origin": "audio_commit",
    }


def _duration_bucket(duration_ms: int) -> str:
    if duration_ms < 2000:
        return "short"
    if duration_ms < 5000:
        return "medium"
    return "long"


def _text_bucket(text: str) -> str:
    if len(text) < 15:
        return "short"
    if len(text) < 35:
        return "medium"
    return "long"
