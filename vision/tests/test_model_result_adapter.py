# -*- coding: utf-8 -*-
"""`vision/tools/model_result_adapter.py` 的测试：权重包核对 + 推理结果转事件。

跑法（仓库根目录）：
    .venv\\python.exe -m pytest vision/tests/test_model_result_adapter.py -q
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from vision.tools.model_result_adapter import to_event, validate_manifest  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def test_fixture_manifest_passes():
    ok, problems, info = validate_manifest(FIXTURES / "manifest-fixture.json")
    assert ok, problems
    assert info["kind"] == "fixture"
    assert info["model_version"] == "fixture-only"


def test_broken_manifest_reports_each_problem():
    ok, problems, info = validate_manifest(FIXTURES / "manifest-broken.json")
    assert not ok
    joined = " | ".join(problems)
    assert "threshold" in joined, joined
    assert "标签表不存在" in joined, joined
    # 本分支没有 vision/training（在 main 上），此时应降级为备注而不是误报成 manifest 问题
    if any("vision.training" in note for note in info.get("notes", [])):
        assert "preprocessing" not in joined


def test_preprocessing_mismatch_is_caught_when_training_module_exists():
    pytest.importorskip("vision.training.common")
    ok, problems, _ = validate_manifest(FIXTURES / "manifest-broken.json")
    assert not ok
    assert any("preprocessing" in p for p in problems), problems


def test_missing_manifest_is_reported_not_raised():
    ok, problems, _ = validate_manifest(FIXTURES / "does-not-exist.json")
    assert not ok
    assert "manifest 不存在" in " ".join(problems)


def test_unknown_result_emits_nothing():
    # 模块 §5：未知结果不触发分类反馈
    assert to_event({"status": "unknown", "model_version": "fixture-only", "labels": []},
                    session_id="S1", seq=0, t_ms=100) is None


def test_ok_result_becomes_contract_valid_event():
    result = {
        "schema_version": 1,
        "model_version": "face8-v2@sha256:abc12345",
        "label_version": "fer8-v1",
        "status": "ok",
        "labels": [{"label_id": "smile", "score": 0.9123}],
    }
    frame = to_event(result, session_id="S1", seq=7, t_ms=1600)
    assert frame is not None
    assert frame["type"] == "vision.event"
    assert frame["event"] == "model_result"
    assert frame["model_version"] == "face8-v2@sha256:abc12345"
    assert frame["labels"] == [{"label_id": "smile", "score": 0.912}]
    assert frame["confidence"] == 0.912
    assert frame["seq"] == 7

    # 再走一遍团队校验器，确认不是"自己说自己合规"
    catalog = json.loads((ROOT / "contracts" / "events.v1.json").read_text(encoding="utf-8"))
    from tools.replay_contract import validate_message

    validate_message("client", frame, catalog)


def test_ok_result_without_version_is_rejected():
    from tools.replay_contract import validate_message

    catalog = json.loads((ROOT / "contracts" / "events.v1.json").read_text(encoding="utf-8"))
    frame = {
        "v": 1,
        "type": "vision.event",
        "session_id": "S1",
        "seq": 0,
        "t_ms": 1,
        "event": "model_result",
        "quality": "good",
        "confidence": 0.9,
        "labels": [{"label_id": "smile", "score": 0.9}],
    }
    with pytest.raises(ValueError):
        validate_message("client", frame, catalog)