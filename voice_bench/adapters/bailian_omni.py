from __future__ import annotations

import asyncio

from ..domain import AdapterOutput, EventName, Sample
from ..timeline import TimelineRecorder
from .base import AdapterError
from .ws_common import is_state_prefix, normalize_state
from .ws_common import (
    bailian_realtime_url,
    cancel_and_retrieve,
    default_connector,
    open_initialized_socket,
    receive_message,
    send_json,
    stream_audio_input,
)


class BailianOmniFactory:
    def __init__(self, config, connector=None) -> None:
        self.config = config
        self.connector = connector or default_connector()

    async def prepare(
        self,
        sample: Sample,
        request_id: str,
    ) -> "BailianOmniSession":
        ws = await open_initialized_socket(
            self.connector,
            bailian_realtime_url(self.config, "omni"),
            {
                "type": "session.update",
                "session": {
                    "modalities": ["text"],
                    "instructions": self.config.omni_system_prompt,
                    "input_audio_format": "pcm",
                    "turn_detection": None,
                },
            },
            "session.updated",
            self.config.connect_timeout_s,
            {"Authorization": f"Bearer {self.config.api_key}"},
        )
        return BailianOmniSession(
            self.config,
            sample,
            request_id,
            ws,
        )


class BailianOmniSession:
    def __init__(self, config, sample: Sample, request_id: str, ws) -> None:
        self.config = config
        self.sample = sample
        self.request_id = request_id
        self.ws = ws
        self.accumulated = ""
        self.final_state = ""
        self._first_state_marked = False

    def handle_event(
        self,
        event: dict,
        recorder: TimelineRecorder,
    ) -> bool:
        event_type = event.get("type")
        if event_type == "response.text.delta":
            delta = str(event.get("delta", ""))
            self.accumulated += delta
            if (
                not self._first_state_marked
                and is_state_prefix(self.accumulated, self.config.omni_states)
            ):
                recorder.mark(EventName.OUTPUT_FIRST_VALID_STATE_TOKEN)
                self._first_state_marked = True
        elif event_type == "response.text.done":
            raw = str(event.get("text", self.accumulated))
            self.final_state = normalize_state(
                raw,
                self.config.omni_states,
            )
            recorder.mark(EventName.OUTPUT_STATE_DONE)
        return event_type == "response.done"

    def build_output(self) -> AdapterOutput:
        state = self.final_state or normalize_state(
            self.accumulated,
            self.config.omni_states,
        )
        return AdapterOutput(state=state)

    async def run(self, start_gate, recorder: TimelineRecorder) -> AdapterOutput:
        await start_gate.wait()

        async def send_input() -> tuple[float, ...]:
            drift = await stream_audio_input(
                self.ws,
                self.sample,
                recorder,
                self.config.audio_chunk_ms,
                "input_audio_buffer.commit",
            )
            await send_json(self.ws, {"type": "response.create"})
            return drift

        sender = asyncio.create_task(
            send_input()
        )
        try:
            while True:
                event = await receive_message(self.ws)
                if isinstance(event, bytes):
                    continue
                if event.get("type") == "error":
                    error = event.get("error", {})
                    raise AdapterError(
                        "receive",
                        str(error.get("code", "server_error")),
                        str(error.get("message", "server error")),
                    )
                if self.handle_event(event, recorder):
                    recorder.mark(EventName.REQUEST_DONE)
                    break
            self.frame_drift_ms = await sender
            return self.build_output()
        finally:
            await cancel_and_retrieve(sender)

    async def close(self) -> None:
        if self.ws is not None:
            await self.ws.close()
