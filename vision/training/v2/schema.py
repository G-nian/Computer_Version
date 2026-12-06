"""Versioned label/feature contracts and annotation checks."""
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LABELS = ROOT / 'labels.v2.json'
FEATURES = ROOT / 'features.v2.json'


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')


def jsonl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding='utf-8-sig').splitlines() if line.strip()]


def write_jsonl(path, rows):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(''.join(json.dumps(r, ensure_ascii=False, allow_nan=False) + '\n' for r in rows), encoding='utf-8')


def table(path=LABELS):
    value = read(path)
    ids = [x['label_id'] for x in value['labels']]
    base = [x['label_id'] for x in read(ROOT / 'labels.json')['labels']]
    if len(ids) != 12 or len(set(ids)) != 12 or ids[:8] != base:
        raise ValueError('12 unique labels with the original eight IDs/order as prefix required')
    families = {x['id'] for x in value['families']}
    for row in value['labels']:
        for key in ('name_zh', 'family', 'definition', 'positive_example', 'confusable_with',
                    'au_evidence', 'emission_status', 'min_support', 'negative_example'):
            if key not in row:
                raise ValueError(f'Missing label field: {key}')
        if row['family'] not in families or not set(row['confusable_with']) <= set(ids):
            raise ValueError('Invalid family/confusable label reference')
    return value


def annotation(row, label_table=None):
    label_table = label_table or table()
    ids = [x['label_id'] for x in label_table['labels']]
    for key in ('clip_id', 'subject_id', 'session_id', 'annotator_id', 'annotation_version'):
        if not isinstance(row.get(key), str) or not row[key].strip():
            raise ValueError(f'Annotation requires {key}')
    if row.get('unit') != 'clip' or row.get('annotation_role') not in ('independent', 'adjudicated'):
        raise ValueError('unit=clip and annotation_role=independent/adjudicated required')
    for name in ('t_start_ms', 't_end_ms'):
        if not isinstance(row.get(name), (float, int)) or not math.isfinite(row[name]):
            raise ValueError(f'Invalid {name}')
    if not 0 <= row['t_start_ms'] < row['t_end_ms']:
        raise ValueError('Invalid annotation time interval')
    apex = row.get('apex_ms')
    if apex is not None and (not isinstance(apex, (float, int)) or not math.isfinite(apex)
                             or not row['t_start_ms'] <= apex <= row['t_end_ms']):
        raise ValueError('apex_ms must be null or within the interval')
    if type(row.get('speaking')) is not bool or not isinstance(row.get('context_event'), str):
        raise ValueError('speaking boolean and context_event string required')
    if row.get('quality') not in ('good', 'low', 'unavailable'):
        raise ValueError('Invalid quality')
    state = row.get('label_state')
    labels = row.get('labels')
    if state not in ('labeled', 'uncertain', 'unavailable') or not isinstance(labels, list):
        raise ValueError('Explicit label_state and labels list required')
    if len(labels) != len(set(labels)) or not set(labels) <= set(ids):
        raise ValueError('Unknown/duplicate label')
    if (state == 'labeled') != bool(labels):
        raise ValueError('Labeled requires labels; uncertain/unavailable must have none')
    if 'neutral' in labels and len(labels) > 1:
        raise ValueError('Neutral cannot coexist with expression labels')
    if row['quality'] != 'good' and state == 'labeled':
        raise ValueError('Low-quality clips cannot be labeled as reliable expressions')
    if (row.get('valence') is None) != (row.get('arousal') is None):
        raise ValueError('VA requires both values or both null')
    for key in ('valence', 'arousal'):
        v = row.get(key)
        if v is not None and (not isinstance(v, (int, float)) or not math.isfinite(v) or not -1 <= v <= 1):
            raise ValueError('VA scale is [-1,1]')
    if row.get('valence') is not None and row.get('va_source') not in ('observer', 'self_report'):
        raise ValueError('VA source required; never infer targets from labels')
    dist = row.get('dominant_distribution')
    if dist is not None:
        if state != 'labeled' or not isinstance(dist, list) or len(dist) != len(ids):
            raise ValueError('Dominant-expression distribution requires 12 probabilities')
        if any(not isinstance(v, (float, int)) or not math.isfinite(v) or v < 0 for v in dist) or abs(sum(dist)-1) > 1e-5:
            raise ValueError('Invalid dominant distribution')
        if not row.get('distribution_source'):
            raise ValueError('Distribution provenance required')
    return row
