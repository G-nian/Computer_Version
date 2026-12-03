import test from "node:test";
import assert from "node:assert/strict";

import {
  EMOTION_LABEL_IDS,
  EMOTION_MODEL_VERSION,
  createEmotionTracker,
  scoreEmotions,
} from "../runtime/emotion.js";

const blend = (pairs) => [{ categories: pairs.map(([categoryName, score]) => ({ categoryName, score })) }];
const top = (labels) => labels[0];

test("静息脸输出中性，不会七类都低却全零", () => {
  const labels = scoreEmotions(blend([["jawOpen", 0.02], ["mouthClose", 0.1]]));
  assert.equal(labels.length, 8);
  assert.equal(top(labels).label_id, "neutral");
  assert.ok(top(labels).score > 0.8);
});

test("对称笑被判为高兴，单侧笑偏向轻蔑", () => {
  const happy = scoreEmotions(blend([
    ["mouthSmileLeft", 0.8], ["mouthSmileRight", 0.8], ["cheekSquintLeft", 0.4],
  ]));
  assert.equal(top(happy).label_id, "happiness");
  const smug = scoreEmotions(blend([
    ["mouthSmileLeft", 0.8], ["mouthSmileRight", 0.1],
  ]));
  assert.ok(["contempt", "happiness"].includes(top(smug).label_id));
});

test("张嘴+瞪眼+抬眉被判为惊讶", () => {
  const labels = scoreEmotions(blend([
    ["jawOpen", 0.8], ["eyeWideLeft", 0.7], ["eyeWideRight", 0.7],
    ["browOuterUpLeft", 0.6], ["browOuterUpRight", 0.6],
  ]));
  assert.equal(top(labels).label_id, "surprise");
});

test("tracker 只接受 good 质量，并按 4 Hz 节流", () => {
  const tracker = createEmotionTracker({ intervalMs: 250, smooth: 0, minScore: 0.4 });
  const face = blend([["mouthSmileLeft", 0.8], ["mouthSmileRight", 0.8]]);
  // 新语义：low 仍产出过程量（供录制/证据），但不发标签
  const low = tracker.update(face, 0, "low");
  assert.ok(low, "low 质量应仍返回过程量");
  assert.deepEqual(low.labels, []);
  assert.equal(low.emit_model_result, false);
  const first = tracker.update(face, 0, "good");
  assert.equal(first.event, undefined);
  assert.equal(first.model_version, EMOTION_MODEL_VERSION);
  assert.ok(first.labels.length >= 1 && first.labels.length <= 3);
  assert.deepEqual(first.labels.map((item) => item.label_id).sort(),
    [...new Set(first.labels.map((item) => item.label_id))].sort());
  assert.equal(tracker.update(face, 100, "good"), null);
  assert.ok(tracker.update(face, 250, "good"));
});

test("没有 blendshape 或证据低于阈值时不产出 model_result", () => {
  const tracker = createEmotionTracker({ intervalMs: 0, smooth: 0, minScore: 0.99 });
  assert.equal(tracker.update(null, 0, "good"), null);
  assert.equal(tracker.update(blend([]), 0, "good"), null);
  // 中等强度的笑：规则能算出来，但概率没到苛刻的 0.99。
  // 新语义：不发标签（labels 为空、emission_status=unknown），过程量仍然产出；
  // 调用方见 labels 为空就不再 push model_result，所以"不产出 model_result"仍成立。
  const mild = blend([["mouthSmileLeft", 0.5], ["mouthSmileRight", 0.5]]);
  const result = tracker.update(mild, 0, "good");
  assert.ok(result, "过程量应仍可产出");
  assert.deepEqual(result.labels, []);
  assert.equal(result.emission_status, "unknown");
});

test("标签 id 与训练侧 labels.json 的八类一致", () => {
  assert.deepEqual(EMOTION_LABEL_IDS, [
    "neutral", "happiness", "surprise", "sadness",
    "anger", "disgust", "fear", "contempt",
  ]);
});
