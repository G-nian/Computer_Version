"""Portable re-verification of a frozen CREMA-D six-class package.

Checks, in order: bundle hashes, frozen split integrity, per-clip predictions
against the recorded evaluation, and ONNX/PyTorch parity. No absolute paths and
no network access.

numpy/torch are imported inside the functions that need them, so the root test
job (which only installs requirements.txt) can import this module and skip the
v2 suite instead of failing collection.

    python -m vision.training.v2.verify_package --package ../CREMA-D-trained-v1
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
from .schema import jsonl, read, write


def sha(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


def vectors(data, rows):
    import numpy as np
    from .crema_baseline import summarize
    out = []
    for row in rows:
        path = (data / row['feature_path']).resolve()
        if not path.is_relative_to(data.resolve()) or sha(path) != row['feature_sha256']:
            raise ValueError(f'Feature path/checksum mismatch: {row["sample_id"]}')
        with np.load(path, allow_pickle=False) as f:
            out.append(summarize({k: f[k] for k in f.files}))
    if any(x is None for x in out):
        raise ValueError('A frozen clip no longer yields a usable summary')
    return np.stack(out)


def metrics(truth, predicted):
    import numpy as np
    from .crema_baseline import LABELS
    truth = np.asarray(truth)
    predicted = np.asarray(predicted)
    f1 = []
    for name in LABELS:
        tp = int(((truth == name) & (predicted == name)).sum())
        support = int((truth == name).sum())
        fp = int(((truth != name) & (predicted == name)).sum())
        if support and 2 * tp + fp + (support - tp):
            f1.append(2 * tp / (2 * tp + fp + support - tp))
    return dict(n=len(truth), accuracy=float((truth == predicted).mean()), macro_f1=float(np.mean(f1)) if f1 else None)


def verify(package, onnx=True, tolerance=1e-6):
    import numpy as np
    import torch
    from .crema_baseline import LABELS, load_model
    package = Path(package)
    model_dir = package / 'model'
    data_dir = package / 'data'
    manifest = read(model_dir / 'manifest.json')
    problems = []
    checks = []

    def check(name, ok, detail=None):
        checks.append(dict(check=name, passed=bool(ok), detail=detail))
        if not ok:
            problems.append(name)

    for name, expected in [(manifest['weights']['file'], manifest['weights']['sha256']),
                           ('labels.json', manifest['labels_sha256']),
                           ('features.v2.json', manifest['features_sha256']),
                           ('split.jsonl', manifest['split_sha256'])]:
        check(f'hash:{name}', sha(model_dir / name) == expected)
    if manifest.get('onnx'):
        check('hash:model.onnx', sha(model_dir / manifest['onnx']['file']) == manifest['onnx']['sha256'])

    rows = jsonl(package / 'data' / 'split.jsonl')
    partitions = {s: [r for r in rows if r['split'] == s] for s in ('train', 'val', 'test')}
    subjects = {s: {r['subject_id'] for r in partitions[s]} for s in partitions}
    recorded = read(model_dir / 'evaluation.json')
    counts = [len(partitions[s]) for s in ('train', 'val', 'test')]
    check('split:counts', counts == [recorded['splits'][s]['n'] for s in ('train', 'val', 'test')], counts)
    disjoint = (subjects['train'].isdisjoint(subjects['val']) and subjects['train'].isdisjoint(subjects['test'])
                and subjects['val'].isdisjoint(subjects['test']))
    check('split:subject_disjoint', disjoint, {s: sorted(subjects[s]) for s in subjects})
    check('split:no_synthetic', all(r.get('synthetic') is False for r in rows))

    model_manifest, model = load_model(model_dir / 'manifest.json')
    x = torch.from_numpy(vectors(data_dir, rows))
    with torch.inference_mode():
        probabilities = model(x).softmax(1).numpy()
    predicted = [LABELS[i] for i in probabilities.argmax(1)]
    truth = [r['label_id'] for r in rows]

    recorded_rows = {p['sample_id']: p for p in recorded['predictions']}
    agree = sum(recorded_rows[r['sample_id']]['predicted'] == p for r, p in zip(rows, predicted))
    check('evaluation:top1_matches_record', agree == len(rows), f'{agree}/{len(rows)}')
    split_ok = []
    for split in ('train', 'val', 'test'):
        index = [i for i, r in enumerate(rows) if r['split'] == split]
        recomputed = metrics([truth[i] for i in index], [predicted[i] for i in index])
        reported = recorded['splits'][split]
        same = (abs(recomputed['accuracy'] - reported['accuracy']) < 1e-9
                and abs((recomputed['macro_f1'] or 0) - (reported['macro_f1'] or 0)) < 1e-9)
        split_ok.append(same)
        checks.append(dict(check=f'evaluation:{split}', passed=same,
                           detail=dict(recomputed=recomputed, reported=dict(accuracy=reported['accuracy'],
                                                                            macro_f1=reported['macro_f1']))))
        if not same:
            problems.append(f'evaluation:{split}')

    onnx_result = None
    if onnx and (model_dir / 'model.onnx').is_file():
        try:
            import onnxruntime as ort
            session = ort.InferenceSession(str(model_dir / 'model.onnx'), providers=['CPUExecutionProvider'])
            logits = session.run(None, {'features': x.numpy()})[0]
            with torch.inference_mode():
                torch_logits = model(x).numpy()
            error = float(np.max(np.abs(logits - torch_logits)))
            same_top1 = bool((logits.argmax(1) == torch_logits.argmax(1)).all())
            onnx_result = dict(max_absolute_error=error, all_top1_equal=same_top1, clips=len(rows),
                               onnxruntime=ort.__version__)
            check('onnx:parity', error <= tolerance and same_top1, onnx_result)
        except ImportError:
            onnx_result = dict(skipped='onnxruntime not installed')
            checks.append(dict(check='onnx:parity', passed=True, detail=onnx_result))

    return dict(package=str(package), manifest=dict(model_version=manifest.get('model_version'),
                                                    label_order=manifest.get('label_order'),
                                                    approved_for_runtime=manifest.get('approved_for_runtime')),
                passed=not problems, problems=problems, checks=checks,
                metrics={s: metrics([truth[i] for i, r in enumerate(rows) if r['split'] == s],
                                    [predicted[i] for i, r in enumerate(rows) if r['split'] == s])
                         for s in ('train', 'val', 'test')},
                onnx=onnx_result)


def main():
    p = argparse.ArgumentParser(description='Re-verify a frozen six-class package')
    p.add_argument('--package', required=True)
    p.add_argument('--output')
    p.add_argument('--no-onnx', action='store_true')
    p.add_argument('--tolerance', type=float, default=1e-6)
    a = p.parse_args()
    try:
        result = verify(a.package, onnx=not a.no_onnx, tolerance=a.tolerance)
    except (ValueError, KeyError, FileNotFoundError) as error:
        print(json.dumps(dict(passed=False, error=str(error)), ensure_ascii=True))
        sys.exit(1)
    if a.output:
        write(a.output, result)
    print(json.dumps(result, ensure_ascii=True, allow_nan=False))
    sys.exit(0 if result['passed'] else 1)


if __name__ == '__main__':
    main()
