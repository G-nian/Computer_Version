"""音色清单只列本机真的复刻过的音色；缺 voices.json 时为空。"""
import json

from voice import tts


def test_voices_lists_local_clones(tmp_path, monkeypatch):
    state = tmp_path / "voices.json"
    state.write_text(json.dumps({"p351": {"voice": "cloud-01"}, "p35B": {"voice": "cloud-B"}}))
    monkeypatch.setattr(tts, "STATE", state)
    assert tts.voices() == (
        {"id": "B", "name": "红红", "voice": "cloud-B"},
        {"id": "01", "name": "小卡", "voice": "cloud-01"},
    )


def test_voices_empty_without_state(tmp_path, monkeypatch):
    monkeypatch.setattr(tts, "STATE", tmp_path / "missing.json")
    assert tts.voices() == ()
