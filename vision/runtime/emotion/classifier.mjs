import { blendshapeMap } from "../signals.js";
import {scoreEmotions,EMOTION_LABEL_IDS} from "../emotion.js";
import { createTemporalEvidence } from "./temporal.js";

export const manifest = {
  unit: "clip", window_ms: [2000,10000,60000], temporal_version: "blendshape-temporal-v2",
  approved_for_runtime: false
};

export function createTemporalClassifier({baseline=null}={}) {
  const dynamics = createTemporalEvidence(baseline);
  function analyze({blendshapes, t_ms, quality="good", speaking=false, lk=null, affect=null}) {
    const map = blendshapeMap(blendshapes);
    if (quality !== "good" || !Object.keys(map).length || !Number.isFinite(t_ms)) {
      dynamics.reset();
      return { t_ms, valid:false, labels:[], events:[], temporal:{}, status:"unknown", affect:null };
    }
    const motion = dynamics.update(map,t_ms,speaking,lk);
    const labels = scoreEmotions(blendshapes,motion.evidence);
    return {t_ms, valid:true, affect, labels, temporal:motion.evidence, events:motion.completed,
      status:labels[0].score < 0.4 ? "unknown" : "ok"};
  }
  return { analyze, predict: input => analyze(input).labels, reset:dynamics.reset,
    setBaseline:dynamics.calibrate, labelIds:EMOTION_LABEL_IDS, modelVersion:manifest.temporal_version,
    labelVersion:"blendshape-au" };
}

// 输入按时间升序。分母包括低置信度的有效帧，persistence 按有效帧占比计算。
export function aggregate(frames, windows_ms=manifest.window_ms) {
  if (frames.some((f,i)=>!Number.isFinite(f.t_ms) || (i && f.t_ms <= frames[i-1].t_ms)))
    throw new Error("帧时间必须严格递增");
  const end = frames.at(-1)?.t_ms ?? 0;
  return windows_ms.map(window_ms=>{
    if (!Number.isFinite(window_ms) || window_ms <= 0) throw new Error("窗口必须为正数");
    const all=frames.filter(f=>f.t_ms>end-window_ms);
    const valid=all.filter(f=>f.valid!==false && (!f.quality || f.quality==="good") && f.labels?.length);
    const n=valid.length;
    const per_class={};
    for(const id of EMOTION_LABEL_IDS){
      let sum=0,max=0,hits=0;
      for(const f of valid){
        const v=f.labels.find(x=>x.label_id===id)?.score??0;
        sum+=v;
        max=Math.max(max,v);
        if(f.labels[0].label_id===id && v>=0.4 && f.status!=="unknown") hits++;
      }
      per_class[id]={mean:n?sum/n:null,max:n?max:null,persistence:n?hits/n:null};
    }
    const va=valid.map(f=>f.affect).filter(a=>Number.isFinite(a?.valence)&&Number.isFinite(a?.arousal));
    const affect=va.length?Object.fromEntries(["valence","arousal"].map(k=>[k,va.reduce((s,a)=>s+a[k],0)/va.length])):null;
    return {window_ms,n_frames:all.length,valid_ratio:all.length?n/all.length:0,per_class,affect,
      confidence:n?valid.reduce((s,f)=>s+f.labels[0].score,0)/n:null,source:manifest.temporal_version};
  });
}
