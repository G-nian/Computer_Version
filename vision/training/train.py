"""ResNet-18 ImageNet backbone + trained linear head; image baseline only."""
import argparse
import copy
import platform
import random
import shutil
import sys
from pathlib import Path

from .common import PREPROCESS, image_tensor, label_ids, metrics, read_json, sha256, write_json
from .data import read_records, validate


def train(args):
    import torch
    import torchvision
    from torchvision.models import ResNet18_Weights, resnet18
    if args.epochs < 1 or args.batch_size < 1 or args.lr <= 0 or not 0 <= args.threshold <= 1:
        raise ValueError("Invalid training hyperparameters")
    output = Path(args.output)
    if output.exists() and any(output.iterdir()):
        raise ValueError("Output must be empty; preserve previous model versions")
    table = read_json(args.labels)
    ids = label_ids(table)
    if len(ids) < 8:
        raise ValueError("At least eight declared classes required")
    if args.base_labels:
        old = label_ids(read_json(args.base_labels))
        if ids[:len(old)] != old:
            raise ValueError("Expanded labels must preserve original IDs and order as prefix")
    rows = read_records(args.split)
    audit = validate(rows, args.data_root, ids, allow_missing_subjects=args.allow_missing_subjects)
    if any(not n for values in audit["counts"].values() for n in values.values()):
        raise ValueError("Every declared class needs train, val and test support")
    if not args.smoke_test and not args.data_license:
        raise ValueError("Record --data-license before real training")
    random.seed(args.seed)
    torch.manual_seed(args.seed)
    torch.set_num_threads(args.threads)
    torch.use_deterministic_algorithms(True)
    weights = None if args.smoke_test else ResNet18_Weights.IMAGENET1K_V1
    model = resnet18(weights=weights)
    model.fc = torch.nn.Identity()
    model.eval().to(args.device)
    feature_sets = {}
    for split in ("train", "val"):
        selected = [row for row in rows if row["split"] == split]
        features = []
        with torch.inference_mode():
            for start in range(0, len(selected), args.batch_size):
                batch = selected[start:start + args.batch_size]
                tensors = torch.stack([image_tensor(Path(args.data_root) / row["path"]) for row in batch])
                features.append(model(tensors.to(args.device)).cpu())
        # Clone outside inference mode so gradients for head weights can be saved.
        feature_sets[split] = (torch.cat(features).clone(), torch.tensor([ids.index(r["label_id"]) for r in selected]))
    head = torch.nn.Linear(512, len(ids))
    optimizer = torch.optim.AdamW(head.parameters(), lr=args.lr, weight_decay=0.01)
    best_f1, history, best_state = -1, [], None
    features, targets = feature_sets["train"]
    for epoch in range(args.epochs):
        head.train()
        total_loss = 0.0
        for indices in torch.randperm(len(targets)).split(args.batch_size):
            optimizer.zero_grad()
            loss = torch.nn.functional.cross_entropy(head(features[indices]), targets[indices])
            loss.backward()
            optimizer.step()
            total_loss += loss.item() * len(indices)
        head.eval()
        with torch.inference_mode():
            val_features, val_targets = feature_sets["val"]
            predicted = head(val_features).argmax(1).tolist()
        report = metrics([ids[i] for i in val_targets.tolist()], [ids[i] for i in predicted], ids)
        history.append(dict(epoch=epoch + 1, train_loss=total_loss / len(targets), val_macro_f1=report["macro_f1"]))
        print(history[-1], file=sys.stderr)
        if report["macro_f1"] > best_f1:
            best_f1, best_state = report["macro_f1"], copy.deepcopy(head.state_dict())
    head.load_state_dict(best_state)
    model = model.cpu()
    model.fc = head
    output.mkdir(parents=True, exist_ok=True)
    torch.save(model.state_dict(), output / "model.pt")
    shutil.copyfile(args.labels, output / "labels.json")
    shutil.copyfile(args.split, output / "split.jsonl")
    manifest = dict(schema_version=1, kind="resnet18", model_version=args.model_version,
                    label_version=table["label_version"], labels_file="labels.json", label_order=ids,
                    preprocessing=PREPROCESS, threshold=args.threshold,
                    threshold_note="Predeclared confidence cutoff; not calibrated OOD detection",
                    weights=dict(file="model.pt", sha256=sha256(output / "model.pt")),
                    split_file="split.jsonl", split_sha256=sha256(output / "split.jsonl"),
                    evaluation_only=bool(args.smoke_test), data_license=args.data_license,
                    subject_disjoint_verified=audit["subject_disjoint_verified"])
    write_json(output / "manifest.json", manifest)
    write_json(output / "training.json", dict(
        config=vars(args), history=history, best_validation_macro_f1=best_f1, data_audit=audit,
        pretrained="NONE: SYNTHETIC PIPELINE TEST ONLY" if args.smoke_test else "ResNet18_Weights.IMAGENET1K_V1",
        backbone_frozen=True, test_used_for_selection=False,
        environment=dict(python=platform.python_version(), platform=platform.platform(),
                         torch=torch.__version__, torchvision=torchvision.__version__, device=args.device,
                         accelerator=torch.cuda.get_device_name(0) if args.device == "cuda" else platform.processor())))
    return manifest


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("split", "data-root", "labels", "output", "model-version"):
        p.add_argument("--" + name, required=True)
    p.add_argument("--base-labels")
    p.add_argument("--data-license")
    p.add_argument("--allow-missing-subjects", action="store_true", help="Explicitly marks evaluation NOT subject-disjoint")
    p.add_argument("--smoke-test", action="store_true", help="Random backbone, only for synthetic pipeline checks")
    p.add_argument("--device", choices=["cpu", "cuda", "mps"], default="cpu")
    p.add_argument("--epochs", type=int, default=20)
    p.add_argument("--batch-size", type=int, default=32)
    p.add_argument("--lr", type=float, default=0.001)
    p.add_argument("--threshold", type=float, default=0.5)
    p.add_argument("--seed", type=int, default=20261128)
    p.add_argument("--threads", type=int, default=4)
    return p


if __name__ == "__main__":
    train(parser().parse_args())
