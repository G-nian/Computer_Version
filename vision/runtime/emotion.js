/**
 * 表情输出：MediaPipe 的 52 个 ARKit 风格 blendshape → 标签 + 过程量。
 *
 * 结构（按《一周技术路线与验收方案》4.7「emotion.js 拆成三个文件」）：
 *   emotion/features.js  52 维 → 区域聚合 / 左右差 / 强度 / 眨眼
 *   emotion/affect.js    动作直算 效价·唤醒（不从标签反推）+ 一致性检查
 *   emotion/events.js    动作事件的生命周期（start / peak / end）
 *   本文件               薄壳：节流 + EMA + 组装，保持 createEmotionTracker 接口不变
 *
 * 标签仍来自规则版（blendshape-au-v1）：训练侧目前只有 fixture，不能拿假权重冒充模型。
 * 郭子毅交付真权重后，通过 classifier 注入替换（见 emotion-model.js），本文件不用改。
 *
 * 本文件必须只依赖 signals.js 与 emotion/ 下的纯逻辑——它会被拼进 classic worker。
 */

import { blendshapeMap, clamp01 } from "./signals.js";
import { asymmetry, blinkStats, intensity, regionStats } from "./emotion/features.js";
import { AFFECT_SOURCE, checkConsistency, estimateAffect } from "./emotion/affect.js";
import { createEventDetector } from "./emotion/events.js";

export const EMOTION_MODEL_VERSION = "blendshape-au-v1";
export const EMOTION_LABEL_IDS = [
  "neutral", "happiness", "surprise", "sadness",
  "anger", "disgust", "fear", "contempt",
];

const avg = (map, ...keys) => keys.reduce((sum, key) => sum + (map[key] ?? 0), 0) / keys.length;

/**
 * 单帧 blendshape → 八类概率（已归一化，按分数降序）。
 * 纯函数，方便用固定动作单元做回归测试。
 */
export function scoreEmotions(faceBlendshapes) {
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

/**
 * 连续帧的节流 + EMA，并在同一结果里附带过程量。
 *
 * `classifier` 可注入（真实模型见 emotion-model.js）；默认规则版。
 * `baseline` 是 calibrate.js 采到的 52 维个人基线聚合（按区域均值），用于算强度。
 *
 * @returns {{t_ms:number, labels:object[], model_version:string, label_version?:string,
 *   regions?:object, asym?:object, intensity?:object, affect?:object,
 *   events?:object[], blink?:object, gaze?:object, head?:object,
 *   emission_status:string, consistency?:object}|null}
 */
export function createEmotionTracker({
  intervalMs = 250,
  smooth = 0.35,
  minScore = 0.4,
  classifier = null,
  baseline = null,
  affect = true,
  events = true,
  consistency = true,
} = {}) {
  const active = classifier ?? {
    modelVersion: EMOTION_MODEL_VERSION,
    labelVersion: "blendshape-au",
    labelIds: EMOTION_LABEL_IDS,
    predict: ({ blendshapes }) => scoreEmotions(blendshapes),
  };
  const labelIds = active.labelIds ?? EMOTION_LABEL_IDS;
  const detector = events ? createEventDetector() : null;

  let smoothed = null;
  let lastEmit = -Infinity;
  // 52 维个人基线（calibrate.js 产出）；没有它时强度用默认静息先验
  let baselineRegions = null;

  /** 校准完成后注入基线；只保留在内存里（文档 §0.4 隐私约束） */
  function setBaseline(baseline) {
    baselineRegions = baseline?.regions ?? null;
  }

  function reset() {
    smoothed = null;
    lastEmit = -Infinity;
    detector?.reset();
  }

  /**
   * @param {any} faceBlendshapes MediaPipe 的 Classifications[]
   * @param {number} t_ms
   * @param {string} quality
   * @param {{source?:any, box?:object, gaze?:object, head?:object}} [extras]
   */
  function update(faceBlendshapes, t_ms, quality = "good", extras = {}) {
    if (quality !== "good") return null;

    const map = blendshapeMap(faceBlendshapes);
    // 事件每帧都跑（事件需要连续帧才能定起止），但输出仍按 intervalMs 节流
    const fired = detector ? detector.update({ map, gaze: extras.gaze ?? null, head: extras.head ?? null, t_ms }) : [];
    if (!(t_ms - lastEmit >= intervalMs)) return null;

    const scores = active.predict({ blendshapes: faceBlendshapes, t_ms, quality, ...extras });
    if (!Array.isArray(scores) || scores.length === 0) return null;

    const byId = new Map(scores.map((item) => [item.label_id, item.score]));
    smoothed = smoothed === null
      ? Object.fromEntries(byId)
      : Object.fromEntries(Array.from(byId, ([id, score]) => [
        id,
        smooth * (smoothed[id] ?? score) + (1 - smooth) * score,
      ]));

    const sorted = labelIds
      .filter((id) => smoothed[id] !== undefined)
      .map((label_id) => ({ label_id, score: smoothed[label_id] }))
      .sort((a, b) => b.score - a.score);
    if (sorted.length === 0) return null;

    const top = sorted[0];
    const weak = top.label_id !== "neutral" && top.score < minScore;
    const affectResult = affect ? estimateAffect(map) : null;

    lastEmit = t_ms;
    return {
      t_ms,
      // 弱证据时不编标签：labels 空，emission_status 标 unknown（"没看清"是合法输出）
      labels: weak ? [] : sorted.filter((item) => item.score >= 0.05).slice(0, 3),
      model_version: active.modelVersion,
      label_version: active.labelVersion ?? undefined,
      emission_status: weak ? "unknown" : "ok",
      // FR1 的过程量
      regions: regionStats(map),
      asym: asymmetry(map),
      intensity: intensity(map, baseline?.regions ?? baselineRegions),
      blink: blinkStats(map),
      // FR2：动作直算的效价/唤醒 + 与标签的一致性（只报告矛盾，不互相修正）
      affect: affectResult
        ? {
          ...affectResult,
          source: affectResult.source ?? AFFECT_SOURCE,
          ...(consistency && !weak && sorted.length
            ? { consistency: checkConsistency(affectResult, sorted, { minScore }) }
            : {}),
        }
        : undefined,
      events: fired.length ? fired : undefined,
      gaze: extras.gaze ?? undefined,
      head: extras.head ?? undefined,
    };
  }

  return { update, reset, setBaseline, classifier: active };
}