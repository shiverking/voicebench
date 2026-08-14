from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, replace
from collections.abc import Callable, Sequence
from typing import Literal

import psutil

from .adapters.base import AdapterError, AdapterFactory, RequestSession
from .domain import (
    AdapterOutput,
    EventName,
    PointSummary,
    RequestError,
    RequestResult,
    Sample,
)
from .metrics import MetricError, compute_request_result
from .metrics import summarize_requests
from .monitor import ClientValidity, evaluate_client_validity
from .timeline import TimelineRecorder


@dataclass(frozen=True)
class WaveResult:
    wave_id: str
    release_ns: int
    requests: tuple[RequestResult, ...]
    prepare_duration_s: float
    request_duration_s: float
    cleanup_duration_s: float
    execution_duration_s: float
    duration_s: float


@dataclass(frozen=True)
class WaveProgress:
    concurrency: int
    phase: Literal["warmup", "measured"]
    wave_index: int
    warmup_waves: int
    min_waves: int
    target_requests: int
    measured_requests: int
    success_count: int
    failure_count: int
    elapsed_s: float
    estimated_remaining_s: float
    wave: WaveResult


@dataclass(frozen=True)
class PointResult:
    concurrency: int
    waves: tuple[WaveResult, ...]
    requests: tuple[RequestResult, ...]
    summary: PointSummary
    duration_s: float


async def _prepare_one(
    factory: AdapterFactory,
    sample: Sample,
    request_id: str,
    timeout_s: float,
) -> RequestSession | Exception:
    try:
        async with asyncio.timeout(timeout_s):
            return await factory.prepare(sample, request_id)
    except Exception as exc:
        return exc


def _failure(
    request_id: str,
    sample: Sample,
    error: Exception,
    events=(),
) -> RequestResult:
    if isinstance(error, AdapterError):
        request_error = RequestError(error.stage, error.code, error.message)
    elif isinstance(error, TimeoutError):
        request_error = RequestError("timeout", "timeout", str(error))
    else:
        request_error = RequestError(
            "internal",
            type(error).__name__,
            str(error),
        )
    return RequestResult(
        request_id=request_id,
        sample_id=sample.id,
        task=sample.task,
        status="failed",
        events=tuple(events),
        metrics={},
        error=request_error,
    )


