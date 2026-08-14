from __future__ import annotations

from typing import Protocol

from ..domain import AdapterOutput, Sample
from ..timeline import TimelineRecorder


class AdapterError(RuntimeError):
    def __init__(self, stage: str, code: str, message: str) -> None:
        super().__init__(message)
        self.stage = stage
        self.code = code
        self.message = message


class RequestSession(Protocol):
    request_id: str

    async def run(
        self,
        start_gate,
        recorder: TimelineRecorder,
    ) -> AdapterOutput: ...

    async def close(self) -> None: ...


class AdapterFactory(Protocol):
    async def prepare(
        self,
        sample: Sample,
        request_id: str,
    ) -> RequestSession: ...
