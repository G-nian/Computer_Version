"""Deterministic T5 replay driver.

It feeds scripted ASR finals into the real ``UtteranceBuffer`` with a virtual
clock. No audio, WebSocket or model is involved, so a failed case points at the
turn policy rather than machine timing.

Timing contract used by the fixtures: a final arrives ``end_t_ms`` (300–500 ms
after its last voiced sample), and the next final's ``onset_t_ms`` may be only
hundreds of milliseconds later while the user is still talking. That gap is the
VAD's "still speaking" evidence; it must suppress an already-expired hold.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from conversation.turn_taking import (
    DEFAULT_POLICY,
    HoldPolicy,
    UtteranceBuffer,
    last_voice_at_from_media,
)

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "turn_taking" / "t5_cases.json"


@dataclass
class Commit:
    input_id: str
    text: str
    turn_id: str
    at_ms: int
    eot_ms: int


@dataclass
class ReplayResult:
    case_id: str
    commits: list[Commit] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)

    @property
    def texts(self) -> list[str]:
        return [item.text for item in self.commits]

    @property
    def eot_p95_ms(self) -> float:
        if not self.commits:
            return 0.0
        values = sorted(item.eot_ms for item in self.commits)
        return values[min(len(values) - 1, int(round(0.95 * (len(values) - 1))))]


def load_cases(path=FIXTURE):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("version") != 1:
        raise ValueError("T5 fixture 版本不支持。")
    return data["cases"]


def replay(case, policy: HoldPolicy = DEFAULT_POLICY) -> ReplayResult:
    buffer = UtteranceBuffer(policy=policy)
    result = ReplayResult(case["id"])
    last_voice_ms = None
    turn_no = 0
    speech_active = False
    pending_due = None
    events = case["events"]

    def commit_at(at_ms):
        nonlocal last_voice_ms
        current = buffer.current
        if current is None:
            return
        eot = max(0, int(at_ms - (current.last_voice_at * 1000.0)))
        taken = buffer.take()
        # 生产端每次提交都会清掉上一段的末次发声时间；不重置就会把两个话轮
        # 之间的长静音算成新一轮的“句内停顿”，白送 300 ms hold。
        last_voice_ms = None
        if taken is not None:
            input_id, text, turn_id = taken
            result.commits.append(Commit(input_id, text, turn_id, at_ms, eot))

    for index, event in enumerate(events):
        at_ms = int(event["at_ms"])
        if pending_due is not None and pending_due <= at_ms:
            commit_at(pending_due)
            pending_due = None
        kind = event["kind"]
        if kind in ("echo", "backchannel"):
            result.skipped.append({"at_ms": at_ms, "kind": kind, "text": event["text"]})
            continue
        if kind != "speech":
            raise ValueError(f"未知 T5 事件类型：{kind}")
        if buffer.current is None:
            turn_no += 1
            buffer.begin(now=at_ms / 1000.0,
                         input_id=event.get("input_id", f"A{turn_no}"),
                         turn_id=f"T{turn_no}")
        onset = int(event["onset_t_ms"])
        pause_ms = 0 if last_voice_ms is None else max(0, onset - last_voice_ms)
        voice_at = last_voice_at_from_media(
            at_ms / 1000.0, event["end_t_ms"], event["last_voice_t_ms"])
        buffer.add(event["text"], now=at_ms / 1000.0,
                   voiced_ms=int(event.get("voiced_ms", 0)), pause_ms=pause_ms,
                   last_voice_at=voice_at,
                   explicit_end=bool(event.get("explicit_end")))
        last_voice_ms = int(event["last_voice_t_ms"])

        if buffer.current.explicit_end:
            # “我说完了”的 hold 是 0：生产端当场提交，后面再接的话算新一轮。
            pending_due = at_ms
            speech_active = False
            continue
        due_ms = at_ms + max(
            0, buffer.current.wait_ms(at_ms / 1000.0, buffer.policy))
        # 生产端在 hold 到期那一刻看能量 VAD 是否仍为有声。下一段 speech 的
        # 到达可能晚于它的起始（point 尾静音），所以要用它的 onset 换算成
        # 服务端时刻，而不是“下一个事件到达”的时刻。
        next_onset_ms = None
        for later in events[index + 1:]:
            if later["kind"] == "speech":
                next_onset_ms = (int(later["at_ms"])
                                 - (int(later["end_t_ms"])
                                    - int(later["onset_t_ms"])))
                break
        speech_active = (next_onset_ms is not None
                         and next_onset_ms < due_ms)
        if not speech_active:
            pending_due = due_ms

    if buffer.current is not None:
        last = int(events[-1]["at_ms"]) if events else 0
        if pending_due is None:
            pending_due = last + buffer.current.wait_ms(last / 1000.0, buffer.policy)
        speech_active = False
        commit_at(max(pending_due, last))
    return result


def check(case, result: ReplayResult) -> list[str]:
    expected = case["expected"]
    problems = []
    if len(result.commits) != expected["commits"]:
        problems.append(f"提交次数 {len(result.commits)} != {expected['commits']}")
    joined = "".join(result.texts)
    for needle in expected.get("text_contains", ()):
        if needle not in joined:
            problems.append(f"缺少文本 {needle!r}")
    for needle in expected.get("text_excludes", ()):
        if needle in joined:
            problems.append(f"不应包含 {needle!r}")
    cap = expected.get("max_eot_ms")
    if cap and result.commits and result.eot_p95_ms > cap:
        problems.append(f"EOT P95 {result.eot_p95_ms}ms > {cap}ms")
    return problems
