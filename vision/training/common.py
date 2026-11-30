"""Shared validation, preprocessing and metrics; no services or camera access."""
import hashlib
import json
import math
from pathlib import Path


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def label_ids(table):
    ids = [row["label_id"] for row in table["labels"]]
    if not ids or len(ids) != len(set(ids)) or any(not isinstance(x, str) or not x for x in ids):
        raise ValueError("labels must have unique, nonempty string label_id values")
    if table.get("task") != "single_label_image" or not table.get("label_version"):
        raise ValueError("Only versioned single-label image tables are supported")
    return ids


PREPROCESS = {
    "input_type": "image", "crop": "pre_cropped_face_no_detector",
    "resize": [224, 224], "interpolation": "bilinear", "antialias": True,
    "channel_order": "RGB", "scale": 255.0,
    "mean": [0.485, 0.456, 0.406], "std": [0.229, 0.224, 0.225],
    "exif_transpose": True,
}


def transform():
    from torchvision import transforms
    return transforms.Compose([
        transforms.Resize((224, 224), interpolation=transforms.InterpolationMode.BILINEAR, antialias=True),
        transforms.ToTensor(), transforms.Normalize(PREPROCESS["mean"], PREPROCESS["std"]),
    ])


def image_tensor(path):
    from PIL import Image, ImageOps
    with Image.open(path) as image:
        image.load()
        return transform()(ImageOps.exif_transpose(image).convert("RGB"))


def metrics(truth, predictions, ids):
    if len(truth) != len(predictions) or not truth:
        raise ValueError("Metrics require equal, nonempty truth and prediction lists")
    index = {name: i for i, name in enumerate(ids)}
    matrix = [[0 for _ in ids] for _ in ids]
    for actual, predicted in zip(truth, predictions):
        matrix[index[actual]][index[predicted]] += 1
    rows = []
    for i, name in enumerate(ids):
        tp = matrix[i][i]
        support = sum(matrix[i])
        predicted_count = sum(row[i] for row in matrix)
        precision = tp / predicted_count if predicted_count else 0.0
        recall = tp / support if support else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        rows.append(dict(label_id=name, precision=precision, recall=recall, f1=f1, support=support))
    return dict(n=len(truth), accuracy=sum(matrix[i][i] for i in range(len(ids))) / len(truth),
                macro_f1=sum(row["f1"] for row in rows) / len(ids), per_class=rows,
                label_order=ids, confusion_matrix=matrix, matrix_axes="rows=true, columns=predicted",
                zero_division=0, macro_average="all declared labels including zero-support labels")


WEAK_CANDIDATE_MIN_SCORE = 0.4


def result(probabilities, manifest):
    if len(probabilities) != len(manifest["label_order"]):
        raise ValueError("Output dimension does not match labels")
    if any(not math.isfinite(x) or not 0 <= x <= 1 for x in probabilities):
        raise ValueError("Invalid model probabilities")
    best = max(range(len(probabilities)), key=probabilities.__getitem__)
    score = probabilities[best]
    unique = sum(value == score for value in probabilities) == 1
    confirmed = unique and score >= manifest["threshold"]
    label = {"label_id": manifest["label_order"][best], "score": score}
    prediction = dict(schema_version=1, model_version=manifest["model_version"],
                      label_version=manifest["label_version"], status="ok" if confirmed else "unknown",
                      labels=[label] if confirmed else [])
    if unique and not confirmed and score >= WEAK_CANDIDATE_MIN_SCORE:
        prediction["candidate"] = label
    return prediction
