from __future__ import annotations

import math
import unicodedata
from collections.abc import Mapping, Sequence

from .domain import (
    AdapterOutput,
    BackendKind,
    EventName,
    EventRecord,
    MetricSummary,
    PointSummary,
    RequestResult,
    Sample,
    TaskKind,
)


class MetricError(ValueError):
    pass


def percentile_type7(values: Sequence[float], q: float) -> float:
    if not values:
        raise ValueError("values must not be empty")
    if not 0 <= q <= 1:
        raise ValueError("q must be between 0 and 1")
    ordered = sorted(float(value) for value in values)
    position = (len(ordered) - 1) * q
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] + (position - lower) * (
        ordered[upper] - ordered[lower]
    )


def character_error_rate(reference: str, hypothesis: str) -> float:
    normalized_reference = _normalize_text(reference)
    normalized_hypothesis = _normalize_text(hypothesis)
    if not normalized_reference:
        return 0.0 if not normalized_hypothesis else 1.0
    return _levenshtein(normalized_reference, normalized_hypothesis) / len(
        normalized_reference
    )


def _normalize_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).lower()
    return "".join(character for character in normalized if not character.isspace())


def _levenshtein(left: str, right: str) -> int:
    previous = list(range(len(right) + 1))
    for left_index, left_character in enumerate(left, start=1):
        current = [left_index]
        for right_index, right_character in enumerate(right, start=1):
            current.append(
                min(
                    current[-1] + 1,
                    previous[right_index] + 1,
                    previous[right_index - 1]
                    + (left_character != right_character),
                )
            )
        previous = current
    return previous[-1]


def _event_index(
    events: Sequence[EventRecord],
) -> Mapping[EventName, EventRecord]:
    index: dict[EventName, EventRecord] = {}
    for event in events:
        index.setdefault(event.name, event)
        if event.name in {
            EventName.OUTPUT_FINAL_TEXT,
            EventName.OUTPUT_STATE_DONE,
            EventName.OUTPUT_AUDIO_DONE,
            EventName.REQUEST_DONE,
        }:
            index[event.name] = event
    return index


def _elapsed_ms(
    index: Mapping[EventName, EventRecord],
    start: EventName,
    end: EventName,
) -> float:
    try:
        return (
            index[end].timestamp_ns - index[start].timestamp_ns
        ) / 1_000_000
    except KeyError as exc:
        raise MetricError(f"missing event: {exc.args[0].value}") from exc


