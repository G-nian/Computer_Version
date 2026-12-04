import test from "node:test";
import assert from "node:assert/strict";

import { createPipeline } from "../runtime/pipeline.js";

function centeredFace(overrides = {}) {
  const points = Array.from({ length: 478 }, () => ({ x: 0.5, y: 0.5 }));
  points[1] = { x: 0.5, y: 0.55 };
  points[10] = { x: 0.5, y: 0.3 };
  points[152] = { x: 0.5, y: 0.78 };
  points[33] = { x: 0.38, y: 0.45 };
  points[133] = { x: 0.46, y: 0.45 };
  points[362] = { x: 0.54, y: 0.45 };
  points[263] = { x: 0.62, y: 0.45 };
  return Object.assign(points, overrides);
}

const blend = (pairs) => [{ categories: pairs.map(([categoryName, score]) => ({ categoryName, score })) }];

test("pipeline 把观察值同时返回并转给 onObservation", () => {
  const seen = [];
  const pipeline = createPipeline({ onObservation: (observation) => seen.push(observation) });

  const base = { landmarks: centeredFace(), blendshapes: blend([["jawOpen", 0.7]]), brightness: 130 };
  let returned = null;
  for (let t = 0; t <= 200; t += 40) {
    const observation = pipeline.feed({ ...base, t_ms: t });
    if (observation) returned = observation;
  }

  assert.ok(returned, "应至少产出一条观察值");
  assert.equal(seen.length >= 1, true);
  assert.deepEqual(seen.at(-1), returned, "回调与返回值必须一致");
  assert.equal(returned.event, "mouth_motion");
});

test("pipeline 无人脸时按宽限期产出一条 unavailable", () => {
  const seen = [];
  const pipeline = createPipeline({ thresholds: { faceGraceMs: 300 }, onObservation: (o) => seen.push(o) });
  for (let t = 0; t <= 900; t += 100) {
    pipeline.feed({ t_ms: t, landmarks: null, blendshapes: null, brightness: null });
  }
  assert.equal(seen.length, 1);
  assert.deepEqual(seen[0], { t_ms: 300, event: "unavailable", quality: "unavailable", confidence: 0 });
});

test("pipeline.reset 之后重新计时", () => {
  const seen = [];
  const pipeline = createPipeline({ thresholds: { faceGraceMs: 300 }, onObservation: (o) => seen.push(o) });
  for (let t = 0; t <= 500; t += 100) {
    pipeline.feed({ t_ms: t, landmarks: null, blendshapes: null, brightness: null });
  }
  assert.equal(seen.length, 1);

  pipeline.reset();
  for (let t = 600; t <= 1000; t += 100) {
    pipeline.feed({ t_ms: t, landmarks: null, blendshapes: null, brightness: null });
  }
  assert.equal(seen.length, 2, "reset 后应能再次报 unavailable");
});

test("pipeline 在 calibrateMs 到点后回调一次 onCalibration（M2）", () => {
  const reports = [];
  const pipeline = createPipeline({ calibrateMs: 200, onCalibration: (result) => reports.push(result) });
  const base = { landmarks: centeredFace(), blendshapes: blend([["jawOpen", 0.01]]), brightness: 130 };
  for (let t = 0; t <= 400; t += 50) pipeline.feed({ ...base, t_ms: t });
  assert.equal(reports.length, 1, "应只上报一次");
  assert.equal(reports[0].verdict, "good");
  assert.ok(reports[0].frames >= 4);

  pipeline.feed({ ...base, t_ms: 500 });
  assert.equal(reports.length, 1, "上报后不再重复");
});

test("pipeline.finishCalibration 能提前结项（例如用户提前关摄像头）", () => {
  const reports = [];
  const pipeline = createPipeline({ calibrateMs: 5000, onCalibration: (result) => reports.push(result) });
  pipeline.feed({ t_ms: 0, landmarks: centeredFace(), blendshapes: blend([["jawOpen", 0.01]]), brightness: 130 });
  pipeline.finishCalibration();
  assert.equal(reports.length, 1);
  pipeline.finishCalibration();
  assert.equal(reports.length, 1);
});

test("pipeline.pushModelResult 透传并遵守契约", () => {
  const seen = [];
  const pipeline = createPipeline({ onObservation: (o) => seen.push(o) });
  const observation = pipeline.pushModelResult({
    t_ms: 120,
    labels: [{ label_id: "smile", score: 0.4999 }],
    model_version: "face8-v1@sha256:abc",
    classification_status: "unknown",
  });
  assert.equal(observation.event, "model_result");
  assert.equal(observation.labels[0].score, 0.4999);
  assert.equal(observation.classification_status, "unknown");
  assert.equal(seen.length, 1);
  assert.throws(() => pipeline.pushModelResult({ t_ms: 1, labels: [], model_version: "x" }));
});

test("校准期间不推 model_result：开局不会先冒一条 neutral", () => {
  const seen = [];
  const pipeline = createPipeline({ calibrateMs: 200, onObservation: (o) => seen.push(o) });
  const payload = {
    t_ms: 100,
    labels: [{ label_id: "neutral", score: 0.9 }],
    model_version: "blendshape-au-v1",
  };

  assert.equal(pipeline.calibrating, true, "刚开始应处于校准中");
  assert.equal(pipeline.pushModelResult(payload), null, "校准期应丢弃");
  assert.equal(seen.length, 0);

  // 喂满校准窗口
  const base = { landmarks: centeredFace(), blendshapes: blend([["jawOpen", 0.01]]), brightness: 130 };
  for (let t = 0; t <= 300; t += 50) pipeline.feed({ ...base, t_ms: t });
  assert.equal(pipeline.calibrating, false, "校准应已结束");

  const observation = pipeline.pushModelResult({ ...payload, t_ms: 400 });
  assert.equal(observation?.event, "model_result");
  assert.equal(seen.length, 1);
});
