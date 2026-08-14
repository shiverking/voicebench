from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import platform
import sys
from datetime import datetime, timedelta, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from collections.abc import Sequence

from .adapters.bailian_asr import BailianAsrFactory
from .adapters.bailian_omni import BailianOmniFactory
from .adapters.bailian_tts import BailianTtsFactory
from .adapters.local_asr import LocalAsrFactory
from .adapters.local_omni import LocalOmniFactory
from .adapters.local_tts import LocalTtsFactory
from .audio_latency_eval import import_audio_latency_eval
from .compare import compare_runs, write_comparison_report
from .config import ConfigError, load_config
from .corpus import (
    build_starter_manifest,
    load_manifest,
    select_omni_smoke_samples,
    validate_samples,
)
from .domain import BackendKind, RunResult, TaskKind
from .report import (
    ProgressiveRunWriter,
    load_summaries,
    write_run_results,
)
from .runner import WaveProgress, run_point
from .omni_corpus import synthesize_omni_manifest
from .windows_timer import high_resolution_timer


SMOKE_MAX_AGE = timedelta(hours=24)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="voice-bench")
    subparsers = parser.add_subparsers(dest="command", required=True)

    validate = subparsers.add_parser("validate-corpus")
    validate.add_argument("--manifest", type=Path, required=True)

    build = subparsers.add_parser("build-corpus")
    build.add_argument("--aishell-root", type=Path, required=True)
    build.add_argument("--output", type=Path, required=True)
    build.add_argument(
        "--omni-semantic-manifest",
        type=Path,
        required=True,
    )
    build.add_argument("--seed", type=int, default=20260729)
    build.add_argument("--asr-count", type=int, default=120)
    build.add_argument("--omni-per-label", type=int, default=30)
    build.add_argument("--tts-count", type=int, default=90)

    import_audio = subparsers.add_parser("import-audio-latency-eval")
    import_audio.add_argument("--dataset-root", type=Path, required=True)
    import_audio.add_argument("--output", type=Path, required=True)

    synthesize = subparsers.add_parser("synthesize-omni-semantic")
    synthesize.add_argument("--config", type=Path, required=True)
    synthesize.add_argument("--output", type=Path, required=True)
    synthesize.add_argument("--per-label-count", type=int, default=30)

    for command in ("smoke", "run"):
        current = subparsers.add_parser(command)
        current.add_argument("--config", type=Path, required=True)
        current.add_argument("--task", choices=[value.value for value in TaskKind], required=True)
        current.add_argument("--manifest", type=Path, required=True)
        current.add_argument("--output", type=Path, default=Path("results"))
        current.add_argument(
            "--smoke-dir",
            type=Path,
            default=Path(".voice-bench-smoke"),
        )
        current.add_argument("--concurrency", default="")
        current.add_argument("--target-requests", type=int)
        current.add_argument("--warmup-waves", type=int)
        current.add_argument("--min-waves", type=int)
        current.add_argument(
            "--mode",
            choices=("scan", "confirm"),
            default="scan",
        )
        current.add_argument("--dry-run", action="store_true")

    compare = subparsers.add_parser("compare")
    compare.add_argument("--baseline", type=Path, required=True)
    compare.add_argument("--candidate", type=Path, required=True)
    compare.add_argument("--output", type=Path, required=True)
    return parser


def _config_hash(path: Path, task: TaskKind) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    digest.update(task.value.encode("utf-8"))
    return digest.hexdigest()[:16]


def _smoke_marker(path: Path, config: Path, task: TaskKind) -> Path:
    return path / f"{_config_hash(config, task)}-{task.value}.json"


def _valid_smoke_marker(path: Path) -> bool:
    if not path.exists():
        return False
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        created_at = datetime.fromisoformat(payload["created_at"])
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return False
    if created_at.tzinfo is None:
        return False
    age = datetime.now(timezone.utc) - created_at.astimezone(timezone.utc)
    return timedelta(0) <= age <= SMOKE_MAX_AGE


def _parse_concurrency(value: str, defaults: tuple[int, ...]) -> tuple[int, ...]:
    if not value:
        return defaults
    parsed = tuple(int(item) for item in value.split(","))
    if not parsed or any(item < 1 for item in parsed):
        raise ValueError("concurrency values must be positive")
    return parsed


def _validate_manifest(path: Path) -> tuple[int, list[str]]:
    samples = load_manifest(path)
    errors = validate_samples(samples)
    return len(samples), errors


