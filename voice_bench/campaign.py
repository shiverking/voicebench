from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import json
import math
import os
import re
import subprocess
import sys
import threading
import time
import wave
import zipfile
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time as datetime_time, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

from .audio_latency_eval import import_audio_latency_eval
from .corpus import load_manifest, validate_samples
from .domain import TaskKind
from .report import load_summaries


TASKS = (TaskKind.ASR, TaskKind.TTS, TaskKind.OMNI)
DEFAULT_SCHEDULE = ("00:00", "03:00", "06:00", "09:00", "12:00", "15:00", "18:00", "21:00")
INDEX_FIELDS = (
    "date",
    "slot",
    "phase",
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
    "observations",
    "expected_load_label",
    "load_evidence",
    "started_at",
    "finished_at",
    "deployment_fingerprint",
    "run_id",
    "result_path",
)


class CampaignError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        stage: str,
        task: str = "",
        concurrency: int | None = None,
        run_id: str = "",
        result_path: Path | None = None,
    ) -> None:
        super().__init__(message)
        self.stage = stage
        self.task = task
        self.concurrency = concurrency
        self.run_id = run_id
        self.result_path = result_path


@dataclass(frozen=True)
class DatasetPlan:
    asr_tts_zip: Path
    omni_zip: Path
    extracted_root: Path
    output_root: Path


@dataclass(frozen=True)
class CampaignPlan:
    source_path: Path
    benchmark_config: Path
    manifest: Path
    results_root: Path
    dataset: DatasetPlan
    timezone_name: str
    schedule: tuple[str, ...]
    concurrency: tuple[int, ...]
    target_requests: int
    warmup_waves: int
    min_waves: int
    cooldown_seconds: float
    startup_proximity_minutes: float
    duration_hours: float
    expected_counts: dict[str, int]
    expected_load_labels: dict[str, str]
    client_validity_policy: str
    request_failure_policy: str


@dataclass(frozen=True)
class ProcessResult:
    returncode: int
    started_at: str
    finished_at: str
    progress_error: dict[str, Any] | None = None


@dataclass(frozen=True)
class ValidationResult:
    run_id: str
    observations: tuple[str, ...] = ()
    total_successes: int = 0
    total_failures: int = 0


def _resolve(base: Path, value: object) -> Path:
    path = Path(str(value))
    return path if path.is_absolute() else (base / path).resolve()


def _mapping(value: object, name: str) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise CampaignError(f"{name} must be a mapping", stage="load_plan")
    return {str(key): item for key, item in value.items()}


