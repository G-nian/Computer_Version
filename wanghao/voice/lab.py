"""实验室 IndexTTS-2.5 流式 TTS（HTTP）。

云端 CosyVoice 的替代后端：模型和音色都放在实验室服务器（2×5090）上，
本机只发一句台词、收回裸 PCM。接口对外与 ``tts.synthesize`` 完全一致，
``app/media.py`` 按 ``PSYCHE_TTS_BACKEND=lab`` 选择它，上层无需感知。

    synthesize(text, voice_style, cancelled, *, voice, extra, speech_rate)
        -> Iterator[(pcm_s16le, 22050)]

为什么是 22050：IndexTTS 的原生采样率。``media.stream_sentence`` 已放行这个
采样率，浏览器按 ``reply.audio.sample_rate`` 解码，不需要在上层重采样。

情绪方案（2026-12-02 用户定稿）：
  * 三个音色**每个语调都带感情向量**，不再有 emo=None 的请求；参考音决定
    主要音色，向量只做小幅修饰；
  * **逐句选情绪**：安慰/道歉用 calm，玩笑/被夸用轻 happy，意外用
    surprised；没有线索才退回整轮语调。陪伴系统以安慰贴心为主，自动档不会
    给对白套 sad/angry/afraid 等重情绪，8 维其余情感只通过 ``emotion=``
    显式调用；
  * 红红 B、小U 13 用零样本，小卡 01 用 LoRA 合并模型（服务端按音色切换，
    并给小卡固定 ×1.2 的时长补偿），本模块只传 voice id；
  * 强度沿用试听选中的 calm 0.24（alpha 0.4 × 服务端 0.6 权重），不同语调
    略有差异；neutral/steady 也给一点 calm，避免“干声”回到试听前的状态。

实验室的 8430 只对 SSH 开放，所以默认地址是**本机隧道**的端口：
``tools/lab_tts_tunnel.py`` 把 ``127.0.0.1:8430`` 转到服务器的 8430，应用只连本机。

地址与令牌都从环境变量读，不写进仓库：
  PSYCHE_TTS_URL    默认 http://127.0.0.1:8430（SSH 隧道）
  PSYCHE_TTS_TOKEN  服务端设置了 PSYCHE_TTS_TOKEN 时才需要
"""

from __future__ import annotations

import json
import os
import queue
import threading
import urllib.error
import urllib.request
from time import monotonic
from typing import Callable, Iterator

SAMPLE_RATE = 22050

# 试听后“语速有一点点慢”：与云端 ``tts.BASE_SPEECH_RATE`` 对齐，统一提 1.05×。
# 用户偏好 ``speech_rate`` 的语义不变（0.85/1.0/1.15），只在发往服务端时乘一次，
# 避免上层已经按偏好降速后又被悄悄放大。
BASE_SPEECH_RATE = 1.05

# 2026-12-09 试听定稿：小卡的 LoRA 模型本身偏快。服务端对 01 还会再乘固定
# ×1.2，这里再给小卡一个音色内时长系数，使常速（speech_rate=1.0）的最终
# duration_factor = 1.30 —— 用户在六档试听里选定的速度，约 4.6 字/秒，
# 接近红红的 4.7，明显低于原来线上 01 的约 5.3–6.9 字/秒。
# 只作用于 01，红红和小U 的语速语义不变。
VOICE_DURATION_SCALE = {"01": 1.1375}

# 三个音色与人设一一对应，和云端版本同名，页面换音色时只传 id。
VOICES = {"B": "红红", "01": "小卡", "13": "小U"}

# 语调 → (情绪名, alpha)。alpha 再乘服务端向量里的 0.6 权重，得到最终强度。
# 每个语调都带向量（用户 2026-12-02 定稿）；neutral/steady/soft 用轻 calm，
# gentle/check_in 用 calm 收住语速与尾音，light/warm 给一点 happy，
# practice 保持鼓励感但不甜。
# 字面“哈哈/嘿嘿/呵呵”在 IndexTTS 里会被念成两个字，三个音色都不自然。
# 用户 2026-12-02 试听 30 条候选后，只认可“快乐参考音”这一条；因此带笑声
# 的句子改走 emo_audio_prompt，不再用 happy 向量。参考音放在服务端
# EMO_REFS 目录，客户端只传文件名。
LAUGH_CUES = ("哈哈", "嘿嘿", "呵呵")
LAUGH_EMO_AUDIO = "happy_s11.wav"

