"""Run the deterministic long-dialogue replay without pytest.

    python3 tools/replay_long_dialogue.py
    python3 tools/replay_long_dialogue.py --json

T5 is pure CPU: scripted ASR finals go through the real UtteranceBuffer. It is
safe to run while a model server is busy; no GPU, network or audio is used.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from conversation import service, summary  # noqa: E402
from tests.support.live_driver import check, load_cases, replay  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"


def run_t6() -> tuple[list[dict], bool]:
    script = json.loads((FIXTURES / "memory" / "t6_script.json").read_text(encoding="utf-8"))
    overrides = {item["index"]: item["text"] for item in script["turns"]}
    history = [{"role": "user", "text": overrides.get(i, script["fill"].format(i=i)),
                "turn_id": f"T{i}", "ts": float(i)}
               for i in range(1, script["turn_count"] + 1)]
    fields = summary.refine(None, history)
    rows, failed = [], False
    for probe in script["probes"]:
        problems = []
        if probe["turn_id"]:
            if not any(item["turn_ids"] == [probe["turn_id"]]
                       and probe["expect_contains"] in item["text"]
                       for item in fields[probe["field"]]):
                problems.append("探针没有命中带来源的条目")
        elif probe["id"] == "no-source":
            if not all(item["turn_ids"] for name in summary.FIELDS for item in fields[name]):
                problems.append("存在无来源条目")
        elif fields[probe["field"]]:
            problems.append("应弃答的字段却有内容")
        failed = failed or bool(problems)
        rows.append({"id": probe["id"], "problems": problems})
    return rows, failed


def run_t7() -> tuple[list[dict], bool]:
    fixture = json.loads((FIXTURES / "conversation" / "extended_reply.json").read_text(encoding="utf-8"))
    sentences = fixture["sentences"]
    expected = fixture["expected"]
    candidate = {"intent": "listen", "voice_style": "gentle",
                 "sentences": sentences, "memory_draft": None}
    problems = []
    limits = service._limits(service._config().policy, service.EXTENDED)
    if service._invalid_candidate(candidate, limits):
        problems.append("extended 候选未通过结构校验")
    total = sum(map(len, sentences))
    if not expected["min_total_chars"] <= total <= expected["max_total_chars"]:
        problems.append(f"整轮 {total} 字不在 {expected['min_total_chars']}–{expected['max_total_chars']}")
    questions = sum(s.count("?") + s.count("？") for s in sentences)
    if questions > expected["max_questions"]:
        problems.append(f"问句 {questions} 个")
    return [{"id": "extended-reply", "sentences": len(sentences),
             "chars": total, "questions": questions, "problems": problems}], bool(problems)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true", help="输出机器可读结果")
    parser.add_argument("--set", choices=("t5", "t6", "t7"), default="t5")
    parser.add_argument("--case", action="append", help="只跑指定 T5 case id，可重复")
    args = parser.parse_args()

    if args.set == "t6":
        rows, failed = run_t6()
        for row in rows:
            print(f"{'PASS' if not row['problems'] else 'FAIL':4} {row['id']}")
            for problem in row["problems"]:
                print("     -", problem)
        return 1 if failed else 0
    if args.set == "t7":
        rows, failed = run_t7()
        for row in rows:
            print(f"{'PASS' if not row['problems'] else 'FAIL':4} {row['id']} "
                  f"sentences={row['sentences']} chars={row['chars']} questions={row['questions']}")
            for problem in row["problems"]:
                print("     -", problem)
        return 1 if failed else 0

    cases = load_cases()
    if args.case:
        wanted = set(args.case)
        cases = [case for case in cases if case["id"] in wanted]
        if not cases:
            print("没有匹配的 case", file=sys.stderr)
            return 2

    rows, failed = [], False
    for case in cases:
        result = replay(case)
        problems = check(case, result)
        failed = failed or bool(problems)
        rows.append({
            "id": case["id"],
            "commits": len(result.commits),
            "eot_ms": [commit.eot_ms for commit in result.commits],
            "texts": result.texts,
            "problems": problems,
        })

    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        for row in rows:
            status = "PASS" if not row["problems"] else "FAIL"
            print(f"{status:4} {row['id']:28} commits={row['commits']} "
                  f"eot_ms={row['eot_ms']}")
            for problem in row["problems"]:
                print(f"     - {problem}")
        total = sum(row["commits"] for row in rows)
        print(f"\n{len(rows)} cases, {total} commits, "
              f"{'all passed' if not failed else 'FAILURES'}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
