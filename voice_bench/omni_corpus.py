from __future__ import annotations

import base64
import json
import wave
from pathlib import Path
from collections.abc import Sequence

from .adapters.base import AdapterError
from .adapters.ws_common import (
    bailian_realtime_url,
    default_connector,
    open_initialized_socket,
    receive_message,
    send_json,
)


DEFAULT_REJECT_PHRASES = (
    "请继续",
    "你继续说",
    "你接着说",
    "不用停，请继续",
    "没关系，你接着说",
    "好，你继续",
    "嗯，请继续",
    "不用管我，继续吧",
    "我没有问题，你继续",
    "先不用回答，接着说",
    "请接着往下说",
    "继续播放就好",
    "不用暂停，继续说",
    "你刚才说到哪了，继续吧",
    "好的，请继续讲",
    "嗯嗯，你接着讲",
    "不用理会我，你继续",
    "我只是回应一下，请继续",
    "没有别的问题，你继续吧",
    "先听你说完，请继续",
    "继续，我还在听",
    "请继续往下讲",
    "不用停下来回答我",
    "你先继续说完",
    "好的，你接着往下说",
    "我明白了，请继续",
    "嗯，继续播放",
    "暂时不用停，你继续",
    "不用打断原来的内容",
    "请把刚才的内容继续说完",
)

DEFAULT_COMPLETE_PHRASES = (
    "等一下，请帮我查询明天的天气",
    "先停一下，我想换一个话题",
    "请暂停，我有一个新的问题",
    "帮我查一下今天的会议安排",
    "请告诉我附近有哪些餐厅",
    "暂停播放，把音量调小一点",
    "我想知道明天是否会下雨",
    "请重新播放刚才的第一段",
    "帮我记录一下接下来的内容",
    "先别继续，我需要确认一件事",
    "请帮我设置明早八点的提醒",
    "我想改成另外一个声音",
    "暂停一下，刚才的数据不对",
    "请从头开始播放这段内容",
    "帮我取消刚才设置的提醒",
    "请回答我刚才提出的问题",
    "我想查询这个订单的状态",
    "请把当前内容翻译成英文",
    "先暂停，我需要接一个电话",
    "请告诉我现在的具体时间",
    "把这一段内容再解释一遍",
    "请帮我导航到最近的车站",
    "我想听另外一首音乐",
    "请停止播放并退出当前页面",
    "帮我把刚才的内容总结一下",
    "请调高音量然后重新播放",
    "我想修改刚才发送的信息",
    "请暂停一下，我已经听懂了",
    "帮我查一下今天还有什么任务",
    "请停止，我现在不需要继续听了",
)

DEFAULT_WAIT_PHRASES = (
    "我想问一下那个",
    "你能不能帮我把",
    "等一下，我刚才想说",
    "关于明天的安排我还想",
    "请帮我查一下那个订单的",
    "我需要你先把刚才的内容",
    "能不能暂停然后帮我",
    "我还有一个问题就是",
    "刚才你提到的那个地方",
    "我想把播放速度调整到",
    "请先等一下因为我还没有",
    "关于这个事情我觉得应该",
    "你能再解释一下为什么会",
    "我想确认的是刚才那个",
    "等我想一下接下来要问",
    "请帮忙看看明天上午的",
    "那个提醒能不能改成",
    "我刚刚说的不是这个而是",
    "先别回答我还想补充",
    "如果明天下雨的话能不能",
    "我需要查询的订单编号是",
    "关于刚才播放的第二部分",
    "请把音量调到大概",
    "我希望接下来的声音可以",
    "你刚才说的价格是不是",
    "帮我导航到那个叫做",
    "我想重新设置一个时间在",
    "请先暂停因为后面还有",
    "我真正想表达的意思是",
    "还有一个条件我没有说完就是",
)

DEFAULT_PHRASES_BY_STATE = {
    "拒识": DEFAULT_REJECT_PHRASES,
    "已说完": DEFAULT_COMPLETE_PHRASES,
    "继续等待": DEFAULT_WAIT_PHRASES,
}