STYLE_EMO: dict[str, tuple[str | None, float]] = {
    # 合同层的四个语调
    "neutral": ("calm", 0.30),
    "gentle": ("calm", 0.35),
    "practice": ("calm", 0.30),
    "check_in": ("calm", 0.40),
    # 非合同语调（试听/离线可用）
    "light": ("happy", 0.30),
    "steady": ("calm", 0.30),
    "soft": ("calm", 0.30),
    "warm": ("happy", 0.20),
    # 8 维情感的其余六种；不自动用于对白，只给显式调用方
    "happy": ("happy", 0.30),
    "sad": ("sad", 0.30),
    "angry": ("angry", 0.20),
    "afraid": ("afraid", 0.20),
    "disgusted": ("disgusted", 0.15),
    "melancholic": ("melancholic", 0.30),
    "surprised": ("surprised", 0.25),
}

# 逐句自动情绪（2026-12-02 用户要求）：不能整轮只用一种情绪，也不能把
# “生气/难过”硬套到安慰的话上。陪伴系统以安慰贴心为主，所以自动档只在
# calm/happy/surprised 里选；sad/angry/afraid 等只留给显式调用。
# 顺序即优先级：先安慰，再道歉，再惊讶/玩笑，最后才是温暖、鼓励、提问。
_COMFORT = ("没关系", "别急", "不急", "慢慢", "我在呢", "我在陪你", "陪着你",
            "辛苦", "抱抱", "歇一歇", "歇会儿", "歇一会儿", "先休息", "放松",
            "放心", "别怕", "不用怕", "会好的", "已经很好")
_APOLOGY = ("对不起", "抱歉", "不好意思", "是我不好", "怪我")
_SURPRISE = ("真的吗", "没想到", "居然", "竟然", "天哪")
_PLAYFUL = ("哈哈", "开玩笑", "逗你", "有趣", "好玩")
_WARM = ("谢谢你", "喜欢你", "想你", "真好", "可爱", "开心", "高兴", "温暖")
_PRAISE = ("很好", "真棒", "很棒", "进步", "不错", "你可以的", "做到了",
           "试试看", "加油")
_QUESTION = ("要不要", "好吗", "怎么样", "是不是", "呢？", "呢?", "？", "?")

LINE_RULES: tuple[tuple[str, tuple[str, ...], float], ...] = (
    ("calm", _COMFORT, 0.40),
    ("calm", _APOLOGY, 0.38),
    ("surprised", _SURPRISE, 0.20),
    ("happy", _PLAYFUL, 0.25),
    ("happy", _WARM, 0.15),
    ("happy", _PRAISE, 0.18),
    ("calm", _QUESTION, 0.35),
)

AUTO_EMOTIONS = frozenset({"calm", "happy", "surprised"})


def line_emotion(text: str, voice_style: str) -> tuple[str, float]:
    """按这一句在说什么选情绪；没有线索时退回整轮语调的基线。

    安慰类如果和基线同为 calm，就沿用整轮语调的 alpha（neutral 0.30 /
    gentle 0.35 / check_in 0.40），这样逐句适配不会把三种语调抹平。
    """
    base_emotion, base_alpha = STYLE_EMO.get(voice_style, ("calm", 0.30))
    for emotion, cues, alpha in LINE_RULES:
        if any(cue in text for cue in cues):
            if emotion == "calm" and base_emotion == "calm":
                return emotion, base_alpha
            return emotion, alpha
    return base_emotion, base_alpha


DEFAULT_URL = "http://127.0.0.1:8430"
FIRST_PACKET_TIMEOUT_S = 8.0
# 单句上限：整段合成实测 RTF≈0.7–1.5，30 s 足够覆盖合同层最长一句。
CHUNK_TIMEOUT_S = 30.0


def url() -> str:
    return os.environ.get("PSYCHE_TTS_URL", DEFAULT_URL).rstrip("/")


def voices() -> tuple[dict[str, str], ...]:
    """与 tts.voices() 同形：[{"id", "name", "voice"}]。"""
    return tuple({"id": k, "name": v, "voice": k} for k, v in VOICES.items())


def health(timeout_s: float = 2.0) -> dict:
    with urllib.request.urlopen(url() + "/health", timeout=timeout_s) as r:
        return json.loads(r.read())


