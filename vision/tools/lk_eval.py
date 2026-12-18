import json,sys,csv,hashlib,subprocess
import numpy as np
import argparse
from pathlib import Path
parser=argparse.ArgumentParser(description="Replay frozen A1 or retrain the comparison heads")
parser.add_argument("model",nargs="?",default="model")
parser.add_argument("--compare",action="store_true")
args=parser.parse_args()
m=Path(args.model)
read=lambda p:json.loads(p.read_text(encoding='utf8'))
rows=list(map(json.loads,(m/'split.jsonl').read_text().splitlines()))
tracks=dict(map(json.loads,Path('tracks.jsonl').read_text().splitlines()))
labels=[v['label_id'] for v in read(m/'labels.json')['labels']]
names=read(m/'features.v2.json')['blendshape_names']
split=np.array([r['split'] for r in rows])
train=split=='train'
y=np.array([labels.index(r['label_id']) for r in rows])
assert len(rows)==len(tracks)==120
assert all(len(set(split[[r['subject_id']==s for r in rows]]))==1 for s in set(r['subject_id'] for r in rows))
clips={}
vec=[]
flows=[]
coverage=[]
def stats(x):
    return np.concatenate([x.mean(0),x.std(0),x.max(0),x[-1]-x[0]])
for r in rows:
    id=r['sample_id']
    file=m.parent/'data'/r['feature_path']
    assert hashlib.sha256(file.read_bytes()).hexdigest()==r['feature_sha256']
    a=np.load(file)
    good=a['valid']&(a['quality']==2)
    assert good.sum()>=2 and good.mean()>=.6 and len(good)==len(tracks[id])
    vec.append(stats(np.column_stack([a['blendshapes'],a['yaw'],a['pitch'],a['gaze']])[good]))
    seq=[]
    state=np.zeros(8)
    clips[id]=[]
    for i,(t,x) in enumerate(zip(a['t_ms'],tracks[id])):
        valid=x is not None and good[i] and good[i-1]
        state=.95*state+x if valid else np.zeros(8)
        pairs=state.reshape(4,2).mean(1)
        if valid:seq.append(state)
        clips[id].append([float(t),a['blendshapes'][i].tolist() if good[i] else None,
                           pairs[:2].tolist() if valid else None,pairs[2:].tolist() if valid else None])
    coverage.append(len(seq)/(len(good)-1))
    flows.append(np.array(seq).reshape(-1,8))
    a.close()
events=json.loads(subprocess.check_output(['node',str(Path(__file__).with_name('lk_replay.mjs'))],input=json.dumps(dict(names=names,clips=clips)).encode()))
def soft(x):
    e=np.exp(x-x.max(1,keepdims=True))
    return e/e.sum(1,keepdims=True)
def dtw(x,z):
    n,l=len(x),len(z)
    d=np.full((n+1,l+1),np.inf)
    d[0,0]=0
    dist=np.linalg.norm(x[:,None]-z[None,:],axis=2)
    for i in range(1,n+1):
        for j in range(1,l+1):
            if abs(i/n-j/l)<=.3:d[i,j]=dist[i-1,j-1]+min(d[i-1,j],d[i,j-1],d[i-1,j-1])
    return d[n,l]/(n+l)
def head(branch,dim=29):
    seq=[x[:,0:4] if branch==1 else x[:,4:] for x in flows]
    def resize(x):
        return np.array([np.interp(np.linspace(0,1,20),np.linspace(0,1,len(x)),v) for v in x.T]).T
    if args.compare:
        templates=[np.mean([resize(seq[i]) for i in np.where(train&(y==c))[0] if len(seq[i])>=5],0) for c in range(6)]
    else:
        with np.load('lk_A1.npz') as weights:
            templates,mu,sd,W=[weights[k] for k in ('templates','mu','sd','W')]
    X=[]
    for r,x in zip(rows,seq):
        e=events[r['sample_id']][branch]
        X.append(np.r_[stats(x),x.min(0),[dtw(x,z) for z in templates],e['count'],e['peak'],(e['lag'] or 0)/1000] if len(x)>=5 else np.zeros(29))
    X=np.array(X)[:,:dim]
    if not args.compare:
        return soft(4*np.c_[np.clip((X-mu)/sd,-5,5),np.ones(len(X))]@W)
    mu=X[train].mean(0)
    sd=X[train].std(0).clip(1e-5)
    X=np.c_[np.clip((X-mu)/sd,-5,5),np.ones(len(X))]
    A=X[train]
    W=np.linalg.solve(A.T@A+10*np.eye(A.shape[1]),A.T@np.eye(6)[y[train]])
    if dim==29: np.savez(f'lk_A{branch}.npz',mu=mu,sd=sd,W=W,templates=templates)
    return soft(4*X@W)
