from __future__ import annotations

import asyncio

from ..domain import AdapterOutput, EventName, Sample
from ..timeline import TimelineRecorder
from .base import AdapterError
from .ws_common import (
    cancel_and_retrieve,
    default_connector,
    open_initialized_socket,
    receive_message,
    stream_text_input,
)


class LocalTtsFactory:
    def __init__(self, config, connector=None) -> None:
        self.config = config
        self.connector = connector or default_connector()

    async def prepare(
        self,
        sample: Sample,
        request_id: str,
    ) -> "LocalTtsSession":
        ws = await open_initialized_socket(
            self.connector,
            self.config.endpoints["tts"],
            {
                "type": "session.config",
                "model": self.config.models["tts"],
                "voice": self.config.tts_voice,
                "response_format": "pcm",
                "stream_audio": True,
            },
            None,
            self.config.connect_timeout_s,
        )
        return LocalTtsSession(
            self.config,
            sample,
            request_id,
            ws,
        )


class LocalTtsSession:
    def __init__(self, config, sample: Sample, request_id: str, ws) -> None:
        self.config = config
        self.sample = sample
        self.request_id = request_id
        self.ws = ws
        self.pcm_bytes = 0
        self.sample_rate = config.tts_sample_rate
        self._first_audio_marked = False
        self._audio_done_marked = False

    def handle_message(
        self,
        message: dict | bytes,
        recorder: TimelineRecorder,
    ) -> bool:
        if isinstance(message, bytes):
            if message:
                self.pcm_bytes += len(message)
                if not self._first_audio_marked:
                    recorder.mark(EventName.OUTPUT_FIRST_PLAYABLE_PCM)
                    self._first_audio_marked = True
            return False
        event_type = message.get("type")
        if event_type == "audio.start":
            self.sample_rate = int(
                message.get("sample_rate", self.sample_rate)
            )
        elif event_type == "audio.done" and not self._audio_done_marked:
            recorder.mark(EventName.OUTPUT_AUDIO_DONE)
            self._audio_done_marked = True
        elif event_type == "session.done":
            recorder.mark(EventName.REQUEST_DONE)
            return True
        return False

    def build_output(self) -> AdapterOutput:
        return AdapterOutput(
            pcm_bytes=self.pcm_bytes,
            sample_rate=self.sample_rate,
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
                "input.text",
                "text",
                "input.done",
            )
        )
        try:
            while True:
                message = await receive_message(self.ws)
                if (
                    isinstance(message, dict)
                    and message.get("type") == "error"
                ):
                    raise AdapterError(
                        "receive",
                        "server_error",
                        str(message.get("message", "server error")),
                    )
                if self.handle_message(message, recorder):
                    break
            await sender
            return self.build_output()
        finally:
            await cancel_and_retrieve(sender)

    async def close(self) -> None:
        if self.ws is not None:
            await self.ws.close()
