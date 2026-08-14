from __future__ import annotations

import asyncio
import base64

from ..domain import AdapterOutput, EventName, Sample
from ..timeline import TimelineRecorder
from .base import AdapterError
from .ws_common import (
    bailian_realtime_url,
    cancel_and_retrieve,
    default_connector,
    open_initialized_socket,
    receive_message,
    stream_text_input,
)


class BailianTtsFactory:
    def __init__(self, config, connector=None) -> None:
        self.config = config
        self.connector = connector or default_connector()

    async def prepare(
        self,
        sample: Sample,
        request_id: str,
    ) -> "BailianTtsSession":
        ws = await open_initialized_socket(
            self.connector,
            bailian_realtime_url(self.config, "tts"),
            {
                "type": "session.update",
                "session": {
                    "voice": self.config.tts_voice,
                    "mode": "server_commit",
                    "language_type": "Chinese",
                    "response_format": "pcm",
                    "sample_rate": self.config.tts_sample_rate,
                },
            },
            "session.updated",
            self.config.connect_timeout_s,
            {"Authorization": f"Bearer {self.config.api_key}"},
        )
        return BailianTtsSession(
            self.config,
            sample,
            request_id,
            ws,
        )


class BailianTtsSession:
    def __init__(self, config, sample: Sample, request_id: str, ws) -> None:
        self.config = config
        self.sample = sample
        self.request_id = request_id
        self.ws = ws
        self.pcm_bytes = 0
        self._first_audio_marked = False
        self._done_marked = False

    def handle_event(
        self,
        event: dict,
        recorder: TimelineRecorder,
    ) -> bool:
        event_type = event.get("type")
        if event_type == "response.audio.delta":
            encoded = str(event.get("delta", ""))
            chunk = base64.b64decode(encoded) if encoded else b""
            if chunk:
                self.pcm_bytes += len(chunk)
                if not self._first_audio_marked:
                    recorder.mark(EventName.OUTPUT_FIRST_PLAYABLE_PCM)
                    self._first_audio_marked = True
        elif event_type == "response.audio.done" and not self._done_marked:
            recorder.mark(EventName.OUTPUT_AUDIO_DONE)
            self._done_marked = True
        elif event_type == "response.done":
            if not self._done_marked:
                recorder.mark(EventName.OUTPUT_AUDIO_DONE)
                self._done_marked = True
            recorder.mark(EventName.REQUEST_DONE)
        return event_type == "response.done"

    def build_output(self) -> AdapterOutput:
        return AdapterOutput(
            pcm_bytes=self.pcm_bytes,
            sample_rate=self.config.tts_sample_rate,
            sample_width_bytes=2,
            channels=1,
        )

    async def run(self, start_gate, recorder: TimelineRecorder) -> AdapterOutput:
        await start_gate.wait()
        sender = asyncio.create_task(
            stream_text_input(
                self.ws,
                self.sample.text or "",
                recorder,
                self.config.tts_text_chunk_chars,
                self.config.tts_text_chunk_interval_ms,
                "input_text_buffer.append",
                "text",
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
                    break
            await sender
            return self.build_output()
        finally:
            await cancel_and_retrieve(sender)

    async def close(self) -> None:
        if self.ws is not None:
            await self.ws.close()
