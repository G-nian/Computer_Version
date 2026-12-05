"""Six-class real-video pilot. Separate categorical head, no invented 12-class targets."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import platform
import shutil
import time
import numpy as np
import torch
from torch import nn
from ..common import metrics
from .data import validate_arrays
from .schema import FEATURES, read, write, write_jsonl

LABELS=['neutral','happiness','sadness','anger','disgust','fear']
ZH=['中性','高兴','悲伤','愤怒','厌恶','恐惧']
POLICY=dict(seed=20261204,epochs=400,patience=80,learning_rate=.003,weight_decay=.01,hidden=32,dropout=.1,
            quality_min_valid_ratio=.6,quality_min_valid_frames=2,threshold=.5,
            selection='validation macro F1, ties broken by lower validation cross entropy; no test selection',
            input='mean/std/max/last-minus-first over good valid 56-channel frames; 224 raw statistics')


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def summarize(a):
    validate_arrays(a)
    good=a['valid']&(a['quality']==2)
    if good.sum()<POLICY['quality_min_valid_frames'] or good.mean()<POLICY['quality_min_valid_ratio']:return None
    x=np.column_stack([a['blendshapes'],a['yaw'],a['pitch'],a['gaze']])[good]
    return np.concatenate([x.mean(0),x.std(0),x.max(0),x[-1]-x[0]]).astype(np.float32)


class SixClassModel(nn.Module):
    def __init__(self,mean,scale):
        super().__init__()
        self.register_buffer('mean',torch.as_tensor(mean,dtype=torch.float32))
        self.register_buffer('scale',torch.as_tensor(scale,dtype=torch.float32))
        self.net=nn.Sequential(nn.Linear(224,32),nn.ReLU(),nn.Dropout(.1),nn.Linear(32,6))

    def forward(self,features):return self.net((features-self.mean)/self.scale)


def build_features(extracted,output):
    output=Path(output);output.mkdir(parents=True,exist_ok=True);(output/'features').mkdir(exist_ok=True)
    rows=[];audit=[];contents=set();subjects={}
    for path in sorted(Path(extracted).glob('*.json')):
        sample=read(path)
        if sample['synthetic'] or sample['label_id'] not in LABELS:raise ValueError('Only real labeled CREMA-D pilot records allowed')
        if sample['feature_version']!=read(FEATURES)['feature_version']:raise ValueError('Feature version mismatch')
        if sample['subject_id'] in subjects and subjects[sample['subject_id']]!=sample['split']:raise ValueError('Subject leakage')
        subjects[sample['subject_id']]=sample['split']
        frames=sample['frames']
        arrays={k:np.asarray([f[k] for f in frames],dtype=np.float64 if k=='t_ms' else np.float32) for k in ('t_ms','blendshapes','yaw','pitch','gaze')}
        arrays['quality']=np.asarray([{'good':2,'low':1,'unavailable':0}[f['quality']] for f in frames],dtype=np.uint8)
        arrays['valid']=np.asarray([f['valid'] for f in frames],dtype=bool)
        vector=summarize(arrays)
        content=hashlib.sha256(arrays['blendshapes'].tobytes()+arrays['valid'].tobytes()).hexdigest()
        if content in contents:raise ValueError('Duplicate feature content')
        contents.add(content)
        ratio=float(arrays['valid'].mean())
        info=dict(sample_id=sample['sample_id'],subject_id=sample['subject_id'],split=sample['split'],label_id=sample['label_id'],
                  frames=len(frames),valid_frames=int(arrays['valid'].sum()),valid_ratio=ratio,included=vector is not None,
                  reasons=dict(Counter(reason for f in frames if not f['valid'] for reason in f['reasons'])),
                  duration_ms=sample['duration_ms'],resolution=[sample['width'],sample['height']])
        audit.append(info)
        if vector is None:continue
        relative=f"features/{sample['sample_id']}.npz";target=output/relative
        np.savez_compressed(target,**arrays)
        rows.append(dict(sample_id=sample['sample_id'],subject_id=sample['subject_id'],session_id=sample['session_id'],
                         split=sample['split'],label_id=sample['label_id'],feature_path=relative,feature_sha256=sha(target),
                         feature_version=sample['feature_version'],source_video_sha256=sample['source_sha256'],
                         source_url=sample['source_url'],source_commit=sample['source_commit'],
                         label_source=sample['label_source'],synthetic=False,valid_ratio=ratio))
    if not rows:raise ValueError('No usable clips')
    for split in ('train','val','test'):
        count=Counter(r['label_id'] for r in rows if r['split']==split)
        if any(count[k]==0 for k in LABELS):raise ValueError('Missing usable class in '+split+'; do not silently change held-out subjects')
    write_jsonl(output/'split.jsonl',rows);write(output/'quality-audit.json',dict(policy=POLICY,input_clips=len(audit),usable_clips=len(rows),per_clip=audit))
    write(output/'features.v2.json',read(FEATURES))
    return rows


def load_vectors(root,rows):
    vectors=[]
    for row in rows:
        path=(Path(root)/row['feature_path']).resolve()
        if not path.is_relative_to(Path(root).resolve()) or sha(path)!=row['feature_sha256']:raise ValueError('Feature path/checksum mismatch')
        with np.load(path,allow_pickle=False) as f:vector=summarize({k:f[k] for k in f.files})
        if vector is None:raise ValueError('Frozen usable clip became invalid')
        vectors.append(vector)
    return np.stack(vectors)


def score(y,probabilities):
    predicted=probabilities.argmax(1)
    report=metrics([LABELS[i] for i in y],[LABELS[i] for i in predicted],LABELS)
    report['confidence_rejection_rate']=float((probabilities.max(1)<POLICY['threshold']).mean())
    report['metrics_policy']='Top-1 categorical metrics before rejection; 0.5 cutoff is uncalibrated'
    n=len(y);p=report['accuracy'];z=1.96
    center=(p+z*z/(2*n))/(1+z*z/n);half=z*np.sqrt(p*(1-p)/n+z*z/(4*n*n))/(1+z*z/n)
    report['accuracy_wilson_95_interval']=[float(center-half),float(center+half)]
    report['interval_note']='Clip-level binomial interval ignores within-actor dependence; not a population generalization interval'
    return report


def train_and_evaluate(data,output):
    output=Path(output)
    if output.exists() and any(output.iterdir()):raise ValueError('Model output must be empty')
    output.mkdir(parents=True,exist_ok=True);torch.set_num_threads(4);torch.manual_seed(POLICY['seed']);np.random.seed(POLICY['seed']);torch.use_deterministic_algorithms(True)
    rows=[json.loads(line) for line in (Path(data)/'split.jsonl').read_text().splitlines()]
    # Load only train/validation feature vectors until selection is frozen.
    partitions={s:[r for r in rows if r['split']==s] for s in ('train','val','test')}
    tensors={s:torch.from_numpy(load_vectors(data,partitions[s])) for s in ('train','val')}
    targets={s:torch.tensor([LABELS.index(r['label_id']) for r in partitions[s]]) for s in ('train','val')}
    mean=tensors['train'].numpy().mean(0);scale=np.maximum(tensors['train'].numpy().std(0),.01)
    model=SixClassModel(mean,scale)
    optimizer=torch.optim.AdamW(model.parameters(),lr=POLICY['learning_rate'],weight_decay=POLICY['weight_decay'])
    counts=torch.bincount(targets['train'],minlength=6).float();class_weights=len(targets['train'])/(6*counts)
    criterion=nn.CrossEntropyLoss(weight=class_weights)
    best_f1=-1;best_nll=float('inf');best_epoch=0;best_state=None;history=[]
    for epoch in range(1,POLICY['epochs']+1):
        model.train();optimizer.zero_grad();loss=criterion(model(tensors['train']),targets['train']);loss.backward();optimizer.step();model.eval()
        with torch.inference_mode():
            logits=model(tensors['val']);probabilities=logits.softmax(1).numpy();val_nll=float(nn.functional.cross_entropy(logits,targets['val']))
        report=score(targets['val'].numpy(),probabilities);value=report['macro_f1']
        history.append(dict(epoch=epoch,train_loss=float(loss.detach()),val_loss=val_nll,val_macro_f1=value,val_accuracy=report['accuracy']))
        if value>best_f1+1e-12 or abs(value-best_f1)<1e-12 and val_nll<best_nll:
            best_f1=value;best_nll=val_nll;best_epoch=epoch;best_state={k:v.detach().clone() for k,v in model.state_dict().items()}
        if epoch-best_epoch>=POLICY['patience']:break
    model.load_state_dict(best_state);model.eval();torch.save(model.state_dict(),output/'model.pt')
    write(output/'training.json',dict(policy=POLICY,history=history,selected_epoch=best_epoch,best_val_macro_f1=best_f1,
          selected_val_nll=best_nll,test_used_for_selection=False,train_support=dict(Counter(r['label_id'] for r in partitions['train'])),
          environment=dict(python=platform.python_version(),torch=torch.__version__,numpy=np.__version__,device='cpu')))
    # One held-out evaluation after validation selection; no hyperparameter changes after this point.
    tensors['test']=torch.from_numpy(load_vectors(data,partitions['test']));targets['test']=torch.tensor([LABELS.index(r['label_id']) for r in partitions['test']])
    reports={};timings=[];predictions=[]
    with torch.inference_mode():
        for split in ('train','val','test'):
            probabilities=model(tensors[split]).softmax(1).numpy();reports[split]=score(targets[split].numpy(),probabilities)
            for row,probs in zip(partitions[split],probabilities):
                predictions.append(dict(sample_id=row['sample_id'],subject_id=row['subject_id'],split=split,truth=row['label_id'],
                    predicted=LABELS[int(probs.argmax())],confidence=float(probs.max()),scores={k:float(v) for k,v in zip(LABELS,probs)}))
        for x in tensors['test']:
            started=time.perf_counter();model(x[None]);timings.append((time.perf_counter()-started)*1000)
    errors=[r for r in predictions if r['split']=='test' and r['truth']!=r['predicted']]
    write(output/'evaluation.json',dict(task='single_label_clip_six_classes',real_data=True,synthetic=False,
        splits=reports,subject_ids={s:sorted({r['subject_id'] for r in partitions[s]}) for s in partitions},
        selected_epoch=best_epoch,predictions=predictions,test_errors=errors,
        latency=dict(mean_ms=float(np.mean(timings)),p95_ms=float(np.percentile(timings,95)),includes_decode_and_mediapipe=False),
        limitations=['Only 5 actors with 1 held-out test actor','120-clip support-selected pilot, not the complete CREMA-D benchmark',
                     'Acted English speech, not natural psychological support conversations','No VA or new-class supervision','Test metrics are exploratory']))
    shutil.copy2(Path(data)/'split.jsonl',output/'split.jsonl');shutil.copy2(Path(data)/'features.v2.json',output/'features.v2.json')
    write(output/'labels.json',dict(task='single_label_clip_six_classes',label_version='crema-facevote-6-v1',
        labels=[dict(label_id=k,name_zh=v) for k,v in zip(LABELS,ZH)]))
    manifest=dict(schema_version=1,kind='crema-six-class-clip-mlp',model_version='guo-crema-real-six-v1',
        label_version='crema-facevote-6-v1',label_order=LABELS,feature_version=read(FEATURES)['feature_version'],
        input_shape=[None,224],preprocessing=read(FEATURES)['preprocessing'],architecture='224 -> 32 ReLU Dropout(0.1) -> 6 logits',
        outputs='Six mutually exclusive logits; use softmax. All six unobserved project labels absent, not negative targets.',
        weights=dict(file='model.pt',sha256=sha(output/'model.pt')),split_sha256=sha(output/'split.jsonl'),
        labels_sha256=sha(output/'labels.json'),features_sha256=sha(output/'features.v2.json'),
        threshold=.5,threshold_note='Uncalibrated research cutoff; not OOD detector',
        synthetic_pipeline_test=False,evaluation_only=True,approved_for_runtime=False,subject_disjoint_verified=True,
        source='CREMA-D official face-only crowd vote',source_commit='1658cd342dff90010aa843eaeebd53610a08b1dc',
        license='ODbL 1.0 database / DbCL 1.0 content',va_trained=False,expanded_classes_trained=False)
    write(output/'manifest.json',manifest)
    return manifest,reports


def load_model(manifest_path):
    m=read(manifest_path);root=Path(manifest_path).parent
    if m['kind']!='crema-six-class-clip-mlp' or m['label_order']!=LABELS:raise ValueError('Unexpected model/label order')
    for name,checksum in [(m['weights']['file'],m['weights']['sha256']),('labels.json',m['labels_sha256']),('features.v2.json',m['features_sha256'])]:
        path=(root/name).resolve()
        if not path.is_relative_to(root.resolve()) or sha(path)!=checksum:raise ValueError('Bundle checksum mismatch')
    model=SixClassModel(np.zeros(224),np.ones(224));model.load_state_dict(torch.load(root/m['weights']['file'],weights_only=True,map_location='cpu'));model.eval()
    return m,model


def export(manifest_path):
    import onnx
    import onnxruntime as ort
    m,model=load_model(manifest_path);root=Path(manifest_path).parent;target=root/'model.onnx'
    torch.manual_seed(POLICY['seed']);probe=model.mean[None]+torch.randn(4,224)*model.scale[None]
    torch.onnx.export(model,probe,target,input_names=['features'],output_names=['logits'],dynamic_axes={'features':{0:'batch'},'logits':{0:'batch'}},opset_version=17,dynamo=False)
    onnx.checker.check_model(onnx.load(target));session=ort.InferenceSession(str(target),providers=['CPUExecutionProvider'])
    with torch.inference_mode():expected=model(probe).numpy()
    actual=session.run(None,{'features':probe.numpy()})[0];np.testing.assert_allclose(expected,actual,rtol=1e-4,atol=1e-5)
    write(root/'onnx-verification.json',dict(passed=True,max_absolute_error=float(np.max(np.abs(actual-expected))),opset=17,onnxruntime=ort.__version__,sha256=sha(target)))
    m['onnx']=dict(file='model.onnx',sha256=sha(target),outputs='logits[batch,6], softmax for categorical probabilities');write(root/'manifest.json',m)


def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='command',required=True)
    prepare=sub.add_parser('prepare');prepare.add_argument('--extracted',required=True);prepare.add_argument('--output',required=True)
    train=sub.add_parser('train');train.add_argument('--data',required=True);train.add_argument('--output',required=True)
    predict=sub.add_parser('predict');predict.add_argument('--manifest',required=True);predict.add_argument('--features',required=True)
    args=p.parse_args()
    if args.command=='prepare':
        rows=build_features(args.extracted,args.output);print(json.dumps(dict(included=len(rows),split_counts=dict(Counter(r['split'] for r in rows)))))
    elif args.command=='train':
        _,reports=train_and_evaluate(args.data,args.output);export(Path(args.output)/'manifest.json');print(json.dumps({s:{k:v for k,v in r.items() if k in ('n','accuracy','macro_f1')} for s,r in reports.items()}))
    else:
        m,model=load_model(args.manifest)
        with np.load(args.features,allow_pickle=False) as f:x=summarize({k:f[k] for k in f.files})
        if x is None:print(json.dumps(dict(status='unavailable',labels=[])));return
        with torch.inference_mode():scores=model(torch.tensor(x[None])).softmax(1)[0].numpy()
        print(json.dumps(dict(status='research_only',model_version=m['model_version'],predicted_label=LABELS[int(scores.argmax())],score=float(scores.max()),scores={k:float(v) for k,v in zip(LABELS,scores)})))


if __name__=='__main__':main()
