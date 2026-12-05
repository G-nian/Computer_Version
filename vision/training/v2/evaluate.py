"""Held-out evaluation; no threshold tuning or promotion to live runtime."""
import json
from pathlib import Path
import subprocess
import time
import numpy as np
import torch
from .data import digest, load_features, validate_split
from .metrics import binary_ece, ccc, multilabel
from .model import load, samples, tensors
from .schema import FEATURES, jsonl, read, write


def evaluate(args):
    torch.set_num_threads(4)
    manifest,model,label_table=load(args.manifest)
    if digest(args.split)!=manifest['split_sha256']:
        raise ValueError('Evaluation split differs from frozen training split')
    rows=jsonl(args.split);audit=validate_split(rows,args.data_root)
    test=[r for r in rows if r['split']=='test']
    items,excluded=samples(test,args.data_root,label_table,manifest['va_source'])
    if not items:raise ValueError('No usable test clips')
    batch=tensors(items);timings=[];outputs=[]
    with torch.inference_mode():
        for x in batch['x']:
            started=time.perf_counter();value=model(x.unsqueeze(0));timings.append((time.perf_counter()-started)*1000)
            outputs.append([v[0].numpy() for v in value])
    logits,va,dist,family=[np.stack([o[i] for o in outputs]) for i in range(4)]
    scores=torch.tensor(logits).sigmoid().numpy()
    scores[:,~np.asarray(manifest['trained_label_mask'],dtype=bool)]=0
    mask=batch['label_mask'].numpy();truth=batch['y'].numpy();ids=manifest['label_order']
    report=dict(model_version=manifest['model_version'],synthetic_pipeline_test=manifest['synthetic_pipeline_test'],
                approved_for_runtime=False,split_sha256=digest(args.split),audit=audit,
                test_clips=len(test),usable_test_clips=len(items),excluded=excluded,
                multilabel=multilabel(truth[mask],scores[mask],ids,manifest['thresholds']),
                original_eight=multilabel(truth[mask,:8],scores[mask,:8],ids[:8],manifest['thresholds'][:8]),
                calibration={ids[i]:binary_ece(truth[mask,i],scores[mask,i]) for i in range(12)},
                latency=dict(device='cpu',includes_preprocessing=False,n=len(timings),first_ms=timings[0],
                             mean_ms=float(np.mean(timings)),p95_ms=float(np.percentile(timings,95))),
                va=None,soft_distribution=None,family=None)
    vm=batch['va_mask'].numpy()
    if manifest['enabled_heads']['va'] and vm.any():
        target=batch['va'].numpy()[vm]
        report['va']=dict(source=manifest['va_source'],n=int(vm.sum()),valence_ccc=ccc(target[:,0],va[vm,0]),
                         arousal_ccc=ccc(target[:,1],va[vm,1]),mae=float(np.abs(target-va[vm]).mean()))
    dm=batch['distribution_mask'].numpy()
    if manifest['enabled_heads']['distribution'] and dm.any():
        target=batch['distribution'].numpy()[dm]
        probabilities=torch.tensor(dist[dm]).softmax(1).numpy()
        report['soft_distribution']=dict(n=int(dm.sum()),kl=float(np.sum(target*np.log((target+1e-12)/(probabilities+1e-12)),axis=1).mean()))
    if manifest['enabled_heads']['family']:
        report['family']=multilabel(batch['family'].numpy()[mask],torch.tensor(family).sigmoid().numpy()[mask],manifest['family_order'])
    report['predictions']=[dict(clip_id=item['row']['clip_id'],truth=item['row']['labels'],label_state=item['row']['label_state'],
                               scores={k:float(s) for k,s in zip(ids,p)},predicted=[k for k,s,t in zip(ids,p,manifest['thresholds']) if s>=t]) for item,p in zip(items,scores)]
    report['errors']=[dict(r,analysis='pending human review; no inferred cause') for r in report['predictions'] if r['label_state']=='labeled' and set(r['truth'])!=set(r['predicted'])]
    if args.rule_baseline:
        prepared=[];names=read(FEATURES)['blendshape_names']
        for item in items:
            row=item['row'];a=load_features(args.data_root,row)
            valid=a['valid']&(a['t_ms']>=row.get('annotation_start_ms',row['t_start_ms']))&(a['t_ms']<=row.get('annotation_end_ms',row['t_end_ms']))
            prepared.append(dict(clip_id=row['clip_id'],frames=a['blendshapes'][valid].tolist()))
        script=Path(__file__).with_name('rules.mjs')
        result=subprocess.run(['node',str(script)],input=json.dumps(dict(names=names,clips=prepared)),capture_output=True,text=True,check=True)
        rule=np.asarray(json.loads(result.stdout),dtype=float)
        report['rule_baseline']=dict(implementation='Existing scoreEmotions, mean valid-frame scores, argmax; excludes tracker EMA and throttling',
                                    original_eight=multilabel(truth[mask,:8],rule[mask,:8],ids[:8]),
                                    limitation='Rule has only 8 classes; not a learned 12-class baseline')
    write(args.output,report)
    return report


def export_onnx(args):
    import onnx
    import onnxruntime as ort
    manifest,model,_=load(args.manifest)
    target=Path(args.output)
    if target.exists():raise ValueError('ONNX destination already exists')
    target.parent.mkdir(parents=True,exist_ok=True)
    # Check a random batch and a mean-centered batch; full real-browser validation remains separate.
    torch.manual_seed(20261202)
    probe=model.mean.unsqueeze(0)+torch.randn(5,224)*model.scale.unsqueeze(0)
    torch.onnx.export(model,probe,target,input_names=['features'],
                      output_names=['label_logits','va','distribution_logits','family_logits'],
                      dynamic_axes={name:{0:'batch'} for name in ['features','label_logits','va','distribution_logits','family_logits']},
                      opset_version=17,dynamo=False)
    onnx.checker.check_model(onnx.load(target))
    session=ort.InferenceSession(str(target),providers=['CPUExecutionProvider'])
    errors=[]
    for sample in (probe,model.mean.unsqueeze(0)):
        with torch.inference_mode():expected=[v.numpy() for v in model(sample)]
        actual=session.run(None,{'features':sample.numpy()})
        for a,b in zip(actual,expected):
            np.testing.assert_allclose(a,b,rtol=1e-4,atol=1e-5);errors.append(float(np.max(np.abs(a-b))))
    report=dict(model_version=manifest['model_version'],file=target.name,sha256=digest(target),
                max_absolute_error=max(errors),opset=17,onnxruntime=ort.__version__,verified_provider='CPUExecutionProvider',
                approved_for_runtime=False,evaluation_only=True,synthetic_pipeline_test=manifest['synthetic_pipeline_test'],
                label_version=manifest['label_version'],feature_version=manifest['feature_version'],
                preprocessing=manifest['preprocessing'],label_order=manifest['label_order'],
                enabled_heads=manifest['enabled_heads'],trained_label_mask=manifest['trained_label_mask'],
                thresholds=manifest['thresholds'],input='features[batch,224]',
                output_note='Raw logits except VA. Sigmoid label/family; softmax distribution. Mask untrained labels. Untrained heads must be ignored.')
    write(str(target)+'.manifest.json',report)
    return report
