from __future__ import annotations

import math
import json
from dataclasses import dataclass
from collections.abc import Mapping, Sequence
from pathlib import Path

from .domain import PointSummary, TaskKind


@dataclass(frozen=True)
class ComparisonThresholds:
    mean_ratio: float = 1.05
    p95_ratio: float = 1.10
    error_rate: float = 0.01
    cer_delta: float = 0.005
    accuracy_delta: float = 0.01


DEFAULT_THRESHOLDS = ComparisonThresholds()


@dataclass(frozen=True)
class MetricComparison:
    baseline_mean: float
    candidate_mean: float
    mean_ratio: float
    baseline_p95: float
    candidate_p95: float
    p95_ratio: float


@dataclass(frozen=True)
class ComparisonPoint:
    task: TaskKind
    concurrency: int
    passed: bool
    reasons: tuple[str, ...]
    metrics: Mapping[str, MetricComparison]
    baseline_quality: float | None = None
    candidate_quality: float | None = None


@dataclass(frozen=True)
class ComparisonReport:
    points: tuple[ComparisonPoint, ...]
    max_qualified_concurrency: Mapping[TaskKind, int | None]


CORE_METRICS = {
    TaskKind.ASR: ("ttft_ms", "tail_latency_ms"),
    TaskKind.OMNI: ("ttft_ms",),
    TaskKind.TTS: ("ttft_ms", "rtf"),
}


def _ratio(candidate: float, baseline: float) -> float:
    if baseline == 0:
        return 1.0 if candidate == 0 else math.inf
    return candidate / baseline


def compare_runs(
    baseline: Sequence[PointSummary],
    candidate: Sequence[PointSummary],
    thresholds: ComparisonThresholds = DEFAULT_THRESHOLDS,
) -> ComparisonReport:
    baseline_index = {
        (point.task, point.concurrency): point for point in baseline
    }
    points: list[ComparisonPoint] = []
    for local in candidate:
        cloud = baseline_index.get((local.task, local.concurrency))
        reasons: list[str] = []
        metric_comparisons: dict[str, MetricComparison] = {}
        if cloud is None:
            reasons.append("missing baseline")
        else:
            for metric_name in CORE_METRICS[local.task]:
                if (
                    metric_name not in cloud.metrics
                    or metric_name not in local.metrics
                ):
                    reasons.append(f"missing metric {metric_name}")
                    continue
                mean_ratio = _ratio(
                    local.metrics[metric_name].mean,
                    cloud.metrics[metric_name].mean,
                )
                p95_ratio = _ratio(
                    local.metrics[metric_name].p95,
                    cloud.metrics[metric_name].p95,
                )
                metric_comparisons[metric_name] = MetricComparison(
                    baseline_mean=cloud.metrics[metric_name].mean,
                    candidate_mean=local.metrics[metric_name].mean,
                    mean_ratio=mean_ratio,
                    baseline_p95=cloud.metrics[metric_name].p95,
                    candidate_p95=local.metrics[metric_name].p95,
                    p95_ratio=p95_ratio,
                )
                if mean_ratio > thresholds.mean_ratio:
                    reasons.append(
                        f"{metric_name} mean ratio {mean_ratio:.3f} > "
                        f"{thresholds.mean_ratio:.3f}"
                    )
                if p95_ratio > thresholds.p95_ratio:
                    reasons.append(
                        f"{metric_name} P95 ratio {p95_ratio:.3f} > "
                        f"{thresholds.p95_ratio:.3f}"
                    )
            if local.error_rate >= thresholds.error_rate:
                reasons.append(
                    f"error rate {local.error_rate:.3%} >= "
                    f"{thresholds.error_rate:.3%}"
                )
            if not local.client_valid:
                reasons.extend(local.invalid_reasons or ("client invalid",))
            if (
                local.task is TaskKind.ASR
                and cloud.cer is not None
                and local.cer is not None
                and local.cer - cloud.cer > thresholds.cer_delta
            ):
                reasons.append("CER regression exceeds 0.5 percentage points")
            if (
                local.task is TaskKind.OMNI
                and cloud.omni_accuracy is not None
                and local.omni_accuracy is not None
                and cloud.omni_accuracy - local.omni_accuracy
                > thresholds.accuracy_delta
            ):
                reasons.append("accuracy regression exceeds 1 percentage point")
        points.append(
            ComparisonPoint(
                task=local.task,
                concurrency=local.concurrency,
                passed=not reasons,
                reasons=tuple(reasons),
                metrics=metric_comparisons,
                baseline_quality=(
                    None
                    if cloud is None
                    else (
                        cloud.cer
                        if local.task is TaskKind.ASR
                        else cloud.omni_accuracy
                    )
                ),
                candidate_quality=(
                    local.cer
                    if local.task is TaskKind.ASR
                    else local.omni_accuracy
                ),
            )
        )
    maxima: dict[TaskKind, int | None] = {}
    for task in TaskKind:
        passing = [
            point.concurrency
            for point in points
            if point.task is task and point.passed
        ]
        maxima[task] = max(passing) if passing else None
    return ComparisonReport(tuple(points), maxima)


def write_comparison_report(
    report: ComparisonReport,
    output_dir: Path,
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "points": [
            {
                "task": point.task.value,
                "concurrency": point.concurrency,
                "passed": point.passed,
                "reasons": list(point.reasons),
                "metrics": {
                    name: {
                        "baseline_mean": metric.baseline_mean,
                        "candidate_mean": metric.candidate_mean,
                        "mean_ratio": metric.mean_ratio,
                        "baseline_p95": metric.baseline_p95,
                        "candidate_p95": metric.candidate_p95,
                        "p95_ratio": metric.p95_ratio,
                    }
                    for name, metric in point.metrics.items()
                },
                "baseline_quality": point.baseline_quality,
                "candidate_quality": point.candidate_quality,
            }
            for point in report.points
        ],
        "max_qualified_concurrency": {
            task.value: value
            for task, value in report.max_qualified_concurrency.items()
        },
    }
    (output_dir / "comparison.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    lines = [
        "# Baseline Comparison",
        "",
        "| Task | C | Metric | Baseline mean | Candidate mean | "
        "Mean ratio | Baseline P95 | Candidate P95 | P95 ratio | Pass |",
        "|---|---:|---|---:|---:|---:|---:|---:|---:|:---:|",
    ]
    for point in report.points:
        if point.metrics:
            for name, metric in point.metrics.items():
                lines.append(
                    f"| {point.task.value} | {point.concurrency} | {name} | "
                    f"{metric.baseline_mean:.3f} | "
                    f"{metric.candidate_mean:.3f} | "
                    f"{metric.mean_ratio:.3f} | "
                    f"{metric.baseline_p95:.3f} | "
                    f"{metric.candidate_p95:.3f} | "
                    f"{metric.p95_ratio:.3f} | "
                    f"{'yes' if point.passed else 'no'} |"
                )
        else:
            lines.append(
                f"| {point.task.value} | {point.concurrency} | - | "
                f"- | - | - | - | - | - | no |"
            )
        if point.reasons:
            lines.append(
                f"\nReasons ({point.task.value}, C={point.concurrency}): "
                f"{'；'.join(point.reasons)}\n"
            )
    lines.extend(["", "## Max qualified concurrency", ""])
    for task, value in report.max_qualified_concurrency.items():
        rendered = "none" if value is None else str(value)
        lines.append(f"- {task.value}: {rendered}")
    (output_dir / "comparison.md").write_text(
        "\n".join(lines) + "\n",
        encoding="utf-8",
    )
