"""逐句语气与指令拼装：不进网络，只验证参数怎么算、指令怎么拼。"""

from voice import tts


def test_effective_rate_applies_base_and_clamps():
    assert tts._effective_rate(1.0) == 1.05
    assert tts._effective_rate(0.85) == 0.8925
    # 用户偏好仍保留语义：慢速依然比常速慢
    assert tts._effective_rate(0.85) < tts._effective_rate(1.0) < tts._effective_rate(1.15)
    assert tts._effective_rate(2.0) == 2.0


def test_contract_styles_stay_complete():
    # conversation/service.py 的白名单就是这四个；少了任何一个，合同键会静默退化成空指令。
    assert {"neutral", "gentle", "practice", "check_in"} <= set(tts.STYLE_PROMPT)
    for style in ("neutral", "gentle", "practice", "check_in"):
        assert tts.STYLE_PROMPT[style].strip()


def test_every_style_has_a_default_scene():
    for style in ("neutral", "gentle", "practice", "check_in"):
        assert tts.STYLE_SCENE[style] in tts.SCENE_PROMPT


def test_scene_prompts_are_distinct_and_nonempty():
    scenes = {key: value.strip() for key, value in tts.SCENE_PROMPT.items()}
    assert all(scenes.values())
    assert len(set(scenes.values())) == len(scenes)


def test_instruction_composes_style_scene_and_position():
    prompt = tts._instruction("neutral", "开口自然", "chat")
    assert tts.STYLE_PROMPT["neutral"] in prompt
    assert tts.SCENE_PROMPT["chat"] in prompt
    assert prompt.endswith("开口自然")
    # 没显式传 scene 时不再自动追加
    assert tts.SCENE_PROMPT["chat"] not in tts._instruction("neutral", "开口自然")


def test_composed_instructions_fit_official_limit():
    # 官方上限 100 计数字符（汉字按 2 计），超了会 428。
    for style in ("neutral", "gentle", "practice", "check_in"):
        for extra in ("", "开口自然，别起太急", "收尾稳，不拖长音", "先说第一句，开口自然，别起得太急"):
            assert tts._counted(tts._instruction(style, extra)) <= 100
            for scene in tts.SCENE_PROMPT:
                assert tts._counted(tts._instruction(style, extra, scene)) <= 100


def test_instruction_falls_back_for_unknown_style():
    prompt = tts._instruction("legacy-name", "", "safety")
    assert prompt == tts.SCENE_PROMPT["safety"]


def test_single_sentence_has_no_position_hint_and_no_pause():
    plan = tts.delivery_plan(["只有一句。"])
    assert plan == (tts.Delivery("", 0),)


def test_multi_sentence_marks_opening_and_closing():
    plan = tts.delivery_plan(["第一句。", "中间这句。", "最后一句。"])
    assert len(plan) == 3
    assert plan[0] == tts.Delivery("开口自然，别起太急", 0)
    assert plan[1] == tts.Delivery("", 120)
    assert plan[2] == tts.Delivery("收尾稳，不拖长音", 120)


def test_two_sentences_are_opening_and_closing():
    plan = tts.delivery_plan(["开头。", "结尾。"])
    assert plan[0].extra.startswith("开口自然")
    assert plan[1].extra.startswith("收尾稳")


def test_empty_reply_yields_empty_plan():
    assert tts.delivery_plan([]) == ()
