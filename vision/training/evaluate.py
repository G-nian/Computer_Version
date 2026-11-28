"""Report per-class metrics and compare two bundles on identical retained inputs."""
import argparse
from pathlib import Path
import time

from .common import image_tensor, label_ids, metrics, read_json, sha256, write_json
from .data import read_records, validate
from .predict import load_bundle


def evaluate(manifest_path, rows, root, old_ids):
    import torch
    manifest, model = load_bundle(manifest_path)
    ids = manifest["label_order"]
    if ids[:len(old_ids)] != old_ids:
        raise ValueError("Baseline IDs/order changed")
    selected = [r for r in rows if r["split"] == "test" and r["label_id"] in ids]
    predictions, errors, timings, probabilities = [], [], [], []
    with torch.inference_mode():
        for row in selected:
            tensor = image_tensor(Path(root) / row["path"]).unsqueeze(0)
            start = time.perf_counter()
            scores = model(tensor).softmax(1)[0].tolist()
            timings.append((time.perf_counter() - start) * 1000)
            predicted = ids[max(range(len(ids)), key=scores.__getitem__)]
            predictions.append(predicted)
            probabilities.append(max(scores))
            if predicted != row["label_id"]:
                errors.append(dict(sample_id=row["sample_id"], expected=row["label_id"], predicted=predicted,
                                   score=max(scores), analysis="pending manual image review; no inferred cause"))
    old_pairs = [(r["label_id"], p) for r, p in zip(selected, predictions) if r["label_id"] in old_ids]
    # Include new-class predictions in the matrix, but average F1 only over old labels.
    old_report = metrics([a for a, _ in old_pairs], [b for _, b in old_pairs], ids)
    old_report["macro_f1"] = sum(x["f1"] for x in old_report["per_class"][:len(old_ids)]) / len(old_ids)
    old_report["macro_average"] = "original labels only; new-class predictions count as old-class false negatives"
    return dict(model_version=manifest["model_version"], synthetic_pipeline_test=manifest.get("evaluation_only", False),
                all_classes=metrics([r["label_id"] for r in selected], predictions, ids), old_classes=old_report,
                old_test_sample_ids=[r["sample_id"] for r in selected if r["label_id"] in old_ids],
                errors=errors, errors_available=len(errors), required_manual_error_reviews=2,
                confidence_rejection_rate=sum(x < manifest["threshold"] for x in probabilities) / len(probabilities),
                metrics_policy="argmax before confidence rejection; rejection reported separately",
                latency=dict(device="cpu", includes_preprocessing=False, first_inference_ms=timings[0],
                             mean_ms=sum(timings) / len(timings), n=len(timings)),
                predictions=[dict(sample_id=r["sample_id"], true=r["label_id"], predicted=p, score=s)
                             for r, p, s in zip(selected, predictions, probabilities)])


def main():
    import torch
    torch.set_num_threads(4)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest", required=True)
    p.add_argument("--baseline-manifest")
    p.add_argument("--split", required=True)
    p.add_argument("--data-root", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--allow-missing-subjects", action="store_true")
    args = p.parse_args()
    rows = read_records(args.split)
    candidate = read_json(args.manifest)
    ids = candidate["label_order"]
    audit = validate(rows, args.data_root, ids, allow_missing_subjects=args.allow_missing_subjects)
    if sha256(args.split) != candidate["split_sha256"]:
        raise ValueError("Evaluation split differs from candidate training manifest")
    old_ids = read_json(args.baseline_manifest)["label_order"] if args.baseline_manifest else ids
    report = dict(audit=audit, split_sha256=sha256(args.split), candidate=evaluate(args.manifest, rows, args.data_root, old_ids))
    if args.baseline_manifest:
        baseline_path = Path(args.baseline_manifest)
        baseline = read_json(baseline_path)
        baseline_rows = read_records(baseline_path.parent / baseline["split_file"])
        if sha256(baseline_path.parent / baseline["split_file"]) != baseline["split_sha256"]:
            raise ValueError("Baseline split hash mismatch")
        old = {r["sample_id"]: r for r in baseline_rows}
        current = {r["sample_id"]: r for r in rows if r["label_id"] in old_ids}
        if old != current:
            raise ValueError("Old-class records changed between models; comparison rejected")
        report["baseline"] = evaluate(args.baseline_manifest, rows, args.data_root, old_ids)
        report["old_macro_f1_delta"] = report["candidate"]["old_classes"]["macro_f1"] - report["baseline"]["old_classes"]["macro_f1"]
        report["deployment_decision"] = "manual review required; metrics alone do not approve deployment"
    write_json(args.output, report)


if __name__ == "__main__":
    main()
