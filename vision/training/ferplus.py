"""Audit official FER+ votes; optionally import user-obtained FER2013 pixels."""
import argparse
from collections import Counter
import csv
import json
from pathlib import Path

from .common import sha256, write_json

EMOTIONS = ["neutral", "happiness", "surprise", "sadness", "anger", "disgust", "fear", "contempt"]
SOURCE_COMMIT = "ae2128abf776409c93e50cf7c9d87180673314e6"
SOURCE_URL = f"https://raw.githubusercontent.com/microsoft/FERPlus/{SOURCE_COMMIT}/fer2013new.csv"
SPLITS = {"Training": "train", "PublicTest": "val", "PrivateTest": "test"}


def choose_label(row):
    votes = [int(row[name]) for name in EMOTIONS + ["unknown", "NF"]]
    if any(v < 0 for v in votes):
        raise ValueError("Negative vote count")
    top = max(votes)
    # Our explicitly declared strict-majority policy, not a reproduction of CNTK preprocessing.
    if not top or votes.count(top) != 1 or top <= sum(votes) / 2:
        return None, "no_strict_majority"
    index = votes.index(top)
    return (EMOTIONS[index], None) if index < 8 else (None, "unknown_or_not_face")


def audit(rows, source):
    counts = {s: Counter() for s in SPLITS.values()}
    excluded = Counter()
    for row in rows:
        label, reason = choose_label(row)
        split = SPLITS[row["Usage"]]
        if label:
            counts[split][label] += 1
        else:
            excluded[reason] += 1
    return dict(source_url=SOURCE_URL, source_commit=SOURCE_COMMIT, source_sha256=sha256(source),
                annotation_rows=len(rows), majority_policy="unique winner > half of ALL votes; unknown/NF excluded",
                retained_counts={s: {name: count[name] for name in EMOTIONS} for s, count in counts.items()},
                excluded=dict(excluded), images_available=False, trained=False,
                unit="image", source_resolution=[48, 48], fps=None, speaking_context="not annotated",
                verified_subject_ids=False, subject_disjoint_verified=False,
                annotation_license="Microsoft FERPlus MIT; does not establish rights to FER2013 image content",
                image_source="https://www.kaggle.com/c/challenges-in-representation-learning-facial-expression-recognition-challenge/data",
                image_license="Must verify original data access/use terms before training or redistribution")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--annotations", required=True, help="official fer2013new.csv")
    p.add_argument("--audit-output", required=True)
    p.add_argument("--fer2013", help="optional original fer2013.csv with pixels, Usage columns")
    p.add_argument("--output", help="empty image/annotation directory for optional import")
    args = p.parse_args()
    with open(args.annotations, encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    report = audit(rows, args.annotations)
    if args.fer2013:
        from PIL import Image
        if not args.output:
            p.error("--fer2013 requires --output")
        output = Path(args.output)
        if output.exists() and any(output.iterdir()):
            raise ValueError("Import output must be empty")
        with open(args.fer2013, encoding="utf-8-sig", newline="") as stream:
            originals = list(csv.DictReader(stream))
        if len(originals) != len(rows):
            raise ValueError("FER and FER+ row counts differ; never join shuffled exports")
        prepared = []
        for index, (original, annotation) in enumerate(zip(originals, rows)):
            if original["Usage"] != annotation["Usage"]:
                raise ValueError(f"Usage mismatch at row {index}")
            label, _ = choose_label(annotation)
            if label:
                expected = f"fer{index:07d}.png"
                if annotation["Image name"] != expected:
                    raise ValueError(f"Image name/order mismatch at row {index}")
                pixels = bytes(int(x) for x in original["pixels"].split())
                if len(pixels) != 48 * 48:
                    raise ValueError(f"Invalid pixel count at row {index}")
                prepared.append((index, label, pixels, original["Usage"], expected))
        output.mkdir(parents=True, exist_ok=True)
        records = []
        for index, label, pixels, usage, name in prepared:
            Image.frombytes("L", (48, 48), pixels).save(output / name)
            records.append(dict(annotation_version="ferplus-strict-majority-v1", sample_id=f"fer-{index}",
                                subject_id=None, unit="image", path=name, label_id=label,
                                split=SPLITS[usage], sha256=sha256(output / name)))
        (output / "split.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
        report.update(images_available=True, imported_images=len(records), fer2013_sha256=sha256(args.fer2013))
    write_json(args.audit_output, report)


if __name__ == "__main__":
    main()