async def run_one(
    session: RequestSession,
    sample: Sample,
    gate: asyncio.Event,
    config,
) -> RequestResult:
    recorder = TimelineRecorder(session.request_id)
    run_task: asyncio.Task[AdapterOutput] | None = None
    first_output_task: asyncio.Task[None] | None = None
    try:
        async with asyncio.timeout(config.complete_timeout_s):
            run_task = asyncio.create_task(session.run(gate, recorder))
            first_output_task = asyncio.create_task(
                _wait_for_first_output(
                    recorder,
                    config.first_output_timeout_s,
                )
            )
            done, _ = await asyncio.wait(
                {run_task, first_output_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            if first_output_task in done:
                try:
                    first_output_task.result()
                except TimeoutError as exc:
                    run_task.cancel()
                    await asyncio.gather(
                        run_task,
                        return_exceptions=True,
                    )
                    raise AdapterError(
                        "first_output",
                        "timeout",
                        "first output timeout",
                    ) from exc
                output = await run_task
            else:
                output = run_task.result()
                first_output_task.cancel()
                await asyncio.gather(
                    first_output_task,
                    return_exceptions=True,
                )
        result = compute_request_result(
            session.request_id,
            sample,
            recorder.events,
            output,
        )
        return replace(
            result,
            frame_drift_ms=tuple(
                getattr(session, "frame_drift_ms", ())
            ),
        )
    except (AdapterError, MetricError, TimeoutError) as exc:
        return _failure(session.request_id, sample, exc, recorder.events)
    except Exception as exc:
        return _failure(session.request_id, sample, exc, recorder.events)
    finally:
        for task in (run_task, first_output_task):
            if task is not None and not task.done():
                task.cancel()
        pending = [
            task
            for task in (run_task, first_output_task)
            if task is not None
        ]
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        await session.close()


async def _wait_for_first_output(
    recorder: TimelineRecorder,
    timeout_s: float,
) -> None:
    input_names = {
        EventName.INPUT_FIRST_FRAME_SENT,
        EventName.INPUT_FIRST_TEXT_CHUNK_SENT,
    }
    output_names = {
        EventName.OUTPUT_FIRST_NONEMPTY_TEXT,
        EventName.OUTPUT_FIRST_VALID_STATE_TOKEN,
        EventName.OUTPUT_FIRST_PLAYABLE_PCM,
    }
    while not any(event.name in input_names for event in recorder.events):
        await asyncio.sleep(0)
    async with asyncio.timeout(timeout_s):
        while not any(
            event.name in output_names for event in recorder.events
        ):
            await asyncio.sleep(0.001)


async def run_wave(
    samples: Sequence[Sample],
    factory: AdapterFactory,
    config,
    wave_id: str,
) -> WaveResult:
    started_ns = time.perf_counter_ns()
    request_ids = [
        f"{wave_id}-{index:04d}" for index in range(len(samples))
    ]
    prepared = await asyncio.gather(
        *[
            _prepare_one(
                factory,
                sample,
                request_id,
                config.connect_timeout_s,
            )
            for sample, request_id in zip(samples, request_ids)
        ]
    )
    gate = asyncio.Event()
    tasks: dict[int, asyncio.Task[RequestResult]] = {}
    results: list[RequestResult | None] = [None] * len(samples)
    for index, (sample, request_id, item) in enumerate(
        zip(samples, request_ids, prepared)
    ):
        if isinstance(item, Exception):
            results[index] = _failure(request_id, sample, item)
        else:
            tasks[index] = asyncio.create_task(
                run_one(item, sample, gate, config)
            )
    release_ns = time.perf_counter_ns()
    gate.set()
    if tasks:
        task_results = await asyncio.gather(*tasks.values())
        for index, result in zip(tasks, task_results):
            results[index] = result
    finished_ns = time.perf_counter_ns()
    request_done_ns = [
        event.timestamp_ns
        for result in results
        if result is not None
        for event in result.events
        if event.name is EventName.REQUEST_DONE
        and release_ns <= event.timestamp_ns <= finished_ns
    ]
    request_finished_ns = (
        max(request_done_ns) if request_done_ns else finished_ns
    )
    return WaveResult(
        wave_id=wave_id,
        release_ns=release_ns,
        requests=tuple(
            result for result in results if result is not None
        ),
        prepare_duration_s=(release_ns - started_ns) / 1_000_000_000,
        request_duration_s=(
            request_finished_ns - release_ns
        ) / 1_000_000_000,
        cleanup_duration_s=(
            finished_ns - request_finished_ns
        ) / 1_000_000_000,
        execution_duration_s=(finished_ns - release_ns) / 1_000_000_000,
        duration_s=(finished_ns - started_ns) / 1_000_000_000,
    )


async def run_point(
    samples: Sequence[Sample],
    factory: AdapterFactory,
    config,
    *,
    concurrency: int,
    target_requests: int,
    warmup_waves: int,
    min_waves: int,
    cpu_samples: Sequence[float] | None = None,
    on_wave: Callable[[WaveProgress], None] | None = None,
) -> PointResult:
    if not samples:
        raise ValueError("samples must not be empty")
    if concurrency < 1:
        raise ValueError("concurrency must be positive")
    if target_requests < 1 or min_waves < 1 or warmup_waves < 0:
        raise ValueError("invalid point run counts")

    cursor = 0

    def next_wave_samples() -> list[Sample]:
        nonlocal cursor
        selected = [
            samples[(cursor + index) % len(samples)]
            for index in range(concurrency)
        ]
        cursor += concurrency
        return selected

    point_started_ns = time.perf_counter_ns()
    completed_wave_durations: list[float] = []

    def notify(
        phase: Literal["warmup", "measured"],
        wave_index: int,
        wave: WaveResult,
        measured_requests: int,
        successes: int,
        failures: int,
        remaining_waves: int,
    ) -> None:
        completed_wave_durations.append(wave.duration_s)
        if on_wave is None:
            return
        average_wave_s = sum(completed_wave_durations) / len(
            completed_wave_durations
        )
        on_wave(
            WaveProgress(
                concurrency=concurrency,
                phase=phase,
                wave_index=wave_index,
                warmup_waves=warmup_waves,
                min_waves=min_waves,
                target_requests=target_requests,
                measured_requests=measured_requests,
                success_count=successes,
                failure_count=failures,
                elapsed_s=(
                    time.perf_counter_ns() - point_started_ns
                ) / 1_000_000_000,
                estimated_remaining_s=average_wave_s * remaining_waves,
                wave=wave,
            )
        )

    planned_measured_waves = max(
        (target_requests + concurrency - 1) // concurrency,
        min_waves,
    )
    for warmup_index in range(warmup_waves):
        wave = await run_wave(
            next_wave_samples(),
            factory,
            config,
            wave_id=f"c{concurrency}-warmup-{warmup_index + 1}",
        )
        notify(
            "warmup",
            warmup_index + 1,
            wave,
            0,
            0,
            0,
            (warmup_waves - warmup_index - 1)
            + planned_measured_waves,
        )

    measured: list[WaveResult] = []
    request_count = 0
    success_count = 0
    max_requests = max(
        target_requests * 2,
        min_waves * concurrency,
    )
    measured_cpu = list(cpu_samples or ())
    cpu_stop = asyncio.Event()
    cpu_task = None
    if cpu_samples is None:
        cpu_task = asyncio.create_task(
            _sample_cpu(cpu_stop, measured_cpu)
        )
    try:
        while (
            success_count < target_requests
            or len(measured) < min_waves
        ) and request_count < max_requests:
            wave = await run_wave(
                next_wave_samples(),
                factory,
                config,
                wave_id=f"c{concurrency}-wave-{len(measured) + 1}",
            )
            measured.append(wave)
            request_count += len(wave.requests)
            success_count += sum(
                request.status == "success"
                for request in wave.requests
            )
            failure_count = request_count - success_count
            remaining_successes = max(
                0,
                target_requests - success_count,
            )
            remaining_waves = max(
                (
                    remaining_successes + concurrency - 1
                ) // concurrency,
                min_waves - len(measured),
                0,
            )
            notify(
                "measured",
                len(measured),
                wave,
                request_count,
                success_count,
                failure_count,
                remaining_waves,
            )
    finally:
        if cpu_task is not None:
            cpu_stop.set()
            await cpu_task

    requests = tuple(
        request
        for wave in measured
        for request in wave.requests
    )
    duration_s = sum(wave.duration_s for wave in measured)
    frame_drift = [
        drift
        for request in requests
        for drift in request.frame_drift_ms
    ]
    validity = evaluate_client_validity(
        cpu_samples=measured_cpu,
        frame_drift_ms=frame_drift,
        cpu_limit=config.cpu_limit,
        drift_p95_limit_ms=config.frame_drift_p95_limit_ms,
    )
    skew_reasons = _start_skew_reasons(
        measured,
        config.start_skew_limit_ms,
    )
    if skew_reasons:
        validity = ClientValidity(
            valid=False,
            reasons=validity.reasons + tuple(skew_reasons),
            max_cpu=validity.max_cpu,
            frame_drift_p95_ms=validity.frame_drift_p95_ms,
        )
    summary = summarize_requests(
        requests,
        backend=config.backend,
        concurrency=concurrency,
        duration_s=duration_s,
        client_validity=validity,
    )
    return PointResult(
        concurrency=concurrency,
        waves=tuple(measured),
        requests=requests,
        summary=summary,
        duration_s=duration_s,
    )


def _start_skew_reasons(
    waves: Sequence[WaveResult],
    limit_ms: float,
) -> list[str]:
    reasons: list[str] = []
    input_events = {
        EventName.INPUT_FIRST_FRAME_SENT,
        EventName.INPUT_FIRST_TEXT_CHUNK_SENT,
    }
    for wave in waves:
        starts = [
            event.timestamp_ns
            for request in wave.requests
            for event in request.events
            if event.name in input_events
        ]
        if len(starts) < 2:
            continue
        skew_ms = (max(starts) - min(starts)) / 1_000_000
        if skew_ms > limit_ms:
            reasons.append(
                f"{wave.wave_id} start skew {skew_ms:.3f} ms > "
                f"{limit_ms:.3f} ms"
            )
    return reasons


async def _sample_cpu(
    stop: asyncio.Event,
    samples: list[float],
) -> None:
    psutil.cpu_percent(interval=None)
    while not stop.is_set():
        samples.append(float(psutil.cpu_percent(interval=None)))
        try:
            await asyncio.wait_for(stop.wait(), timeout=0.1)
        except TimeoutError:
            pass
