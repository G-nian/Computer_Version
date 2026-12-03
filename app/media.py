"""Adapters for streaming ASR and TTS. Only the socket loop sends events."""

import base64
from dataclasses import dataclass, field
from functools import partial
from importlib.util import find_spec
from os import environ
from queue import Full
from time import monotonic

from voice import asr, lab, tts


@dataclass
class Media:
    open_asr: object = None
    synthesize: object = None
    voices: tuple = ()                 # 可供网页选择的音色：[{"id", "name"}]
    default_voice: str | None = None   # 默认音色 id
    default_cloud: str | None = None   # PSYCHE_TTS_VOICE 指定的云端音色
    cloud_voices: dict = field(default_factory=dict, repr=False)  # 音色 id → 云端音色

    @classmethod
    def from_environment(cls, logger):
        backend = environ.get("VOICE_ASR_BACKEND")
        open_asr = None
        if backend:
            try:
                asr.warmup(backend)
                open_asr = partial(asr.open_stream, backend=backend)
            except Exception:
                logger.warning("ASR 预热失败，当前可用文字输入。")
        synthesize = None
        voices = ()
        default_voice = None
        default_cloud = environ.get("PSYCHE_TTS_VOICE")
        cloud_voices = {}
        # 语音后端：lab=实验室 IndexTTS-2.5，cloud=百炼 CosyVoice，auto=先探活再决定。
        # auto 让同一份代码在“能连实验室”和“只带云端凭据”的机器上都能跑。
        tts_backend = (environ.get("PSYCHE_TTS_BACKEND") or "auto").strip().lower()
        if tts_backend == "auto":
            try:
                lab.health(timeout_s=1.5)
                tts_backend = "lab"
            except Exception:
                tts_backend = "cloud"
        if tts_backend == "lab":
            # 实验室 IndexTTS-2.5：模型常驻 2×5090，本机只收发 PCM。
            # 首包实测 1–2 s，比云端的 3 s 预算留一点余量。
            synthesize = partial(lab.synthesize)
            voices = tuple({"id": v["id"], "name": v["name"]} for v in lab.voices())
            default_voice = voices[0]["id"] if voices else None
        elif (environ.get("DASHSCOPE_API_KEY") and environ.get("DASHSCOPE_API_HOST")
                and find_spec("dashscope")):
            synthesize = partial(tts.synthesize, timeout_s=3, first_packet_timeout_s=3)
            catalog = tts.voices()
            voices = tuple({"id": v["id"], "name": v["name"]} for v in catalog)
            cloud_voices = {v["id"]: v["voice"] for v in catalog}
            default_voice = next(
                (v["id"] for v in catalog if v["voice"] == default_cloud),
                voices[0]["id"] if voices else None,
            )
        return cls(open_asr, synthesize, voices, default_voice, default_cloud, cloud_voices)

    def cloud_voice(self, voice_id=None):
        """会话里选的音色 id → 后端实际音色。

        云端：id 映射到复刻 id；实验室：id 本身就是服务端音色，直接透传。
        没有这条透传，app 里选小卡/小U 都会被换成默认的红红。
        """
        if self.cloud_voices:
            return self.cloud_voices.get(voice_id) or self.default_cloud
        return voice_id or self.default_voice or self.default_cloud


def synthesize_reply(provider, items, style, rate, cancelled, emit, voice=None):
    # 一轮内的句子位置决定开口和收尾的说法，以及句间换气。语速整轮只有
    # conversation.speech_rate_factor 一个来源，这里不再乘系数。
    plan = tts.delivery_plan([text for _, text in items])
    for (sentence_id, text), delivery in zip(items, plan):
        if cancelled():
            return
        try:
            stream_sentence(provider, sentence_id, text, style, rate,
                            cancelled, emit, voice,
                            extra=delivery.extra, pause_ms=delivery.pause_ms)
        except (Exception, SystemExit):
            if not cancelled():
                emit("session.error", sentence_id=sentence_id, code="TTS_UNAVAILABLE",
                     message="语音暂不可用，已切换到字幕。", retryable=True)


def stream_sentence(provider, sentence_id, text, style, rate, cancelled, emit, voice=None,
                    extra="", pause_ms=0):
    tail = b""
    sample_rate = None
    seq = 0
    padded = False
    chunks = iter(provider(text, style, cancelled, speech_rate=rate, voice=voice, extra=extra))

    def publish(pcm, last):
        emit("reply.audio", sentence_id=sentence_id, seq=seq, sample_rate=sample_rate,
             codec="pcm_s16le", data=base64.b64encode(pcm).decode("ascii"), is_last=last)

    try:
        for pcm, hz in chunks:
            if cancelled():
                return
            if (not isinstance(pcm, bytes) or not pcm or len(pcm) % 2
                    or type(hz) is not int or hz not in (16000, 22050, 24000)
                    or (sample_rate is not None and sample_rate != hz)):
                raise ValueError("TTS returned invalid PCM")
            sample_rate = hz
            # Hold one sample until successful EOF so the first audio can play immediately.
            body, tail = tail + pcm[:-2], pcm[-2:]
            # 句间停顿：CosyVoice 不吃 SSML，停顿只能在 PCM 前面补静音。
            # 只在第二句及以后补，且整句只补一次，不影响这一句的 is_last。
            if pause_ms and not padded:
                body = b"\x00\x00" * int(sample_rate * pause_ms / 1000) + body
                padded = True
            for offset in range(0, len(body), 4096):
                if cancelled():
                    return
                publish(body[offset:offset + 4096], False)
                seq += 1
        if not cancelled():
            if not tail:
                raise ValueError("TTS returned no PCM")
            publish(tail, True)
    finally:
        if hasattr(chunks, "close"):
            chunks.close()


def enqueue_audio(queue, cancelled, kind, **fields):
    while not cancelled():
        try:
            queue.put((kind, fields), timeout=0.05)
            return
        except Full:
            continue
