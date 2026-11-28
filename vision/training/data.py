"""Validate annotations and create reproducible subject-disjoint splits."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import random

from .common import label_ids, read_json, sha256, write_json


def read_records(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def validate(rows, root, ids, require_split=True, allow_missing_subjects=False):
    from PIL import Image, ImageOps
    if not rows:
        raise ValueError("Empty annotation list")
    samples, subjects, files, pixels = set(), {}, {}, {}
    root = Path(root).resolve()
    counts = {split: Counter() for split in ("train", "val", "test")}
    for row in rows:
        sample = row.get("sample_id")
        if not isinstance(sample, str) or not sample or sample in samples:
            raise ValueError("Missing or duplicate sample_id")
        samples.add(sample)
        if row.get("unit") != "image" or row.get("label_id") not in ids:
            raise ValueError(f"{sample}: invalid unit or label_id")
        if not row.get("annotation_version"):
            raise ValueError(f"{sample}: annotation_version required")
        subject = row.get("subject_id")
        if not subject and not allow_missing_subjects:
            raise ValueError(f"{sample}: verified subject_id required; do not invent a person per image")
        split = row.get("split")
        if require_split and split not in counts:
            raise ValueError(f"{sample}: split must be train, val or test")
        if subject:
            if subject in subjects and subjects[subject] != split:
                raise ValueError(f"Subject leakage: {subject}")
            subjects[subject] = split
        path = (root / row["path"]).resolve()
        if not path.is_relative_to(root):
            raise ValueError(f"{sample}: image path escapes data root")
        digest = sha256(path)
        if row.get("sha256") and digest != row["sha256"]:
            raise ValueError(f"{sample}: image checksum mismatch")
        if digest in files:
            raise ValueError(f"Duplicate image: {sample}, {files[digest]}")
        files[digest] = sample
        with Image.open(path) as image:
            image.load()
            rgb = ImageOps.exif_transpose(image).convert("RGB")
            pixel_hash = hashlib.sha256(str(rgb.size).encode() + rgb.tobytes()).hexdigest()
        if pixel_hash in pixels:
            raise ValueError(f"Duplicate decoded pixels: {sample}, {pixels[pixel_hash]}")
        pixels[pixel_hash] = sample
        if require_split:
            counts[split][row["label_id"]] += 1
    return dict(samples=len(rows), verified_subjects=len(subjects),
                missing_subject_samples=sum(not row.get("subject_id") for row in rows),
                subject_disjoint_verified=all(row.get("subject_id") for row in rows),
                counts={split: {label: count[label] for label in ids} for split, count in counts.items()})


def subject_split(rows, seed=20261128):
    subjects = sorted({row.get("subject_id") for row in rows if row.get("subject_id")})
    if any(not row.get("subject_id") for row in rows) or len(subjects) < 3:
        raise ValueError("At least three verified subjects required for subject split")
    random.Random(seed).shuffle(subjects)
    n_test = max(1, round(len(subjects) * 0.15))
    n_val = max(1, round(len(subjects) * 0.15))
    mapping = {s: "test" if i < n_test else "val" if i < n_test + n_val else "train"
               for i, s in enumerate(subjects)}
    return [dict(row, split=mapping[row["subject_id"]]) for row in sorted(rows, key=lambda x: x["sample_id"])]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--annotations", required=True)
    parser.add_argument("--data-root", required=True)
    parser.add_argument("--labels", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--seed", type=int, default=20261128)
    args = parser.parse_args()
    rows = read_records(args.annotations)
    ids = label_ids(read_json(args.labels))
    validate(rows, args.data_root, ids, require_split=False)
    rows = subject_split(rows, args.seed)
    report = validate(rows, args.data_root, ids)
    # Do not silently choose a seed based on held-out performance.
    if any(not value for values in report["counts"].values() for value in values.values()):
        raise ValueError("A split lacks a class. Collect more subjects or document a predeclared split; no output written.")
    for row in rows:
        row["sha256"] = sha256(Path(args.data_root) / row["path"])
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
    write_json(str(output) + ".audit.json", dict(report, seed=args.seed, split_sha256=sha256(output)))


if __name__ == "__main__":
    main()
