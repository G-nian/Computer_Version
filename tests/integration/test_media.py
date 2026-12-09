"""语音输出适配层：逐句参数是否真的交给 TTS、句间静音是否补对位置。"""

import base64
import types

import pytest

from app import media


def _provider(chunks):
    def synthesize(text, style, cancelled, *, speech_rate, voice=None, extra=""):
        yield from chunks
    return synthesize


def test_synthesize_reply_marks_opening_and_closing():
    calls = []

    def provider(text, style, cancelled, *, speech_rate, voice=None, extra=""):
        calls.append((text, style, speech_rate, voice, extra))
        yield b"\x01\x00", 24000

    emitted = []

    def emit(kind, **fields):
        emitted.append((kind, fields))

    media.synthesize_reply(
        provider, (("s0", "第一句。"), ("s1", "最后一句。")),
        "gentle", 0.85, lambda: False, emit, voice="cloud-B",
    )

    assert [(c[0], c[1], c[2], c[3]) for c in calls] == [
        ("第一句。", "gentle", 0.85, "cloud-B"),
        ("最后一句。", "gentle", 0.85, "cloud-B"),
    ]
    assert calls[0][4].startswith("开口自然")
    assert calls[1][4].startswith("收尾稳")


def test_second_sentence_is_padded_with_pause_silence():
    emitted = []

    def emit(kind, **fields):
        emitted.append((kind, fields))

    media.synthesize_reply(
        _provider([(b"\x01\x00\x02\x00", 24000)]),
        (("s0", "第一句。"), ("s1", "第二句。")),
        "neutral", 1.0, lambda: False, emit,
    )

    def pcm_of(sentence_id):
        packets = [f for kind, f in emitted
                   if kind == "reply.audio" and f["sentence_id"] == sentence_id]
        packets.sort(key=lambda f: f["seq"])
        assert packets[-1]["is_last"] is True
        return b"".join(base64.b64decode(f["data"]) for f in packets)

    first = pcm_of("s0")
    second = pcm_of("s1")
    # 24 kHz × 120 ms × 2 字节/采样
    pause_bytes = 24000 * 120 // 1000 * 2
    assert len(first) == 4
    assert len(second) == pause_bytes + 4
    assert second[:pause_bytes] == b"\x00" * pause_bytes
    assert second[pause_bytes:] == b"\x01\x00\x02\x00"


def test_lab_backend_needs_no_cloud_credentials(monkeypatch):
    # 全部搬到实验室服务器后，云端凭据不再参与后端选择。
    for name in ("DASHSCOPE_API_KEY", "DASHSCOPE_API_HOST", "PSYCHE_TTS_VOICE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PSYCHE_TTS_BACKEND", "lab")
    logger = types.SimpleNamespace(warning=lambda *a, **k: None)

    m = media.Media.from_environment(logger)

    assert m.synthesize is not None
    assert [v["id"] for v in m.voices] == ["B", "01", "13"]
    assert m.default_voice == "B"
    assert m.cloud_voices == {}
    # 实验室音色 id 就是服务端音色：选中 01 必须原样透传，不能被默认 B 覆盖。
    assert m.cloud_voice("01") == "01"
    assert m.cloud_voice(None) == "B"


def test_contract_accepts_lab_output_rate():
    import json
    from pathlib import Path

    catalog = json.loads(
        (Path(__file__).resolve().parents[2] / "contracts/events.v1.json").read_text(encoding="utf-8")
    )
    # 实验室 IndexTTS 原生 22050 Hz；契约若丢掉它，前端会静默无声。
    assert 22050 in catalog["types"]["output_rate"]["enum"]


def test_index_tts_sample_rate_is_accepted():
    emitted = []

    def emit(kind, **fields):
        emitted.append((kind, fields))

    media.synthesize_reply(
        _provider([(b"\x01\x00\x02\x00", 22050)]),
        (("s0", "只有一句。"),), "neutral", 1.0, lambda: False, emit,
    )

    audio = [f for kind, f in emitted if kind == "reply.audio"]
    assert audio[0]["sample_rate"] == 22050
    assert b"".join(base64.b64decode(f["data"]) for f in audio) == b"\x01\x00\x02\x00"


def test_unexpected_sample_rate_still_rejected():
    emitted = []

    def emit(kind, **fields):
        emitted.append((kind, fields))

    with pytest.raises(ValueError):
        media.stream_sentence(
            _provider([(b"\x01\x00", 44100)]), "s0", "只有一句。",
            "neutral", 1.0, lambda: False, emit,
        )


def test_single_sentence_has_no_pause():
    emitted = []

    def emit(kind, **fields):
        emitted.append((kind, fields))

    media.synthesize_reply(
        _provider([(b"\x01\x00\x02\x00", 24000)]),
        (("s0", "只有一句。"),), "neutral", 1.0, lambda: False, emit,
    )
    packets = [f for kind, f in emitted if kind == "reply.audio"]
    assert b"".join(base64.b64decode(f["data"]) for f in packets) == b"\x01\x00\x02\x00"