def compute_request_result(
    request_id: str,
    sample: Sample,
    events: Sequence[EventRecord],
    output: AdapterOutput,
) -> RequestResult:
    index = _event_index(events)
    metrics: dict[str, float] = {}
    if sample.task is TaskKind.ASR:
        provisional_event = (
            EventName.OUTPUT_FIRST_PROVISIONAL_TEXT
            if EventName.OUTPUT_FIRST_PROVISIONAL_TEXT in index
            else EventName.OUTPUT_FIRST_NONEMPTY_TEXT
        )
        provisional_ttft_ms = _elapsed_ms(
            index,
            EventName.INPUT_FIRST_FRAME_SENT,
            provisional_event,
        )
        metrics["ttft_ms"] = provisional_ttft_ms
        metrics["provisional_ttft_ms"] = provisional_ttft_ms
        metrics["confirmed_ttft_ms"] = _elapsed_ms(
            index,
            EventName.INPUT_FIRST_FRAME_SENT,
            EventName.OUTPUT_FIRST_NONEMPTY_TEXT,
        )
        metrics["tail_latency_ms"] = _elapsed_ms(
            index,
            EventName.USER_SPEECH_END,
            EventName.OUTPUT_FINAL_TEXT,
        )
        metrics["request_latency_ms"] = _elapsed_ms(
            index,
            EventName.INPUT_FIRST_FRAME_SENT,
            EventName.REQUEST_DONE,
        )
        metrics["cer"] = character_error_rate(
            sample.transcript or "",
            output.text or "",
        )
    elif sample.task is TaskKind.OMNI:
        post_input_ttft_ms = _elapsed_ms(
            index,
            EventName.USER_SPEECH_END,
            EventName.OUTPUT_FIRST_VALID_STATE_TOKEN,
        )
        request_ttft_ms = _elapsed_ms(
            index,
            EventName.INPUT_FIRST_FRAME_SENT,
            EventName.OUTPUT_FIRST_VALID_STATE_TOKEN,
        )
        metrics["ttft_ms"] = request_ttft_ms
        metrics["request_ttft_ms"] = request_ttft_ms
        metrics["post_input_ttft_ms"] = post_input_ttft_ms
        metrics["state_latency_ms"] = _elapsed_ms(
            index,
            EventName.USER_SPEECH_END,
            EventName.OUTPUT_STATE_DONE,
        )
        if sample.omni_label is not None:
            metrics["accuracy"] = float(output.state == sample.omni_label)
    elif sample.task is TaskKind.TTS:
        if output.pcm_bytes <= 0 or output.sample_rate <= 0:
            raise MetricError("TTS output must contain PCM audio")
        audio_duration_ms = (
            output.pcm_bytes
            / (
                output.sample_rate
                * output.sample_width_bytes
                * output.channels
            )
            * 1000
        )
        generation_ms = _elapsed_ms(
            index,
            EventName.INPUT_FIRST_TEXT_CHUNK_SENT,
            EventName.OUTPUT_AUDIO_DONE,
        )
        metrics["ttft_ms"] = _elapsed_ms(
            index,
            EventName.INPUT_FIRST_TEXT_CHUNK_SENT,
            EventName.OUTPUT_FIRST_PLAYABLE_PCM,
        )
        metrics["post_commit_ttft_ms"] = _elapsed_ms(
            index,
            EventName.INPUT_TEXT_DONE,
            EventName.OUTPUT_FIRST_PLAYABLE_PCM,
        )
        metrics["audio_duration_ms"] = audio_duration_ms
        metrics["rtf"] = generation_ms / audio_duration_ms
        metrics["request_latency_ms"] = _elapsed_ms(
            index,
            EventName.INPUT_FIRST_TEXT_CHUNK_SENT,
            EventName.REQUEST_DONE,
        )
    return RequestResult(
        request_id=request_id,
        sample_id=sample.id,
        task=sample.task,
        status="success",
        events=tuple(events),
        metrics=metrics,
        output=output,
    )


def summarize_requests(
    results: Sequence[RequestResult],
    backend: BackendKind,
    concurrency: int,
    duration_s: float,
    client_validity,
) -> PointSummary:
    if not results:
        raise ValueError("results must not be empty")
    task = results[0].task
    successes = [result for result in results if result.status == "success"]
    failures = [result for result in results if result.status != "success"]
    metric_names = sorted(
        {
            name
            for result in successes
            for name in result.metrics
            if name not in {"cer", "accuracy"}
        }
    )
    metrics: dict[str, MetricSummary] = {}
    for name in metric_names:
        values = [
            float(result.metrics[name])
            for result in successes
            if name in result.metrics
        ]
        metrics[name] = MetricSummary(
            count=len(values),
            mean=sum(values) / len(values),
            p95=percentile_type7(values, 0.95),
        )
    timeout_count = sum(
        result.error is not None
        and (
            result.error.code == "timeout"
            or result.error.stage == "timeout"
        )
        for result in failures
    )
    cer_values = [
        float(result.metrics["cer"])
        for result in successes
        if "cer" in result.metrics
    ]
    accuracy_values = [
        float(result.metrics["accuracy"])
        for result in successes
        if "accuracy" in result.metrics
    ]
    return PointSummary(
        task=task,
        backend=backend,
        concurrency=concurrency,
        metrics=metrics,
        success_count=len(successes),
        failure_count=len(failures),
        error_rate=len(failures) / len(results),
        timeout_rate=timeout_count / len(results),
        cer=(sum(cer_values) / len(cer_values)) if cer_values else None,
        omni_accuracy=(
            sum(accuracy_values) / len(accuracy_values)
            if accuracy_values
            else None
        ),
        throughput_rps=(
            len(successes) / duration_s if duration_s > 0 else 0.0
        ),
        client_valid=client_validity.valid,
        invalid_reasons=client_validity.reasons,
    )
