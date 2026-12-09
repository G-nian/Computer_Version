"""Seven-field summary: provenance, bounds, tiering and a hard privacy denylist."""
import json

import pytest

from conversation import summary
from conversation.memory import DomainError, MemoryStore


def turn(text, turn_id, ts):
    return {"role": "user", "text": text, "turn_id": turn_id, "ts": ts}


def test_seven_fields_keep_turn_and_time_provenance():
    history = [
        turn("今天和朋友吃饭，聊了工作的事。", "T1", 100.0),
        turn("下周五我要答辩，想准备一下开场。", "T2", 120.0),
        turn("别记失眠这件事。", "T3", 130.0),
        turn("这两天睡得好多了。", "T4", 140.0),
    ]
    fields = summary.extract(history)
    assert set(fields) == set(summary.FIELDS)
    assert any("朋友" in item["text"] for item in fields["people"])
    assert any(item["turn_ids"] == ["T2"] for item in fields["goals"])
    assert any(item["turn_ids"] == ["T3"] for item in fields["taboos"])
    assert fields["affect_trend"][-1]["text"] == "自述好转"
    assert fields["last_stop"][-1]["turn_ids"] == ["T4"]
    for name in summary.FIELDS:
        for item in fields[name]:
            assert 1 <= len(item["turn_ids"]) <= summary.MAX_TURN_IDS
            assert isinstance(item["ts"], float)


def test_forbidden_turns_are_excluded_whole():
    history = [
        turn("我小时候被性侵，一直很难受。", "T1", 1.0),
        turn("我确诊抑郁症了。", "T2", 2.0),
        turn("我今天吃了两片药。", "T3", 3.0),
        {"role": "user", "text": "我有点难过。", "turn_id": "T4", "ts": 4.0,
         "event": "model_result", "labels": [{"label_id": "sadness", "score": 0.9}]},
        {"role": "user", "text": "我有点难过。", "turn_id": "T5", "ts": 5.0,
         "audio": b"\x00", "frame": "raw"},
    ]
    fields = summary.extract(history)
    assert all(fields[name] == [] for name in summary.FIELDS)
    assert fields["affect_trend"] == []


def test_medication_denylist_is_case_insensitive_and_covers_common_forms():
    for text in ("我最近吃的药换了，医生说每天5MG。",
                 "我在用胰岛素，剂量没变。",
                 "医生让我每天吃半片药。"):
        fields = summary.extract([turn(text, "T1", 1.0)])
        assert all(fields[name] == [] for name in summary.FIELDS), text
    with pytest.raises(ValueError):
        summary.sanitize_fields(
            {"people": [{"text": "每天5MG", "turn_ids": ["T1"], "ts": 1.0}]})


def test_extractor_output_always_fits_the_write_bound():
    text = "想" * 58
    fields = {
        name: [{"text": f"{name}{i}{text}", "turn_ids": ["T" * 20], "ts": float(i)}
               for i in range(summary.MAX_ENTRIES)]
        for name in summary.FIELDS if name != "last_stop"
    }
    fields["last_stop"] = [{"text": "上次停在答辩开场", "turn_ids": ["T9"], "ts": 9.0}]
    assert summary._encoded_size(fields) > summary.MAX_JSON_BYTES
    fitted = summary._fit_size(fields)
    assert summary._encoded_size(fitted) <= summary.MAX_JSON_BYTES
    # 最新的“上次停在哪”永远保留；被丢的是更早的普通条目。
    assert fitted["last_stop"][0]["text"] == "上次停在答辩开场"
    assert summary.sanitize_fields(fitted)


def test_affect_trend_is_enum_only_never_a_visual_label():
    fields = summary.extract([turn("今天更难受了，感觉撑不住。", "T1", 1.0)])
    assert [item["text"] for item in fields["affect_trend"]] == ["自述变差"]


def test_bounds_are_hard_and_trim_is_deterministic():
    history = [
        turn(f"我想准备第{i}次汇报，先把开场写下来。", f"T{i}", float(i))
        for i in range(1, 9)
    ]
    fields = summary.refine(None, history)
    assert len(fields["goals"]) == summary.MAX_ENTRIES
    # 最新三条保留，旧目标不会冒充当前目标。
    assert [item["turn_ids"][0] for item in fields["goals"]] == ["T6", "T7", "T8"]
    assert all(len(item["text"]) <= summary.MAX_TEXT for name in summary.FIELDS
               for item in fields[name])
    encoded = json.dumps(fields, ensure_ascii=False).encode()
    assert len(encoded) <= summary.MAX_JSON_BYTES


def test_sanitize_rejects_bad_keys_empty_provenance_and_forbidden_text():
    with pytest.raises(ValueError):
        summary.sanitize_fields({"unknown": []})
    with pytest.raises(ValueError):
        summary.sanitize_fields({"people": [{"text": "朋友", "turn_ids": [], "ts": 1.0}]})
    with pytest.raises(ValueError):
        summary.sanitize_fields({"people": [{"text": "我确诊抑郁症", "turn_ids": ["T1"], "ts": 1.0}]})


def test_tier_boundaries_pin_turn_seq_not_message_count():
    assert summary.tier_for(39) == "full"
    assert summary.tier_for(40) == "window40"
    assert summary.tier_for(150) == "window40"
    assert summary.tier_for(151) == "retrieval"
    history = [turn(f"第{i}轮", f"T{i}", float(i)) for i in range(60)]
    assert len(summary.select_history(history, "full")) == 60
    assert len(summary.select_history(history, "window40")) == 40
    assert len(summary.select_history(history, "retrieval")) == 20


def test_store_round_trip_is_session_scoped_and_deletable(tmp_path):
    store = MemoryStore(tmp_path / "summary.sqlite")
    fields = summary.extract([turn("下周五我要答辩，想准备一下开场。", "T5", 5.0)])
    saved = store.save_summary("user-a", "session-1", fields,
                               window_end_turn="T5", source_count=5)
    assert saved["revision"] == 1
    same = store.save_summary("user-a", "session-1", fields,
                              window_end_turn="T5", source_count=5)
    assert same["revision"] == 1
    changed = store.save_summary("user-a", "session-1",
                                 summary.extract([turn("下周五我要答辩，想准备开场和结尾。", "T6", 6.0)]),
                                 window_end_turn="T6", source_count=6)
    assert changed["revision"] == 2
    assert store.read_summary("user-a", "session-1")["fields"]["goals"]
    assert store.read_summary("user-b", "session-1") is None
    assert store.read_summary("user-a", "session-2") is None
    store.delete_summary("user-a", "session-1")
    assert store.read_summary("user-a", "session-1") is None
    store.close()


def test_store_rejects_bytes_bad_keys_and_oversize_provenance(tmp_path):
    store = MemoryStore(tmp_path / "invalid.sqlite")
    with pytest.raises(DomainError) as bad_bytes:
        store.save_summary("user-a", "s", {"people": b"x"})
    assert bad_bytes.value.status == 400
    with pytest.raises(DomainError):
        store.save_summary("user-a", "s", {"not_a_field": []})
    huge = {"people": [{"text": "朋友", "turn_ids": ["T" * 2000], "ts": 1.0}] * 3}
    with pytest.raises(DomainError):
        store.save_summary("user-a", "s", huge)
    store.close()
