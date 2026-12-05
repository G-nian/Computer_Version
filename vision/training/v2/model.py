"""Small CPU multi-head model, masked losses and reproducible experimental bundles."""
import platform
from pathlib import Path
import numpy as np
import torch
from torch import nn
from .data import digest, validate_split, vector
from .metrics import multilabel
from .schema import FEATURES, LABELS, jsonl, read, table, write, write_jsonl


class ClipModel(nn.Module):
    def __init__(self,mean,scale):
        super().__init__()
        self.register_buffer('mean',torch.as_tensor(mean,dtype=torch.float32))
        self.register_buffer('scale',torch.as_tensor(scale,dtype=torch.float32))
        self.shared=nn.Sequential(nn.Linear(224,32),nn.ReLU())
        self.labels=nn.Linear(32,12);self.va=nn.Linear(32,2)
        self.distribution=nn.Linear(32,12);self.family=nn.Linear(32,4)

    def forward(self,x):
        hidden=self.shared((x-self.mean)/self.scale)
        return self.labels(hidden),torch.tanh(self.va(hidden)),self.distribution(hidden),self.family(hidden)


def samples(rows,root,label_table,va_source='observer'):
    ids=[r['label_id'] for r in label_table['labels']];families=[f['id'] for f in label_table['families']]
    items=[];excluded=[]
    for row in rows:
        x=vector(root,row)
        if x is None or row['quality']!='good':
            excluded.append(dict(clip_id=row['clip_id'],reason='insufficient_valid_frames_or_annotation_quality'));continue
        y=np.asarray([int(k in row['labels']) for k in ids],dtype=np.float32)
        family=np.asarray([int(any(r['family']==f and r['label_id'] in row['labels'] for r in label_table['labels'])) for f in families],dtype=np.float32)
        items.append(dict(row=row,x=x,y=y,label_mask=row['label_state']=='labeled',family=family,
                          va=np.asarray([row.get('valence') or 0.,row.get('arousal') or 0.],dtype=np.float32),
                          va_mask=row.get('valence') is not None and row.get('va_source')==va_source,
                          distribution=np.asarray(row.get('dominant_distribution') or [0.]*12,dtype=np.float32),
                          distribution_mask=row.get('dominant_distribution') is not None))
    return items,excluded


def tensors(items):
    return {k:torch.tensor(np.asarray([r[k] for r in items])) for k in
            ('x','y','label_mask','family','va','va_mask','distribution','distribution_mask')}


def ccc_loss(pred,target):
    pm=pred.mean(0);tm=target.mean(0)
    covariance=((pred-pm)*(target-tm)).mean(0)
    variance=((pred-pm)**2).mean(0)+((target-tm)**2).mean(0)+(pm-tm)**2
    return (1-2*covariance/(variance+1e-6)).mean()


def loss(outputs,batch,active_classes,enabled):
    logits,va,dist,family=outputs;terms={}
    mask=batch['label_mask']
    if mask.any():
        terms['multilabel_bce']=nn.functional.binary_cross_entropy_with_logits(logits[mask][:,active_classes],batch['y'][mask][:,active_classes])
        if enabled['family']:terms['family_bce']=.2*nn.functional.binary_cross_entropy_with_logits(family[mask],batch['family'][mask])
    mask=batch['va_mask']
    if enabled['va'] and mask.any():
        term=nn.functional.mse_loss(va[mask],batch['va'][mask])
        if int(mask.sum())>=2:term=term+.2*ccc_loss(va[mask],batch['va'][mask])
        terms['va_mse_ccc']=.2*term
    mask=batch['distribution_mask']
    if enabled['distribution'] and mask.any():
        terms['distribution_kl']=.2*nn.functional.kl_div(nn.functional.log_softmax(dist[mask],dim=1),batch['distribution'][mask],reduction='batchmean')
    if not terms:raise ValueError('No supervised targets available')
    return sum(terms.values())


