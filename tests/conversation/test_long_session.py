"""T6: long-session context, summary provenance, cadence, restart and deletion."""
import json
from pathlib import Path

import pytest

from conversation import service
from conversation.memory import MemoryStore

pytestmark = pytest.mark.t6


def ctx(seq, turn_id="T1"):
    return {"user_id": "user-a", "session_id": "session-1", "turn_id": turn_id,
            "input_id": f"I{turn_id}", "background": {}, "history": [], "turn_seq": seq}


def row(text, turn_id, ts=None):
    return {"role": "user", "text": text, "turn_id": turn_id,
            "ts": float(ts if ts is not None else len(turn_id))}


def reply(text):
    return {"intent": "listen", "voice_style": "gentle",
            "sentences": [text], "memory_draft": None}


T6_FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "memory" / "t6_script.json"


def test_t6_fixture_goals_and_abstention():
    script = json.loads(T6_FIXTURE.read_text(encoding="utf-8"))
    overrides = {item["index"]: item["text"] for item in script["turns"]}
    history = []
    for i in range(1, script["turn_count"] + 1):
        history.append(row(overrides.get(i, script["fill"].format(i=i)), f"T{i}", i))
    fields = service.session_summary.refine(None, history)
    for probe in script["probes"]:
        if probe["turn_id"]:
            assert any(item["turn_ids"] == [probe["turn_id"]]
                       and probe["expect_contains"] in item["text"]
                       for item in fields[probe["field"]]), probe
        elif probe["id"] == "no-source":
            assert all(item["turn_ids"] for name in fields for item in fields[name])
        else:
            assert fields[probe["field"]] == []


@pytest.fixture
def store(tmp_path):
    db = MemoryStore(tmp_path / "long.sqlite")
    service.configure(store=db)
    yield db
    service.configure()
    db.close()


def test_turn15_still_carries_the_opening(store):
    seen = {}
    history = [row(f"第{i}轮聊今天的小事。", f"T{i}", i) for i in range(1, 15)]

    def generator(context):
        seen.update(context)
        return reply("我在听。")

    service.configure(store=store, generator=generator, reviewer=lambda *_: True)
    service.respond({**ctx(15, "T15"), "history": history}, "今天有点累。", lambda: False)
    assert any("第1轮" in item["text"] for item in seen["history"])
    assert seen["summary"] is None


def test_turn50_keeps_turn5_goal_with_provenance(store):
    history, seen = [], {}
    for i in range(1, 51):
        text = ("下周五我要答辩，想准备一下开场。" if i == 5
                else f"第{i}轮聊今天的小事。")
        history.append(row(text, f"T{i}", i))
        if i % 10 == 0:
            service.refresh_summary(ctx(i, f"T{i}"), text, history)
    saved = store.read_summary("user-a", "session-1")
    goal = next(item for item in saved["fields"]["goals"] if item["turn_ids"] == ["T5"])
    assert "准备" in goal["text"]
    assert goal["ts"] == 5.0

    def generator(context):
        seen.update(context)
        return reply("我在听。")

    service.configure(store=store, generator=generator, reviewer=lambda *_: True)
    service.respond({**ctx(50, "T50"), "history": history}, "今天有点累。", lambda: False)
    assert any(item["turn_ids"] == ["T5"] for item in seen["summary"]["goals"])


def test_cadence_is_idempotent_when_history_is_unchanged(store):
    history, revisions = [], []
    for i in range(1, 31):
        text = f"第{i}轮聊今天的小事。"
        history.append(row(text, f"T{i}", i))
        if i % 10 == 0:
            revisions.append(service.refresh_summary(ctx(i, f"T{i}"), text, history)["revision"])
    assert revisions == [1, 2, 3]
    again = service.refresh_summary(ctx(30, "T30"), "第30轮聊今天的小事。", history)
    assert again["revision"] == 3


def test_summary_survives_restart_and_is_user_scoped(tmp_path):
    path = tmp_path / "restart.sqlite"
    first = MemoryStore(path)
    fields = service.session_summary.extract([row("下周五我要答辩，想准备一下开场。", "T5", 5)])
    first.save_summary("user-a", "session-1", fields, window_end_turn="T5", source_count=5)
    before = first.read_summary("user-a", "session-1")
    first.close()

    second = MemoryStore(path)
    after = second.read_summary("user-a", "session-1")
    assert after == before
    assert second.read_summary("user-b", "session-1") is None
    second.delete_summary("user-a", "session-1")
    assert second.read_summary("user-a", "session-1") is None
    second.close()


def test_new_goal_supersedes_old_without_hiding_it(store):
    first = service.refresh_summary(ctx(1, "T1"), "我打算准备答辩的开场。", [row("我打算准备答辩的开场。", "T1", 1)])
    assert first["fields"]["goals"][0]["turn_ids"] == ["T1"]
    history = [row("我打算准备答辩的开场。", "T1", 1),
               row("我改主意了，想先准备答辩的结尾。", "T2", 2)]
    second = service.refresh_summary(ctx(2, "T2"), "我改主意了，想先准备答辩的结尾。", history)
    goals = second["fields"]["goals"]
    assert goals[-1]["turn_ids"] == ["T2"]
    assert all(item["turn_ids"] for item in goals)
