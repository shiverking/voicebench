from __future__ import annotations

import csv
import io
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .domain import (
    BackendKind,
    MetricSummary,
    PointSummary,
    RunResult,
    TaskKind,
)
from .runner import PointResult, WaveProgress


SUMMARY_FIELDS = [
    "task",
    "backend",
    "concurrency",
    "metric",
    "count",
    "mean",
    "p95",
    "success_count",
    "failure_count",
    "error_rate",
    "timeout_rate",
    "cer",
    "omni_accuracy",
    "throughput_rps",
    "client_valid",
    "invalid_reasons",
]


def write_run_results(run: RunResult, output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    _atomic_write_text(
        output_dir / "run_metadata.json",
        json.dumps(run.metadata, ensure_ascii=False, indent=2),
    )
    _write_events(run, output_dir / "raw_events.jsonl")
    _write_requests(run, output_dir / "requests.csv")
    _write_summary_csv(run.summaries, output_dir / "summary.csv")
    _atomic_write_text(
        output_dir / "report.md",
        _render_markdown(run.summaries),
    )


def _write_events(run: RunResult, path: Path) -> None:
    content = "".join(
        json.dumps(
            {
                "request_id": event.request_id,
                "name": event.name.value,
                "timestamp_ns": event.timestamp_ns,
                "payload": event.payload,
            },
            ensure_ascii=False,
        )
        + "\n"
        for event in run.events
    )
    _atomic_write_text(path, content)


def _write_requests(run: RunResult, path: Path) -> None:
    metric_names = sorted(
        {
            name
            for request in run.requests
            for name in request.metrics
        }
    )
    request_fields = [
        "request_id",
        "sample_id",
        "task",
        "status",
        "error_stage",
        "error_code",
        "error_message",
        "output_text",
        "output_state",
        "output_pcm_bytes",
        "output_sample_rate",
        *metric_names,
    ]
    output = io.StringIO(newline="")
    writer = csv.DictWriter(
        output,
        fieldnames=request_fields,
        lineterminator="\n",
    )
    writer.writeheader()
    for request in run.requests:
        row: dict[str, Any] = {
            "request_id": request.request_id,
            "sample_id": request.sample_id,
            "task": request.task.value,
            "status": request.status,
            "error_stage": request.error.stage if request.error else "",
            "error_code": request.error.code if request.error else "",
            "error_message": request.error.message if request.error else "",
            "output_text": request.output.text or "",
            "output_state": request.output.state or "",
            "output_pcm_bytes": request.output.pcm_bytes,
            "output_sample_rate": request.output.sample_rate,
        }
        row.update(request.metrics)
        writer.writerow(row)
    _atomic_write_text(path, "\ufeff" + output.getvalue())


def _atomic_write_text(path: Path, content: str) -> None:
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)