def load_plan(path: Path) -> CampaignPlan:
    path = path.resolve()
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise CampaignError(f"cannot load campaign plan: {exc}", stage="load_plan") from exc
    if not isinstance(raw, dict):
        raise CampaignError("campaign plan root must be a mapping", stage="load_plan")
    base = path.parent
    dataset_raw = _mapping(raw.get("dataset"), "dataset")
    try:
        dataset = DatasetPlan(
            asr_tts_zip=_resolve(base, dataset_raw["asr_tts_zip"]),
            omni_zip=_resolve(base, dataset_raw["omni_zip"]),
            extracted_root=_resolve(base, dataset_raw.get("extracted_root", "datasets/upstream")),
            output_root=_resolve(base, dataset_raw.get("output_root", "datasets/audio_latency_eval")),
        )
        concurrency = tuple(int(value) for value in raw.get("concurrency", (1, 2, 4, 8, 16)))
        schedule = tuple(str(value) for value in raw.get("schedule", DEFAULT_SCHEDULE))
        expected_counts_raw = _mapping(raw.get("expected_counts"), "expected_counts")
        expected_counts = {
            task.value: int(expected_counts_raw.get(task.value, 100)) for task in TASKS
        }
        labels = {
            str(key).replace(":", ""): str(value)
            for key, value in _mapping(raw.get("expected_load_labels"), "expected_load_labels").items()
        }
        plan = CampaignPlan(
            source_path=path,
            benchmark_config=_resolve(base, raw["benchmark_config"]),
            manifest=_resolve(base, raw.get("manifest", dataset.output_root / "manifest.jsonl")),
            results_root=_resolve(base, raw.get("results_root", "results")),
            dataset=dataset,
            timezone_name=str(raw.get("timezone", "Asia/Shanghai")),
            schedule=schedule,
            concurrency=concurrency,
            target_requests=int(raw.get("target_requests", 100)),
            warmup_waves=int(raw.get("warmup_waves", 2)),
            min_waves=int(raw.get("min_waves", 2)),
            cooldown_seconds=float(raw.get("cooldown_seconds", 60)),
            startup_proximity_minutes=float(raw.get("startup_proximity_minutes", 60)),
            duration_hours=float(raw.get("duration_hours", 24)),
            expected_counts=expected_counts,
            expected_load_labels=labels,
            client_validity_policy=str(raw.get("client_validity_policy", "warn")),
            request_failure_policy=str(raw.get("request_failure_policy", "record")),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise CampaignError(f"invalid campaign plan: {exc}", stage="load_plan") from exc
    _validate_plan(plan)
    return plan


def _parse_clock(value: str) -> datetime_time:
    try:
        parsed = datetime.strptime(value, "%H:%M")
    except ValueError as exc:
        raise CampaignError(f"invalid schedule time: {value!r}", stage="load_plan") from exc
    return datetime_time(parsed.hour, parsed.minute)


def _validate_plan(plan: CampaignPlan) -> None:
    if plan.concurrency != (1, 2, 4, 8, 16):
        raise CampaignError("concurrency must be exactly [1, 2, 4, 8, 16]", stage="load_plan")
    if plan.target_requests != 100:
        raise CampaignError("target_requests must be exactly 100", stage="load_plan")
    if plan.schedule != DEFAULT_SCHEDULE:
        raise CampaignError(f"schedule must be exactly {list(DEFAULT_SCHEDULE)}", stage="load_plan")
    for value in plan.schedule:
        _parse_clock(value)
    numeric = (
        plan.warmup_waves,
        plan.min_waves,
        plan.cooldown_seconds,
        plan.startup_proximity_minutes,
        plan.duration_hours,
    )
    if any(value < 0 for value in numeric) or plan.min_waves < 1 or plan.duration_hours <= 0:
        raise CampaignError("campaign counts and durations are invalid", stage="load_plan")
    if (
        plan.warmup_waves != 2
        or plan.min_waves != 2
        or plan.cooldown_seconds != 60
        or plan.startup_proximity_minutes != 60
        or plan.duration_hours != 24
    ):
        raise CampaignError(
            "warmup_waves, min_waves, cooldown_seconds, startup_proximity_minutes, and duration_hours must be 2, 2, 60, 60, and 24",
            stage="load_plan",
        )
    if any(plan.expected_counts.get(task.value) != 100 for task in TASKS):
        raise CampaignError("expected_counts must be 100 for every task", stage="load_plan")
    if plan.client_validity_policy != "warn":
        raise CampaignError("client_validity_policy must be warn", stage="load_plan")
    if plan.request_failure_policy != "record":
        raise CampaignError("request_failure_policy must be record", stage="load_plan")


def _timezone(name: str):
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        if name == "Asia/Shanghai":
            return timezone(timedelta(hours=8), name="Asia/Shanghai")
        raise CampaignError(f"timezone data is unavailable: {name}", stage="preflight")


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def _atomic_text(path: Path, content: str, encoding: str = "utf-8") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(content, encoding=encoding)
    temporary.replace(path)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def deployment_fingerprint(plan: CampaignPlan) -> str:
    digest = hashlib.sha256()
    for path in (plan.benchmark_config, plan.manifest):
        digest.update(str(path).encode("utf-8"))
        digest.update(path.read_bytes())
    package_root = Path(__file__).resolve().parent
    for path in sorted(package_root.rglob("*.py")):
        digest.update(path.relative_to(package_root).as_posix().encode("utf-8"))
        digest.update(path.read_bytes())
    return digest.hexdigest()


def _safe_extract(archive: Path, destination: Path) -> None:
    if not archive.is_file():
        raise CampaignError(f"dataset archive is missing: {archive}", stage="prepare_data")
    destination.mkdir(parents=True, exist_ok=True)
    root = destination.resolve()
    with zipfile.ZipFile(archive) as handle:
        for item in handle.infolist():
            target = (root / item.filename).resolve()
            if root != target and root not in target.parents:
                raise CampaignError(f"unsafe ZIP member: {item.filename}", stage="prepare_data")
            if item.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with handle.open(item) as source, target.open("wb") as output:
                while chunk := source.read(1024 * 1024):
                    output.write(chunk)


def _validate_manifest_counts(plan: CampaignPlan) -> Counter[str]:
    try:
        samples = load_manifest(plan.manifest)
        errors = validate_samples(samples)
    except Exception as exc:
        raise CampaignError(f"cannot load manifest: {exc}", stage="validate_corpus") from exc
    if errors:
        raise CampaignError("; ".join(errors), stage="validate_corpus")
    counts: Counter[str] = Counter(sample.task.value for sample in samples)
    if dict(counts) != plan.expected_counts:
        raise CampaignError(
            f"unexpected corpus counts: expected={plan.expected_counts}, actual={dict(counts)}",
            stage="validate_corpus",
        )
    for sample in samples:
        if sample.task is TaskKind.ASR and sample.speech_end_ms != sample.duration_ms:
            raise CampaignError(
                f"{sample.id}: ASR speech_end_ms must equal duration_ms for audio-end origin",
                stage="validate_corpus",
            )
        if sample.task is TaskKind.OMNI and sample.omni_label is not None:
            raise CampaignError(
                f"{sample.id}: Omni labels must remain unset for this performance-only corpus",
                stage="validate_corpus",
            )
        if sample.audio_path is not None:
            if not sample.audio_path.is_file():
                raise CampaignError(f"audio file is missing: {sample.audio_path}", stage="validate_corpus")
            try:
                with wave.open(str(sample.audio_path), "rb") as handle:
                    audio_format = (
                        handle.getnchannels(),
                        handle.getsampwidth(),
                        handle.getframerate(),
                        handle.getcomptype(),
                    )
            except (OSError, wave.Error) as exc:
                raise CampaignError(f"cannot read WAV {sample.audio_path}: {exc}", stage="validate_corpus") from exc
            if audio_format != (1, 2, 16000, "NONE"):
                raise CampaignError(
                    f"{sample.audio_path}: expected 16 kHz mono PCM16 WAV, got {audio_format}",
                    stage="validate_corpus",
                )
    return counts


def prepare_data(plan: CampaignPlan) -> Path:
    _safe_extract(plan.dataset.asr_tts_zip, plan.dataset.extracted_root)
    _safe_extract(plan.dataset.omni_zip, plan.dataset.extracted_root)
    try:
        manifest = import_audio_latency_eval(plan.dataset.extracted_root, plan.dataset.output_root)
    except Exception as exc:
        raise CampaignError(f"dataset import failed: {exc}", stage="prepare_data") from exc
    if manifest.resolve() != plan.manifest.resolve():
        raise CampaignError(
            f"imported manifest {manifest} does not match configured manifest {plan.manifest}",
            stage="prepare_data",
        )
    counts = _validate_manifest_counts(plan)
    _atomic_json(
        plan.dataset.output_root / "dataset_info.json",
        {
            "created_at": datetime.now(timezone.utc).isoformat(),
            "source_archives": {
                "asr_tts": {"path": str(plan.dataset.asr_tts_zip), "sha256": _sha256(plan.dataset.asr_tts_zip)},
                "omni": {"path": str(plan.dataset.omni_zip), "sha256": _sha256(plan.dataset.omni_zip)},
            },
            "manifest": str(plan.manifest),
            "manifest_sha256": _sha256(plan.manifest),
            "counts": dict(counts),
            "asr_endpoint_origin": "audio_end",
            "omni_accuracy_available": False,
        },
    )
    return manifest


def _load_benchmark_config(plan: CampaignPlan) -> dict[str, Any]:
    try:
        raw = yaml.safe_load(plan.benchmark_config.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise CampaignError(f"cannot load benchmark config: {exc}", stage="preflight") from exc
    if not isinstance(raw, dict):
        raise CampaignError("benchmark config root must be a mapping", stage="preflight")
    if raw.get("backend") != "bailian":
        raise CampaignError("benchmark backend must be bailian", stage="preflight")
    if "api_key" in raw or "workspace_id" in raw:
        raise CampaignError("literal credentials are forbidden", stage="preflight")
    for field in ("api_key_env", "workspace_id_env"):
        env_name = str(raw.get(field, ""))
        if not env_name or not os.environ.get(env_name):
            raise CampaignError(f"required credential environment variable is missing: {env_name or field}", stage="preflight")
    required_models = {
        "asr": "qwen3-asr-flash-realtime-2026-02-10",
        "tts": "qwen3-tts-instruct-flash-realtime-2026-01-22",
        "omni": "qwen3-omni-flash-realtime",
    }
    models = _mapping(raw.get("models"), "models")
    if models != required_models:
        raise CampaignError(f"models must be exactly {required_models}", stage="preflight")
    return raw


def preflight(plan: CampaignPlan) -> str:
    if sys.version_info < (3, 11):
        raise CampaignError("Python 3.11 or newer is required", stage="preflight")
    for package in ("yaml", "psutil", "websockets"):
        if importlib.util.find_spec(package) is None:
            raise CampaignError(f"required Python package is missing: {package}", stage="preflight")
    if not plan.benchmark_config.is_file():
        raise CampaignError(f"benchmark config is missing: {plan.benchmark_config}", stage="preflight")
    if not plan.manifest.is_file():
        raise CampaignError(f"manifest is missing: {plan.manifest}", stage="preflight")
    _load_benchmark_config(plan)
    _validate_manifest_counts(plan)
    plan.results_root.mkdir(parents=True, exist_ok=True)
    probe = plan.results_root / ".write-probe"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        raise CampaignError(f"results directory is not writable: {exc}", stage="preflight") from exc
    return deployment_fingerprint(plan)


def measured_request_count(target: int, concurrency: int) -> int:
    return math.ceil(target / concurrency) * concurrency


def _command_snapshot(command: Sequence[str]) -> list[str]:
    forbidden = ("sk-", "api_key", "workspace_id")
    snapshot: list[str] = []
    for item in command:
        rendered = str(item)
        if any(token in rendered.lower() for token in forbidden):
            snapshot.append("***")
        else:
            snapshot.append(rendered)
    return snapshot


def _terminate_process(process: subprocess.Popen[str], grace_seconds: float = 5.0) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=grace_seconds)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=grace_seconds)


