"""Adapters for streaming ASR and TTS. Only the socket loop sends events."""

import base64
from dataclasses import dataclass
from functools import partial
from importlib.util import find_spec
from os import environ
from queue import Full
from time import monotonic

from voice import asr, tts


@dataclass
class Media:
    open_asr: object = None
    synthesize: object = None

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
        if (environ.get("DASHSCOPE_API_KEY") and environ.get("DASHSCOPE_API_HOST")
                and find_spec("dashscope")):
            synthesize = partial(tts.synthesize, voice=environ.get("PSYCHE_TTS_VOICE"),
                                 timeout_s=3, first_packet_timeout_s=3)
        return cls(open_asr, synthesize)


def synthesize_reply(provider, items, style, rate, cancelled, emit):
    for sentence_id, text in items:
        if cancelled():
            return
        try:
            stream_sentence(provider, sentence_id, text, style, rate, cancelled, emit)
        except (Exception, SystemExit):
            if not cancelled():
                emit("session.error", sentence_id=sentence_id, code="TTS_UNAVAILABLE",
                     message="语音暂不可用，已切换到字幕。", retryable=True)


def stream_sentence(provider, sentence_id, text, style, rate, cancelled, emit):
    tail = b""
    sample_rate = None
    seq = 0
    chunks = iter(provider(text, style, cancelled, speech_rate=rate))

    def publish(pcm, last):
        emit("reply.audio", sentence_id=sentence_id, seq=seq, sample_rate=sample_rate,
             codec="pcm_s16le", data=base64.b64encode(pcm).decode("ascii"), is_last=last)

    try:
        for pcm, hz in chunks:
            if cancelled():
                return
            if (not isinstance(pcm, bytes) or not pcm or len(pcm) % 2
                    or type(hz) is not int or hz not in (16000, 24000)
                    or (sample_rate is not None and sample_rate != hz)):
                raise ValueError("TTS returned invalid PCM")
            sample_rate = hz
            # Hold one sample until successful EOF so the first audio can play immediately.
            body, tail = tail + pcm[:-2], pcm[-2:]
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