def _dry_run(args, config) -> int:
    samples = [
        sample
        for sample in load_manifest(args.manifest)
        if sample.task is TaskKind(args.task)
    ]
    if not samples:
        print(f"no {args.task} samples in manifest", file=sys.stderr)
        return 1
    concurrency = _parse_concurrency(args.concurrency, config.concurrency)
    target_requests, warmup_waves, min_waves = _run_counts(
        args,
        TaskKind(args.task),
    )
    planned = [
        (
            value,
            max(
                _round_to_wave(target_requests, value),
                min_waves * value,
            ),
            warmup_waves * value,
        )
        for value in concurrency
    ]
    measured_requests = sum(item[1] for item in planned)
    warmup_requests = sum(item[2] for item in planned)
    total_requests = measured_requests + warmup_requests
    average_audio_s = sum(
        (sample.duration_ms or 0) / 1000 for sample in samples
    ) / len(samples)
    print(f"estimated measured requests: {measured_requests}")
    print(f"estimated warmup requests: {warmup_requests}")
    print(f"estimated API calls: {total_requests}")
    print(
        f"estimated input audio: "
        f"{total_requests * average_audio_s:.1f} s"
    )
    print(f"concurrency: {','.join(map(str, concurrency))}")
    for value, measured, warmup in planned:
        print(
            f"  c={value}: measured={measured}, warmup={warmup}, "
            f"API calls={measured + warmup}"
        )
    return 0


def _round_to_wave(target: int, concurrency: int) -> int:
    return ((target + concurrency - 1) // concurrency) * concurrency


def _run_counts(
    args,
    task: TaskKind | None = None,
) -> tuple[int, int, int]:
    if args.command == "smoke":
        return (3 if task is TaskKind.OMNI else 1), 0, 1
    confirm = args.mode == "confirm"
    target = args.target_requests
    if target is None:
        target = 500 if confirm else 60
    warmups = args.warmup_waves
    if warmups is None:
        warmups = 2
    minimum = args.min_waves
    if minimum is None:
        minimum = 10 if confirm else 2
    if target < 1 or warmups < 0 or minimum < 1:
        raise ValueError("run counts must be positive")
    return target, warmups, minimum


def _factory_for(config, task: TaskKind):
    _ensure_task_config(config, task)
    factories = {
        (BackendKind.BAILIAN, TaskKind.ASR): BailianAsrFactory,
        (BackendKind.BAILIAN, TaskKind.OMNI): BailianOmniFactory,
        (BackendKind.BAILIAN, TaskKind.TTS): BailianTtsFactory,
        (BackendKind.LOCAL, TaskKind.ASR): LocalAsrFactory,
        (BackendKind.LOCAL, TaskKind.OMNI): LocalOmniFactory,
        (BackendKind.LOCAL, TaskKind.TTS): LocalTtsFactory,
    }
    return factories[(config.backend, task)](config)


def _ensure_task_config(config, task: TaskKind) -> None:
    key = task.value
    if config.backend is BackendKind.BAILIAN:
        if not config.workspace_id:
            raise ConfigError("Bailian workspace environment variable is missing")
        if key not in config.models:
            raise ConfigError(f"models.{key} is required")
    else:
        if key not in config.endpoints:
            raise ConfigError(f"endpoints.{key} is required")
        if task in {TaskKind.OMNI, TaskKind.TTS} and key not in config.models:
            raise ConfigError(f"models.{key} is required")
        if task is TaskKind.ASR:
            required = {
                "partial_event",
                "partial_field",
                "final_event",
                "final_field",
                "done_event",
            }
            missing = sorted(required - set(config.local_asr))
            if missing:
                raise ConfigError(
                    "local_asr is missing: " + ", ".join(missing)
                )


async def _execute_run(
    args,
    config,
    task: TaskKind,
    concurrency: tuple[int, ...],
) -> RunResult:
    started_at = datetime.now(timezone.utc)
    all_samples = load_manifest(args.manifest)
    errors = validate_samples(all_samples)
    if errors:
        raise ValueError("; ".join(errors))
    samples = [
        sample for sample in all_samples if sample.task is task
    ]
    if not samples:
        raise ValueError(f"no {task.value} samples in manifest")
    if args.command == "smoke" and task is TaskKind.OMNI:
        samples = select_omni_smoke_samples(samples)
    target_requests, warmup_waves, min_waves = _run_counts(args, task)
    created_at = datetime.now(timezone.utc).isoformat()
    metadata = {
        "run_id": datetime.now(timezone.utc).strftime(
            "%Y%m%dT%H%M%S.%fZ"
        ),
        "started_at": started_at.isoformat(),
        "created_at": created_at,
        "task": task.value,
        "mode": "smoke" if args.command == "smoke" else args.mode,
        "manifest": str(args.manifest.resolve()),
        "config": config.redacted_dict(),
        "concurrency": list(concurrency),
        "target_requests": target_requests,
        "warmup_waves": warmup_waves,
        "min_waves": min_waves,
        "percentile_method": "Hyndman-Fan Type 7",
        "runtime": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "dependencies": {
                package: _package_version(package)
                for package in ("PyYAML", "psutil", "websockets")
            },
        },
    }
    factory = _factory_for(config, task)
    writer = ProgressiveRunWriter(args.output, metadata)
    writer.start()

    def record_progress(progress: WaveProgress) -> None:
        writer.record_wave(progress)
        if progress.phase == "warmup":
            position = f"{progress.wave_index}/{progress.warmup_waves}"
            counts = "warmup"
        else:
            position = str(progress.wave_index)
            counts = (
                f"requests={progress.measured_requests} "
                f"success={progress.success_count}/"
                f"{progress.target_requests} "
                f"failed={progress.failure_count}"
            )
        print(
            f"[{task.value} c={progress.concurrency} "
            f"{progress.phase} {position}] {counts} "
            f"prepare={progress.wave.prepare_duration_s:.1f}s "
            f"request={progress.wave.request_duration_s:.1f}s "
            f"cleanup={progress.wave.cleanup_duration_s:.1f}s "
            f"elapsed={progress.elapsed_s:.1f}s "
            f"ETA={progress.estimated_remaining_s:.1f}s",
            flush=True,
        )

    try:
        for value in concurrency:
            print(
                f"running {task.value}: concurrency={value}, "
                f"target={target_requests}",
                flush=True,
            )
            point = await run_point(
                samples,
                factory,
                config,
                concurrency=value,
                target_requests=target_requests,
                warmup_waves=warmup_waves,
                min_waves=min_waves,
                on_wave=record_progress,
            )
            writer.record_point(point)
    except asyncio.CancelledError:
        writer.finish("interrupted")
        raise
    except KeyboardInterrupt as exc:
        writer.finish("interrupted", f"KeyboardInterrupt: {exc}")
        raise
    except Exception as exc:
        writer.finish("failed", f"{type(exc).__name__}: {exc}")
        raise
    return writer.finish("completed")


