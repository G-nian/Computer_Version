import { blendshapeMap, clamp01 } from "../../../vision/runtime/signals.js";
import { createTemporalEvidence } from "./temporal.js";

export const manifest = {
  unit: "clip", window_ms: [2000,10000,60000], temporal_version: "blendshape-temporal-v2",
  approved_for_runtime: false
};

export const EMOTION_LABEL_IDS = [
  "neutral", "happiness", "surprise", "sadness",
  "anger", "disgust", "fear", "contempt",
];

const avg = (map, ...keys) => keys.reduce((sum, key) => sum + (map[key] ?? 0), 0) / keys.length;

export function scoreEmotions(faceBlendshapes, temporalEvidence = null) {
  const map = blendshapeMap(faceBlendshapes);
  if (Object.keys(map).length === 0) return [];

  const smileLeft = map.mouthSmileLeft ?? 0;
  const smileRight = map.mouthSmileRight ?? 0;
  const smile = (smileLeft + smileRight) / 2;
  const dimple = avg(map, "mouthDimpleLeft", "mouthDimpleRight");
  const squint = avg(map, "eyeSquintLeft", "eyeSquintRight",
    "cheekSquintLeft", "cheekSquintRight");
  const frown = avg(map, "mouthFrownLeft", "mouthFrownRight");
  const lowerDown = avg(map, "mouthLowerDownLeft", "mouthLowerDownRight");
  const innerUp = map.browInnerUp ?? 0;
  const browDown = avg(map, "browDownLeft", "browDownRight");
  const browUp = avg(map, "browOuterUpLeft", "browOuterUpRight");
  const press = avg(map, "mouthPressLeft", "mouthPressRight");
  const sneer = avg(map, "noseSneerLeft", "noseSneerRight");
  const upperUp = avg(map, "mouthUpperUpLeft", "mouthUpperUpRight");
  const jaw = map.jawOpen ?? 0;
  const wide = avg(map, "eyeWideLeft", "eyeWideRight");
  const stretch = avg(map, "mouthStretchLeft", "mouthStretchRight");

  // 每类先算 0..1 的动作单元证据强度；系数来自 FACS 的常见组合，
  // 没做人群校准，所以下游只当弱线索。
  const raw = {
    happiness: 0.9 * smile + 0.2 * dimple + 0.15 * squint,
    sadness: 0.55 * innerUp + 0.5 * frown + 0.15 * lowerDown,
    anger: 0.7 * browDown + 0.35 * press + 0.25 * sneer + 0.15 * upperUp,
    surprise: 0.5 * jaw + 0.3 * wide + 0.35 * browUp,
    fear: 0.4 * wide + 0.35 * innerUp + 0.25 * stretch + 0.2 * jaw,
    disgust: 0.6 * sneer + 0.45 * upperUp + 0.15 * press,
    contempt: 0.8 * Math.abs(smileLeft - smileRight) + 0.1 * dimple,
  };
  for (const [id, signal] of Object.entries(temporalEvidence ?? {})) {
    if (Object.hasOwn(raw, id) && Number.isFinite(signal?.boost)) raw[id] += signal.boost;
  }
  // 静息脸不是“七类都很低、概率全零”，要有明确的中性先验。
  const peak = Math.max(...Object.values(raw));
  raw.neutral = clamp01(1 - 1.7 * peak);

  // 温度越低越果断；0.16 让 0.5 以上的证据能压过中性先验，
  // 又不会把 0.1 的噪声放大成 90%。
  const temperature = 0.16;
  const exps = {};
  let total = 0;
  for (const [label, score] of Object.entries(raw)) {
    const value = Math.exp(clamp01(score) / temperature);
    exps[label] = value;
    total += value;
  }
  return EMOTION_LABEL_IDS
    .map((label_id) => ({ label_id, score: exps[label_id] / total }))
    .sort((a, b) => b.score - a.score);
}



// 每路视频独立创建实例。逐帧输入，分类结果可按需抽样。
export function createTemporalClassifier({baseline=null}={}) {
  const dynamics = createTemporalEvidence(baseline);
  function analyze({blendshapes, t_ms, quality="good", speaking=false}) {
    const map = blendshapeMap(blendshapes);
    if (quality !== "good" || !Object.keys(map).length || !Number.isFinite(t_ms)) {
      dynamics.reset();
      return { t_ms, valid:false, labels:[], events:[] };
    }
    const motion = dynamics.update(map,t_ms,speaking);
    const labels = scoreEmotions(blendshapes,motion.evidence);
    return {t_ms, valid:true, labels, temporal:motion.evidence, events:motion.completed,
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
