"""实验室 IndexTTS 后端：请求参数怎么算、HTTP 流怎么切成整采样。"""

import io
import json

from voice import lab


class _Resp(io.BytesIO):
    """够用的假响应：read(n) 逐块吐，headers 带采样率。"""

    def __init__(self, chunks, rate=22050):
        super().__init__(b"".join(chunks))
        self.headers = {"X-Sample-Rate": str(rate)}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_every_style_uses_an_emotion_vector_and_dialogue_avoids_sad():
    # 2026-12-02 用户定稿：每个语调都要带感情向量，不再有 None。
    # 对白合同层仍不自动用 sad；sad 只作为显式可选项。
    assert all(name for name, _ in lab.STYLE_EMO.values())
    contract = {"neutral", "gentle", "practice", "check_in"}
    assert all(lab.STYLE_EMO[s][0] != "sad" for s in contract)
    assert {"happy", "sad", "angry", "afraid",
            "disgusted", "melancholic", "surprised"} <= set(lab.STYLE_EMO)


def test_line_emotion_fits_the_sentence_and_is_comfort_first():
    # 同一轮里每句可以不同；安慰的话不能被套上难过/生气。
    # calm 沿用整轮 alpha，三种语调不会被逐句适配抹平。
    assert lab.line_emotion("没关系，慢慢来。", "neutral") == ("calm", 0.30)
    assert lab.line_emotion("我在呢，慢慢来。", "check_in") == ("calm", 0.40)
    assert lab.line_emotion("对不起，刚才没听清。", "gentle") == ("calm", 0.35)
    assert lab.line_emotion("真的吗？", "neutral")[0] == "surprised"
    assert lab.line_emotion("哈哈，你逗我。", "neutral")[0] == "happy"
    assert lab.line_emotion("真棒，再来一次。", "practice")[0] == "happy"
    assert lab.line_emotion("你现在感觉怎么样？", "neutral")[0] == "calm"
    # 没有线索时退回整轮语调
    assert lab.line_emotion("你先做三次深呼吸。", "practice") == ("calm", 0.30)


def test_auto_emotion_never_uses_heavy_emotions():
    # 用户原话：陪伴系统以安慰贴心为主；难过/生气/害怕只留给显式调用。
    for text in ("我很难过。", "我很生气。", "我有点害怕。", "这让我很烦。"):
        assert lab.line_emotion(text, "neutral")[0] in lab.AUTO_EMOTIONS


def test_auto_emotion_reaches_the_request(monkeypatch):
    seen = {}

    def fake_urlopen(req, timeout=None):
        seen["body"] = json.loads(req.data.decode("utf-8"))
        return _Resp([b"\x01\x00"])

    monkeypatch.setattr(lab.urllib.request, "urlopen", fake_urlopen)

    list(lab.synthesize("我在呢，慢慢来。", "neutral", voice="B"))

    assert seen["body"]["emo"] == "calm"
    assert seen["body"]["alpha"] == 0.30
    assert "emo_audio" not in seen["body"]


def test_laugh_uses_the_happy_reference_audio(monkeypatch):
    # 用户 2026-12-02 试听 30 条候选：只有“快乐参考音”这一条不像念字。
    seen = {}

    def fake_urlopen(req, timeout=None):
        seen["body"] = json.loads(req.data.decode("utf-8"))
        return _Resp([b"\x01\x00"])

    monkeypatch.setattr(lab.urllib.request, "urlopen", fake_urlopen)

    list(lab.synthesize("哈哈，你这是在逗我开心吗？", "light", voice="B"))

    assert seen["body"]["emo_audio"] == "happy_s11.wav"
    assert seen["body"]["emo"] is None
    assert seen["body"]["alpha"] == 1.0
    assert seen["body"]["stable"] is False
    assert "compensate" not in seen["body"]


def test_laugh_on_lora_voice_skips_the_1_2_compensation(monkeypatch):
    # 选中的小卡候选是在不乘 ×1.2 的条件下生成的，成品要一致。
    seen = {}

    def fake_urlopen(req, timeout=None):
        seen["body"] = json.loads(req.data.decode("utf-8"))
        return _Resp([b"\x01\x00"])

    monkeypatch.setattr(lab.urllib.request, "urlopen", fake_urlopen)

    list(lab.synthesize("哈哈，你这是在逗我开心吗？", "light", voice="01"))

    assert seen["body"]["emo_audio"] == "happy_s11.wav"
    assert seen["body"]["stable"] is False
    assert seen["body"]["compensate"] is False