def _package_version(package: str) -> str:
    try:
        return version(package)
    except PackageNotFoundError:
        return "unknown"


def _write_smoke_marker(
    marker: Path,
    run: RunResult,
    output: Path,
) -> None:
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(
        json.dumps(
            {
                "run_id": run.metadata["run_id"],
                "output": str(output.resolve()),
                "created_at": run.metadata["created_at"],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "validate-corpus":
            count, errors = _validate_manifest(args.manifest)
            if errors:
                for error in errors:
                    print(error, file=sys.stderr)
                return 1
            print(f"valid samples: {count}")
            return 0
        if args.command == "import-audio-latency-eval":
            manifest = import_audio_latency_eval(
                args.dataset_root,
                args.output,
            )
            count, errors = _validate_manifest(manifest)
            if errors:
                raise ValueError("; ".join(errors))
            print(
                f"created {count} samples: {manifest.resolve()}"
            )
            return 0
        if args.command in {"smoke", "run"}:
            config = load_config(
                args.config,
                require_secrets=not args.dry_run,
            )
            if (
                args.command == "run"
                and args.mode == "confirm"
                and not args.concurrency
            ):
                raise ValueError(
                    "confirm mode requires explicit --concurrency"
                )
            if args.dry_run:
                return _dry_run(args, config)
            task = TaskKind(args.task)
            concurrency = (
                (1,)
                if args.command == "smoke"
                else _parse_concurrency(
                    args.concurrency,
                    config.concurrency,
                )
            )
            marker = _smoke_marker(args.smoke_dir, args.config, task)
            if (
                args.command == "run"
                and not _valid_smoke_marker(marker)
            ):
                print(
                    f"run smoke first; marker is missing or older than "
                    f"24 hours: {marker}",
                    file=sys.stderr,
                )
                return 2
            with high_resolution_timer():
                run = asyncio.run(
                    _execute_run(args, config, task, concurrency)
                )
            write_run_results(run, args.output)
            if args.command == "smoke":
                expected_successes = int(run.metadata["target_requests"])
                passed = all(
                    summary.success_count == expected_successes
                    and summary.failure_count == 0
                    and summary.client_valid
                    and (
                        task is not TaskKind.OMNI
                        or summary.omni_accuracy is None
                        or summary.omni_accuracy == 1.0
                    )
                    for summary in run.summaries
                )
                if not passed:
                    print(
                        f"smoke failed; inspect {args.output}",
                        file=sys.stderr,
                    )
                    return 1
                _write_smoke_marker(marker, run, args.output)
            print(f"results: {args.output.resolve()}")
            return 0
        if args.command == "build-corpus":
            build_starter_manifest(
                args.aishell_root,
                args.output,
                omni_semantic_manifest=args.omni_semantic_manifest,
                seed=args.seed,
                asr_count=args.asr_count,
                omni_per_label=args.omni_per_label,
                tts_count=args.tts_count,
            )
            count, errors = _validate_manifest(args.output)
            if errors:
                raise ValueError("; ".join(errors))
            print(f"created {count} samples: {args.output.resolve()}")
            return 0
        if args.command == "synthesize-omni-semantic":
            config = load_config(args.config)
            if config.backend is not BackendKind.BAILIAN:
                raise ValueError(
                    "synthesize-omni-semantic requires a Bailian config"
                )
            manifest = asyncio.run(
                synthesize_omni_manifest(
                    config,
                    args.output,
                    per_label_count=args.per_label_count,
                )
            )
            print(f"created Omni semantic audio: {manifest.resolve()}")
            return 0
        if args.command == "compare":
            report = compare_runs(
                load_summaries(args.baseline),
                load_summaries(args.candidate),
            )
            write_comparison_report(report, args.output)
            print(f"comparison: {args.output.resolve()}")
            return 0
    except KeyboardInterrupt:
        output = getattr(args, "output", Path("results"))
        print(
            f"run interrupted; partial results: {output.resolve()}",
            file=sys.stderr,
        )
        return 130
    except (ConfigError, ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0
