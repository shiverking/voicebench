from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Sequence

from .metrics import percentile_type7


@dataclass(frozen=True)
class ClientValidity:
    valid: bool
    reasons: tuple[str, ...]
    max_cpu: float
    frame_drift_p95_ms: float


def evaluate_client_validity(
    cpu_samples: Sequence[float],
    frame_drift_ms: Sequence[float],
    cpu_limit: float,
    drift_p95_limit_ms: float,
) -> ClientValidity:
    max_cpu = max(cpu_samples, default=0.0)
    drift_p95 = (
        percentile_type7(frame_drift_ms, 0.95)
        if frame_drift_ms
        else 0.0
    )
    reasons: list[str] = []
    if max_cpu > cpu_limit:
        reasons.append(f"client CPU {max_cpu:.1f}% > {cpu_limit:.1f}%")
    if drift_p95 > drift_p95_limit_ms:
        reasons.append(
            f"frame drift P95 {drift_p95:.3f} ms > "
            f"{drift_p95_limit_ms:.3f} ms"
        )
    return ClientValidity(
        valid=not reasons,
        reasons=tuple(reasons),
        max_cpu=max_cpu,
        frame_drift_p95_ms=drift_p95,
    )
