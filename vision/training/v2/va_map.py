"""Valence/arousal -> discrete emotion, with an explicit untrained prior.

Two modes that must never be reported as the same thing:

1. ``prior`` - a declared, hand-set circumplex prototype table. It orders
   candidates and nothing else. It has no accuracy, no calibration and no
   cross-subject validity, and every output says so.
2. ``fit`` - a diagonal Gaussian discriminant fitted on real
   (valence, arousal, single label) annotations, split by subject. It refuses
   to run without enough subjects and clips, and never turns unobserved
   classes into negative targets.

VA alone cannot separate several project classes (fear/anger/frustration,
happiness/amusement/engagement). ``identifiability`` measures that collapse
so the limitation is a number instead of a disclaimer.
"""
import argparse
from pathlib import Path
import json
import numpy as np
from .schema import ROOT, jsonl, read, table, write

PRIOR = ROOT / 'va-prior.v1.json'
NOTE = 'Untrained design prior: ordering only, no accuracy or calibration claim'


def load_prior(path=PRIOR):
    value = read(path)
    if value.get('kind') != 'va-prototype-prior' or value.get('status') != 'uncalibrated_design_prior':
        raise ValueError('Unexpected VA prior kind/status')
    ids = [c['label_id'] for c in value['classes']]
    declared = [r['label_id'] for r in table()['labels']]
    if ids != declared:
        raise ValueError('VA prior must list exactly the declared label order')
    for row in value['classes']:
        for key in ('valence', 'arousal', 'sigma_scale'):
            v = row.get(key)
            if not isinstance(v, (int, float)) or not np.isfinite(v):
                raise ValueError(f'Invalid prior coordinate: {row["label_id"]}/{key}')
        if not -1 <= row['valence'] <= 1 or not -1 <= row['arousal'] <= 1:
            raise ValueError('Prior coordinates must stay inside [-1,1]')
        if row['sigma_scale'] <= 0:
            raise ValueError('sigma_scale must be positive')
    if value['sigma']['valence'] <= 0 or value['sigma']['arousal'] <= 0:
        raise ValueError('Invalid global sigma')
    return value


def _va(valence, arousal):
    for name, v in (('valence', valence), ('arousal', arousal)):
        if not isinstance(v, (int, float)) or not np.isfinite(v) or not -1 <= v <= 1:
            raise ValueError(f'{name} must be a finite number in [-1,1]')
    return float(valence), float(arousal)


def _logits(valence, arousal, prior):
    sv0, sa0 = prior['sigma']['valence'], prior['sigma']['arousal']
    out = []
    for row in prior['classes']:
        sv, sa = sv0 * row['sigma_scale'], sa0 * row['sigma_scale']
        out.append(-0.5 * (((valence - row['valence']) / sv) ** 2 + ((arousal - row['arousal']) / sa) ** 2)
                   - np.log(sv * sa))
    return np.asarray(out, dtype=float)


def posterior(valence, arousal, prior, temperature=1.0, margin=0.10):
    valence, arousal = _va(valence, arousal)
    if temperature <= 0:
        raise ValueError('temperature must be positive')
    logits = _logits(valence, arousal, prior) / temperature
    logits = logits - logits.max()
    p = np.exp(logits)
    p = p / p.sum()
    order = np.argsort(-p)
    ids = [prior['classes'][i]['label_id'] for i in order]
    ranked = [dict(label_id=i, probability=float(p[j])) for i, j in zip(ids, order)]
    top = ranked[0]['probability']
    second = ranked[1]['probability']
    entropy = float(-np.sum(p * np.log2(np.maximum(p, 1e-12))) / np.log2(len(p)))
    return dict(status='prior_untrained', mode='va_prior', prior_version=prior['version'],
                input=dict(valence=valence, arousal=arousal), candidates=ranked,
                top=ranked[0]['label_id'], margin=float(top - second),
                ambiguous=bool(top - second < margin), entropy_normalized=entropy, note=NOTE)


