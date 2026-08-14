from __future__ import annotations

import json
import random
import shutil
import wave
from pathlib import Path
from collections.abc import Sequence

from .domain import Sample, TaskKind


OMNI_STATES = ("拒识", "已说完", "继续等待")


def load_manifest(path: Path) -> list[Sample]:
    samples: list[Sample] = []
    base_dir = path.parent
    for line_number, line in enumerate(
        path.read_text(encoding="utf-8").splitlines(),
        start=1,
    ):
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
            task = TaskKind(str(raw["task"]))
        except (json.JSONDecodeError, KeyError, ValueError, TypeError) as exc:
            raise ValueError(f"{path}:{line_number}: invalid manifest record") from exc
        audio_value = raw.get("audio_path")
        audio_path = None
        if audio_value:
            audio_path = Path(str(audio_value))
            if not audio_path.is_absolute():
                audio_path = base_dir / audio_path
        samples.append(
            Sample(
                id=str(raw["id"]),
                task=task,
                audio_path=audio_path,
                text=_optional_str(raw.get("text")),
                transcript=_optional_str(raw.get("transcript")),
                omni_label=_optional_str(raw.get("omni_label")),
                duration_ms=_optional_int(raw.get("duration_ms")),
                speech_end_ms=_optional_int(raw.get("speech_end_ms")),
                length_bucket=str(raw.get("length_bucket", "unknown")),
                tags=tuple(str(value) for value in raw.get("tags", ())),
                source=str(raw.get("source", "")),
                generation_params=dict(raw.get("generation_params", {}) or {}),
            )
        )
    return samples


def _optional_str(value: object) -> str | None:
    return None if value is None else str(value)


def _optional_int(value: object) -> int | None:
    return None if value is None else int(value)


def select_samples(
    samples: Sequence[Sample],
    task: TaskKind,
    count: int,
    seed: int,
) -> list[Sample]:
    selected = [sample for sample in samples if sample.task is task]
    if count > len(selected):
        raise ValueError(
            f"requested {count} {task.value} samples but only {len(selected)} exist"
        )
    random.Random(seed).shuffle(selected)
    return selected[:count]


def select_omni_smoke_samples(samples: Sequence[Sample]) -> list[Sample]:
    if all(sample.omni_label is None for sample in samples):
        if len(samples) < 3:
            raise ValueError(
                "at least 3 unlabeled Omni smoke samples are required"
            )
        return list(samples[:3])
    selected: list[Sample] = []
    for state in OMNI_STATES:
        match = next(
            (
                sample
                for sample in samples
                if sample.task is TaskKind.OMNI
                and sample.omni_label == state
            ),
            None,
        )
        if match is None:
            raise ValueError(f"missing Omni smoke sample: {state}")
        selected.append(match)
    return selected


def validate_samples(samples: Sequence[Sample]) -> list[str]:
    errors: list[str] = []
    seen: set[str] = set()
    for sample in samples:
        if sample.id in seen:
            errors.append(f"{sample.id}: duplicate id")
        seen.add(sample.id)
        if sample.task in {TaskKind.ASR, TaskKind.OMNI}:
            if sample.audio_path is None:
                errors.append(f"{sample.id}: audio_path is required")
            if sample.duration_ms is None or sample.speech_end_ms is None:
                errors.append(
                    f"{sample.id}: duration_ms and speech_end_ms are required"
                )
            elif not 0 <= sample.speech_end_ms <= sample.duration_ms:
                errors.append(
                    f"{sample.id}: speech_end_ms must be within duration_ms"
                )
        if sample.task is TaskKind.ASR and not sample.transcript:
            errors.append(f"{sample.id}: transcript is required")
        if (
            sample.task is TaskKind.OMNI
            and sample.omni_label is not None
            and sample.omni_label not in set(OMNI_STATES)
        ):
            errors.append(f"{sample.id}: invalid omni_label")
        if sample.task is TaskKind.TTS and not sample.text:
            errors.append(f"{sample.id}: text is required")
    return errors


