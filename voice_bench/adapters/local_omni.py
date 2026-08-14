from __future__ import annotations

from ..domain import Sample
from ..timeline import TimelineRecorder
from .bailian_omni import BailianOmniSession
from .ws_common import (
    default_connector,
    open_initialized_socket,
)


class LocalOmniFactory:
    def __init__(self, config, connector=None) -> None:
        self.config = config
        self.connector = connector or default_connector()

    async def prepare(
        self,
        sample: Sample,
        request_id: str,
    ) -> "LocalOmniSession":
        ws = await open_initialized_socket(
            self.connector,
            self.config.endpoints["omni"],
            {
                "type": "session.update",
                "session": {
                    "model": self.config.models["omni"],
                    "modalities": ["text"],
                    "instructions": self.config.omni_system_prompt,
                    "input_audio_format": "pcm16",
                    "turn_detection": None,
                },
            },
            "session.updated",
            self.config.connect_timeout_s,
        )
        return LocalOmniSession(
            self.config,
            sample,
            request_id,
            ws,
        )


class LocalOmniSession(BailianOmniSession):
    def handle_event(
        self,
        event: dict,
        recorder: TimelineRecorder,
    ) -> bool:
        response_done = super().handle_event(event, recorder)
        return response_done or event.get("type") == "session.done"
