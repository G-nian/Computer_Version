"""长对话优先的轮转策略：等多久、怎么把 ASR 片段拼成一段话。

心理陪伴不是客服：用户说 3 分钟、中间停 2 秒想事情，都是正常的。这里只放
纯函数，不碰 WebSocket 和计时器，方便先用单测把口径固定下来。

设计见 docs/long-dialogue-adaptive-design-2026-12-09.md。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# 只看话轮末尾这么多个字来判断“然后/我说完了”等标记；整段太长时，
# 尾部标记仍然有效，但不会因为句中偶然出现“因为”就误判。
_TAIL_CHARS = 24
_MIN_PAUSE_MS = 300

# 句尾话语标记：用户还在组织语言，不要急着接。ASR 把一句话切成“没说完，”
# 这种带逗号的片段时，也按继续处理——逗号本身就是“后面还有”的提示。
_CONTINUE = re.compile(
    r"(然后|还有|就是说|我想想|我想一下|其实|因为|所以|但是|不过|而且|另外|"
    r"后来|接着|就是|呃|嗯|[，,、])[，,。.！!？?、\s]*$"
)
# 用户在问助手，通常希望马上有反应。
_ASKING = re.compile(r"(你觉得呢|你说呢|你听懂了吗|你明白吗|是不是|好吗|行吗|可以吗)[？?]?$")
# 用户明确表示说完了。
_DONE = re.compile(r"(我说完了|说完了|就这些|没有了|先这样|先到这儿)[。.!！]?$")


@dataclass(frozen=True)
class HoldPolicy:
    """等待用户继续说的时长；所有值单位毫秒。"""

    short_ms: int = 900
    medium_ms: int = 1600
    long_ms: int = 2200
    min_ms: int = 600
    max_ms: int = 3000
    # 这段话里出现过较长停顿、用户又继续：说明他习惯边说边想。
    returned_pause_ms: int = 800
    returned_bonus_ms: int = 300
    continue_bonus_ms: int = 600
    asking_penalty_ms: int = 400


DEFAULT_POLICY = HoldPolicy()


def hold_ms(
    speech_ms: int,
    *,
    pause_history_ms: tuple[int, ...] = (),
    tail_text: str = "",
    explicit_end: bool = False,
    asking_assistant: bool | None = None,
    policy: HoldPolicy = DEFAULT_POLICY,
) -> int:
    """用户停止发声后，等多久再提交这一轮。

    ``speech_ms`` 是这一段已说出的有声时长，不是墙钟时长；沉默不算。
    ``explicit_end`` 为真时立即提交（返回 0），用于“我说完了”。
    """
    if explicit_end or _DONE.search(tail_text.strip()):
        return 0

    if speech_ms < 10_000:
        base = policy.short_ms
    elif speech_ms < 60_000:
        base = policy.medium_ms
    else:
        base = policy.long_ms

    if any(p >= policy.returned_pause_ms for p in pause_history_ms):
        base += policy.returned_bonus_ms
    if _CONTINUE.search(tail_text.strip()):
        base += policy.continue_bonus_ms
    asks = _ASKING.search(tail_text.strip()) if asking_assistant is None else asking_assistant
    if asks:
        base -= policy.asking_penalty_ms
    return max(policy.min_ms, min(policy.max_ms, base))


def _strip_dup_punct(text: str) -> str:
    text = re.sub(r"[，,]{2,}", "，", text)
    text = re.sub(r"[。.]{2,}", "。", text)
    text = re.sub(r"[！!]{2,}", "！", text)
    text = re.sub(r"[？?]{2,}", "？", text)
    return text.strip()


def _overlap(previous: str, current: str, max_chars: int = 40) -> int:
    """返回 previous 的后缀与 current 的前缀最长重合字数。"""
    limit = min(len(previous), len(current), max_chars)
    for size in range(limit, 1, -1):
        if previous[-size:] == current[:size]:
            return size
    return 0


def merge_segments(segments: list[str]) -> str:
    """把 ASR 的多个 final 片段拼成一段用户原话。

    规则刻意保守：只去掉完全重复和明显的前后重合，不改写、不摘要。
    """
    kept: list[str] = []
    for raw in segments:
        current = _strip_dup_punct(raw or "")
        if not current:
            continue
        if kept and current == kept[-1]:
            continue
        if kept:
            size = _overlap(kept[-1], current)
            if size:
                current = current[size:].lstrip("，,。.！!？?、 ")
                if not current:
                    continue
        kept.append(current)

    if not kept:
        return ""
    out = kept[0]
    for current in kept[1:]:
        if out[-1] in "。！？!?" or current[0] in "，,。！？!?、":
            out += current
        else:
            out += "，" + current
    return _strip_dup_punct(out)


def last_voice_at_from_media(arrival_at: float, arrival_t_ms: int,
                             last_voice_t_ms: int) -> float:
    """把 ASR 的媒体时间戳换算成服务端 ``monotonic`` 秒。

    ``arrival_at`` 是收到该块时的服务端时刻，``arrival_t_ms`` 是同一块的媒体
    时间戳，``last_voice_t_ms`` 是这段语音最后一次有声的媒体时间戳。转换只在
    这一处做，``Utterance`` 内部始终用 monotonic 秒。
    """
    trailing_ms = max(0, int(arrival_t_ms) - int(last_voice_t_ms))
    return arrival_at - trailing_ms / 1000.0


@dataclass
class Utterance:
    """一段用户话语；ASR 可以切很多段，这里只留一个逻辑回合。"""

    input_id: str
    started_at: float
    segments: list[str] = field(default_factory=list)
    segment_times: list[tuple[float, float]] = field(default_factory=list)
    speech_ms: int = 0
    pause_history_ms: list[int] = field(default_factory=list)
    last_voice_at: float = 0.0
    explicit_end: bool = False
    committed: bool = False

    def add(self, text: str, *, now: float, voiced_ms: int = 0,
            pause_ms: int = 0, last_voice_at: float | None = None,
            explicit_end: bool = False) -> str:
        """加入一个 ASR final 片段。

        ``now`` 是片段到达时刻；``last_voice_at`` 是这段语音真正停止发声的
        monotonic 时刻。二者必须分开，否则 endpoint 的 700 ms 尾静音会被算成
        “用户还在说”，把 hold 白白吃掉。调用方不传时退回 ``now``，仅用于
        文字输入和旧测试。
        """
        clean = _strip_dup_punct(text or "")
        if clean:
            self.segments.append(clean)
            self.segment_times.append((now, voiced_ms))
        self.speech_ms += max(0, voiced_ms)
        # pause_ms 只表示“上一段结束到这一段重新开口”的间隔；尾静音不算。
        if pause_ms >= _MIN_PAUSE_MS:
            self.pause_history_ms.append(pause_ms)
        voice_at = now if last_voice_at is None else min(now, last_voice_at)
        if voice_at > self.last_voice_at:
            self.last_voice_at = voice_at
        self.explicit_end = self.explicit_end or explicit_end
        return self.text

    @property
    def text(self) -> str:
        return merge_segments(self.segments)

    def wait_ms(self, now: float, policy: HoldPolicy = DEFAULT_POLICY) -> int:
        """距离可以提交还差多少毫秒；已到期返回 0。"""
        hold = hold_ms(
            self.speech_ms,
            pause_history_ms=tuple(self.pause_history_ms),
            tail_text=self.text[-_TAIL_CHARS:],
            explicit_end=self.explicit_end,
            policy=policy,
        )
        elapsed_ms = max(0.0, (now - self.last_voice_at) * 1000.0)
        return max(0, int(hold - elapsed_ms))


@dataclass
class UtteranceBuffer:
    """把连续的 ASR 片段聚成一个逻辑话轮，只在合适的时候提交一次。

    时间全部由调用方传入，方便测试用假时钟回放；这里不启动线程/定时器。
    """

    policy: HoldPolicy = DEFAULT_POLICY
    max_utterance_ms: int = 300_000
    current: Utterance | None = None
    turn_id: str | None = None

    def begin(self, *, now: float, input_id: str, turn_id: str) -> Utterance:
        self.current = Utterance(input_id=input_id, started_at=now)
        self.turn_id = turn_id
        return self.current

    def add(self, text: str, *, now: float, voiced_ms: int = 0,
            pause_ms: int = 0, last_voice_at: float | None = None,
            explicit_end: bool = False) -> str:
        if self.current is None:
            raise RuntimeError("UtteranceBuffer.add() 前必须先 begin()")
        return self.current.add(
            text, now=now, voiced_ms=voiced_ms, pause_ms=pause_ms,
            last_voice_at=last_voice_at, explicit_end=explicit_end,
        )

    def due(self, now: float) -> bool:
        if self.current is None:
            return False
        if (now - self.current.started_at) * 1000 >= self.max_utterance_ms:
            return True
        return self.current.wait_ms(now, self.policy) == 0

    def take(self) -> tuple[str, str, str] | None:
        """取出 ``(input_id, text, turn_id)`` 并清空；没有内容时返回 None。"""
        current, turn_id = self.current, self.turn_id
        self.clear()
        if current is None or turn_id is None or not current.text:
            return None
        current.committed = True
        return current.input_id, current.text, turn_id

    def clear(self) -> None:
        self.current = None
        self.turn_id = None