def build_starter_manifest(
    aishell_root: Path,
    output_path: Path,
    *,
    omni_semantic_manifest: Path,
    seed: int,
    asr_count: int,
    omni_per_label: int,
    tts_count: int,
) -> Path:
    """Build a deterministic starter corpus from an extracted AISHELL-1 tree."""
    transcripts = _load_aishell_transcripts(aishell_root)
    wav_by_id = {
        path.stem: path
        for path in aishell_root.rglob("*.wav")
        if path.stem in transcripts
    }
    candidates = sorted(wav_by_id)
    required_audio = asr_count
    if len(candidates) < required_audio:
        raise ValueError(
            f"AISHELL-1 contains {len(candidates)} usable audio files; "
            f"at least {required_audio} are required"
        )

    rng = random.Random(seed)
    rng.shuffle(candidates)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    audio_dir = output_path.parent / "derived_audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, object]] = []

    for index, utterance_id in enumerate(candidates[:asr_count]):
        source = wav_by_id[utterance_id]
        derived = audio_dir / f"asr-{index:04d}-{utterance_id}.wav"
        speech_ms, total_ms = _copy_with_tail_silence(source, derived, 600)
        records.append(
            {
                "id": f"asr-{index:04d}",
                "task": "asr",
                "audio_path": _relative_path(derived, output_path.parent),
                "transcript": transcripts[utterance_id],
                "duration_ms": total_ms,
                "speech_end_ms": speech_ms,
                "length_bucket": _length_bucket(speech_ms),
                "tags": ["aishell1", "tail-silence"],
                "source": str(source),
                "generation_params": {"tail_silence_ms": 600},
            }
        )

    semantic_records = _load_semantic_records(omni_semantic_manifest)
    labels = OMNI_STATES
    for label_index, label in enumerate(labels):
        label_records = semantic_records[label]
        if len(label_records) < omni_per_label:
            raise ValueError(
                f"semantic manifest contains {len(label_records)} "
                f"{label} records; at least {omni_per_label} are required"
            )
        for item_index in range(omni_per_label):
            semantic = label_records[item_index]
            source = semantic["audio_path"]
            derived = audio_dir / (
                f"omni-{label_index}-{item_index:04d}.wav"
            )
            shutil.copyfile(source, derived)
            speech_ms = semantic["speech_end_ms"]
            total_ms = semantic["duration_ms"]
            params = {
                "variant": "semantic_utterance",
                "text": semantic["text"],
                "tail_silence_ms": total_ms - speech_ms,
            }
            records.append(
                {
                    "id": f"omni-{label_index}-{item_index:04d}",
                    "task": "omni",
                    "audio_path": _relative_path(
                        derived,
                        output_path.parent,
                    ),
                    "omni_label": label,
                    "duration_ms": total_ms,
                    "speech_end_ms": speech_ms,
                    "length_bucket": _length_bucket(speech_ms),
                    "tags": [
                        "semantic-vad",
                        "tts-starter",
                        label,
                    ],
                    "source": str(source),
                    "generation_params": params,
                }
            )

    for index, text in enumerate(_tts_seed_texts(tts_count)):
        records.append(
            {
                "id": f"tts-{index:04d}",
                "task": "tts",
                "text": text,
                "length_bucket": _text_length_bucket(text),
                "tags": ["synthetic-text"],
                "source": "voice-bench-seed",
                "generation_params": {"seed": seed},
            }
        )

    output_path.write_text(
        "".join(
            json.dumps(record, ensure_ascii=False) + "\n"
            for record in records
        ),
        encoding="utf-8",
    )
    return output_path


def _load_aishell_transcripts(root: Path) -> dict[str, str]:
    transcript_paths = sorted(root.rglob("aishell_transcript*.txt"))
    if not transcript_paths:
        raise ValueError("AISHELL-1 transcript file was not found")
    transcripts: dict[str, str] = {}
    for line in transcript_paths[0].read_text(encoding="utf-8").splitlines():
        fields = line.strip().split()
        if len(fields) >= 2:
            transcripts[fields[0]] = "".join(fields[1:])
    return transcripts


