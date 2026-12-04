# -*- coding: utf-8 -*-
"""跨语言校验：适配器产出的上行帧必须被 v1 契约接受。

不是"断言对象传进去了"，而是把帧交给**真实的** `validate_message` 与
`app.transport.parse_frame` 跑一遍：
- `parse_frame` 会做 common 校验（v/type/session_id）与事件枚举/required 校验；
- 因此能直接证伪"照文档接会缺 v/type/session_id/seq"这类问题。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.transport import parse_frame  # noqa: E402
from tools.replay_contract import validate_message  # noqa: E402

CATALOG = json.loads((ROOT / "contracts" / "events.v1.json").read_text(encoding="utf-8"))
FRAMES = [
    json.loads(line)
    for line in (Path(__file__).resolve().parent / "fixtures" / "transport-frames.jsonl")
    .read_text(encoding="utf-8")
    .splitlines()
    if line.strip()
]

ALLOWED_KEYS = (
    set(CATALOG["common"])
    | set(CATALOG["events"]["vision.event"]["required"])
    | set(CATALOG["events"]["vision.event"].get("optional", {}))
)


def test_fixture_covers_three_event_kinds() -> None:
    events = {frame["event"] for frame in FRAMES}
    assert {"mouth_motion", "unavailable", "model_result"} <= events, events


def test_frames_have_all_common_fields() -> None:
    for frame in FRAMES:
        for key in ("v", "type", "session_id", "seq", "t_ms", "event", "confidence", "quality"):
            assert key in frame, f"缺少 {key}: {frame}"
        assert frame["type"] == "vision.event"
        assert isinstance(frame["session_id"], str) and frame["session_id"]


def test_frames_do_not_exceed_v1_contract_keys() -> None:
    for frame in FRAMES:
        extra = set(frame) - ALLOWED_KEYS
        assert not extra, f"v1 帧出现契约外字段 {extra}: {frame}"


def test_frames_pass_validate_message() -> None:
    for frame in FRAMES:
        validate_message("client", frame, CATALOG)  # 不应抛错


def test_frames_pass_transport_parse_frame() -> None:
    """真实服务端入口：parse_frame 返回 (frame, None) 才算通过。"""
    for frame in FRAMES:
        parsed, code = parse_frame(json.dumps(frame, ensure_ascii=False), CATALOG)
        assert code is None, f"parse_frame 拒绝：{code} {frame}"
        assert parsed["seq"] == frame["seq"]


def test_seq_is_strictly_increasing() -> None:
    seqs = [frame["seq"] for frame in FRAMES]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs), seqs