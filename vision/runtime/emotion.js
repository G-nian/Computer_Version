/**
 * 表情八类输出：MediaPipe 的 52 个 ARKit 风格 blendshape → FER+ 八类概率。
 *
 * 为什么先做规则版：
 *   vision/training 目前只有 fixture（manifest 写明 "No trained facial-expression
 *   weights are available"），现场不能拿假权重冒充分类器。MediaPipe 已经给出
 *   眼、眉、嘴、鼻的动作单元强度，可以先把「动作单元 → 八类」的规则链路跑通，
 *   让面板和对话真正收到 model_result；郭子毅交付真权重后，只需把这里换成
 *   ONNX/XGBoost 推理，事件字段和下游完全不变。
 *
 * 因此 model_version 固定为 blendshape-au-v1，绝不写成训练模型的名字。
 * 标签 id 与 vision/training/labels.json、web/avatar-preview/vision-panel.mjs 一致。
 *
 * 本文件不引用 DOM，可在 Node 里直接跑 `node --test`。
 */

import { blendshapeMap, clamp01 } from "./signals.js";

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
 * 连续帧的节流 + EMA。模型结果上限 4 Hz；同一 2 秒窗口内标签抖动明显时，
 * 分数会先被平滑掉，不会一帧一个标签刷进对话。
 */
export function createEmotionTracker({
  intervalMs = 250,
  smooth = 0.35,
  minScore = 0.4,
} = {}) {
  let smoothed = null;
  let lastEmit = -Infinity;

  function reset() {
    smoothed = null;
    lastEmit = -Infinity;
  }

  /**
   * @returns {{t_ms:number, labels:{label_id:string, score:number}[], model_version:string}|null}
   *   null 表示这一帧不产出可靠结果（无脸、画面质量不足、节流中、证据太弱）。
   */
  function update(faceBlendshapes, t_ms, quality = "good") {
    if (quality !== "good") return null;
    if (!(t_ms - lastEmit >= intervalMs)) return null;
    const frame = scoreEmotions(faceBlendshapes);
    if (frame.length === 0) return null;

    smoothed = smoothed === null
      ? Object.fromEntries(frame.map((item) => [item.label_id, item.score]))
      : Object.fromEntries(frame.map((item) => [
        item.label_id,
        smooth * (smoothed[item.label_id] ?? item.score) + (1 - smooth) * item.score,
      ]));
    const sorted = EMOTION_LABEL_IDS
      .map((label_id) => ({ label_id, score: smoothed[label_id] }))
      .sort((a, b) => b.score - a.score);

    const top = sorted[0];
    // 规则版知道自己的边界：非中性标签低于阈值时宁可不发，
    // 面板显示“画面里没有明确表情”，而不是编一个标签。
    if (top.label_id !== "neutral" && top.score < minScore) return null;
    lastEmit = t_ms;
    return {
      t_ms,
      labels: sorted.filter((item) => item.score >= 0.05).slice(0, 3),
      model_version: EMOTION_MODEL_VERSION,
    };
  }

  return { update, reset };
}