def _load_semantic_records(
    path: Path,
) -> dict[str, list[dict[str, object]]]:
    records = {state: [] for state in OMNI_STATES}
    for line_number, line in enumerate(
        path.read_text(encoding="utf-8").splitlines(),
        start=1,
    ):
        if not line.strip():
            continue
        raw = json.loads(line)
        state = str(raw["omni_label"])
        if state not in records:
            raise ValueError(
                f"{path}:{line_number}: invalid Omni state: {state}"
            )
        audio_path = Path(str(raw["audio_path"]))
        if not audio_path.is_absolute():
            audio_path = path.parent / audio_path
        params, _ = _read_wav(audio_path)
        if (
            params.framerate != 16000
            or params.nchannels != 1
            or params.sampwidth != 2
        ):
            raise ValueError(
                f"{path}:{line_number}: semantic audio must be "
                "16 kHz mono PCM16"
            )
        duration_ms = int(raw["duration_ms"])
        speech_end_ms = int(raw["speech_end_ms"])
        if duration_ms - speech_end_ms < 1000:
            raise ValueError(
                f"{path}:{line_number}: semantic audio requires "
                "1000 ms tail silence"
            )
        records[state].append(
            {
                "audio_path": audio_path,
                "text": str(raw["text"]),
                "duration_ms": duration_ms,
                "speech_end_ms": speech_end_ms,
            }
        )
    return records


def _read_wav(path: Path) -> tuple[wave._wave_params, bytes]:
    with wave.open(str(path), "rb") as handle:
        params = handle.getparams()
        if params.nchannels != 1 or params.sampwidth != 2:
            raise ValueError(f"{path}: expected mono PCM16 WAV")
        frames = handle.readframes(params.nframes)
    return params, frames


def _write_wav(
    path: Path,
    params: wave._wave_params,
    frames: bytes,
) -> None:
    with wave.open(str(path), "wb") as handle:
        handle.setparams(params._replace(nframes=0))
        handle.writeframes(frames)


def _copy_with_tail_silence(
    source: Path,
    destination: Path,
    tail_silence_ms: int,
) -> tuple[int, int]:
    params, frames = _read_wav(source)
    tail_frames = round(params.framerate * tail_silence_ms / 1000)
    _write_wav(
        destination,
        params,
        frames + b"\x00" * tail_frames * params.sampwidth,
    )
    speech_ms = round(params.nframes / params.framerate * 1000)
    return speech_ms, speech_ms + tail_silence_ms


def _truncate_with_tail_silence(
    source: Path,
    destination: Path,
    *,
    fraction: float,
    tail_silence_ms: int,
) -> tuple[int, int]:
    params, frames = _read_wav(source)
    kept_frames = max(1, round(params.nframes * fraction))
    byte_count = kept_frames * params.sampwidth * params.nchannels
    tail_frames = round(params.framerate * tail_silence_ms / 1000)
    derived = (
        frames[:byte_count]
        + b"\x00" * tail_frames * params.sampwidth * params.nchannels
    )
    _write_wav(destination, params, derived)
    speech_ms = round(kept_frames / params.framerate * 1000)
    return speech_ms, speech_ms + tail_silence_ms


def _relative_path(path: Path, base: Path) -> str:
    return path.relative_to(base).as_posix()


def _length_bucket(duration_ms: int) -> str:
    if duration_ms < 3000:
        return "short"
    if duration_ms < 8000:
        return "medium"
    return "long"


def _text_length_bucket(text: str) -> str:
    if len(text) < 20:
        return "short"
    if len(text) < 60:
        return "medium"
    return "long"


def _tts_seed_texts(count: int) -> list[str]:
    seeds = (
        "您好，请问有什么可以帮您？",
        "订单已经提交，预计明天下午送达。",
        "为了确认您的身份，请说出手机号后四位。",
        "今天天气晴朗，适合外出散步，也请注意及时补充水分。",
        "系统正在为您查询，请稍候，查询完成后会立即播报结果。",
        "本次测试覆盖短句、中等长度句子和较长句子，以观察不同文本长度下的首包时延与实时率。",
    )
    return [
        seeds[index % len(seeds)]
        + (f"（样本{index + 1}）" if index >= len(seeds) else "")
        for index in range(count)
    ]
