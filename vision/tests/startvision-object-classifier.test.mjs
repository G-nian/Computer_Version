import test from "node:test";
import assert from "node:assert/strict";

import { createOnnxClassifier } from "../runtime/emotion-model.js";
import { createEmotionFromConfig, resolveConfig } from "../runtime/index.js";
import { createEmotionTracker } from "../runtime/emotion.js";

/**
 * 运行时接线测试：用真实的 createOnnxClassifier 产出对象（ONNX 会话用本地替身），
 * 走 resolveConfig → createEmotionFromConfig → 首帧 update，
 * 验证"对象型分类器经 startVision 主线程分支"真的会执行推理，而不是退回规则版。
 */

const LABELS = {
  label_version: "fer8-v1",
  task: "single_label_image",
  labels: [
    { label_id: "neutral" },
    { label_id: "happiness" },
    { label_id: "surprise" },
    { label_id: "sadness" },
  ],
};

const MANIFEST = {
  schema_version: 1,
  kind: "resnet18",
  model_version: "fer8-v2@sha256:abc12345",
  label_version: "fer8-v1",
  preprocessing: {
    input_type: "image",
    crop: "pre_cropped_face_no_detector",
    resize: [224, 224],
    interpolation: "bilinear",
    antialias: true,
    channel_order: "RGB",
    scale: 255.0,
    mean: [0.485, 0.456, 0.406],
    std: [0.229, 0.224, 0.225],
    exif_transpose: true,
  },
  threshold: 0.4,
  io: { input: "input", output: "probabilities" },
  labels_file: "labels.json",
  label_order: ["neutral", "happiness", "surprise", "sadness"],
  weights: { file: "weights.pt", sha256: "a".repeat(64) },
};

function fakeRuntime() {
  const calls = { run: 0 };
  const ort = {
    Tensor: class {
      constructor(type, data, dims) {
        this.type = type;
        this.data = data;
        this.dims = dims;
      }
    },
  };
  const session = {
    run(inputs) {
      calls.run += 1;
      assert.ok(inputs.input, "推理必须传入 input 张量");
      // 固定输出：happiness 最高
      return { probabilities: { data: new Float32Array([0.05, 0.7, 0.15, 0.1]) } };
    },
  };
  return { ort, session, calls };
}

function fakeCrop(source, box, { size } = {}) {
  assert.ok(source && box, "裁剪需要原图与脸框");
  const data = new Uint8ClampedArray(size * size * 4).fill(200);
  for (let i = 3; i < data.length; i += 4) data[i] = 255;
  return { data, width: size, height: size };
}

const blend = (pairs) => [{ categories: pairs.map(([categoryName, score]) => ({ categoryName, score })) }];
const face = blend([["mouthSmileLeft", 0.9], ["mouthSmileRight", 0.9]]);

test("createOnnxClassifier 对象经 startVision 配置 → 主线程 → 首帧真的调用 ONNX", () => {
  const { ort, session, calls } = fakeRuntime();
  const classifier = createOnnxClassifier({
    manifest: MANIFEST,
    labels: LABELS,
    ort,
    session,
    crop: fakeCrop,
  });

  const notices = [];
  const config = resolveConfig({
    emotionClassifier: classifier,
    onNotice: (text) => notices.push(text),
  });

  assert.equal(config.useWorker, false, "对象型分类器必须切主线程");
  assert.equal(notices.length, 1, "必须触发 onNotice，不能静默");
  assert.match(notices[0], /主线程/);

  const tracker = createEmotionFromConfig({
    ...config,
    emotionIntervalMs: 0,
    emotionStateIntervalMs: 0,
    emotionMinScore: 0.1,
  });

  const state = tracker.update(face, 0, "good", { source: {}, box: {} });
  assert.ok(state, "首帧应返回状态");
  assert.equal(calls.run, 1, "ONNX session.run 必须被真实调用一次");
  assert.equal(state.model_version, MANIFEST.model_version, "model_version 应来自权重包");
  assert.equal(state.labels[0]?.label_id, "happiness", "标签应来自 ONNX 输出");
});

test("对象型分类器 + 显式 useWorker:true → 抛错，不允许静默走 Worker", () => {
  const { ort, session } = fakeRuntime();
  const classifier = createOnnxClassifier({
    manifest: MANIFEST,
    labels: LABELS,
    ort,
    session,
    crop: fakeCrop,
  });
  assert.throws(
    () => resolveConfig({ useWorker: true, emotionClassifier: classifier }),
    /无法传给 Worker|useWorker/,
  );
});

test("对象型分类器经 createEmotionFromConfig 时不能退回规则版", () => {
  const { ort, session } = fakeRuntime();
  const classifier = createOnnxClassifier({
    manifest: MANIFEST,
    labels: LABELS,
    ort,
    session,
    crop: fakeCrop,
  });
  const tracker = createEmotionFromConfig({
    emotion: true,
    emotionIntervalMs: 0,
    emotionStateIntervalMs: 0,
    emotionMinScore: 0.1,
    emotionClassifier: classifier,
  });
  assert.ok(tracker, "应建出 tracker");
  const state = tracker.update(face, 0, "good", { source: {}, box: {} });
  assert.equal(state.model_version, MANIFEST.model_version, "不能用 blendshape-au-v1 规则版");
});

test("裸函数包装后的 model_version 仍如实标为 custom-fn（不冒充训练模型）", () => {
  const tracker = createEmotionTracker({
    intervalMs: 0,
    stateIntervalMs: 0,
    minScore: 0.1,
    classifier: { modelVersion: "custom-fn", predict: () => [{ label_id: "happiness", score: 0.9 }] },
  });
  const state = tracker.update(face, 0, "good");
  assert.equal(state.model_version, "custom-fn");
});