def _request(text: str, voice_style: str, voice: str | None,
             extra: str, speech_rate: float, emotion: str | None = None,
             alpha: float | None = None,
             stable: bool | None = None) -> urllib.request.Request:
    emo, emo_alpha = line_emotion(text, voice_style)
    if emotion is not None:
        emo = emotion
    if alpha is not None:
        emo_alpha = alpha
    # 字面笑声走成品情绪参考音；IndexTTS 规定它不能和 emo_vector 同用，
    # 所以这里同时把向量清空，服务端也以 emo_audio 为准。
    laugh = any(cue in text for cue in LAUGH_CUES)
    if laugh:
        emo, emo_alpha = None, 1.0
    # IndexTTS 的 duration_factor 是时长倍数：<1 更快。用户语速 >1 时应缩短时长。
    factor = 1.0 / max(0.5, min(2.0, speech_rate * BASE_SPEECH_RATE))
    factor = min(2.0, factor * VOICE_DURATION_SCALE.get(voice or "B", 1.0))
    payload = {
        "text": text,
        "voice": voice or "B",
        "emo": emo,
        "alpha": emo_alpha,
        "duration_factor": round(factor, 3),
    }
    if laugh:
        payload["emo_audio"] = LAUGH_EMO_AUDIO
        # 用户选中的候选是采样解码；叠字的自动 beam 会把小卡的“哈哈”读成“啊”。
        if stable is None:
            payload["stable"] = False
        # 试听候选没有乘小卡 LoRA 的 ×1.2 时长补偿，成品按同一条件复现。
        if (voice or "B") == "01":
            payload["compensate"] = False
    if stable is not None:
        payload["stable"] = stable
    if extra:
        # 位置提示（“开口自然/收尾稳”）暂不映射到 2.5 的参数：它的情感只认
        # 向量或参考音，硬塞文字不如不加。保留字段以便服务端后续扩展。
        payload["extra"] = extra
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    token = os.environ.get("PSYCHE_TTS_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return urllib.request.Request(url() + "/tts", data=body, headers=headers, method="POST")


def synthesize(
    text: str,
    voice_style: str = "neutral",
    cancelled: Callable[[], bool] | None = None,
    *,
    voice: str | None = None,
    extra: str = "",
    speech_rate: float = 1.0,
    emotion: str | None = None,
    alpha: float | None = None,
    stable: bool | None = None,
    timeout_s: float = CHUNK_TIMEOUT_S,
    first_packet_timeout_s: float = FIRST_PACKET_TIMEOUT_S,
) -> Iterator[tuple[bytes, int]]:
    """一句话进去，``(pcm, 22050)`` 陆续出来；``cancelled()`` 为真时立刻停。

    ``emotion``/``alpha`` 可绕过 ``voice_style`` 直接指定 8 维情感之一；
    ``stable`` 强制确定性 beam search（叠字默认自动启用）。
    """
    req = _request(text, voice_style, voice, extra, speech_rate,
                   emotion=emotion, alpha=alpha, stable=stable)
    chunks: queue.Queue[tuple[bytes, int] | Exception | None] = queue.Queue()
    stop = threading.Event()

    def reader() -> None:
        try:
            with urllib.request.urlopen(req, timeout=max(timeout_s, first_packet_timeout_s)) as r:
                rate = int(r.headers.get("X-Sample-Rate") or SAMPLE_RATE)
                # 必须用 read1：read(n) 会一直等满 n 字节才返回，首包会被整句拖住。
                read = getattr(r, "read1", r.read)
                while not stop.is_set():
                    data = read(4096)
                    if not data:
                        break
                    chunks.put((data, rate))
            chunks.put(None)
        except Exception as exc:  # 连接拒绝、超时、5xx 都走这一条
            chunks.put(exc)

    threading.Thread(target=reader, daemon=True).start()

    got_first = False
    deadline = monotonic() + first_packet_timeout_s
    tail = b""  # 奇数字节先攥着，和下一块拼起来
    try:
        while not (cancelled and cancelled()):
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError("TTS 音频流超时" if got_first else "TTS 首包超时")
            try:
                item = chunks.get(timeout=min(remaining, 0.05))
            except queue.Empty:
                continue
            if item is None:
                if tail:
                    # 服务端理论上按整采样输出；万一流尾还剩 1 字节，补零凑成完整采样，
                    # 不能把奇数字节交给上层（media 会判 invalid PCM）。
                    yield tail + b"\x00", SAMPLE_RATE
                return
            if isinstance(item, Exception):
                raise item
            data, rate = item
            if cancelled and cancelled():
                return
            got_first = True
            deadline = monotonic() + timeout_s
            data = tail + data
            even = len(data) - (len(data) % 2)
            tail = data[even:]
            if even:
                yield data[:even], rate
    finally:
        stop.set()


def synthesize_text(text: str, voice_style: str = "neutral", **kw) -> bytes:
    """整段 PCM，给测试/离线用。"""
    return b"".join(chunk for chunk, _ in synthesize(text, voice_style, **kw))