class ProgressiveRunWriter:
    def __init__(
        self,
        output_dir: Path,
        metadata: dict[str, Any],
    ) -> None:
        self.output_dir = output_dir
        self.metadata = dict(metadata)
        self.requests = []
        self.events = []
        self.summaries = []

    @property
    def run(self) -> RunResult:
        return RunResult(
            metadata=dict(self.metadata),
            events=tuple(self.events),
            requests=tuple(self.requests),
            summaries=tuple(self.summaries),
        )

    def start(self) -> None:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.metadata.update(
            status="running",
            updated_at=datetime.now(timezone.utc).isoformat(),
        )
        (self.output_dir / "progress.jsonl").write_text(
            "",
            encoding="utf-8",
        )
        write_run_results(self.run, self.output_dir)

    def record_wave(self, progress: WaveProgress) -> None:
        self.metadata.update(
            status="running",
            current_concurrency=progress.concurrency,
            current_phase=progress.phase,
            current_wave=progress.wave_index,
            measured_requests=progress.measured_requests,
            success_count=progress.success_count,
            failure_count=progress.failure_count,
            updated_at=datetime.now(timezone.utc).isoformat(),
        )
        payload = {
            "timestamp": self.metadata["updated_at"],
            "concurrency": progress.concurrency,
            "phase": progress.phase,
            "wave_index": progress.wave_index,
            "wave_id": progress.wave.wave_id,
            "measured_requests": progress.measured_requests,
            "target_requests": progress.target_requests,
            "success_count": progress.success_count,
            "failure_count": progress.failure_count,
            "prepare_duration_s": progress.wave.prepare_duration_s,
            "request_duration_s": progress.wave.request_duration_s,
            "cleanup_duration_s": progress.wave.cleanup_duration_s,
            "execution_duration_s": progress.wave.execution_duration_s,
            "wave_duration_s": progress.wave.duration_s,
            "elapsed_s": progress.elapsed_s,
            "estimated_remaining_s": progress.estimated_remaining_s,
        }
        with (self.output_dir / "progress.jsonl").open(
            "a",
            encoding="utf-8",
        ) as handle:
            handle.write(json.dumps(payload, ensure_ascii=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        if progress.phase == "measured":
            self.requests.extend(progress.wave.requests)
            self.events.extend(
                event
                for request in progress.wave.requests
                for event in request.events
            )
        write_run_results(self.run, self.output_dir)

    def record_point(self, point: PointResult) -> None:
        self.summaries.append(point.summary)
        self.metadata.update(
            completed_concurrency=point.concurrency,
            updated_at=datetime.now(timezone.utc).isoformat(),
        )
        write_run_results(self.run, self.output_dir)

    def finish(self, status: str, error: str | None = None) -> RunResult:
        self.metadata.update(
            status=status,
            updated_at=datetime.now(timezone.utc).isoformat(),
        )
        if error:
            self.metadata["error"] = error
        write_run_results(self.run, self.output_dir)
        return self.run


def _write_summary_csv(
    summaries: tuple[PointSummary, ...],
    path: Path,
) -> None:
    output = io.StringIO(newline="")
    writer = csv.DictWriter(
        output,
        fieldnames=SUMMARY_FIELDS,
        lineterminator="\n",
    )
    writer.writeheader()
    for summary in summaries:
        for metric_name, metric in summary.metrics.items():
            writer.writerow(
                _summary_row(summary, metric_name, metric)
            )
    _atomic_write_text(path, "\ufeff" + output.getvalue())


def _summary_row(
    summary: PointSummary,
    name: str,
    metric: MetricSummary,
) -> dict[str, Any]:
    return {
        "task": summary.task.value,
        "backend": summary.backend.value,
        "concurrency": summary.concurrency,
        "metric": name,
        "count": metric.count,
        "mean": metric.mean,
        "p95": metric.p95,
        "success_count": summary.success_count,
        "failure_count": summary.failure_count,
        "error_rate": summary.error_rate,
        "timeout_rate": summary.timeout_rate,
        "cer": "" if summary.cer is None else summary.cer,
        "omni_accuracy": (
            "" if summary.omni_accuracy is None
            else summary.omni_accuracy
        ),
        "throughput_rps": summary.throughput_rps,
        "client_valid": summary.client_valid,
        "invalid_reasons": " | ".join(summary.invalid_reasons),
    }


def load_summaries(output_dir: Path) -> tuple[PointSummary, ...]:
    grouped: dict[tuple[str, str, int], dict[str, Any]] = {}
    with (output_dir / "summary.csv").open(
        newline="",
        encoding="utf-8-sig",
    ) as handle:
        for row in csv.DictReader(handle):
            key = (
                row["task"],
                row["backend"],
                int(row["concurrency"]),
            )
            item = grouped.setdefault(
                key,
                {"row": row, "metrics": {}},
            )
            item["metrics"][row["metric"]] = MetricSummary(
                int(row["count"]),
                float(row["mean"]),
                float(row["p95"]),
            )
    summaries: list[PointSummary] = []
    for (task, backend, concurrency), item in grouped.items():
        row = item["row"]
        summaries.append(
            PointSummary(
                task=TaskKind(task),
                backend=BackendKind(backend),
                concurrency=concurrency,
                metrics=item["metrics"],
                success_count=int(row["success_count"]),
                failure_count=int(row["failure_count"]),
                error_rate=float(row["error_rate"]),
                timeout_rate=float(row["timeout_rate"]),
                cer=_optional_float(row["cer"]),
                omni_accuracy=_optional_float(row["omni_accuracy"]),
                throughput_rps=float(row["throughput_rps"]),
                client_valid=row["client_valid"].lower() == "true",
                invalid_reasons=tuple(
                    value
                    for value in row["invalid_reasons"].split(" | ")
                    if value
                ),
            )
        )
    return tuple(sorted(summaries, key=lambda value: (
        value.task.value,
        value.concurrency,
    )))


def _optional_float(value: str) -> float | None:
    return None if value == "" else float(value)


def _render_markdown(summaries: tuple[PointSummary, ...]) -> str:
    lines = [
        "# Voice Benchmark Report",
        "",
        "| Task | Backend | Concurrency | Metric | Mean | P95 | Errors |",
        "|---|---|---:|---|---:|---:|---:|",
    ]
    for summary in summaries:
        for name, metric in summary.metrics.items():
            lines.append(
                f"| {summary.task.value} | {summary.backend.value} | "
                f"{summary.concurrency} | {name} | {metric.mean:.3f} | "
                f"{metric.p95:.3f} | {summary.error_rate:.2%} |"
            )
    return "\n".join(lines) + "\n"
