"""Import explicit browser downloads; validate immutable features and subject splits."""
import hashlib
from pathlib import Path
import random
import re
import numpy as np
from .schema import FEATURES, annotation, jsonl, read, table, write, write_jsonl

QUALITY = {'unavailable': 0, 'low': 1, 'good': 2}


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def safe_path(root, relative):
    root = Path(root).resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError('Feature path escapes data root')
    return path


def validate_arrays(a):
    n = len(a['t_ms'])
    shapes = {'t_ms': (n,), 'blendshapes': (n,52), 'yaw': (n,), 'pitch': (n,),
              'gaze': (n,2), 'quality': (n,), 'valid': (n,)}
    if n < 2:
        raise ValueError('At least two frames required')
    for key, shape in shapes.items():
        if a[key].shape != shape or not np.isfinite(a[key]).all():
            raise ValueError(f'Invalid shape/finite values: {key}')
    if a['t_ms'][0] < 0 or not (np.diff(a['t_ms']) > 0).all():
        raise ValueError('Timestamps must strictly increase')
    if not ((a['blendshapes'] >= 0) & (a['blendshapes'] <= 1)).all():
        raise ValueError('Blendshape range must be [0,1]')
    if not np.isin(a['quality'], [0,1,2]).all() or a['valid'].dtype != np.bool_:
        raise ValueError('Invalid quality/valid mask')
    if (a['valid'] & (a['quality'] != 2)).any():
        raise ValueError('Only good-quality frames can be valid')
    if any((np.abs(a[key]) > 1.201).any() for key in ('yaw','pitch','gaze')):
        raise ValueError('Geometry proxy out of range')
    return a


def load_features(root, row):
    path = safe_path(root, row['feature_path'])
    if digest(path) != row['feature_sha256']:
        raise ValueError('Feature checksum mismatch')
    with np.load(path, allow_pickle=False) as archive:
        a = {name: archive[name] for name in ('t_ms','blendshapes','yaw','pitch','gaze','quality','valid')}
    return validate_arrays(a)


