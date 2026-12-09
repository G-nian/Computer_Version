"""Synthetic verification only. No face pictures, true accuracy, or deployable model."""
from argparse import Namespace
from pathlib import Path
import numpy as np
from .data import import_packets, join_annotations, split_subjects, validate_split
from .evaluate import evaluate, export_onnx
from .model import train
from .schema import FEATURES, read, table, write, write_jsonl


def fixture(output):
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    schema=read(FEATURES);ids=[r['label_id'] for r in table()['labels']]
    rng=np.random.default_rng(20261202);clips=[];annotations=[]
    # Five subjects with every class present. This is a software fixture, not evidence.
    for person in range(5):
        for label_i,label in enumerate(ids):
            cid=f'synthetic-P{person}-{label}';frames=[]
            for t in range(12):
                shape=rng.uniform(0,.15,52);shape[label_i+1]=.6+.02*t
                frames.append(dict(t_ms=float(t*85),blendshapes=shape.tolist(),yaw=float(rng.uniform(-.1,.1)),pitch=0.,gaze=[0.,0.],quality='good',valid=True))
            clips.append(dict(clip_id=cid,subject_id=f'SYN{person}',session_id=f'SYNSESSION{person}',
                              feature_version=schema['feature_version'],consent_confirmed=False,synthetic=True,
                              context_event='SYNTHETIC SOFTWARE TEST',source={'synthetic':True},frames=frames))
            for rater,role in [('A','independent'),('B','independent'),('C','adjudicated')]:
                annotations.append(dict(unit='clip',clip_id=cid,subject_id=f'SYN{person}',session_id=f'SYNSESSION{person}',
                    t_start_ms=0.,t_end_ms=935.,apex_ms=None,annotator_id=rater,annotation_version='synthetic-v2',annotation_role=role,
                    speaking=False,context_event='SYNTHETIC SOFTWARE TEST',quality='good',label_state='labeled',labels=[label],
                    valence=float(label_i/11*2-1),arousal=float(person/4*2-1),va_source='observer',
                    dominant_distribution=[float(i==label_i) for i in range(12)],distribution_source='synthetic_test_only'))
    packet=dict(schema_version=2,feature_version=schema['feature_version'],blendshape_names=schema['blendshape_names'],synthetic=True,clips=clips)
    write(output/'synthetic-features.json',packet);write_jsonl(output/'synthetic-annotations.jsonl',annotations)
    return output/'synthetic-features.json',output/'synthetic-annotations.jsonl'


def smoke(output,onnx=False):
    output=Path(output)
    if output.exists() and any(output.iterdir()):raise ValueError('Smoke output must be empty')
    packet,annotations=fixture(output)
    root=output/'data';import_packets([packet],root)
    rows,_,_=join_annotations(root,[annotations]);rows=split_subjects(rows);audit=validate_split(rows,root)
    split=root/'split.jsonl';write_jsonl(split,rows)
    model=output/'model'
    train(Namespace(split=str(split),data_root=str(root),output=str(model),model_version='synthetic-clip-smoke-only',
                    epochs=3,lr=.003,seed=20261202,va=True,soft=True,family=True,va_source='observer',smoke_test=True,data_license='synthetic software fixture'))
    report=evaluate(Namespace(manifest=str(model/'manifest.json'),split=str(split),data_root=str(root),output=str(output/'evaluation.json'),rule_baseline=True))
    exported=export_onnx(Namespace(manifest=str(model/'manifest.json'),output=str(model/'model.onnx'))) if onnx else None
    verification=dict(passed=True,purpose='synthetic_pipeline_only',real_expression_training=False,
                      real_clips=0,synthetic_clips=audit['clips'],subjects=audit['subjects'],
                      stages=['browser-export-format','npz-import','adjudication-join','subject-split','masked-multitask-train','save-load','held-out-evaluate','existing-rule-comparison'],
                      onnx_verified=bool(exported),onnx_max_absolute_error=exported['max_absolute_error'] if exported else None)
    write(output/'verification.json',verification)
    return verification
