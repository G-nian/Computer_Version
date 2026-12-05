"""Metrics with explicit masks, supports and undefined values (JSON null)."""
import numpy as np


def multilabel(truth, scores, ids, thresholds=.5, mask=None):
    y=np.asarray(truth,dtype=bool);p=np.asarray(scores,dtype=float)
    if y.ndim!=2 or y.shape!=p.shape or y.shape[1]!=len(ids) or not np.isfinite(p).all():
        raise ValueError('Metric input dimensions/values invalid')
    m=np.ones_like(y,dtype=bool) if mask is None else np.asarray(mask,dtype=bool)
    if m.shape!=y.shape or (p<0).any() or (p>1).any():
        raise ValueError('Invalid metric mask/probabilities')
    pred=p>=thresholds; rows=[]
    for j,name in enumerate(ids):
        known=m[:,j];actual=y[:,j]&known;positive=pred[:,j]&known
        tp=int((actual&positive).sum());fp=int((~actual&positive).sum());fn=int((actual&~positive).sum())
        support=int(actual.sum());n=int(known.sum())
        rows.append(dict(label_id=name,n=n,support=support,tp=tp,fp=fp,fn=fn,
                         precision=tp/(tp+fp) if tp+fp else 0.,recall=tp/support if support else None,
                         f1=2*tp/(2*tp+fp+fn) if support and 2*tp+fp+fn else None))
    defined=[r['f1'] for r in rows if r['f1'] is not None]
    tp=sum(r['tp'] for r in rows);fp=sum(r['fp'] for r in rows);fn=sum(r['fn'] for r in rows)
    return dict(n=len(y),per_class=rows,macro_f1_supported=float(np.mean(defined)) if defined else None,
                macro_policy='Average only classes with positive reference support; list omitted classes explicitly',
                unsupported_labels=[r['label_id'] for r in rows if not r['support']],
                micro_f1=2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else None,
                rejection_rate=float((~pred.any(1)).mean()) if len(y) else None)


def ccc(truth,prediction):
    y=np.asarray(truth,dtype=float);p=np.asarray(prediction,dtype=float)
    if len(y)<2:return None
    denominator=y.var()+p.var()+(y.mean()-p.mean())**2
    return float(2*np.mean((y-y.mean())*(p-p.mean()))/denominator) if denominator>1e-12 else None


def binary_ece(truth,scores,bins=5):
    y=np.asarray(truth,dtype=float).reshape(-1);p=np.asarray(scores,dtype=float).reshape(-1)
    if not len(y):return None
    error=0.; occupied=[]
    for i in range(bins):
        mask=(p>=i/bins)&(p<(i+1)/bins if i<bins-1 else p<=1)
        if mask.any():
            count=int(mask.sum());acc=float(y[mask].mean());confidence=float(p[mask].mean())
            error+=count/len(y)*abs(acc-confidence)
            occupied.append(dict(n=count,mean_target=acc,mean_probability=confidence))
    return dict(ece=error,bins=bins,samples=len(y),occupied_bins=occupied,
                interpretation='Exploratory binary calibration per label; not multiclass top-label ECE')


def agreement(annotations,ids):
    grouped={}
    for row in annotations:
        if row['annotation_role']=='independent': grouped.setdefault(row['clip_id'],{})[row['annotator_id']]=row
    raters=sorted({r for group in grouped.values() for r in group});reports=[]
    for i,left in enumerate(raters):
        for right in raters[i+1:]:
            shared=[g for g in grouped.values() if left in g and right in g]
            comparable=[g for g in shared if g[left]['label_state']=='labeled' and g[right]['label_state']=='labeled']
            rows=[]
            for label in ids:
                a=np.asarray([label in g[left]['labels'] for g in comparable]);b=np.asarray([label in g[right]['labels'] for g in comparable])
                if len(a):
                    observed=float((a==b).mean());pa=float(a.mean());pb=float(b.mean());expected=pa*pb+(1-pa)*(1-pb)
                    kappa=(observed-expected)/(1-expected) if 1-expected>1e-12 else None
                else:observed=kappa=None
                rows.append(dict(label_id=label,n=len(a),left_positive=int(a.sum()),right_positive=int(b.sum()),agreement=observed,kappa=kappa))
            reports.append(dict(annotators=[left,right],shared_clips=len(shared),both_labeled=len(comparable),
                                excluded_uncertain_or_unavailable=len(shared)-len(comparable),per_class=rows))
    return dict(pairs=reports,policy='Per-label Cohen kappa on independently labeled clips; unknown judgments excluded, counts reported')