def test_explicit_emotion_overrides_style(monkeypatch):
    seen = {}

    def fake_urlopen(req, timeout=None):
        seen["body"] = json.loads(req.data.decode("utf-8"))
        return _Resp([b"\x01\x00"])

    monkeypatch.setattr(lab.urllib.request, "urlopen", fake_urlopen)

    list(lab.synthesize("你好。", "gentle", emotion="sad", alpha=0.25,
                        stable=False, voice="01"))

    assert seen["body"]["emo"] == "sad"
    assert seen["body"]["alpha"] == 0.25
    assert seen["body"]["stable"] is False


def test_neutral_also_carries_a_mild_calm_vector(monkeypatch):
    seen = {}

    def fake_urlopen(req, timeout=None):
        seen["body"] = json.loads(req.data.decode("utf-8"))
        return _Resp([b"\x01\x00"])

    monkeypatch.setattr(lab.urllib.request, "urlopen", fake_urlopen)

    list(lab.synthesize("你好。", "neutral", voice="B"))

    assert seen["body"]["emo"] == "calm"
    assert seen["body"]["alpha"] == 0.30


def test_payload_maps_rate_to_duration_factor(monkeypatch):
    seen = {}

    def fake_urlopen(req, timeout=None):
        seen["url"] = req.full_url
        seen["body"] = json.loads(req.data.decode("utf-8"))
        seen["auth"] = req.get_header("Authorization")
        return _Resp([b"\x01\x00"])

    monkeypatch.setenv("PSYCHE_TTS_URL", "http://lab:8430/")
    monkeypatch.setenv("PSYCHE_TTS_TOKEN", "t0k")
    monkeypatch.setattr(lab.urllib.request, "urlopen", fake_urlopen)

    out = list(lab.synthesize("你好。", "check_in", voice="B", speech_rate=1.15))

    assert seen["url"] == "http://lab:8430/tts"
    assert seen["body"]["voice"] == "B"
    assert seen["body"]["emo"] == "calm"
    assert seen["body"]["alpha"] == 0.40
    assert seen["body"]["duration_factor"] == round(1 / (1.15 * lab.BASE_SPEECH_RATE), 3)
    assert seen["auth"] == "Bearer t0k"
    assert out == [(b"\x01\x00", 22050)]


def test_default_rate_already_includes_the_1_05_baseline(monkeypatch):
    # 2026-12-02 试听反馈“整体有一点点慢”：默认 1.0 偏好也要发 1.05×。
    seen = {}

    def fake_urlopen(req, timeout=None):
        seen["body"] = json.loads(req.data.decode("utf-8"))
        return _Resp([b"\x01\x00"])

    monkeypatch.setattr(lab.urllib.request, "urlopen", fake_urlopen)

    list(lab.synthesize("你好。", "neutral", voice="B"))

    assert lab.BASE_SPEECH_RATE == 1.05
    assert seen["body"]["duration_factor"] == round(1 / 1.05, 3)


def test_stream_keeps_every_chunk_an_even_byte_count(monkeypatch):
    monkeypatch.setattr(lab.urllib.request, "urlopen",
                        lambda req, timeout=None: _Resp([b"\x01\x02\x03", b"\x04\x05"]))

    chunks = list(lab.synthesize("你好。"))

    assert all(len(pcm) % 2 == 0 for pcm, _ in chunks)
    assert b"".join(pcm for pcm, _ in chunks) == b"\x01\x02\x03\x04\x05\x00"
    assert {hz for _, hz in chunks} == {22050}


def test_cancelled_stops_before_first_chunk(monkeypatch):
    monkeypatch.setattr(lab.urllib.request, "urlopen",
                        lambda req, timeout=None: _Resp([b"\x01\x00"]))

    assert list(lab.synthesize("你好。", cancelled=lambda: True)) == []


def test_voices_expose_the_three_personas():
    assert lab.voices() == (
        {"id": "B", "name": "红红", "voice": "B"},
        {"id": "01", "name": "小卡", "voice": "01"},
        {"id": "13", "name": "小U", "voice": "13"},
    )
