"""Check the CosyVoice adapter's completion and failure without cloud credentials."""

import sys
from threading import Event
from types import ModuleType, SimpleNamespace

import pytest

from voice import tts


@pytest.fixture
def sdk(monkeypatch):
    class Synthesizer:
        fail = False
        completed = Event()
        closed = Event()

        def __init__(self, *, callback, **kwargs):
            self.callback = callback

        def streaming_call(self, text):
            self.callback.on_data(b"\x01\x02")

        def streaming_complete(self, timeout):
            self.completed.set()
            if self.fail:
                self.callback.on_error("fixture")
            else:
                self.callback.on_data(b"\x03\x04")
                self.callback.on_complete()

        def close(self):
            self.closed.set()

    monkeypatch.setitem(sys.modules, "dashscope", ModuleType("dashscope"))
    monkeypatch.setitem(sys.modules, "dashscope.audio.tts_v2", SimpleNamespace(
        SpeechSynthesizer=Synthesizer, AudioFormat=SimpleNamespace(PCM_24000HZ_MONO_16BIT=1),
    ))
    monkeypatch.setenv("DASHSCOPE_API_KEY", "fixture")
    monkeypatch.setenv("DASHSCOPE_API_HOST", "fixture.invalid")
    return Synthesizer


def test_sdk_finishes_after_streaming_input(sdk):
    assert list(tts.synthesize("你好。", voice="fixture")) == [
        (b"\x01\x02", 24000), (b"\x03\x04", 24000),
    ]
    assert sdk.completed.is_set() and sdk.closed.is_set()


def test_sdk_failure_after_first_packet_is_not_success(sdk):
    sdk.fail = True
    stream = tts.synthesize("你好。", voice="fixture")
    assert next(stream) == (b"\x01\x02", 24000)
    with pytest.raises(RuntimeError, match="CosyVoice"):
        next(stream)
    assert sdk.closed.is_set()
