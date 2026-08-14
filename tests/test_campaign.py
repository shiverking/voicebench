from __future__ import annotations

import csv
import json
import sys
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from voice_bench.campaign import (
    CampaignError,
    ProcessResult,
    _command_snapshot,
    _load_benchmark_config,
    _validate_benchmark_output,
    aggregate_day,
    execute_task,
    load_plan,
    measured_request_count,
    run_campaign,
    run_process,
    scheduled_instants,
)
from voice_bench.domain import TaskKind
from voice_bench.report import SUMMARY_FIELDS


def _write_summary(
    path: Path,
    *,
    failure_at: int | None = None,
    client_invalid_at: int | None = None,
    concurrencies: tuple[int, ...] = (1, 2, 4, 8, 16),
    target_requests: int = 100,
) -> None:
    path.mkdir(parents=True)
    (path / "run_metadata.json").write_text(
        json.dumps(
            {
                "status": "completed",
                "run_id": "fixture-run",
                "created_at": "2026-08-05T00:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )
    with (path / "summary.csv").open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=SUMMARY_FIELDS)
        writer.writeheader()
        for concurrency in concurrencies:
            failures = 1 if concurrency == failure_at else 0
            client_valid = concurrency != client_invalid_at
            writer.writerow(
                {
                    "task": "asr",
                    "backend": "bailian",
                    "concurrency": concurrency,
                    "metric": "tail_latency_ms",
                    "count": measured_request_count(target_requests, concurrency),
                    "mean": 100,
                    "p95": 150,
                    "success_count": measured_request_count(target_requests, concurrency),
                    "failure_count": failures,
                    "error_rate": failures / 100,
                    "timeout_rate": 0,
                    "cer": 0.01,
                    "omni_accuracy": "",
                    "throughput_rps": 2.0,
                    "client_valid": client_valid,
                    "invalid_reasons": "start skew 12.652 ms > 10.000 ms" if not client_valid else "",
                }
            )
    with (path / "requests.csv").open("w", newline="", encoding="utf-8-sig") as handle:
        fields = ["request_id", "status", "error_stage", "error_code"]
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for concurrency in concurrencies:
            success_count = measured_request_count(target_requests, concurrency)
            for index in range(success_count):
                writer.writerow(
                    {
                        "request_id": f"c{concurrency}-wave-{index + 1}-0000",
                        "status": "success",
                        "error_stage": "",
                        "error_code": "",
                    }
                )
            if concurrency == failure_at:
                writer.writerow(
                    {
                        "request_id": f"c{concurrency}-wave-failed-0000",
                        "status": "failed",
                        "error_stage": "receive",
                        "error_code": "rate_limit",
                    }
                )


def test_default_plan_has_locked_workload() -> None:
    plan = load_plan(Path("campaign.yaml"))
    assert plan.concurrency == (1, 2, 4, 8, 16)
    assert plan.target_requests == 100
    assert plan.duration_hours == 24
    assert plan.schedule == (
        "00:00",
        "03:00",
        "06:00",
        "09:00",
        "12:00",
        "15:00",
        "18:00",
        "21:00",
    )


def test_complete_wave_request_counts() -> None:
    assert [measured_request_count(100, value) for value in (1, 2, 4, 8, 16)] == [
        100,
        100,
        100,
        104,
        112,
    ]


def test_schedule_covers_eight_instants_in_a_24_hour_window() -> None:
    plan = load_plan(Path("campaign.yaml"))
    start = datetime(2026, 8, 5, 1, 0, tzinfo=timezone(timedelta(hours=8)))
    values = scheduled_instants(start, start + timedelta(hours=24), plan)
    assert [slot for slot, _ in values] == ["0300", "0600", "0900", "1200", "1500", "1800", "2100", "0000"]


def test_command_snapshot_redacts_secret_like_values() -> None:
    snapshot = _command_snapshot(["python", "--token", "sk-example", "--api_key=value"])
    assert snapshot == ["python", "--token", "***", "***"]


def test_config_error_names_variable_without_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    plan = load_plan(Path("campaign.yaml"))
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    monkeypatch.setenv("DASHSCOPE_WORKSPACE_ID", "workspace-secret-value")
    with pytest.raises(CampaignError) as captured:
        _load_benchmark_config(plan)
    assert "DASHSCOPE_API_KEY" in str(captured.value)
    assert "workspace-secret-value" not in str(captured.value)


def test_process_records_progress_failure_without_stopping_campaign(tmp_path: Path) -> None:
    progress = tmp_path / "benchmark" / "progress.jsonl"
    script = (
        "import json,pathlib,sys,time; "
        "p=pathlib.Path(sys.argv[1]); p.parent.mkdir(parents=True); "
        "p.write_text(json.dumps({'failure_count':1,'concurrency':8})+'\\n'); "
        "time.sleep(0.2)"
    )
    started = time.monotonic()
    result = run_process(
        [sys.executable, "-c", script, str(progress)],
        tmp_path / "console.log",
        progress,
    )
    assert result.progress_error is not None
    assert result.progress_error["concurrency"] == 8
    assert result.returncode == 0
    assert time.monotonic() - started < 2


def test_result_validation_accepts_complete_waves(tmp_path: Path) -> None:
    output = tmp_path / "benchmark"
    _write_summary(output)
    validation = _validate_benchmark_output(output, TaskKind.ASR, (1, 2, 4, 8, 16), 100)
    assert validation.run_id == "fixture-run"
    assert validation.observations == ()


def test_result_validation_records_request_failure(tmp_path: Path) -> None:
    output = tmp_path / "benchmark"
    _write_summary(output, failure_at=8)
    validation = _validate_benchmark_output(output, TaskKind.ASR, (1, 2, 4, 8, 16), 100)
    assert validation.total_failures == 1
    assert any("c8:" in value and "failures=1" in value for value in validation.observations)


def test_result_validation_preserves_client_invalid_as_warning(tmp_path: Path) -> None:
    output = tmp_path / "benchmark"
    _write_summary(output, client_invalid_at=8)
    validation = _validate_benchmark_output(output, TaskKind.ASR, (1, 2, 4, 8, 16), 100)
    assert validation.run_id == "fixture-run"
    assert validation.observations == (
        "c8: client invalid: start skew 12.652 ms > 10.000 ms",
    )


def test_smoke_exit_one_is_tolerated_only_for_client_warning(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = replace(load_plan(Path("campaign.yaml")), results_root=tmp_path)
    task_dir = tmp_path / "smoke" / "asr"
    _write_summary(
        task_dir / "benchmark",
        client_invalid_at=1,
        concurrencies=(1,),
        target_requests=1,
    )
    monkeypatch.setattr(
        "voice_bench.campaign.run_process",
        lambda *_args, **_kwargs: ProcessResult(
            returncode=1,
            started_at="2026-08-05T00:00:00+00:00",
            finished_at="2026-08-05T00:00:01+00:00",
        ),
    )
    observations = execute_task(
        plan,
        TaskKind.ASR,
        task_dir,
        phase="smoke",
        slot_id="startup",
        fingerprint="fixture",
        smoke=True,
        expected_load_label="unobserved",
    )
    assert observations
    markers = list((tmp_path / ".smoke").glob("*-asr.json"))
    assert len(markers) == 1
    marker = json.loads(markers[0].read_text(encoding="utf-8"))
    assert marker["accepted_with_observations"] is True


def test_full_run_request_failure_is_recorded_not_raised(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = replace(load_plan(Path("campaign.yaml")), results_root=tmp_path)
    task_dir = tmp_path / "full" / "asr"
    _write_summary(task_dir / "benchmark", failure_at=8)
    monkeypatch.setattr(
        "voice_bench.campaign.run_process",
        lambda *_args, **_kwargs: ProcessResult(
            returncode=0,
            started_at="2026-08-05T00:00:00+00:00",
            finished_at="2026-08-05T00:00:01+00:00",
            progress_error={"failure_count": 1, "concurrency": 8},
        ),
    )
    observations = execute_task(
        plan,
        TaskKind.ASR,
        task_dir,
        phase="startup_full",
        slot_id="startup",
        fingerprint="fixture",
        smoke=False,
        expected_load_label="unobserved",
    )
    assert any("failures=1" in value for value in observations)
    orchestration = json.loads((task_dir / "orchestration.json").read_text(encoding="utf-8"))
    assert orchestration["status"] == "completed_with_observations"
    assert orchestration["total_failures"] == 1


def test_validation_accepts_all_failed_capacity_point(tmp_path: Path) -> None:
    output = tmp_path / "benchmark"
    output.mkdir(parents=True)
    (output / "run_metadata.json").write_text(
        json.dumps({"status": "completed", "run_id": "all-failed"}),
        encoding="utf-8",
    )
    with (output / "summary.csv").open("w", newline="", encoding="utf-8-sig") as handle:
        csv.DictWriter(handle, fieldnames=SUMMARY_FIELDS).writeheader()
    with (output / "requests.csv").open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["request_id", "status", "error_stage", "error_code"],
        )
        writer.writeheader()
        for index in range(2):
            writer.writerow(
                {
                    "request_id": f"c1-wave-{index + 1}-0000",
                    "status": "failed",
                    "error_stage": "receive",
                    "error_code": "rate_limit",
                }
            )
    validation = _validate_benchmark_output(output, TaskKind.ASR, (1,), 1)
    assert validation.total_successes == 0
    assert validation.total_failures == 2
    assert any("no latency metrics" in value for value in validation.observations)


def test_daily_aggregation_marks_asr_audio_end_origin(tmp_path: Path) -> None:
    task_dir = tmp_path / "2026-08-05" / "0300" / "asr"
    _write_summary(task_dir / "benchmark")
    (task_dir / "orchestration.json").write_text(
        json.dumps(
            {
                "status": "completed",
                "phase": "scheduled",
                "slot": "0300",
                "task": "asr",
                "run_id": "fixture-run",
                "expected_load_label": "unknown",
                "load_evidence": "none",
                "deployment_fingerprint": "abc",
            }
        ),
        encoding="utf-8",
    )
    rows = aggregate_day(tmp_path, "2026-08-05")
    assert len(rows) == 5
    report = (tmp_path / "2026-08-05" / "daily_report.md").read_text(encoding="utf-8")
    assert "tail_latency_ms (audio-end origin)" in report
    assert "load evidence is unavailable" in report


def test_campaign_runs_smoke_then_full_at_startup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = replace(load_plan(Path("campaign.yaml")), results_root=tmp_path)
    calls: list[tuple[str, bool]] = []
    monkeypatch.setattr("voice_bench.campaign.preflight", lambda _: "fingerprint")
    monkeypatch.setattr(
        "voice_bench.campaign.execute_batch",
        lambda _plan, _path, *, phase, slot_id, fingerprint, smoke=False: calls.append((phase, smoke)),
    )
    monkeypatch.setattr("voice_bench.campaign.scheduled_instants", lambda *_: [])
    monkeypatch.setattr("voice_bench.campaign.aggregate_all_touched", lambda *_: None)
    assert run_campaign(plan) == 0
    assert calls == [("smoke", True), ("startup_full", False)]
    status = json.loads((tmp_path / "campaign_status.json").read_text(encoding="utf-8"))
    assert status["status"] == "completed"


def test_campaign_fails_fast_and_writes_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = replace(load_plan(Path("campaign.yaml")), results_root=tmp_path)
    calls = 0

    def fail_first_batch(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        raise CampaignError("smoke failed", stage="benchmark_process", task="asr")

    monkeypatch.setattr("voice_bench.campaign.preflight", lambda _: "fingerprint")
    monkeypatch.setattr("voice_bench.campaign.execute_batch", fail_first_batch)
    monkeypatch.setattr("voice_bench.campaign.aggregate_all_touched", lambda *_: None)
    assert run_campaign(plan) == 1
    assert calls == 1
    fatal = json.loads((tmp_path / "fatal_error.json").read_text(encoding="utf-8"))
    assert fatal["stage"] == "benchmark_process"
    assert fatal["task"] == "asr"
