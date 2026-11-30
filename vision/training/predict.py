"""One UTF-8 JSON on stdout; diagnostics on stderr; nonzero exit on failure."""
import argparse
import json
from pathlib import Path
import sys

from .common import PREPROCESS, image_tensor, label_ids, read_json, result, sha256


def load_bundle(manifest_path, device="cpu"):
    import torch
    from torchvision.models import resnet18
    manifest_path = Path(manifest_path)
    manifest = read_json(manifest_path)
    if manifest.get("schema_version") != 1 or manifest.get("kind") != "resnet18":
        raise ValueError("Unsupported model manifest")
    if manifest.get("preprocessing") != PREPROCESS:
        raise ValueError("Unsupported preprocessing; must match training exactly")
    if not 0 <= manifest["threshold"] <= 1:
        raise ValueError("Invalid confidence threshold")
    table = read_json(manifest_path.parent / manifest["labels_file"])
    if label_ids(table) != manifest["label_order"] or table["label_version"] != manifest["label_version"]:
        raise ValueError("Label version/order mismatch")
    weight = manifest_path.parent / manifest["weights"]["file"]
    if sha256(weight) != manifest["weights"]["sha256"]:
        raise ValueError("Weight SHA-256 mismatch")
    model = resnet18(weights=None)
    model.fc = torch.nn.Linear(model.fc.in_features, len(manifest["label_order"]))
    model.load_state_dict(torch.load(weight, map_location="cpu", weights_only=True), strict=True)
    model.to(device).eval()
    return manifest, model


def predict(manifest_path, input_path, device="cpu"):
    manifest = read_json(manifest_path)
    if manifest.get("kind") == "fixture":
        if manifest.get("model_version") != "fixture-only":
            raise ValueError("Fixture must identify itself as fixture-only")
        from PIL import Image
        with Image.open(input_path) as image:
            image.load()
        return dict(schema_version=1, model_version="fixture-only", label_version=manifest["label_version"],
                    status="unknown", labels=[])
    import torch
    tensor = image_tensor(input_path)
    manifest, model = load_bundle(manifest_path, device)
    with torch.inference_mode():
        probabilities = model(tensor.unsqueeze(0).to(device)).softmax(1)[0].cpu().tolist()
    return result(probabilities, manifest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--input", required=True)
    parser.add_argument("--device", default="cpu", choices=["cpu", "cuda", "mps"])
    args = parser.parse_args()
    try:
        value = predict(args.manifest, args.input, args.device)
        print(json.dumps(value, ensure_ascii=False, allow_nan=False))
    except Exception as error:
        print(f"predict: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
