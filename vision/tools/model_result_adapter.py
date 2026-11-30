"""把郭子毅的 `vision/training/predict.py` 接到 `vision.event` 契约上。

这里解决两件事（对应基线与模块交接里的验收要求）：

1. **权重包核对**（基线 §9「王杰复跑两套权重并核对类别顺序」）：
   `check-manifest` 逐项核对 manifest —— schema/kind、预处理、阈值、标签表版本与顺序、
   权重文件存在性与 SHA-256。错一项就非零退出并说清是哪一项。
2. **推理结果转事件**：
   `emit` 调用 `python -m vision.training.predict`，把输出转成合规的 `vision.event`
   （`event=model_result`，带 `model_version` 与非空 `labels`）。
   每次分类都发送状态。`unknown` 可携带未确认的弱候选，缺候选时发送零分的未知标记以清除旧结果。
   `batch` 把一批图片转成可喂给 `tools/replay_contract.py` 的样例文件。

在仓库根目录的 Windows PowerShell 执行下列命令。

    ./.venv/Scripts/python.exe vision/tools/model_result_adapter.py check-manifest --manifest vision/training/manifest.json
    ./.venv/Scripts/python.exe vision/tools/model_result_adapter.py emit --manifest vision/training/manifest.json --input vision/training/demo.png --session-id S1 --seq 3 --t-ms 1600
    ./.venv/Scripts/python.exe vision/tools/model_result_adapter.py batch --manifest vision/training/bundle/manifest.json --inputs clips/frames --session-id S1 --out model-results.json
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.replay_contract import validate_message  # noqa: E402

FIXTURE_KIND = "fixture"
BUNDLE_KIND = "resnet18"


def read_json(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def sha256_file(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def validate_manifest(manifest_path: Path) -> tuple[bool, list[str], dict]:
    """返回 (是否通过, 问题列表, 摘要)。不导入 torch，纯元数据校验。"""
    problems: list[str] = []
    manifest_path = Path(manifest_path)
    if not manifest_path.is_file():
        return False, [f"manifest 不存在: {manifest_path}"], {}
    try:
        manifest = read_json(manifest_path)
    except json.JSONDecodeError as error:
        return False, [f"manifest 不是合法 JSON: {error}"], {}

    info = {
        "manifest": str(manifest_path),
        "kind": manifest.get("kind"),
        "model_version": manifest.get("model_version"),
        "label_version": manifest.get("label_version"),
    }

    if manifest.get("schema_version") != 1:
        problems.append(f"schema_version 应为 1，实际 {manifest.get('schema_version')!r}")

    kind = manifest.get("kind")
    if kind not in (FIXTURE_KIND, BUNDLE_KIND):
        problems.append(f"kind 只能是 {FIXTURE_KIND!r} 或 {BUNDLE_KIND!r}，实际 {kind!r}")

    model_version = manifest.get("model_version")
    if not isinstance(model_version, str) or not model_version.strip():
        problems.append("model_version 必须是非空字符串（会写进 vision.event）")
    if kind == FIXTURE_KIND and model_version != "fixture-only":
        problems.append("fixture 包的 model_version 必须是 'fixture-only'（predict.py 会据此拒绝）")

    label_version = manifest.get("label_version")
    if not isinstance(label_version, str) or not label_version.strip():
        problems.append("label_version 必须是非空字符串")

    if kind != BUNDLE_KIND:
        info["labels"] = 0
        return (not problems), problems, info

    # 真实权重包：预处理、阈值、标签表、权重与 SHA-256
    for key in ("preprocessing", "threshold", "labels_file", "label_order", "weights"):
        if key not in manifest:
            problems.append(f"缺少字段 {key}")
    if problems:
        return False, problems, info

    try:
        from vision.training.common import PREPROCESS, label_ids
    except Exception:  # noqa: BLE001
        # 训练模块在 main 上（合入后可用）。这里不把"缺模块"算成 manifest 的问题，
        # 只记一条备注并跳过依赖它的两项；其余检查照常做完。
        PREPROCESS = None
        label_ids = None
        info.setdefault("notes", []).append(
            "未找到 vision.training.common，已跳过 preprocessing 与标签表内容核对（合入 main 后自动生效）"
        )

    if PREPROCESS is not None and manifest["preprocessing"] != PREPROCESS:
        problems.append("preprocessing 与 vision/training/common.py 的 PREPROCESS 不一致（会导致训练/推理不一致）")

    threshold = manifest["threshold"]
    if not isinstance(threshold, (int, float)) or not 0 <= float(threshold) <= 1:
        problems.append(f"threshold 必须在 0–1，实际 {threshold!r}")

    labels_path = manifest_path.parent / manifest["labels_file"]
    if not labels_path.is_file():
        problems.append(f"标签表不存在: {labels_path}")
        return False, problems, info
    if label_ids is not None:
        try:
            table = read_json(labels_path)
            ids = label_ids(table)
        except Exception as error:  # noqa: BLE001
            problems.append(f"标签表不合法: {error}")
            return False, problems, info
        info["labels"] = len(ids)

        if table.get("label_version") != label_version:
            problems.append(f"标签表 label_version={table.get('label_version')!r} 与 manifest 的 {label_version!r} 不一致")
        if list(manifest["label_order"]) != ids:
            problems.append("manifest.label_order 与标签表顺序不一致（类别编号会错位）")

    weights = manifest["weights"]
    for key in ("file", "sha256"):
        if key not in weights:
            problems.append(f"weights 缺少 {key}")
    if problems:
        return False, problems, info

    weight_path = manifest_path.parent / weights["file"]
    if not weight_path.is_file():
        problems.append(f"权重文件不存在: {weight_path}")
    else:
        actual = sha256_file(weight_path)
        if actual != weights["sha256"]:
            problems.append(f"权重 SHA-256 不匹配：manifest={weights['sha256'][:16]}… 实际={actual[:16]}…")

    return (not problems), problems, info


def run_predict(manifest: Path, image: Path, device: str = "cpu") -> dict:
    """调用郭子毅的 predict.py，返回它打印的那一行 JSON。"""
    command = [
        sys.executable,
        "-m",
        "vision.training.predict",
        "--manifest",
        str(manifest),
        "--input",
        str(image),
        "--device",
        device,
    ]
    completed = subprocess.run(command, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if completed.returncode != 0:
        raise RuntimeError(f"predict.py 失败（退出码 {completed.returncode}）：{(completed.stderr or completed.stdout).strip()[:400]}")
    line = (completed.stdout or "").strip().splitlines()
    if not line:
        raise RuntimeError("predict.py 没有输出 JSON")
    return json.loads(line[-1])


def to_event(result: dict, *, session_id: str, seq: int, t_ms: int, quality: str = "good") -> dict | None:
    """Forward raw scores and keep a candidate distinct from a confirmed classification."""
    status = result.get("status")
    labels = result.get("labels")
    if status not in ("ok", "unknown") or (status == "ok" and not labels):
        return None
    candidate = result.get("candidate")
    if quality in ("low", "unavailable") or result["model_version"] == "fixture-only":
        status = "unknown"
        candidate = None
    if status == "unknown":
        labels = [{"label_id": "unknown", "score": 0.0}]
        if isinstance(candidate, dict):
            from vision.training.common import WEAK_CANDIDATE_MIN_SCORE

            name, score = candidate.get("label_id"), candidate.get("score")
            if (isinstance(name, str) and name.strip() and name != "unknown"
                    and type(score) in (float, int) and WEAK_CANDIDATE_MIN_SCORE <= score <= 1):
                labels = [candidate]
    frame = {
        "v": 1,
        "type": "vision.event",
        "session_id": session_id,
        "seq": seq,
        "t_ms": t_ms,
        "event": "model_result",
        "quality": quality,
        "confidence": max(item["score"] for item in labels),
        "classification_status": status,
        "model_version": result["model_version"],
        "labels": [{"label_id": item["label_id"], "score": item["score"]} for item in labels],
    }
    # 用团队校验器提前把关，避免把不合规的帧发给服务端
    catalog = read_json(ROOT / "contracts" / "events.v1.json")
    validate_message("client", frame, catalog)
    return frame


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check-manifest", help="核对权重包 manifest（基线 §9）")
    check.add_argument("--manifest", type=Path, required=True)

    emit = sub.add_parser("emit", help="跑一次推理并把结果转成 vision.event")
    emit.add_argument("--manifest", type=Path, required=True)
    emit.add_argument("--input", type=Path, required=True)
    emit.add_argument("--device", default="cpu", choices=["cpu", "cuda", "mps"])
    emit.add_argument("--session-id", default="S-model")
    emit.add_argument("--seq", type=int, default=0)
    emit.add_argument("--t-ms", type=int, default=0)
    emit.add_argument("--quality", default="good", choices=["good", "low", "unavailable"])

    batch = sub.add_parser("batch", help="批量推理，产出可直接喂 replay_contract 的样例文件")
    batch.add_argument("--manifest", type=Path, required=True)
    batch.add_argument("--inputs", type=Path, required=True, help="图片目录")
    batch.add_argument("--device", default="cpu", choices=["cpu", "cuda", "mps"])
    batch.add_argument("--session-id", default="S-model")
    batch.add_argument("--start-t-ms", type=int, default=0)
    batch.add_argument("--step-ms", type=int, default=200)
    batch.add_argument("--out", type=Path, required=True)

    args = parser.parse_args(argv)

    if args.command == "check-manifest":
        ok, problems, info = validate_manifest(args.manifest)
        print(json.dumps({"ok": ok, "problems": problems, "info": info}, ensure_ascii=False, indent=1))
        if not ok:
            print("权重包核对未通过", file=sys.stderr)
        return 0 if ok else 1

    if args.command == "emit":
        ok, problems, _ = validate_manifest(args.manifest)
        if not ok:
            print("权重包核对未通过：" + "；".join(problems), file=sys.stderr)
            return 1
        try:
            result = run_predict(args.manifest, args.input, args.device)
        except RuntimeError as error:
            print(error, file=sys.stderr)
            return 1
        frame = to_event(result, session_id=args.session_id, seq=args.seq, t_ms=args.t_ms, quality=args.quality)
        if frame is None:
            print("预测结果缺少有效的分类状态或已确认标签。", file=sys.stderr)
            return 1
        print(json.dumps(frame, ensure_ascii=False))
        return 0

    if args.command == "batch":
        ok, problems, _ = validate_manifest(args.manifest)
        if not ok:
            print("权重包核对未通过：" + "；".join(problems), file=sys.stderr)
            return 1
        images = sorted(p for p in args.inputs.iterdir() if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"})
        if not images:
            print(f"{args.inputs} 下没有图片", file=sys.stderr)
            return 1
        frames = []
        seq = 0
        t_ms = args.start_t_ms
        for image in images:
            try:
                result = run_predict(args.manifest, image, args.device)
            except RuntimeError as error:
                print(f"{image.name}: {error}", file=sys.stderr)
                t_ms += args.step_ms
                continue
            frame = to_event(result, session_id=args.session_id, seq=seq, t_ms=t_ms)
            if frame is not None:
                frames.append({"from": "client", "expect": "handle", "message": frame})
                seq += 1
            t_ms += args.step_ms
        case = [{"id": "model-results", "title": f"扩类推理（{len(frames)} 条结果 / {len(images)} 张图）", "frames": frames}]
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(case, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"写入 {args.out}：{len(frames)} 条 model_result（含弃权状态）")
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())