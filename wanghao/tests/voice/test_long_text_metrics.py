"""T1 长文本指标：纯函数与合成音频，不联网、不调用 TTS。"""

import pytest

# CI 的最小测试环境未安装 numpy；指标测试应跳过，而不是让整个 pytest 收集失败。
np = pytest.importorskip("numpy", reason="长文本指标需要 numpy")

from wanghao.tools.voice import long_text_eval as m


def _tone_wav(tmp_path, *, lead=0.5, speech=1.0, gap=0.6,
              tail=0.5, hz=220.0) -> tuple:
    sr = 22050
    total = lead + speech + gap + speech + tail
    t = np.arange(int(sr * total)) / sr
    y = np.zeros_like(t, dtype=np.float32)
    first = int(sr * lead)
    second = int(sr * (lead + speech + gap))
    n = int(sr * speech)
    y[first:first + n] = 0.25 * np.sin(2 * np.pi * hz * t[first:first + n])
    y[second:second + n] = 0.25 * np.sin(2 * np.pi * hz * t[second:second + n])
    path = tmp_path / "tone.wav"
    m.save_wav(path, y, sr)
    return path, total


def test_synthetic_tone_pause_and_rate(tmp_path):
    path, _ = _tone_wav(tmp_path)
    row = m.analyse_paragraph(path, "你好世界")

    assert row["chars"] == 4
    assert row["pause_count"] == 1
    assert 0.5 <= row["longest_pause_s"] <= 0.65
    # 去掉首尾静音后，2 s 语音 + 约 0.6 s 停顿
    assert 2.4 <= row["duration_s"] <= 2.8
    assert 0.9 * 220 <= row["f0_median_hz"] <= 1.05 * 220
    assert row["f0_drift_hz"] < 5.0


def test_estimate_f0_is_not_octave_low():
    # 朴素自相关容易把 220 Hz 判成 110 Hz；YIN 版本必须落在 220 附近。
    sr = 22050
    t = np.arange(sr * 2) / sr
    y = (0.25 * np.sin(2 * np.pi * 220.0 * t)).astype(np.float32)
    _, f0 = m.estimate_f0(y, sr)
    voiced = f0[~np.isnan(f0)]
    assert len(voiced) > 100
    assert 0.9 * 220 <= float(np.median(voiced)) <= 1.05 * 220


def test_silent_file_raises(tmp_path):
    sr = 22050
    path = tmp_path / "silence.wav"
    m.save_wav(path, np.zeros(sr, dtype=np.float32), sr)
    try:
        m.analyse_paragraph(path, "你好")
    except ValueError as exc:
        assert "没有检测到语音" in str(exc)
    else:
        raise AssertionError("静音文件应当报错")


def test_evaluate_marks_pass_and_check():
    good = {"f0_drift_max_hz": 5.0, "longest_pause_s": 1.0,
            "final_level_rel_db_median": -5.0}
    assert m.evaluate(good)["status"] == "pass_without_asr"
    bad = {"f0_drift_max_hz": 40.0, "longest_pause_s": 1.0,
           "final_level_rel_db_median": -5.0}
    assert m.evaluate(bad)["status"] == "check"


def test_aggregate_adds_gap_between_paragraphs():
    paragraphs = [
        {"duration_s": 10.0, "chars": 50, "pause_count": 3, "pause_total_s": 2.0,
         "longest_pause_s": 0.8, "f0_median_hz": 200.0, "f0_drift_hz": 4.0,
         "f0_drift_st": 0.3, "f0_voiced_ratio": 0.6, "final_level_rel_db": -5.0},
        {"duration_s": 10.0, "chars": 50, "pause_count": 2, "pause_total_s": 1.0,
         "longest_pause_s": 0.6, "f0_median_hz": 210.0, "f0_drift_hz": 6.0,
         "f0_drift_st": 0.5, "f0_voiced_ratio": 0.7, "final_level_rel_db": -7.0},
    ]
    row = m.aggregate(paragraphs, gap_ms=250)
    assert row["duration_s"] == 20.25
    assert row["chars"] == 100
    assert row["longest_pause_s"] == 0.8
    assert row["f0_drift_max_hz"] == 6.0
