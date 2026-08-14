from __future__ import annotations

import time
from bisect import bisect_right
from collections.abc import Callable
from typing import Any

from .domain import EventName, EventRecord


class TimelineError(ValueError):
    pass


class TimelineRecorder:
    def __init__(
        self,
        request_id: str,
        clock: Callable[[], int] = time.perf_counter_ns,
    ) -> None:
        self.request_id = request_id
        self.clock = clock
        self.events: list[EventRecord] = []

    def mark(
        self,
        name: EventName,
        payload: dict[str, Any] | None = None,
        timestamp_ns: int | None = None,
    ) -> EventRecord:
        event = EventRecord(
            request_id=self.request_id,
            name=name,
            timestamp_ns=self.clock() if timestamp_ns is None else timestamp_ns,
            payload=dict(payload or {}),
        )
        if self.events and event.timestamp_ns < self.events[-1].timestamp_ns:
            raise TimelineError("event timestamps must be monotonic")
        self.events.append(event)
        return event

    def mark_ordered(
        self,
        name: EventName,
        *,
        timestamp_ns: int,
        payload: dict[str, Any] | None = None,
    ) -> EventRecord:
        event = EventRecord(
            request_id=self.request_id,
            name=name,
            timestamp_ns=timestamp_ns,
            payload=dict(payload or {}),
        )
        position = bisect_right(
            [item.timestamp_ns for item in self.events],
            timestamp_ns,
        )
        self.events.insert(position, event)
        return event
