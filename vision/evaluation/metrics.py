"""视觉对照实验的指标计算（对应 docs/demo-development-baseline.md §8「CV 增量」）。

读 JSONL 或 JSON 数组，每行一个 trial。字段定义见 annotations.schema.json。

用法：
    python vision/evaluation/metrics.py --log vision/evaluation/samples/demo.jsonl
    python vision/evaluation/metrics.py --log a.jsonl --compare vision_on vision_off
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

REQUIRED = ("trial_id", "clip", "variant", "scenario", "t_pause_ms", "actual_action")


def load(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return []
    if text.startswith("["):
        rows = json.loads(text)
    else:
        rows = [json.loads(line) for line in text.splitlines() if line.strip()]
    for row in rows:
        missing = [key for key in REQUIRED if key not in row]
        if missing:
            raise ValueError(f"{row.get('trial_id', '?')}: 缺少字段 {', '.join(missing)}")
    return rows


def rate(numerator: int, denominator: int) -> float | None:
    return None if denominator == 0 else numerator / denominator


def summarize(rows: list[dict]) -> dict:
    """抢话率 / 该接未接率 / 等待时长 / 额外澄清数。

    分母口径（与基线一致）：
      - 抢话率分母 = 标注为"继续说"的片段数，分子 = 系统在这些片段里提交了接话决定
      - 该接未接率分母 = 标注为"交棒"的片段数，分子 = 交棒后 HANDOFF_BUDGET_MS 内仍未决定接话
    """
    handoff_budget = 1200  # 基线：交棒后 1.2 s 仍未决定即计入"该接未接"

    continue_clips = [r for r in rows if r["scenario"] == "continue"]
    handoff_clips = [r for r in rows if r["scenario"] == "handoff"]

    barge_in = sum(1 for r in continue_clips if r.get("actual_action") == "respond")
    missed = sum(
        1
        for r in handoff_clips
        if r.get("actual_action") != "respond"
        or r.get("t_decision_ms") is None
        or r["t_decision_ms"] - r["t_pause_ms"] > handoff_budget
    )

    decision_waits = [
        r["t_decision_ms"] - r["t_pause_ms"]
        for r in handoff_clips
        if r.get("t_decision_ms") is not None and r.get("actual_action") == "respond"
    ]
    audio_waits = [
        r["t_first_audio_ms"] - r["t_pause_ms"]
        for r in rows
        if r.get("t_first_audio_ms") is not None and r.get("t_pause_ms") is not None
    ]

    qualities = defaultdict(int)
    for r in rows:
        qualities[r.get("visual_quality", "unknown")] += 1

    return {
        "trials": len(rows),
        "continue_clips": len(continue_clips),
        "handoff_clips": len(handoff_clips),
        "barge_in_rate": rate(barge_in, len(continue_clips)),
        "missed_handoff_rate": rate(missed, len(handoff_clips)),
        "decision_wait_ms": {
            "median": round(statistics.median(decision_waits)) if decision_waits else None,
            "p95": round(percentile(decision_waits, 95)) if decision_waits else None,
        },
        "first_audio_wait_ms": {
            "median": round(statistics.median(audio_waits)) if audio_waits else None,
            "p95": round(percentile(audio_waits, 95)) if audio_waits else None,
        },
        "extra_clarifications": sum(int(r.get("extra_clarifications", 0)) for r in rows),
        "visual_quality": dict(qualities),
    }


def percentile(values: list[float], p: float) -> float:
    if not values:
        return float("nan")
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * (p / 100.0)
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    weight = rank - low
    return ordered[low] * (1 - weight) + ordered[high] * weight


def fmt(value) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value * 100:.1f}%" if value <= 1 else f"{value:.1f}"
    return str(value)


def print_report(name: str, stats: dict) -> None:
    print(f"\n== {name} ==")
    print(f"  片段数              {stats['trials']}  (继续说 {stats['continue_clips']} / 交棒 {stats['handoff_clips']})")
    print(f"  抢话率              {fmt(stats['barge_in_rate'])}")
    print(f"  该接未接率          {fmt(stats['missed_handoff_rate'])}")
    wait = stats["decision_wait_ms"]
    print(f"  停顿→决定 中位/P95  {fmt(wait['median'])} / {fmt(wait['p95'])} ms")
    audio = stats["first_audio_wait_ms"]
    print(f"  停顿→首声 中位/P95  {fmt(audio['median'])} / {fmt(audio['p95'])} ms")
    print(f"  额外澄清数          {stats['extra_clarifications']}")
    print(f"  画面质量分布        {stats['visual_quality']}")


def paired(rows: list[dict], left: str, right: str) -> None:
    """同一 clip 的两种条件并排比较（基线要求"同一设备、同一批样本并排"）。"""
    by_clip: dict[str, dict[str, dict]] = defaultdict(dict)
    for row in rows:
        by_clip[row["clip"]][row["variant"]] = row

    pairs = [(clip, variants[left], variants[right]) for clip, variants in by_clip.items() if left in variants and right in variants]
    if not pairs:
        print(f"\n没有同时包含 {left} 与 {right} 的 clip，跳过配对比较")
        return

    print(f"\n== 配对比较 {left} → {right}（{len(pairs)} 个 clip）==")
    print("  clip                场景      决定变化        首声变化")
    for clip, a, b in sorted(pairs):
        def delta(field):
            if a.get(field) is None or b.get(field) is None:
                return "—"
            return f"{(b[field] - a[field]) / 1000:+.2f}s"

        print(f"  {clip:<18} {a['scenario']:<9} {delta('t_decision_ms'):>8}      {delta('t_first_audio_ms'):>8}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--log", type=Path, required=True, help="trial 日志（JSONL 或 JSON 数组）")
    parser.add_argument("--compare", nargs=2, metavar=("LEFT", "RIGHT"), help="两个 variant 名做配对比较")
    args = parser.parse_args()

    try:
        rows = load(args.log)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1
    if not rows:
        print("日志为空", file=sys.stderr)
        return 1

    overall = summarize(rows)
    print_report("全部", overall)
    for variant in sorted({row["variant"] for row in rows}):
        print_report(variant, summarize([row for row in rows if row["variant"] == variant]))

    if args.compare:
        paired(rows, args.compare[0], args.compare[1])

    # 基线要求：现场至少要展示一段"开视觉后决策确实变化"
    changed = 0
    by_clip: dict[str, dict[str, str]] = defaultdict(dict)
    for row in rows:
        by_clip[row["clip"]][row["variant"]] = row.get("actual_action", "?")
    for actions in by_clip.values():
        if len(set(actions.values())) > 1:
            changed += 1
    print(f"\n决策发生变化的 clip 数：{changed}（验收要求 ≥ 1，现场需演示）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())