def train(args):
    torch.set_num_threads(4);torch.manual_seed(args.seed);np.random.seed(args.seed)
    torch.use_deterministic_algorithms(True)
    rows=jsonl(args.split);audit=validate_split(rows,args.data_root);label_table=table()
    if audit['synthetic_clips'] and not args.smoke_test:raise ValueError('Synthetic clips require --smoke-test')
    if not args.smoke_test and not args.data_license:raise ValueError('Record --data-license for real training')
    if args.epochs<1 or args.lr<=0:raise ValueError('Invalid training hyperparameters')
    output=Path(args.output)
    if output.exists() and any(output.iterdir()):raise ValueError('Model output directory must be empty')
    # Do not even load test vectors for selection.
    data,excluded=samples([r for r in rows if r['split']!='test'],args.data_root,label_table,args.va_source)
    training=[r for r in data if r['row']['split']=='train'];validation=[r for r in data if r['row']['split']=='val']
    if not training or not validation:raise ValueError('Usable train and validation clips required')
    tr=tensors(training);val=tensors(validation)
    if not tr['label_mask'].any() or not val['label_mask'].any():raise ValueError('Labeled train and validation clips required')
    y=tr['y'][tr['label_mask']];positive=y.sum(0);negative=len(y)-positive
    active=(positive>0)&(negative>0)
    if not active.any():raise ValueError('At least one label needs both positive and negative training examples')
    mean=tr['x'].mean(0).numpy();scale=np.maximum(tr['x'].numpy().std(0),.01)
    model=ClipModel(mean,scale);optimizer=torch.optim.AdamW(model.parameters(),lr=args.lr,weight_decay=.01)
    enabled=dict(multilabel=True,family=args.family,va=args.va and bool(tr['va_mask'].any()),distribution=args.soft and bool(tr['distribution_mask'].any()))
    history=[];best=-1;best_state=None
    ids=[r['label_id'] for r in label_table['labels']]
    for epoch in range(args.epochs):
        model.train();optimizer.zero_grad();objective=loss(model(tr['x']),tr,active,enabled)
        objective.backward();optimizer.step();model.eval()
        with torch.inference_mode():scores=model(val['x'])[0].sigmoid().numpy();scores[:,~active.numpy()]=0
        mask=np.broadcast_to(active.numpy(),scores.shape)&val['label_mask'].numpy()[:,None]
        report=multilabel(val['y'].numpy(),scores,ids,mask=mask)
        metric=report['macro_f1_supported']
        if metric is None:raise ValueError('No trained class has positive validation support; collect more subjects')
        history.append(dict(epoch=epoch+1,loss=float(objective.detach()),val_macro_f1_supported=metric))
        if metric>best:
            best=metric;best_state={k:v.detach().clone() for k,v in model.state_dict().items()}
    output.mkdir(parents=True,exist_ok=True);torch.save(best_state,output/'model.pt')
    write(output/'labels.v2.json',label_table);write(output/'features.v2.json',read(FEATURES));write_jsonl(output/'split.jsonl',rows)
    manifest=dict(schema_version=2,kind='clip-statistics-mlp',model_version=args.model_version,
                  label_version=label_table['label_version'],label_order=ids,feature_version=read(FEATURES)['feature_version'],
                  input_shape=[None,224],preprocessing=read(FEATURES)['preprocessing'],
                  weights=dict(file='model.pt',sha256=digest(output/'model.pt')),
                  split_sha256=digest(args.split),split_file='split.jsonl',
                  labels_sha256=digest(output/'labels.v2.json'),features_sha256=digest(output/'features.v2.json'),
                  thresholds=[.5]*12,threshold_policy='Fixed experimental threshold; not calibrated',
                  trained_label_mask=active.tolist(),enabled_heads=enabled,va_source=args.va_source,
                  family_order=[f['id'] for f in label_table['families']],
                  evaluation_only=True,synthetic_pipeline_test=bool(args.smoke_test),approved_for_runtime=False,
                  data_license=args.data_license,subject_disjoint_verified=True,real_expression_validation_complete=False)
    write(output/'manifest.json',manifest)
    write(output/'training.json',dict(history=history,best_validation_macro_f1=best,audit=audit,excluded=excluded,
          test_used_for_selection=False,config=vars(args),environment=dict(python=platform.python_version(),torch=torch.__version__,numpy=np.__version__,device='cpu')))
    return manifest


def load(manifest_path):
    manifest=read(manifest_path);root=Path(manifest_path).parent
    if manifest.get('kind')!='clip-statistics-mlp':raise ValueError('Unsupported model kind')
    for name,expected in [(manifest['weights']['file'],manifest['weights']['sha256']),('labels.v2.json',manifest['labels_sha256']),('features.v2.json',manifest['features_sha256'])]:
        from .data import safe_path
        if digest(safe_path(root,name))!=expected:raise ValueError('Model bundle checksum mismatch')
    model=ClipModel(np.zeros(224),np.ones(224))
    model.load_state_dict(torch.load(root/manifest['weights']['file'],map_location='cpu',weights_only=True));model.eval()
    return manifest,model,table(root/'labels.v2.json')