def import_packets(paths, output):
    output = Path(output)
    if output.exists() and any(output.iterdir()):
        raise ValueError('Import destination must be empty')
    schema = read(FEATURES)
    prepared, seen = [], set()
    for path in paths:
        packet = read(path)
        if packet.get('schema_version') != 2 or packet.get('feature_version') != schema['feature_version'] or packet.get('blendshape_names') != schema['blendshape_names']:
            raise ValueError('Feature schema/order mismatch')
        for clip in packet['clips']:
            cid = clip.get('clip_id', '')
            if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', cid) or cid in seen:
                raise ValueError('Invalid/duplicate clip_id')
            seen.add(cid)
            for key in ('subject_id','session_id'):
                if not isinstance(clip.get(key), str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',clip[key]):
                    raise ValueError(f'Invalid {key}')
            if clip.get('feature_version') != schema['feature_version']:
                raise ValueError('Clip feature version differs from packet')
            synthetic = packet.get('synthetic') is True or clip.get('synthetic') is True
            if not synthetic and clip.get('consent_confirmed') is not True:
                raise ValueError('Real feature collection requires consent record')
            frames = clip['frames']
            if any(type(f.get('valid')) is not bool for f in frames):
                raise ValueError('valid must be an explicit boolean')
            a = {key: np.asarray([f[key] for f in frames], dtype=np.float64 if key=='t_ms' else np.float32)
                 for key in ('t_ms','blendshapes','yaw','pitch','gaze')}
            a.update(quality=np.asarray([QUALITY[f['quality']] for f in frames],dtype=np.uint8),
                     valid=np.asarray([f['valid'] for f in frames], dtype=bool))
            validate_arrays(a)
            if len(a['t_ms'])>2000 or a['t_ms'][-1]-a['t_ms'][0]>60000:
                raise ValueError('Clip exceeds the 60-second import limit; split the collection')
            prepared.append((clip, a, synthetic))
    if not prepared:
        raise ValueError('Empty feature collection')
    output.mkdir(parents=True, exist_ok=True)
    rows = []
    for clip,a,synthetic in prepared:
        relative = f"features/{clip['clip_id']}.npz"
        target = output / relative
        target.parent.mkdir(exist_ok=True)
        np.savez_compressed(target, **a)
        rows.append(dict(clip_id=clip['clip_id'],subject_id=clip['subject_id'],session_id=clip['session_id'],
                         feature_path=relative,feature_sha256=digest(target),feature_version=schema['feature_version'],
                         t_start_ms=float(a['t_ms'][0]),t_end_ms=float(a['t_ms'][-1]),
                         context_event=clip.get('context_event',''),source=clip.get('source',{}),
                         consent_confirmed=clip.get('consent_confirmed',False),synthetic=synthetic,
                         frames=len(a['t_ms']),valid_frames=int(a['valid'].sum())))
    write_jsonl(output / 'clips.jsonl', rows)
    write(output / 'import-audit.json', dict(clips=len(rows),subjects=len({r['subject_id'] for r in rows}),
          real_clips=sum(not r['synthetic'] for r in rows),synthetic_clips=sum(r['synthetic'] for r in rows),
          raw_frames_saved=False,feature_schema=schema))
    return rows


def join_annotations(root, paths):
    meta_rows = jsonl(Path(root) / 'clips.jsonl')
    meta = {r['clip_id']: r for r in meta_rows}
    if len(meta) != len(meta_rows):
        raise ValueError('Duplicate clip metadata')
    selected, all_annotations, seen = {}, [], set()
    label_table = table()
    for path in paths:
        for row in jsonl(path):
            annotation(row,label_table)
            key = (row['clip_id'],row['annotator_id'],row['annotation_role'])
            if key in seen:
                raise ValueError('Duplicate annotation; do not silently overwrite judgments')
            seen.add(key)
            if row['clip_id'] not in meta:
                raise ValueError('Annotation references missing clip')
            base = meta[row['clip_id']]
            if any(row[k] != base[k] for k in ('subject_id','session_id')):
                raise ValueError('Annotation identity mismatch')
            if row['t_start_ms'] < base['t_start_ms'] or row['t_end_ms'] > base['t_end_ms']:
                raise ValueError('Annotation time interval outside feature clip')
            all_annotations.append(row)
            if row['annotation_role'] == 'adjudicated':
                if row['clip_id'] in selected:
                    raise ValueError('Multiple adjudications for one clip')
                selected[row['clip_id']] = dict(base, **{k:v for k,v in row.items() if k not in base},
                                                annotation_start_ms=row['t_start_ms'],annotation_end_ms=row['t_end_ms'])
    return list(selected.values()), all_annotations, len(meta)-len(selected)


def split_subjects(rows, seed=20261202):
    subjects=sorted({r['subject_id'] for r in rows})
    if len(subjects)<3:
        raise ValueError('At least 3 real subject IDs needed; 5+ recommended for a pilot')
    random.Random(seed).shuffle(subjects)
    n=max(1,round(len(subjects)*.2))
    mapping={s:'test' if i<n else 'val' if i<2*n else 'train' for i,s in enumerate(subjects)}
    return [dict(r,split=mapping[r['subject_id']]) for r in sorted(rows,key=lambda r:r['clip_id'])]


def validate_split(rows, root):
    if not rows:
        raise ValueError('No adjudicated clips')
    ids=[r['label_id'] for r in table()['labels']]
    subjects, clips, contents = {}, set(), {}
    counts={s:{k:0 for k in ids} for s in ('train','val','test')}
    for row in rows:
        annotation(row)
        if row.get('annotation_role') != 'adjudicated':
            raise ValueError('Training/evaluation requires adjudicated records')
        s=row['split']; subject=row['subject_id']
        if s not in counts:
            raise ValueError('Invalid split')
        if subject in subjects and subjects[subject]!=s:
            raise ValueError('Subject leakage')
        subjects[subject]=s
        if row['clip_id'] in clips:
            raise ValueError('Duplicate clip in split')
        clips.add(row['clip_id'])
        if row['feature_version']!=read(FEATURES)['feature_version']:
            raise ValueError('Feature version mismatch')
        a=load_features(root,row)
        if row['t_start_ms']!=float(a['t_ms'][0]) or row['t_end_ms']!=float(a['t_ms'][-1]):
            raise ValueError('Clip metadata time range differs from features')
        start=row.get('annotation_start_ms',row['t_start_ms']);end=row.get('annotation_end_ms',row['t_end_ms'])
        if not row['t_start_ms']<=start<end<=row['t_end_ms']:
            raise ValueError('Annotation interval outside features')
        # Same values with shifted timestamps still indicate duplicated recordings.
        content=hashlib.sha256(b''.join(a[k].tobytes() for k in ('blendshapes','yaw','pitch','gaze','valid'))).hexdigest()
        if content in contents:
            raise ValueError('Duplicate feature content')
        contents[content]=row['clip_id']
        if row['label_state']=='labeled':
            for label in row['labels']: counts[s][label]+=1
    if set(subjects.values()) != {'train','val','test'}:
        raise ValueError('All three splits require subjects')
    return dict(clips=len(rows),subjects=len(subjects),subjects_per_split={s:sum(v==s for v in subjects.values()) for s in counts},
                label_support=counts,subject_disjoint_verified=True,
                synthetic_clips=sum(r.get('synthetic',False) for r in rows),
                limitations=['Small subject counts support pilot results only','No proof of identity beyond supplied anonymous subject IDs'])


def vector(root, row):
    a=load_features(root,row)
    start=row.get('annotation_start_ms',row['t_start_ms']);end=row.get('annotation_end_ms',row['t_end_ms'])
    mask=a['valid'] & (a['t_ms']>=start) & (a['t_ms']<=end)
    total=int(((a['t_ms']>=start)&(a['t_ms']<=end)).sum())
    if int(mask.sum())<2 or not total or mask.sum()/total<.6:
        return None
    x=np.column_stack([a['blendshapes'],a['yaw'],a['pitch'],a['gaze']])[mask]
    return np.concatenate([x.mean(0),x.std(0),x.max(0),x[-1]-x[0]]).astype(np.float32)
