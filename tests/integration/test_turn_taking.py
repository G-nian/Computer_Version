"""长对话轮转的纯函数：等待时长、片段合并、逻辑话语累积。"""

from conversation.turn_taking import (
    DEFAULT_POLICY,
    HoldPolicy,
    Utterance,
    UtteranceBuffer,
    hold_ms,
    last_voice_at_from_media,
    merge_segments,
)


def test_hold_grows_with_speech_duration():
    assert hold_ms(3_000) == DEFAULT_POLICY.short_ms
    assert hold_ms(20_000) == DEFAULT_POLICY.medium_ms
    assert hold_ms(90_000) == DEFAULT_POLICY.long_ms


def test_explicit_end_commits_immediately():
    assert hold_ms(90_000, explicit_end=True) == 0
    assert hold_ms(5_000, tail_text="我说完了。") == 0
    assert hold_ms(5_000, tail_text="就这些") == 0


def test_discourse_marker_waits_longer():
    assert hold_ms(20_000, tail_text="然后") == DEFAULT_POLICY.medium_ms + 600
    assert hold_ms(20_000, tail_text="因为，") == DEFAULT_POLICY.medium_ms + 600


def test_question_to_assistant_shortens_the_wait():
    # 900 - 400 = 500，但不会低于 min_ms 600：再急也要给用户半秒。
    assert hold_ms(5_000, tail_text="你觉得呢？") == DEFAULT_POLICY.min_ms
    assert hold_ms(5_000, asking_assistant=True) == DEFAULT_POLICY.min_ms


def test_returned_pause_adds_a_bonus_and_clamps():
    policy = HoldPolicy(max_ms=2_500)
    value = hold_ms(90_000, pause_history_ms=(900, 1_200), policy=policy)
    assert value == 2_500  # 2200 + 300，被上限压住
    assert hold_ms(1_000, pause_history_ms=(900,)) == DEFAULT_POLICY.short_ms + 300


def test_merge_drops_exact_repeats_and_overlap():
    assert merge_segments(["我今天很累", "我今天很累"]) == "我今天很累"
    assert merge_segments(["我今天很累", "很累，但是睡不着"]) == "我今天很累，但是睡不着"
    assert merge_segments(["我今天很累。", "但是睡不着。"]) == "我今天很累。但是睡不着。"


def test_merge_keeps_intentional_repetition():
    assert merge_segments(["我很累", "我很累"]) == "我很累"
    # 不是重复片段，而是用户真的又说了一遍
    assert merge_segments(["我很累", "你听见了吗", "我真的很累"]) == "我很累，你听见了吗，我真的很累"


def test_utterance_accumulates_and_waits():
    u = Utterance(input_id="I1", started_at=0.0)
    u.add("我最近睡得不好", now=1.0, voiced_ms=8_000)
    u.add("但是又不想跟家里说", now=3.0, voiced_ms=6_000, pause_ms=1_200)
    assert u.text == "我最近睡得不好，但是又不想跟家里说"
    assert u.speech_ms == 14_000
    assert u.pause_history_ms == [1_200]
    # 刚说完，还差 hold；hold 里含“返回停顿”+300
    assert u.wait_ms(now=3.0) == DEFAULT_POLICY.medium_ms + 300
    assert u.wait_ms(now=5.0) == 0


def test_trailing_silence_does_not_reset_hold_origin():
    # 语音在 10.0 s 停止，ASR 700 ms 后才给出 final。hold 必须从 10.0 算，
    # 而不是从 final 到达的 10.7 算。
    u = Utterance(input_id="I1", started_at=9.0)
    u.add("我没事", now=10.7, voiced_ms=1_000, last_voice_at=10.0)
    assert u.wait_ms(now=10.7) == DEFAULT_POLICY.short_ms - 700
    assert u.wait_ms(now=10.0 + DEFAULT_POLICY.short_ms / 1000) == 0


def test_final_arrival_is_not_used_as_last_voice():
    a = Utterance(input_id="A", started_at=9.0)
    b = Utterance(input_id="B", started_at=9.0)
    a.add("我没事", now=10.0, voiced_ms=1_000, last_voice_at=9.3)
    b.add("我没事", now=10.7, voiced_ms=1_000, last_voice_at=9.3)
    # 在同一个绝对时刻比较：final 晚到不应改变 hold 的起点。
    assert a.wait_ms(now=9.65) == b.wait_ms(now=9.65) == 550


def test_last_voice_at_never_moves_backwards():
    u = Utterance(input_id="I1", started_at=0.0)
    u.add("第一段", now=5.0, voiced_ms=1_000, last_voice_at=4.9)
    u.add("迟到的旧片段", now=5.2, voiced_ms=1_000, last_voice_at=4.0)
    assert u.last_voice_at == 4.9


def test_explicit_end_commits_immediately():
    u = Utterance(input_id="I1", started_at=0.0)
    u.add("我说完了", now=2.0, voiced_ms=1_000, last_voice_at=1.3)
    assert u.wait_ms(now=2.0) == 0

    v = Utterance(input_id="I2", started_at=0.0)
    v.add("先到这儿", now=2.0, voiced_ms=1_000, last_voice_at=1.3, explicit_end=True)
    assert v.wait_ms(now=2.0) == 0


def test_tail_text_comes_from_merged_utterance():
    u = Utterance(input_id="I1", started_at=0.0)
    u.add("我想说说工作", now=1.0, voiced_ms=4_000)
    u.add("然后", now=2.2, voiced_ms=1_000, pause_ms=400)
    assert u.wait_ms(now=2.2) == DEFAULT_POLICY.short_ms + DEFAULT_POLICY.continue_bonus_ms


def test_trailing_silence_is_not_a_pause_history_entry():
    u = Utterance(input_id="I1", started_at=0.0)
    u.add("第一段", now=10.7, voiced_ms=1_000, last_voice_at=10.0)
    assert u.pause_history_ms == []


def test_last_voice_from_media_clock():
    assert last_voice_at_from_media(100.0, 5_000, 4_300) == 99.3
    # 媒体时间戳比当前块还新时不能产生未来时间。
    assert last_voice_at_from_media(100.0, 5_000, 5_100) == 100.0


def test_buffer_commits_one_logical_utterance():
    buffer = UtteranceBuffer(policy=HoldPolicy())
    buffer.begin(now=0.0, input_id="U1", turn_id="T1")
    buffer.add("我今天很累", now=1.0, voiced_ms=4_000, last_voice_at=1.0)
    buffer.add("但是睡不着", now=2.2, voiced_ms=3_000, pause_ms=1_200, last_voice_at=2.2)
    assert not buffer.due(2.3)
    assert buffer.due(4.1)
    assert buffer.take() == ("U1", "我今天很累，但是睡不着", "T1")
    assert buffer.take() is None


def test_buffer_hard_cap_prevents_never_ending_utterance():
    buffer = UtteranceBuffer(policy=HoldPolicy(), max_utterance_ms=60_000)
    buffer.begin(now=0.0, input_id="U1", turn_id="T1")
    buffer.add("还在说", now=59.0, voiced_ms=1_000, last_voice_at=59.0)
    assert buffer.due(60.0)
    assert buffer.take()[1] == "还在说"