def policy_export(scores):
    if not Path("vision/training/v2/label_policy.py").exists():
        print("Optional #34 label policy absent, skipping family export")
        return
    from vision.training.v2.label_policy import apply
    with open("evidence/A1_policy.jsonl","w",encoding="utf8") as out:
        for row,values in zip(rows,scores):
            result=apply([dict(label_id=k,score=float(v)) for k,v in zip(labels,values)])
            print(json.dumps(dict(clip=row["sample_id"],result=result)),file=out)

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
Path("evidence").mkdir(exist_ok=True)
if not args.compare:
    scores=head(1)
    policy_export(scores)
    pred=scores.argmax(1)
    with open('A1.csv','w',newline='',encoding='utf-8-sig') as f:
        w=csv.writer(f)
        w.writerow(['clip','split','FaceVote','A1','coverage',*labels])
        for i,r in enumerate(rows):
            w.writerow([r['sample_id'],split[i],labels[y[i]],labels[pred[i]],coverage[i],*scores[i]])
    print('A1.csv',len(rows),'clips')
    sys.exit()
import onnxruntime as ort
Path('lk_events.json').write_text(json.dumps(events,indent=1))
session=ort.InferenceSession(str(m/'model.onnx'),providers=['CPUExecutionProvider'])
logits=session.run(None,{'features':np.float32(vec)})[0]
P=[soft(logits),head(1),head(2)]
P.append(np.array(json.loads(subprocess.check_output(
    ['node',str(Path(__file__).with_name('lk_fuse.mjs'))],
    input=json.dumps([labels,P[0].tolist(),P[2].tolist(),coverage]).encode()))))
np.testing.assert_allclose(P[3],np.where(np.array(coverage)[:,None]>=.6,.7*P[0]+.3*P[2],P[0]),atol=1e-6)
pred=np.array(P).argmax(2)
with open('lk_results.csv','w',newline='',encoding='utf-8-sig') as f:
    w=csv.writer(f)
    w.writerow(['clip','split','FaceVote','coverage']+[f'A{i}' for i in range(4)]+[f'A{i}_events' for i in range(4)])
    for j,r in enumerate(rows):
        w.writerow([r['sample_id'],split[j],labels[y[j]],coverage[j]]+[labels[k] for k in pred[:,j]]+[e['count'] for e in events[r['sample_id']]])
for part in ['val','test']:
    mask=split==part
    print(part,mask.sum(),'coverage',np.mean(np.array(coverage)[mask]),min(np.array(coverage)[mask]))
    for i,p in enumerate(pred):
        C=np.zeros((6,6),int)
        np.add.at(C,(y[mask],p[mask]),1)
        print(i,C.trace(),round((2*C.diagonal()/(C.sum(0)+C.sum(1)).clip(1)).mean(),5),sum(events[r['sample_id']][i]['count'] for r in rows if r['split']==part))
    print('A0 vs A1 changed',sum((pred[0]!=pred[1])&mask))
print('sha256',hashlib.sha256((m/'model.onnx').read_bytes()).hexdigest())

policy_export(P[1])
ab=[P[0],head(1,20),head(1,26),P[1],P[2]]
legacy=json.loads(subprocess.check_output(['node',str(Path(__file__).with_name('pr43_replay.mjs')),'--windows'],input=json.dumps(dict(names=names,clips=clips)).encode()))
with open('evidence/ablation.csv','w',newline='',encoding='utf-8-sig') as f:
    w=csv.writer(f)
    w.writerow(['clip','actor','split','FaceVote','E0','E1','E2','E3','E4','rule','temporal','coverage'])
    for j,r in enumerate(rows):
        w.writerow([r['sample_id'],r['subject_id'],split[j],labels[y[j]],*[labels[p[j].argmax()] for p in ab],*legacy[r['sample_id']],coverage[j]])
with open('evidence/metrics.csv','w',newline='') as f:
    w=csv.writer(f)
    w.writerow(['split','method','correct','n','accuracy','macro_f1','unknown'])
    for part in ['train','val','test']:
        mask=split==part
        for i,p in enumerate(ab):
            C=np.zeros((6,6),int)
            np.add.at(C,(y[mask],p.argmax(1)[mask]),1)
            w.writerow([part,'E'+str(i),C.trace(),mask.sum(),C.trace()/mask.sum(),(2*C.diagonal()/(C.sum(0)+C.sum(1)).clip(1)).mean(),0])
        for i,name in enumerate(['rule','temporal']):
            a=[legacy[r['sample_id']][i] for r in rows if r['split']==part]
            n=sum(v==labels[t] for v,t in zip(a,y[mask]))
            w.writerow([part,name,n,len(a),n/len(a),'',a.count('unknown')])