def _overlap(a, b, prior):
    sv0, sa0 = prior['sigma']['valence'], prior['sigma']['arousal']
    sv = sv0 * np.sqrt(a['sigma_scale'] * b['sigma_scale'])
    sa = sa0 * np.sqrt(a['sigma_scale'] * b['sigma_scale'])
    d2 = ((a['valence'] - b['valence']) / sv) ** 2 + ((a['arousal'] - b['arousal']) / sa) ** 2
    return float(np.exp(-d2 / 8))


def _regions(rows, prior, threshold):
    parent = list(range(len(rows)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            if _overlap(rows[i], rows[j], prior) >= threshold:
                ri, rj = find(i), find(j)
                if ri != rj:
                    parent[ri] = rj
    buckets = {}
    for i in range(len(rows)):
        buckets.setdefault(find(i), []).append(rows[i]['label_id'])
    return sorted(buckets.values(), key=len, reverse=True)


def identifiability(prior, threshold=0.8):
    rows = prior['classes']
    ids = [r['label_id'] for r in rows]
    pairs, direct = [], []
    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            value = _overlap(rows[i], rows[j], prior)
            if value >= 0.5:
                pairs.append(dict(a=ids[i], b=ids[j], overlap=value))
            if value >= threshold:
                direct.append(dict(a=ids[i], b=ids[j], overlap=value))
    confusable = {name: [p['b'] if p['a'] == name else p['a'] for p in direct if name in (p['a'], p['b'])]
                  for name in ids}
    sweep = []
    for level in (0.9, 0.8, 0.7, 0.6, 0.5):
        regions = _regions(rows, prior, level)
        sweep.append(dict(threshold=level, regions=len(regions), largest=max(len(g) for g in regions)))
    return dict(status='prior_internal_analysis', prior_version=prior['version'],
                method='Bhattacharyya overlap of the declared Gaussian prototypes with geometric-mean sigma; '
                       'confusable_with lists direct overlaps only; regions use single-link closure at each threshold',
                threshold=threshold, classes=len(ids),
                confusable_with={k: v for k, v in confusable.items() if v},
                direct_pairs=sorted(direct, key=lambda p: -p['overlap']),
                pairs=sorted(pairs, key=lambda p: -p['overlap']),
                regions_vs_threshold=sweep,
                regions=[dict(group=f'g{i + 1}', members=g) for i, g in enumerate(_regions(rows, prior, threshold))],
                summary=dict(classes=len(ids), direct_collapsed_pairs=len(direct),
                             regions_at_threshold=len(_regions(rows, prior, threshold)),
                             note='Direct pairs above threshold are not separable by VA alone; '
                                  'regions_vs_threshold shows how the count collapses as the cutoff loosens'))


def roundtrip(labels, prior, margin=0.10):
    known = {r['label_id'] for r in prior['classes']}
    unknown = [x for x in labels if x not in known]
    if unknown:
        raise ValueError(f'Unknown labels: {unknown}')
    rows = {r['label_id']: r for r in prior['classes']}
    per = []
    for name in labels:
        result = posterior(rows[name]['valence'], rows[name]['arousal'], prior, margin=margin)
        point = next(c for c in result['candidates'] if c['label_id'] == name)
        per.append(dict(label_id=name, prototype_probability=point['probability'],
                        top1=result['top'], recovered=result['top'] == name,
                        confused_with=[c['label_id'] for c in result['candidates']
                                       if c['label_id'] != name and c['probability'] >= 0.15]))
    ok = [r for r in per if r['recovered']]
    return dict(status='prior_roundtrip_synthetic', prior_version=prior['version'],
                method='Prototype VA is mapped back through the same prior; this measures prior self-consistency, not recognition',
                labels=list(labels), per_class=per,
                summary=dict(n=len(per), recovered=len(ok),
                             mean_prototype_probability=float(np.mean([r['prototype_probability'] for r in per])),
                             note='A class that fails roundtrip cannot be recovered from VA alone'))


def recovery(labels, prior, noise=0.2, draws=2000, seed=20261205):
    """How often a prototype survives its own VA noise. Prior-internal, not recognition."""
    if noise < 0:
        raise ValueError('noise must be non-negative')
    if draws < 1:
        raise ValueError('draws must be positive')
    rows = {r['label_id']: r for r in prior['classes']}
    unknown = [x for x in labels if x not in rows]
    if unknown:
        raise ValueError(f'Unknown labels: {unknown}')
    rng = np.random.default_rng(seed)
    sv0, sa0 = prior['sigma']['valence'], prior['sigma']['arousal']
    per = []
    for name in labels:
        row = rows[name]
        samples = rng.normal([row['valence'], row['arousal']], noise, size=(draws, 2))
        samples = np.clip(samples, -1, 1)
        hits, top_of = 0, {}
        for v, a in samples:
            logits = _logits(v, a, prior)
            idx = int(np.argmax(logits))
            top = prior['classes'][idx]['label_id']
            hits += top == name
            top_of[top] = top_of.get(top, 0) + 1
        ranked = sorted(top_of.items(), key=lambda kv: -kv[1])
        per.append(dict(label_id=name, draws=draws, noise=noise,
                        recovery_rate=hits / draws,
                        labelled_as=[dict(label_id=k, share=v / draws) for k, v in ranked[:3] if k != name]))
    rate = float(np.mean([r['recovery_rate'] for r in per]))
    return dict(status='prior_internal_simulation', prior_version=prior['version'],
                method='Gaussian VA noise around declared prototypes, mapped back through the same prior; '
                       'no face, video or annotation data is involved',
                caveat='A recovery rate below 1 means the class is not identifiable from VA alone at this noise level',
                noise=noise, labels=list(labels), per_class=per,
                summary=dict(n=len(per), mean_recovery_rate=rate,
                             best=max(per, key=lambda r: r['recovery_rate'])['label_id'],
                             worst=min(per, key=lambda r: r['recovery_rate'])['label_id'],
                             threshold_used=None))


def _softmax(x):
    x = x - x.max(1, keepdims=True)
    e = np.exp(x)
    return e / e.sum(1, keepdims=True)


def _f1(truth, pred, ids):
    rows = []
    for name in ids:
        tp = int(((truth == name) & (pred == name)).sum())
        support = int((truth == name).sum())
        fp = int(((truth != name) & (pred == name)).sum())
        fn = support - tp
        rows.append(dict(label_id=name, support=support, f1=2 * tp / (2 * tp + fp + fn) if support and 2 * tp + fp + fn else None))
    defined = [r['f1'] for r in rows if r['f1'] is not None]
    return (float(np.mean(defined)) if defined else None), rows


def _ece(truth, prob, ids, bins=10):
    pred = [ids[i] for i in prob.argmax(1)]
    conf = prob.max(1)
    correct = np.asarray([p == t for p, t in zip(pred, truth)])
    error = 0.0
    for i in range(bins):
        mask = (conf >= i / bins) & (conf < (i + 1) / bins if i < bins - 1 else conf <= 1)
        if mask.any():
            error += mask.mean() * abs(correct[mask].mean() - conf[mask].mean())
    return float(error)


def _va_rows(rows, ids):
    usable, excluded = [], dict(no_va=0, not_labeled=0, multi_label=0)
    for row in rows:
        if row.get('valence') is None or row.get('arousal') is None:
            excluded['no_va'] += 1
            continue
        if row.get('label_state') != 'labeled':
            excluded['not_labeled'] += 1
            continue
        labels = row.get('labels') or []
        if len(labels) != 1:
            excluded['multi_label'] += 1
            continue
        v, a = _va(row['valence'], row['arousal'])
        usable.append(dict(subject_id=row['subject_id'], valence=v, arousal=a, label=labels[0],
                           synthetic=bool(row.get('synthetic'))))
    for r in usable:
        if r['label'] not in ids:
            raise ValueError('Unknown label in VA annotations')
    return usable, excluded


def fit(rows, prior, seed=20261205, min_clips=60, min_subjects=3, lambdas=(0.2, 0.5, 0.8)):
    ids = [r['label_id'] for r in prior['classes']]
    usable, excluded = _va_rows(rows, ids)
    subjects = sorted({r['subject_id'] for r in usable})
    if len(usable) < min_clips:
        raise ValueError(f'VA fit needs >= {min_clips} labeled clips with real VA; got {len(usable)}')
    if len(subjects) < min_subjects:
        raise ValueError(f'VA fit needs >= {min_subjects} subjects; got {len(subjects)}')
    rng = np.random.default_rng(seed)
    order = list(rng.permutation(len(subjects)))
    shuffled = [subjects[i] for i in order]
    n_test = max(1, int(round(0.2 * len(subjects))))
    n_val = max(1, int(round(0.2 * len(subjects))))
    if len(subjects) - n_test - n_val < 1:
        raise ValueError('Not enough subjects for a train/validation/test split')
    test_subjects = set(shuffled[:n_test])
    val_subjects = set(shuffled[n_test:n_test + n_val])
    train = [r for r in usable if r['subject_id'] not in test_subjects | val_subjects]
    val = [r for r in usable if r['subject_id'] in val_subjects]
    test = [r for r in usable if r['subject_id'] in test_subjects]
    walk = [r['label_id'] for r in table()['labels']]
    active = [i for i, name in enumerate(walk) if any(r['label'] == name for r in train)]
    if len(active) < 2:
        raise ValueError('At least two classes are needed in the training subjects')

    def stats(part, shrink):
        x = np.asarray([[r['valence'], r['arousal']] for r in part])
        names = [walk[i] for i in active]
        pooled = np.maximum(x.var(0), 1e-3)
        means, variances, priors = [], [], []
        for name in names:
            sub = np.asarray([[r['valence'], r['arousal']] for r in part if r['label'] == name])
            if len(sub) >= 2:
                means.append(sub.mean(0))
                variances.append(shrink * sub.var(0) + (1 - shrink) * pooled)
            else:
                means.append(sub.mean(0) if len(sub) else pooled * 0)
                variances.append(pooled)
            priors.append(len(sub) / len(part))
        return np.asarray(means), np.asarray(variances), np.asarray(priors)

    def scores(model, part):
        means, variances, priors = model
        x = np.asarray([[r['valence'], r['arousal']] for r in part])
        logp = (-0.5 * (((x[:, None, :] - means[None]) ** 2) / variances[None]).sum(2)
                - 0.5 * np.log(variances).sum(1)[None] + np.log(np.maximum(priors, 1e-9))[None])
        prob = _softmax(logp)
        names = [walk[i] for i in active]
        truth = [r['label'] for r in part]
        pred = [names[i] for i in prob.argmax(1)]
        return prob, truth, pred, names

    best = None
    tried = []
    for shrink in lambdas:
        model = stats(train, shrink)
        prob, truth, pred, names = scores(model, val)
        f1, _ = _f1(np.asarray(truth), np.asarray(pred), names)
        key = f1 if f1 is not None else 0.0
        tried.append(dict(shrinkage=shrink, val_macro_f1_supported=key))
        if best is None or key > best['f1'] + 1e-12:
            best = dict(f1=key, shrink=shrink, model=model)
    unseen_in_test = sorted({r['label'] for r in test} - {walk[i] for i in active})
    test_used = [r for r in test if r['label'] in {walk[i] for i in active}]
    prob, truth, pred, names = scores(best['model'], test_used)
    macro_f1, per_class = _f1(np.asarray(truth), np.asarray(pred), names)
    means, variances, priors = best['model']
    return dict(
        status='trained_on_synthetic_fixture' if any(r['synthetic'] for r in usable) else 'trained_on_real_va_annotations',
        mode='va_discriminant', prior_version=prior['version'],
        claim='Accuracy is only meaningful for the observed split; it is not a cross-domain or population estimate',
        classes=[walk[i] for i in active],
        unobserved_labels=[n for n in walk if n not in {walk[i] for i in active}],
        test_labels_absent_from_train=dict(labels=unseen_in_test, excluded_rows=len(test) - len(test_used),
                                           policy='A class never seen in training subjects is excluded, not scored as a negative'),
        split=dict(seed=seed, subjects=subjects, train=len(train), val=len(val), test=len(test_used),
                   train_subjects=sorted({r['subject_id'] for r in train}),
                   val_subjects=sorted(val_subjects), test_subjects=sorted(test_subjects)),
        excluded=excluded, shrinkage=best['shrink'], shrinkage_candidates=tried, n_clips=len(usable),
        metrics=dict(test_n=len(test_used), accuracy=float(np.mean([p == t for p, t in zip(pred, truth)])),
                     macro_f1_supported=macro_f1, ece_top_label=_ece(np.asarray(truth), prob, names),
                     per_class=per_class,
                     confusion={t: {p: int(sum(1 for a, b in zip(truth, pred) if a == t and b == p))
                                    for p in names} for t in names}),
        model=dict(label_order=names, mean=means.tolist(), variance=variances.tolist(), prior=priors.tolist()))


def predict_proba(model, valence, arousal):
    valence, arousal = _va(valence, arousal)
    x = np.asarray([[valence, arousal]])
    means = np.asarray(model['mean'])
    variances = np.asarray(model['variance'])
    logp = (-0.5 * (((x[:, None, :] - means[None]) ** 2) / variances[None]).sum(2)
            - 0.5 * np.log(variances).sum(1)[None] + np.log(np.maximum(np.asarray(model['prior']), 1e-9))[None])
    prob = _softmax(logp)[0]
    ranked = sorted(zip(model['label_order'], prob.tolist()), key=lambda kv: -kv[1])
    return dict(status='trained_va_model', candidates=[dict(label_id=a, probability=b) for a, b in ranked],
                top=ranked[0][0])


def main():
    p = argparse.ArgumentParser(description='Valence/arousal -> emotion: prior and fitted modes')
    p.add_argument('--prior', default=str(PRIOR))
    sub = p.add_subparsers(dest='command', required=True)
    one = sub.add_parser('posterior'); one.add_argument('--valence', type=float, required=True)
    one.add_argument('--arousal', type=float, required=True); one.add_argument('--temperature', type=float, default=1.0)
    ident = sub.add_parser('identifiability'); ident.add_argument('--threshold', type=float, default=0.8)
    rt = sub.add_parser('roundtrip'); rt.add_argument('--labels', default='')
    rec = sub.add_parser('recovery'); rec.add_argument('--labels', default='')
    rec.add_argument('--noise', type=float, default=0.2); rec.add_argument('--draws', type=int, default=2000)
    ft = sub.add_parser('fit'); ft.add_argument('--annotations', required=True)
    ft.add_argument('--output'); ft.add_argument('--seed', type=int, default=20261205)
    ft.add_argument('--min-clips', type=int, default=60); ft.add_argument('--min-subjects', type=int, default=3)
    args = p.parse_args()
    prior = load_prior(args.prior)
    if args.command == 'posterior':
        result = posterior(args.valence, args.arousal, prior, args.temperature)
    elif args.command == 'identifiability':
        result = identifiability(prior, args.threshold)
    elif args.command == 'roundtrip':
        labels = [x.strip() for x in args.labels.split(',') if x.strip()] or [r['label_id'] for r in table()['labels']]
        result = roundtrip(labels, prior)
    elif args.command == 'recovery':
        labels = [x.strip() for x in args.labels.split(',') if x.strip()] or [r['label_id'] for r in table()['labels']]
        result = recovery(labels, prior, noise=args.noise, draws=args.draws)
    else:
        rows = jsonl(args.annotations)
        result = fit(rows, prior, seed=args.seed, min_clips=args.min_clips, min_subjects=args.min_subjects)
        if args.output:
            write(args.output, result)
    print(json.dumps(result, ensure_ascii=True, allow_nan=False))


if __name__ == '__main__':
    main()
