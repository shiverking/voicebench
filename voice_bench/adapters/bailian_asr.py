from __future__ import annotations

import asyncio

from ..domain import AdapterOutput, EventName, Sample
from ..timeline import TimelineRecorder
from .base import AdapterError
from .ws_common import (
    bailian_realtime_url,
    cancel_and_retrieve,
    default_connector,
    open_initialized_socket,
    receive_message,
    stream_audio_input,
)


class BailianAsrFactory:
    def __init__(self, config, connector=None) -> None:
        self.config = config
        self.connector = connector or default_connector()

    async def prepare(
        self,
        sample: Sample,
        request_id: str,
    ) -> "BailianAsrSession":
        ws = await open_initialized_socket(
            self.connector,
            bailian_realtime_url(self.config, "asr"),
            {
                "type": "session.update",
                "session": {
                    "input_audio_format": "pcm",
                    "sample_rate": 16000,
                    "turn_detection": {"type": "server_vad"},
                },
            },
            "session.updated",
            self.config.connect_timeout_s,
            {"Authorization": f"Bearer {self.config.api_key}"},
        )
        return BailianAsrSession(
            self.config,
            sample,
            request_id,
            ws,
        )


class BailianAsrSession:
    def __init__(self, config, sample: Sample, request_id: str, ws) -> None:
        self.config = config
        self.sample = sample
        self.request_id = request_id
        self.ws = ws
        self.partial_text = ""
        self.final_text = ""
        self._first_provisional_marked = False
        self._first_text_marked = False

    def handle_event(
        self,
        event: dict,
        recorder: TimelineRecorder,
    ) -> bool:
        event_type = event.get("type")
        if event_type == "conversation.item.input_audio_transcription.text":
            confirmed = str(event.get("text", ""))
            stash = str(event.get("stash", ""))
            self.partial_text = confirmed + stash
            if self.partial_text.strip() and not self._first_provisional_marked:
                recorder.mark(EventName.OUTPUT_FIRST_PROVISIONAL_TEXT)
                self._first_provisional_marked = True
            if confirmed.strip() and not self._first_text_marked:
                recorder.mark(EventName.OUTPUT_FIRST_NONEMPTY_TEXT)
                self._first_text_marked = True
        elif (
            event_type
            == "conversation.item.input_audio_transcription.completed"
        ):
            self.final_text = str(event.get("transcript", ""))
            if self.final_text.strip() and not self._first_provisional_marked:
                recorder.mark(EventName.OUTPUT_FIRST_PROVISIONAL_TEXT)
                self._first_provisional_marked = True
            if self.final_text.strip() and not self._first_text_marked:
                recorder.mark(EventName.OUTPUT_FIRST_NONEMPTY_TEXT)
                self._first_text_marked = True
            recorder.mark(EventName.OUTPUT_FINAL_TEXT)
        return event_type == "session.finished"

    def build_output(self) -> AdapterOutput:
        return AdapterOutput(text=self.final_text or self.partial_text)

    async def run(self, start_gate, recorder: TimelineRecorder) -> AdapterOutput:
        await start_gate.wait()
        sender = asyncio.create_task(
            stream_audio_input(
                self.ws,
                self.sample,
                recorder,
                self.config.audio_chunk_ms,
                "session.finish",
            )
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
