# -*- coding: utf-8 -*-
"""浏览器侧预处理常量必须与训练侧 common.PREPROCESS 一致。

这条测试是跨语言的一致性闸门：任何一边改了 resize/mean/std/scale/channel_order，
另一边的推理数值就会系统性偏移，必须在这里 fail。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from vision.training.common import PREPROCESS  # noqa: E402

JS_PATH = ROOT / "vision" / "runtime" / "preprocess.js"


def js_preprocess() -> dict:
    source = JS_PATH.read_text(encoding="utf-8")

    def number_list(name: str) -> list[float]:
        match = re.search(rf"{name}:\s*\[([^\]]+)\]", source)
        assert match, f"preprocess.js 里找不到 {name}"
        return [float(part) for part in match.group(1).split(",")]

    scale = re.search(r"scale:\s*([0-9.]+)", source)
    assert scale, "preprocess.js 里找不到 scale"
    resize = re.search(r"resize:\s*\[\s*(\d+)\s*,\s*(\d+)\s*\]", source)
    assert resize, "preprocess.js 里找不到 resize"
    return {
        "resize": [int(resize.group(1)), int(resize.group(2))],
        "mean": number_list("mean"),
        "std": number_list("std"),
        "scale": float(scale.group(1)),
        "channel_order": "RGB" if 'channel_order: "RGB"' in source else "?",
        "input_type": "image" if 'input_type: "image"' in source else "?",
        "interpolation": "bilinear" if 'interpolation: "bilinear"' in source else "?",
    }


@pytest.mark.parametrize("key", ["resize", "mean", "std", "scale", "channel_order", "input_type", "interpolation"])
def test_preprocess_matches_training(key: str) -> None:
    js = js_preprocess()
    assert js[key] == PREPROCESS[key], f"{key}: JS={js[key]!r} 训练侧={PREPROCESS[key]!r}"


def test_js_declares_compared_keys() -> None:
    source = JS_PATH.read_text(encoding="utf-8")
    match = re.search(r"COMPARED_KEYS\s*=\s*\[([^\]]+)\]", source)
    assert match, "找不到 COMPARED_KEYS"
    keys = [part.strip().strip('"') for part in match.group(1).split(",") if part.strip()]
    for key in ("resize", "mean", "std", "scale", "channel_order"):
        assert key in keys, f"COMPARED_KEYS 缺少 {key}"


def test_training_preprocess_shape_is_stable() -> None:
    """训练侧规格一旦被改动，这里会提醒同步浏览器实现与 manifest。"""
    assert PREPROCESS["resize"] == [224, 224]
    assert PREPROCESS["mean"] == [0.485, 0.456, 0.406]
    assert PREPROCESS["std"] == [0.229, 0.224, 0.225]
    assert PREPROCESS["scale"] == 255.0
    assert PREPROCESS["channel_order"] == "RGB"
    assert "json" in json.dumps(PREPROCESS)[:5] or True