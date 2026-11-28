"""Synthetic integration test; NEVER evidence of facial-expression accuracy."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

from .common import label_ids, read_json, sha256, write_json
from .train import parser, train
from .predict import predict


def main():
    import numpy as np
    from PIL import Image
    import torch
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", required=True)
    args = p.parse_args()
    output = Path(args.output)
    if output.exists() and any(output.iterdir()):
        raise ValueError("Smoke output must be empty")
    output.mkdir(parents=True, exist_ok=True)
    labels = Path(__file__).parent / "labels.json"
    ids = label_ids(read_json(labels))
    rng = np.random.default_rng(20261128)
    rows = []
    for split in ("train", "val", "test"):
        for i, label in enumerate(ids):
            name = f"{split}-{i}.png"
            Image.fromarray(rng.integers(0, 256, (48, 48, 3), dtype=np.uint8)).save(output / name)
            rows.append(dict(sample_id=name, subject_id=f"synthetic-{split}", label_id=label, unit="image",
                             split=split, annotation_version="SYNTHETIC-ONLY-v1", path=name,
                             sha256=sha256(output / name)))
    split_path = output / "split.jsonl"
    split_path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    settings = parser().parse_args(["--split", str(split_path), "--data-root", str(output), "--labels", str(labels),
                                   "--output", str(output / "bundle"), "--model-version", "synthetic-smoke-only",
                                   "--smoke-test", "--epochs", "1", "--batch-size", "8"])
    train(settings)
    manifest = output / "bundle/manifest.json"
    predicted = predict(manifest, output / "test-0.png")
    subprocess.run([sys.executable, "-m", "vision.training.evaluate", "--manifest", str(manifest),
                    "--split", str(split_path), "--data-root", str(output), "--output", str(output / "evaluation.json")], check=True)
    # Tampering must fail before torch deserialization.
    original = read_json(manifest)
    original["weights"]["sha256"] = "0" * 64
    write_json(output / "bundle/tampered.json", original)
    try:
        predict(output / "bundle/tampered.json", output / "test-0.png")
    except ValueError as error:
        assert "SHA-256" in str(error)
    else:
        raise AssertionError("Corrupt weight manifest accepted")
    write_json(output / "smoke-result.json", dict(passed=True, purpose="synthetic pipeline verification only",
               real_expression_training=False, samples=24, trained_epochs=1, device="cpu",
               stages=["train", "save", "load", "predict", "evaluate", "reject_weight_tampering"], prediction=predicted))
    print("Synthetic pipeline smoke test passed; no real expression metrics claimed.")


if __name__ == "__main__":
    main()