def _new_progress_errors(path: Path, consumed: int) -> tuple[int, dict[str, Any] | None]:
    if not path.is_file():
        return consumed, None
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return consumed, None
    next_consumed = consumed
    for index, line in enumerate(lines[consumed:], start=consumed):
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            break
        next_consumed = index + 1
        if int(payload.get("failure_count", 0)) > 0:
            return next_consumed, payload
    return next_consumed, None


def run_process(
    command: Sequence[str],
    log_path: Path,
    progress_path: Path,
    *,
    fail_on_request_failure: bool = False,
) -> ProcessResult:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    started_at = datetime.now(timezone.utc).isoformat()
    process = subprocess.Popen(
        list(command),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    def pump() -> None:
        assert process.stdout is not None
        with log_path.open("a", encoding="utf-8") as handle:
            for line in process.stdout:
                handle.write(line)
                handle.flush()
                print(line, end="", flush=True)

    thread = threading.Thread(target=pump, name="campaign-output", daemon=True)
    thread.start()
    consumed = 0
    progress_error: dict[str, Any] | None = None
    observed_progress_error: dict[str, Any] | None = None
    try:
        while process.poll() is None:
            consumed, progress_error = _new_progress_errors(progress_path, consumed)
            if progress_error is not None and observed_progress_error is None:
                observed_progress_error = progress_error
            if progress_error is not None and fail_on_request_failure:
                _terminate_process(process)
                break
            time.sleep(0.25)
        if observed_progress_error is None:
            consumed, progress_error = _new_progress_errors(progress_path, consumed)
            if progress_error is not None:
                observed_progress_error = progress_error
    except BaseException:
        _terminate_process(process)
        raise
    finally:
        thread.join(timeout=5)
    return ProcessResult(
        returncode=int(process.returncode or 0),
        started_at=started_at,
        finished_at=datetime.now(timezone.utc).isoformat(),
        progress_error=observed_progress_error,
    )


def _base_command(plan: CampaignPlan, action: str, task: TaskKind, output: Path) -> list[str]:
    return [
        sys.executable,
        "-m",
        "voice_bench",
        action,
        "--config",
        str(plan.benchmark_config),
        "--task",
        task.value,
        "--manifest",
        str(plan.manifest),
        "--output",
        str(output),
        "--smoke-dir",
        str(plan.results_root / ".smoke"),
    ]


def _request_outcomes(output: Path) -> dict[int, dict[str, int]]:
    requests_path = output / "requests.csv"
    if not requests_path.is_file():
        raise CampaignError("benchmark requests.csv is missing", stage="validate_result", result_path=output)
    outcomes: dict[int, dict[str, int]] = {}
    try:
        with requests_path.open(newline="", encoding="utf-8-sig") as handle:
            for row in csv.DictReader(handle):
                match = re.match(r"c(\d+)-", str(row.get("request_id", "")))
                if match is None:
                    continue
                concurrency = int(match.group(1))
                item = outcomes.setdefault(
                    concurrency,
                    {"attempts": 0, "successes": 0, "failures": 0, "timeouts": 0},
                )
                item["attempts"] += 1
                if row.get("status") == "success":
                    item["successes"] += 1
                else:
                    item["failures"] += 1
                    if row.get("error_code") == "timeout" or row.get("error_stage") == "timeout":
                        item["timeouts"] += 1
    except (OSError, csv.Error) as exc:
        raise CampaignError(f"cannot parse requests.csv: {exc}", stage="validate_result", result_path=output) from exc
    return outcomes


def _validate_benchmark_output(
    output: Path,
    task: TaskKind,
    expected_concurrency: Iterable[int],
    target_requests: int,
) -> ValidationResult:
    metadata_path = output / "run_metadata.json"
    summary_path = output / "summary.csv"
    if not metadata_path.is_file() or not summary_path.is_file():
        raise CampaignError("benchmark output is incomplete", stage="validate_result", task=task.value, result_path=output)
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        summaries = load_summaries(output)
        outcomes = _request_outcomes(output)
    except Exception as exc:
        if isinstance(exc, CampaignError):
            raise
        raise CampaignError(f"cannot parse benchmark output: {exc}", stage="validate_result", task=task.value, result_path=output) from exc
    run_id = str(metadata.get("run_id", ""))
    if metadata.get("status") != "completed":
        raise CampaignError("benchmark status is not completed", stage="validate_result", task=task.value, run_id=run_id, result_path=output)
    expected = set(expected_concurrency)
    if set(outcomes) != expected:
        raise CampaignError(
            f"unexpected concurrency requests: expected={sorted(expected)}, actual={sorted(outcomes)}",
            stage="validate_result",
            task=task.value,
            run_id=run_id,
            result_path=output,
        )
    by_concurrency = {summary.concurrency: summary for summary in summaries if summary.task is task}
    observations: list[str] = []
    for concurrency in sorted(expected):
        outcome = outcomes[concurrency]
        required_successes = measured_request_count(target_requests, concurrency)
        if outcome["failures"] > 0 or outcome["successes"] != required_successes:
            observations.append(
                f"c{concurrency}: attempts={outcome['attempts']}, successes={outcome['successes']}, "
                f"failures={outcome['failures']}, timeouts={outcome['timeouts']}, target_successes={required_successes}"
            )
        summary = by_concurrency.get(concurrency)
        if summary is None:
            observations.append(f"c{concurrency}: no latency metrics because no request succeeded")
        elif not summary.client_valid:
            observations.append(
                f"c{concurrency}: client invalid: {'; '.join(summary.invalid_reasons) or 'unspecified'}"
            )
    return ValidationResult(
        run_id=run_id,
        observations=tuple(observations),
        total_successes=sum(item["successes"] for item in outcomes.values()),
        total_failures=sum(item["failures"] for item in outcomes.values()),
    )


def _write_tolerated_smoke_marker(
    plan: CampaignPlan,
    task: TaskKind,
    output: Path,
    run_id: str,
) -> None:
    digest = hashlib.sha256()
    digest.update(plan.benchmark_config.read_bytes())
    digest.update(task.value.encode("utf-8"))
    marker = plan.results_root / ".smoke" / f"{digest.hexdigest()[:16]}-{task.value}.json"
    metadata = json.loads((output / "run_metadata.json").read_text(encoding="utf-8"))
    _atomic_json(
        marker,
        {
            "run_id": run_id,
            "output": str(output.resolve()),
            "created_at": metadata["created_at"],
            "accepted_with_observations": True,
        },
    )


def execute_task(
    plan: CampaignPlan,
    task: TaskKind,
    task_dir: Path,
    *,
    phase: str,
    slot_id: str,
    fingerprint: str,
    smoke: bool,
    expected_load_label: str,
) -> tuple[str, ...]:
    output = task_dir / "benchmark"
    action = "smoke" if smoke else "run"
    command = _base_command(plan, action, task, output)
    expected_concurrency = (1,) if smoke else plan.concurrency
    target = 3 if smoke and task is TaskKind.OMNI else (1 if smoke else plan.target_requests)
    if not smoke:
        command.extend(
            [
                "--mode",
                "scan",
                "--concurrency",
                ",".join(map(str, plan.concurrency)),
                "--target-requests",
                str(plan.target_requests),
                "--warmup-waves",
                str(plan.warmup_waves),
                "--min-waves",
                str(plan.min_waves),
            ]
        )
    orchestration_path = task_dir / "orchestration.json"
    orchestration = {
        "status": "running",
        "phase": phase,
        "slot": slot_id,
        "task": task.value,
        "command": _command_snapshot(command),
        "deployment_fingerprint": fingerprint,
        "expected_load_label": expected_load_label,
        "load_evidence": "none",
        "result_path": str(output.resolve()),
    }
    _atomic_json(orchestration_path, orchestration)
    try:
        process_result = run_process(command, task_dir / "console.log", output / "progress.jsonl")
        orchestration.update(
            started_at=process_result.started_at,
            finished_at=process_result.finished_at,
            returncode=process_result.returncode,
        )
        validation = _validate_benchmark_output(output, task, expected_concurrency, target)
        tolerated_smoke_exit = (
            smoke
            and process_result.returncode == 1
            and validation.total_successes > 0
        )
        if process_result.returncode != 0 and not tolerated_smoke_exit:
            raise CampaignError(
                f"benchmark process exited with code {process_result.returncode}",
                stage="benchmark_process",
                task=task.value,
                run_id=validation.run_id,
                result_path=output,
            )
        if tolerated_smoke_exit:
            _write_tolerated_smoke_marker(plan, task, output, validation.run_id)
        orchestration.update(
            status=("completed_with_observations" if validation.observations else "completed"),
            run_id=validation.run_id,
            observations=list(validation.observations),
            accepted_with_observations=bool(validation.observations),
            total_successes=validation.total_successes,
            total_failures=validation.total_failures,
            progress_failure_observed=process_result.progress_error,
        )
        _atomic_json(orchestration_path, orchestration)
        return validation.observations
    except Exception as exc:
        orchestration.update(status="failed", error=f"{type(exc).__name__}: {exc}")
        _atomic_json(orchestration_path, orchestration)
        raise


def _slot_label(plan: CampaignPlan, slot_id: str) -> str:
    return plan.expected_load_labels.get(slot_id.replace(":", ""), "unobserved")


def execute_batch(
    plan: CampaignPlan,
    batch_dir: Path,
    *,
    phase: str,
    slot_id: str,
    fingerprint: str,
    smoke: bool = False,
) -> None:
    batch_dir.mkdir(parents=True, exist_ok=True)
    label = _slot_label(plan, slot_id)
    metadata_path = batch_dir / "slot_metadata.json"
    metadata = {
        "status": "running",
        "phase": phase,
        "slot": slot_id,
        "tasks": [task.value for task in TASKS],
        "deployment_fingerprint": fingerprint,
        "expected_load_label": label,
        "load_evidence": "none",
        "started_at": datetime.now(timezone.utc).isoformat(),
        "observations": [],
    }
    _atomic_json(metadata_path, metadata)
    try:
        for index, task in enumerate(TASKS):
            observations = execute_task(
                plan,
                task,
                batch_dir / task.value,
                phase=phase,
                slot_id=slot_id,
                fingerprint=fingerprint,
                smoke=smoke,
                expected_load_label=label,
            )
            metadata["observations"].extend(
                f"{task.value}: {observation}" for observation in observations
            )
            if index + 1 < len(TASKS) and not smoke and plan.cooldown_seconds > 0:
                time.sleep(plan.cooldown_seconds)
        metadata.update(
            status=("completed_with_observations" if metadata["observations"] else "completed"),
            finished_at=datetime.now(timezone.utc).isoformat(),
            accepted_with_observations=bool(metadata["observations"]),
        )
        _atomic_json(metadata_path, metadata)
    except Exception as exc:
        metadata.update(
            status="failed",
            finished_at=datetime.now(timezone.utc).isoformat(),
            error=f"{type(exc).__name__}: {exc}",
        )
        _atomic_json(metadata_path, metadata)
        raise


def scheduled_instants(start: datetime, deadline: datetime, plan: CampaignPlan) -> list[tuple[str, datetime]]:
    tz = _timezone(plan.timezone_name)
    local_start = start.astimezone(tz)
    local_deadline = deadline.astimezone(tz)
    clocks = sorted(_parse_clock(value) for value in plan.schedule)
    current: date = local_start.date()
    values: list[tuple[str, datetime]] = []
    while current <= local_deadline.date():
        for clock in clocks:
            instant = datetime.combine(current, clock, tzinfo=tz)
            if local_start < instant < local_deadline:
                values.append((instant.strftime("%H%M"), instant))
        current += timedelta(days=1)
    return values


def _wait_until(instant: datetime, status_path: Path, status: dict[str, Any]) -> None:
    while True:
        remaining = instant.timestamp() - time.time()
        if remaining <= 0:
            return
        status.update(status="waiting", next_slot=instant.isoformat(), updated_at=datetime.now(timezone.utc).isoformat())
        _atomic_json(status_path, status)
        time.sleep(min(30.0, remaining))


def _write_skipped_slot(path: Path, slot_id: str, reason: str, fingerprint: str) -> None:
    _atomic_json(
        path / "slot_metadata.json",
        {
            "status": "skipped",
            "slot": slot_id,
            "reason": reason,
            "deployment_fingerprint": fingerprint,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        },
    )


def _csv_text(rows: list[dict[str, Any]], fieldnames: Sequence[str]) -> str:
    import io

    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=fieldnames, lineterminator="\n", extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue()


def _collect_date_rows(day_dir: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for orchestration_path in sorted(day_dir.rglob("orchestration.json")):
        try:
            orchestration = json.loads(orchestration_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if orchestration.get("status") not in {"completed", "completed_with_observations"} or orchestration.get("phase") == "smoke":
            continue
        summary_path = orchestration_path.parent / "benchmark" / "summary.csv"
        if not summary_path.is_file():
            raise CampaignError(f"completed result is missing summary: {summary_path}", stage="aggregate")
        task_rows: list[dict[str, Any]] = []
        with summary_path.open(newline="", encoding="utf-8-sig") as handle:
            for source in csv.DictReader(handle):
                row = dict(source)
                row.update(
                    {
                        "date": day_dir.name,
                        "slot": orchestration.get("slot", ""),
                        "phase": orchestration.get("phase", ""),
                        "expected_load_label": orchestration.get("expected_load_label", "unobserved"),
                        "load_evidence": orchestration.get("load_evidence", "none"),
                        "started_at": orchestration.get("started_at", ""),
                        "finished_at": orchestration.get("finished_at", ""),
                        "deployment_fingerprint": orchestration.get("deployment_fingerprint", ""),
                        "run_id": orchestration.get("run_id", ""),
                        "observations": " | ".join(orchestration.get("observations", ())),
                        "result_path": str((orchestration_path.parent / "benchmark").resolve()),
                    }
                )
                task_rows.append(row)
        present_concurrency = {int(row["concurrency"]) for row in task_rows}
        outcomes = _request_outcomes(orchestration_path.parent / "benchmark")
        for concurrency, outcome in sorted(outcomes.items()):
            if concurrency in present_concurrency:
                continue
            attempts = outcome["attempts"]
            task_rows.append(
                {
                    "date": day_dir.name,
                    "slot": orchestration.get("slot", ""),
                    "phase": orchestration.get("phase", ""),
                    "task": orchestration.get("task", ""),
                    "backend": "bailian",
                    "concurrency": concurrency,
                    "metric": "__outcome__",
                    "count": 0,
                    "mean": "",
                    "p95": "",
                    "success_count": outcome["successes"],
                    "failure_count": outcome["failures"],
                    "error_rate": outcome["failures"] / attempts if attempts else 0,
                    "timeout_rate": outcome["timeouts"] / attempts if attempts else 0,
                    "cer": "",
                    "omni_accuracy": "",
                    "throughput_rps": "",
                    "client_valid": "",
                    "invalid_reasons": "no successful request; latency metrics unavailable",
                    "observations": " | ".join(orchestration.get("observations", ())),
                    "expected_load_label": orchestration.get("expected_load_label", "unobserved"),
                    "load_evidence": orchestration.get("load_evidence", "none"),
                    "started_at": orchestration.get("started_at", ""),
                    "finished_at": orchestration.get("finished_at", ""),
                    "deployment_fingerprint": orchestration.get("deployment_fingerprint", ""),
                    "run_id": orchestration.get("run_id", ""),
                    "result_path": str((orchestration_path.parent / "benchmark").resolve()),
                }
            )
        rows.extend(task_rows)
    return rows


def aggregate_day(results_root: Path, day: str) -> list[dict[str, Any]]:
    day_dir = results_root / day
    day_dir.mkdir(parents=True, exist_ok=True)
    rows = _collect_date_rows(day_dir)
    _atomic_text(day_dir / "daily_summary_long.csv", _csv_text(rows, INDEX_FIELDS), encoding="utf-8-sig")
    fixed = [
        "date",
        "slot",
        "phase",
        "task",
        "backend",
        "concurrency",
        "success_count",
        "failure_count",
        "error_rate",
        "timeout_rate",
        "cer",
        "omni_accuracy",
        "throughput_rps",
        "client_valid",
        "invalid_reasons",
        "observations",
        "expected_load_label",
        "load_evidence",
        "started_at",
        "finished_at",
        "deployment_fingerprint",
        "run_id",
        "result_path",
    ]
    grouped: dict[tuple[str, ...], dict[str, Any]] = {}
    for row in rows:
        key = tuple(str(row.get(field, "")) for field in fixed)
        wide = grouped.setdefault(key, {field: row.get(field, "") for field in fixed})
        metric = str(row.get("metric", ""))
        wide[f"{metric}_count"] = row.get("count", "")
        wide[f"{metric}_mean"] = row.get("mean", "")
        wide[f"{metric}_p95"] = row.get("p95", "")
    wide_rows = list(grouped.values())
    metric_fields = sorted({field for row in wide_rows for field in row if field not in fixed})
    _atomic_text(day_dir / "daily_summary_wide.csv", _csv_text(wide_rows, fixed + metric_fields), encoding="utf-8-sig")
    lines = [
        f"# Voice Benchmark Daily Report - {day}",
        "",
        "> Server-side load evidence is unavailable. Time-slot labels are expectations, not measured cluster load.",
        "> Rate limits, timeouts, request failures, frame drift, and start skew are retained as observations and do not stop the campaign.",
        "",
        "| Slot | Task | C | Metric | Mean | P95 | Errors | Client valid |",
        "|---|---|---:|---|---:|---:|---:|:---:|",
    ]
    core = {
        "asr": {"ttft_ms", "tail_latency_ms"},
        "tts": {"ttft_ms", "rtf"},
        "omni": {"ttft_ms", "state_latency_ms"},
    }
    for row in rows:
        if row.get("metric") not in core.get(str(row.get("task")), set()):
            continue
        metric = str(row.get("metric"))
        if row.get("task") == "asr" and metric == "tail_latency_ms":
            metric += " (audio-end origin)"
        lines.append(
            f"| {row.get('slot', '')} | {row.get('task', '')} | {row.get('concurrency', '')} | "
            f"{metric} | {float(row.get('mean', 0)):.3f} | {float(row.get('p95', 0)):.3f} | "
            f"{float(row.get('error_rate', 0)):.2%} | {row.get('client_valid', '')} |"
        )
    _atomic_text(day_dir / "daily_report.md", "\n".join(lines) + "\n")
    return rows


def rebuild_campaign_index(results_root: Path) -> None:
    rows: list[dict[str, Any]] = []
    for path in sorted(results_root.iterdir() if results_root.exists() else ()):
        if path.is_dir():
            try:
                date.fromisoformat(path.name)
            except ValueError:
                continue
            rows.extend(_collect_date_rows(path))
    _atomic_text(results_root / "campaign_index.csv", _csv_text(rows, INDEX_FIELDS), encoding="utf-8-sig")


def aggregate_all_touched(plan: CampaignPlan, days: Iterable[str]) -> None:
    for day in sorted(set(days)):
        aggregate_day(plan.results_root, day)
    rebuild_campaign_index(plan.results_root)


def _fatal_payload(exc: BaseException, status: dict[str, Any]) -> dict[str, Any]:
    payload = {
        "status": "failed",
        "error_type": type(exc).__name__,
        "message": str(exc),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if isinstance(exc, CampaignError):
        payload.update(
            stage=exc.stage,
            task=exc.task,
            concurrency=exc.concurrency,
            run_id=exc.run_id,
            result_path=str(exc.result_path.resolve()) if exc.result_path else "",
        )
    payload["campaign_started_at"] = status.get("started_at", "")
    return payload


def _archive_previous_fatal(results_root: Path) -> None:
    current = results_root / "fatal_error.json"
    if not current.is_file():
        return
    history = results_root / ".campaign-state" / "fatal-history"
    history.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    current.replace(history / f"fatal-{stamp}.json")


def run_campaign(plan: CampaignPlan) -> int:
    tz = _timezone(plan.timezone_name)
    started = datetime.now(tz)
    deadline = started + timedelta(hours=plan.duration_hours)
    status_path = plan.results_root / "campaign_status.json"
    state_dir = plan.results_root / ".campaign-state"
    status: dict[str, Any] = {
        "status": "starting",
        "started_at": started.isoformat(),
        "deadline": deadline.isoformat(),
        "load_evidence": "none",
    }
    touched_days: set[str] = set()
    fingerprint = ""
    try:
        _archive_previous_fatal(plan.results_root)
        fingerprint = preflight(plan)
        status["deployment_fingerprint"] = fingerprint
        _atomic_json(status_path, status)
        marker = state_dir / f"{fingerprint}-startup.json"
        startup_finished: datetime | None = None
        if marker.is_file():
            try:
                marker_payload = json.loads(marker.read_text(encoding="utf-8"))
                if marker_payload.get("status") == "completed":
                    startup_finished = datetime.fromisoformat(marker_payload["finished_at"]).astimezone(tz)
            except (OSError, ValueError, KeyError, json.JSONDecodeError):
                startup_finished = None
        if startup_finished is None:
            day = started.strftime("%Y-%m-%d")
            touched_days.add(day)
            startup_root = plan.results_root / day / "startup" / fingerprint[:12]
            status.update(status="startup_smoke", updated_at=datetime.now(timezone.utc).isoformat())
            _atomic_json(status_path, status)
            execute_batch(plan, startup_root / "smoke", phase="smoke", slot_id="startup", fingerprint=fingerprint, smoke=True)
            status.update(status="startup_full", updated_at=datetime.now(timezone.utc).isoformat())
            _atomic_json(status_path, status)
            execute_batch(plan, startup_root / "full", phase="startup_full", slot_id="startup", fingerprint=fingerprint)
            startup_finished = datetime.now(tz)
            _atomic_json(marker, {"status": "completed", "finished_at": startup_finished.isoformat(), "result_path": str(startup_root.resolve())})
            aggregate_all_touched(plan, touched_days)
        for slot_id, instant in scheduled_instants(datetime.now(tz), deadline, plan):
            day = instant.strftime("%Y-%m-%d")
            touched_days.add(day)
            slot_dir = plan.results_root / day / slot_id
            if startup_finished and instant <= startup_finished + timedelta(minutes=plan.startup_proximity_minutes):
                _write_skipped_slot(slot_dir, slot_id, "skipped_startup_proximity", fingerprint)
                aggregate_all_touched(plan, touched_days)
                continue
            _wait_until(instant, status_path, status)
            if datetime.now(tz) >= deadline:
                break
            status.update(status="running_slot", current_slot=slot_id, updated_at=datetime.now(timezone.utc).isoformat())
            _atomic_json(status_path, status)
            execute_batch(plan, slot_dir, phase="scheduled", slot_id=slot_id, fingerprint=fingerprint)
            aggregate_all_touched(plan, touched_days)
        aggregate_all_touched(plan, touched_days)
        status.update(status="completed", finished_at=datetime.now(tz).isoformat(), updated_at=datetime.now(timezone.utc).isoformat())
        _atomic_json(status_path, status)
        return 0
    except BaseException as exc:
        try:
            if touched_days:
                aggregate_all_touched(plan, touched_days)
        except Exception as aggregate_exc:
            status["aggregation_error"] = f"{type(aggregate_exc).__name__}: {aggregate_exc}"
        fatal = _fatal_payload(exc, status)
        _atomic_json(plan.results_root / "fatal_error.json", fatal)
        status.update(fatal)
        _atomic_json(status_path, status)
        print(
            f"campaign failed: stage={fatal.get('stage', 'internal')} task={fatal.get('task', '')} "
            f"concurrency={fatal.get('concurrency', '')} run_id={fatal.get('run_id', '')} "
            f"result={fatal.get('result_path', '')} error={fatal['message']}",
            file=sys.stderr,
            flush=True,
        )
        return 130 if isinstance(exc, KeyboardInterrupt) else 1


def run_slot(plan: CampaignPlan, slot_id: str) -> int:
    tz = _timezone(plan.timezone_name)
    status: dict[str, Any] = {"started_at": datetime.now(tz).isoformat()}
    try:
        _archive_previous_fatal(plan.results_root)
        fingerprint = preflight(plan)
        normalized = slot_id.replace(":", "")
        if normalized not in {value.replace(":", "") for value in plan.schedule}:
            raise CampaignError(f"unknown slot: {slot_id}", stage="run_slot")
        day = datetime.now(tz).strftime("%Y-%m-%d")
        base = plan.results_root / day / normalized
        if base.exists():
            attempt = 2
            while (plan.results_root / day / f"{normalized}-attempt{attempt}").exists():
                attempt += 1
            base = plan.results_root / day / f"{normalized}-attempt{attempt}"
        execute_batch(plan, base, phase="manual", slot_id=normalized, fingerprint=fingerprint)
        aggregate_day(plan.results_root, day)
        rebuild_campaign_index(plan.results_root)
        return 0
    except BaseException as exc:
        fatal = _fatal_payload(exc, status)
        _atomic_json(plan.results_root / "fatal_error.json", fatal)
        print(f"campaign slot failed: {fatal['message']}", file=sys.stderr)
        return 130 if isinstance(exc, KeyboardInterrupt) else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m voice_bench.campaign")
    subparsers = parser.add_subparsers(dest="command", required=True)
    for name in ("prepare-data", "run"):
        current = subparsers.add_parser(name)
        current.add_argument("--plan", type=Path, required=True)
    slot = subparsers.add_parser("run-slot")
    slot.add_argument("--plan", type=Path, required=True)
    slot.add_argument("--slot", required=True)
    aggregate = subparsers.add_parser("aggregate")
    aggregate.add_argument("--results", type=Path, required=True)
    aggregate.add_argument("--date", required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "aggregate":
            aggregate_day(args.results.resolve(), args.date)
            rebuild_campaign_index(args.results.resolve())
            return 0
        plan = load_plan(args.plan)
        if args.command == "prepare-data":
            manifest = prepare_data(plan)
            print(f"prepared dataset: {manifest}")
            return 0
        if args.command == "run-slot":
            return run_slot(plan, args.slot)
        return run_campaign(plan)
    except CampaignError as exc:
        print(f"campaign error: stage={exc.stage} error={exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