async def synthesize_reject_manifest(
    config,
    output_dir: Path,
    *,
    count: int,
    phrases: Sequence[str] = DEFAULT_REJECT_PHRASES,
    connector=None,
) -> Path:
    if count < 1:
        raise ValueError("count must be positive")
    cleaned = tuple(phrase.strip() for phrase in phrases if phrase.strip())
    if not cleaned:
        raise ValueError("at least one reject phrase is required")
    if "tts" not in config.models:
        raise ValueError("models.tts is required")

    output_dir.mkdir(parents=True, exist_ok=True)
    audio_dir = output_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    connect = connector or default_connector()
    records: list[dict[str, object]] = []
    for index in range(count):
        phrase = cleaned[index % len(cleaned)]
        pcm = await _synthesize_phrase(config, phrase, connect)
        speech_frames = len(pcm) // 2
        tail_frames = 16000
        wav_path = audio_dir / f"reject-{index:04d}.wav"
        _write_pcm16_wav(
            wav_path,
            pcm + b"\x00\x00" * tail_frames,
            sample_rate=16000,
        )
        speech_end_ms = round(speech_frames / 16000 * 1000)
        records.append(
            {
                "id": f"reject-{index:04d}",
                "text": phrase,
                "audio_path": wav_path.relative_to(output_dir).as_posix(),
                "duration_ms": speech_end_ms + 1000,
                "speech_end_ms": speech_end_ms,
                "source": config.models["tts"],
                "generation_params": {
                    "voice": config.tts_voice,
                    "sample_rate": 16000,
                    "tail_silence_ms": 1000,
                },
            }
        )
    manifest = output_dir / "manifest.jsonl"
    manifest.write_text(
        "".join(
            json.dumps(record, ensure_ascii=False) + "\n"
            for record in records
        ),
        encoding="utf-8",
    )
    return manifest


async def synthesize_omni_manifest(
    config,
    output_dir: Path,
    *,
    per_label_count: int,
    phrases_by_state=DEFAULT_PHRASES_BY_STATE,
    connector=None,
) -> Path:
    if per_label_count < 1:
        raise ValueError("per_label_count must be positive")
    if "tts" not in config.models:
        raise ValueError("models.tts is required")
    states = ("拒识", "已说完", "继续等待")
    cleaned: dict[str, tuple[str, ...]] = {}
    for state in states:
        phrases = tuple(
            phrase.strip()
            for phrase in phrases_by_state.get(state, ())
            if phrase.strip()
        )
        if not phrases:
            raise ValueError(f"missing phrases for state: {state}")
        cleaned[state] = phrases

    output_dir.mkdir(parents=True, exist_ok=True)
    audio_dir = output_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    connect = connector or default_connector()
    records: list[dict[str, object]] = []
    for state_index, state in enumerate(states):
        phrases = cleaned[state]
        for item_index in range(per_label_count):
            phrase = phrases[item_index % len(phrases)]
            pcm = await _synthesize_phrase(config, phrase, connect)
            speech_frames = len(pcm) // 2
            wav_path = audio_dir / (
                f"omni-{state_index}-{item_index:04d}.wav"
            )
            _write_pcm16_wav(
                wav_path,
                pcm + b"\x00\x00" * 16000,
                sample_rate=16000,
            )
            speech_end_ms = round(speech_frames / 16000 * 1000)
            records.append(
                {
                    "id": f"omni-{state_index}-{item_index:04d}",
                    "omni_label": state,
                    "text": phrase,
                    "audio_path": wav_path.relative_to(
                        output_dir
                    ).as_posix(),
                    "duration_ms": speech_end_ms + 1000,
                    "speech_end_ms": speech_end_ms,
                    "source": config.models["tts"],
                    "generation_params": {
                        "voice": config.tts_voice,
                        "sample_rate": 16000,
                        "tail_silence_ms": 1000,
                    },
                }
            )
    manifest = output_dir / "manifest.jsonl"
    manifest.write_text(
        "".join(
            json.dumps(record, ensure_ascii=False) + "\n"
            for record in records
        ),
        encoding="utf-8",
    )
    return manifest


async def _synthesize_phrase(config, phrase: str, connector) -> bytes:
    ws = await open_initialized_socket(
        connector,
        bailian_realtime_url(config, "tts"),
        {
            "type": "session.update",
            "session": {
                "voice": config.tts_voice,
                "mode": "server_commit",
                "language_type": "Chinese",
                "response_format": "pcm",
                "sample_rate": 16000,
            },
        },
        "session.updated",
        config.connect_timeout_s,
        {"Authorization": f"Bearer {config.api_key}"},
    )
    chunks: list[bytes] = []
    try:
        await send_json(
            ws,
            {"type": "input_text_buffer.append", "text": phrase},
        )
        await send_json(ws, {"type": "session.finish"})
        while True:
            event = await receive_message(ws)
            if isinstance(event, bytes):
                chunks.append(event)
                continue
            event_type = event.get("type")
            if event_type == "response.audio.delta":
                encoded = str(event.get("delta", ""))
                if encoded:
                    chunks.append(base64.b64decode(encoded))
            elif event_type == "error":
                error = event.get("error", {})
                raise AdapterError(
                    "receive",
                    str(error.get("code", "server_error")),
                    str(error.get("message", "server error")),
                )
            elif event_type == "response.done":
                break
    finally:
        await ws.close()
    pcm = b"".join(chunks)
    if not pcm or len(pcm) % 2:
        raise ValueError("TTS returned invalid PCM16 audio")
    return pcm


def _write_pcm16_wav(
    path: Path,
    pcm: bytes,
    *,
    sample_rate: int,
) -> None:
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(pcm)
