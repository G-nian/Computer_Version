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


def test_legacy_fixture_emits_explicit_abstention():
    result = json.loads((ROOT / "vision/training/expected.json").read_text(encoding="utf-8"))
    frame = to_event(result, session_id="S1", seq=0, t_ms=100)
    assert frame["event"] == "model_result"
    assert frame["classification_status"] == "unknown"
    assert frame["labels"] == [{"label_id": "unknown", "score": 0.0}]
    assert frame["confidence"] == 0.0


def test_fixture_batch_replays_explicit_abstentions(tmp_path):
    from tools.replay_contract import replay
    from vision.tools.model_result_adapter import main

    fixture = ROOT / "vision" / "training"
    image = (fixture / "demo.png").read_bytes()
    for name in ("a.png", "b.png"):
        (tmp_path / name).write_bytes(image)
    output = tmp_path / "results.json"
    code = main(["batch", "--manifest", str(fixture / "manifest.json"), "--inputs", str(tmp_path),
                 "--session-id", "fixture-demo", "--step-ms", "150", "--out", str(output)])
    assert code == 0
    case, = json.loads(output.read_text(encoding="utf-8"))
    messages = [frame["message"] for frame in case["frames"]]
    assert [(frame["seq"], frame["t_ms"], frame["classification_status"]) for frame in messages] == [
        (0, 0, "unknown"), (1, 150, "unknown"),
    ]
    catalog = json.loads((ROOT / "contracts/events.v1.json").read_text(encoding="utf-8"))
    replay(case, catalog, None)


@pytest.mark.parametrize(("score", "status", "label_id"), [
    (0.3999, "unknown", "unknown"), (0.4, "unknown", "sadness"),
    (0.4999, "unknown", "sadness"), (0.5, "ok", "sadness"),
])
def test_training_result_to_wire_retains_threshold_and_precision(score, status, label_id):
    from vision.training.common import result

    manifest = dict(model_version="test", label_version="v1", threshold=0.5,
                    label_order=["sadness", "neutral", "fear"])
    prediction = result([score, (1 - score) / 2, (1 - score) / 2], manifest)
    frame = to_event(prediction, session_id="S1", seq=2, t_ms=300)
    expected_score = score if label_id != "unknown" else 0.0
    assert frame["classification_status"] == status
    assert frame["labels"] == [{"label_id": label_id, "score": expected_score}]
    assert frame["confidence"] == expected_score


@pytest.mark.parametrize(("quality", "version"), [
    ("low", "test"), ("unavailable", "test"), ("good", "fixture-only"),
])
def test_unusable_frame_carries_no_candidate(quality, version):
    result = {"status": "unknown", "model_version": version, "labels": [],
              "candidate": {"label_id": "fear", "score": 0.47}}
    frame = to_event(result, session_id="S1", seq=0, t_ms=50, quality=quality)
    assert frame["classification_status"] == "unknown"
    assert frame["quality"] == quality
    assert frame["labels"] == [{"label_id": "unknown", "score": 0.0}]


def test_below_threshold_external_candidate_clears_previous_hint():
    result = {"status": "unknown", "model_version": "test", "labels": [],
              "candidate": {"label_id": "sadness", "score": 0.3999}}
    frame = to_event(result, session_id="S1", seq=0, t_ms=60)
    assert frame["labels"] == [{"label_id": "unknown", "score": 0.0}]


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
    assert frame["classification_status"] == "ok"
    assert frame["labels"] == [{"label_id": "smile", "score": 0.9123}]
    assert frame["confidence"] == 0.9123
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