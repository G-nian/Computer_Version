# -*- coding: utf-8 -*-
"""跨语言验证：契约 v2 的帧在**当前 v1 服务端**上确实会被拒绝。

背景：文档曾写"服务端会忽略未知字段/不会报错"，与代码不符——
`tools/replay_contract.py:validate_message` 对未知 event 直接抛 ValueError，
`app/transport.py:parse_frame` 会把它转成 `session.error/INVALID_EVENT`；
`model_result` 空 labels 也会被拒绝（第 76-77 行、契约 required.labels）。

所以这里把"客户端已就绪、服务端未启用"做成可执行的断言：
v2 帧必须**被拒绝**，直到陈尧武升版契约。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.transport import parse_frame  # noqa: E402
from tools.replay_contract import validate_message  # noqa: E402

CATALOG = json.loads((ROOT / "contracts" / "events.v1.json").read_text(encoding="utf-8"))
FRAMES = [
    json.loads(line)
    for line in (Path(__file__).resolve().parent / "fixtures" / "v2-frames.jsonl")
    .read_text(encoding="utf-8")
    .splitlines()
    if line.strip()
]


def test_fixture_has_both_v2_cases() -> None:
    events = [frame["event"] for frame in FRAMES]
    assert "affect_state" in events, "缺少 affect_state 样例"
    assert "model_result" in events, "缺少空 labels 的 model_result 样例"


def test_affect_state_is_rejected_by_v1_contract() -> None:
    frame = next(item for item in FRAMES if item["event"] == "affect_state")
    with pytest.raises(ValueError) as excinfo:
        validate_message("client", frame, CATALOG)
    assert "expected one of" in str(excinfo.value), str(excinfo.value)


def test_model_result_with_empty_labels_is_rejected() -> None:
    frame = next(item for item in FRAMES if item["event"] == "model_result")
    with pytest.raises(ValueError) as excinfo:
        validate_message("client", frame, CATALOG)
    assert "model_result requires model_version and labels" in str(excinfo.value)


def test_transport_parse_frame_rejects_v2_frames() -> None:
    """服务端真实入口：parse_frame 会把非法帧变成 ValueError（随后回 session.error）。"""
    for frame in FRAMES:
        raw = json.dumps(frame, ensure_ascii=False)
        with pytest.raises(ValueError):
            parse_frame(raw, CATALOG)


def test_unknown_fields_on_allowed_event_are_ignored() -> None:
    """与上面对照：事件名合法时，多出的字段确实会被忽略（这是唯一"忽略"成立的地方）。"""
    frame = {
        "v": 1,
        "type": "vision.event",
        "session_id": "S-v2-check",
        "seq": 99,
        "t_ms": 2000,
        "event": "mouth_motion",
        "quality": "good",
        "confidence": 0.6,
        # 这些字段 v1 契约不认识，但不会被拒绝
        "regions": {"brow": {"mean": 0.1, "peak": 0.2}},
        "affect": {"valence": 0.2, "arousal": 0.3, "confidence": 0.6, "source": "blendshape-au-v2"},
        "phase": "start",
        "start_ms": 1900,
    }
    validate_message("client", frame, CATALOG)  # 不应抛错