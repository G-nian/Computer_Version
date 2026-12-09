import test from "node:test";
import assert from "node:assert/strict";

import { createCalibration, isDrifted, summarize } from "../runtime/calibrate.js";
import { createPipeline } from "../runtime/pipeline.js";
import { createEmotionTracker } from "../runtime/emotion.js";

function blend(pairs) {
  return [{ categories: pairs.map(([categoryName, score]) => ({ categoryName, score })) }];
}

function faceFrame(t, overrides = {}) {
  return {
    t_ms: t,
    face: true,
    quality: "good",
    faceRatio: 0.1,
    brightness: 130,
    yaw: 0.05,
    centerX: 0.5,
    gazeX: 0.05,
    values: { browInnerUp: 0.1, jawOpen: 0.12, mouthSmileLeft: 0.05, mouthSmileRight: 0.05 },
    ...overrides,
  };
}

test("校准产出 52 维中位数基线，并聚合成四区域", () => {
  const calibration = createCalibration({ durationMs: 200, minFrames: 3 });
  calibration.add(faceFrame(0, { values: { jawOpen: 0.1, browInnerUp: 0.2 } }));
  calibration.add(faceFrame(120, { values: { jawOpen: 0.3, browInnerUp: 0.2 } }));
  calibration.add(faceFrame(260, { values: { jawOpen: 0.2, browInnerUp: 0.2 } }));

  assert.equal(calibration.done(), true);
  const result = calibration.result();
  assert.ok(result.baseline, "应有基线");
  assert.equal(result.baseline.frames, 3);
  // 中位数：jawOpen [0.1,0.2,0.3] → 0.2；browInnerUp 全是 0.2
  assert.equal(result.baseline.values.jawOpen, 0.2);
  assert.equal(result.baseline.values.browInnerUp, 0.2);
  assert.ok(result.baseline.regions.brow, "应有区域聚合");
  assert.ok(result.baseline.regions.jaw.mean >= 0);
});

test("没有 blendshape 原值时不出基线（退化为只做画质校准）", () => {
  const calibration = createCalibration({ durationMs: 200, minFrames: 2 });
  calibration.add({ t_ms: 0, face: true, quality: "good", faceRatio: 0.1, brightness: 130, yaw: 0, centerX: 0.5 });
  calibration.add({ t_ms: 220, face: true, quality: "good", faceRatio: 0.1, brightness: 130, yaw: 0, centerX: 0.5 });
  assert.equal(calibration.result().baseline, null);
});

test("低质量帧不进基线（只要好帧）", () => {
  const calibration = createCalibration({ durationMs: 300, minFrames: 3 });
  calibration.add(faceFrame(0, { quality: "low", values: { jawOpen: 0.9 } }));
  calibration.add(faceFrame(120, { quality: "good", values: { jawOpen: 0.1 } }));
  calibration.add(faceFrame(200, { quality: "good", values: { jawOpen: 0.1 } }));
  calibration.add(faceFrame(280, { quality: "good", values: { jawOpen: 0.1 } }));
  const result = calibration.result();
  assert.ok(result.baseline);
  assert.equal(result.baseline.frames, 3);
  assert.ok(result.baseline.values.jawOpen <= 0.2, "低质量帧的 0.9 不应污染基线");
});

test("isDrifted：光照 / 姿态 / 取景 三类变化都能识别", () => {
  const base = summarize([faceFrame(0), faceFrame(100), faceFrame(200)]);

  assert.equal(isDrifted({ brightness: 132, yawSigned: 0.5, faceRatio: 0.1 }, base).stale, false);
  assert.ok(isDrifted({ brightness: 40, yawSigned: 0.5, faceRatio: 0.1 }, base).reasons.includes("lighting_changed"));
  assert.ok(isDrifted({ brightness: 130, yawSigned: 9, faceRatio: 0.1 }, base).reasons.includes("pose_changed"));
  assert.ok(isDrifted({ brightness: 130, yawSigned: 0.5, faceRatio: 0.03 }, base).reasons.includes("framing_changed"));
});

test("emotion.setBaseline：同一帧在高静息的人身上强度更低", () => {
  const map = blend([["jawOpen", 0.5], ["browInnerUp", 0.5]]);
  const low = createEmotionTracker({ intervalMs: 0 });
  const high = createEmotionTracker({ intervalMs: 0 });
  high.setBaseline({ regions: { jaw: { mean: 0.05, peak: 0.4 }, brow: { mean: 0.05, peak: 0.4 } } });

  const a = low.update(map, 1000, "good");
  const b = high.update(map, 1000, "good");
  assert.ok(a.intensity.overall > b.intensity.overall, `低基线=${a.intensity.overall} 高基线=${b.intensity.overall}`);
});

test("pipeline：校准产出基线，条件漂移后自动重采并回调", () => {
  const reports = [];
  const stales = [];
  const pipeline = createPipeline({
    calibrateMs: 200,
    driftFrames: 3,
    onCalibration: (result) => reports.push(result),
    onCalibrationStale: (reasons) => stales.push(reasons),
  });

  const frame = (t, overrides = {}) => ({
    t_ms: t,
    landmarks: Array.from({ length: 478 }, (_, i) => ({ x: i % 2 ? 0.45 : 0.62, y: i % 3 ? 0.42 : 0.8 })),
    blendshapes: blend([["jawOpen", 0.2], ["browInnerUp", 0.1]]),
    brightness: 130,
    ...overrides,
  });

  for (let t = 0; t <= 300; t += 50) pipeline.feed(frame(t));
  assert.equal(reports.length, 1, "第一次校准");
  assert.ok(reports[0].baseline, "第一次校准应带基线");
  assert.ok(pipeline.baseline, "pipeline.baseline 可读");

  // 光照突变：连续 3 帧触发漂移
  for (let t = 350; t <= 650; t += 50) pipeline.feed(frame(t, { brightness: 20 }));
  assert.equal(stales.length, 1, "应触发一次重采");

  // 重采期间继续喂（新条件）→ 再次产出基线
  for (let t = 700; t <= 1000; t += 50) pipeline.feed(frame(t, { brightness: 20 }));
  assert.equal(reports.length, 2, "重采后应再报一次校准");
  // 低光下 verdict 至少不能是 good（low 或 unavailable 都算合理判定）
  assert.notEqual(reports[1].verdict, "good", "低光条件下不应判 good");
});

test("偏航基线不依赖好帧：全 low 也能建立，打破 low→无基线→一直偏头 的死锁", () => {
  const calibration = createCalibration({ durationMs: 200, minFrames: 3 });
  for (let t = 0; t <= 300; t += 60) {
    calibration.add(faceFrame(t, { quality: "low", yaw: 0.5 }));
  }
  const result = calibration.result();
  // 好帧不足时退化用"有原值的帧"，基线仍然建立（否则偏头会死锁）
  assert.ok(result.baseline, "全 low 时基线也应能建立");
  assert.ok(result.baseline.frames >= 3, JSON.stringify(result.baseline));
  assert.ok(result.yawBaseline, "但偏航基线必须有");
  assert.ok(Math.abs(result.yawBaseline.signed - 0.5) < 0.01, JSON.stringify(result.yawBaseline));
});

test("pipeline：偏头的人校准后质量回到 good，且不刷转头事件", () => {
  const pipeline = createPipeline({ calibrateMs: 200, driftFrames: 999 });
  const landmarks = Array.from({ length: 478 }, (_, i) => ({ x: i % 2 ? 0.45 : 0.62, y: i % 3 ? 0.42 : 0.8 }));
  const blend = (pairs) => [{ categories: pairs.map(([categoryName, score]) => ({ categoryName, score })) }];
  const events = [];
  for (let t = 0; t <= 3000; t += 60) {
    const observation = pipeline.feed({
      t_ms: t,
      landmarks,
      blendshapes: blend([["jawOpen", 0.02], ["browInnerUp", 0.05]]),
      brightness: 130,
    });
    if (observation) events.push(observation);
  }
  assert.equal(pipeline.debug().quality, "good", "校准后应判 good");
  const turns = events.filter((item) => item.event === "head_turn" && item.phase !== "end");
  assert.ok(turns.length <= 1, `不应刷转头事件，实际 ${turns.length} 条`);
});

test("校准期间不发事件：没动也不会先冒一条 head_turn", () => {
  const reports = [];
  const pipeline = createPipeline({
    calibrateMs: 600,
    driftFrames: 999,
    onCalibration: (result) => reports.push(result),
  });
  // 一个"天生偏头"的正脸：偏航超过阈值，校准前会被误判
  const landmarks = Array.from({ length: 478 }, (_, i) => ({ x: i % 2 ? 0.45 : 0.62, y: i % 3 ? 0.42 : 0.8 }));
  const blend = (pairs) => [{ categories: pairs.map(([categoryName, score]) => ({ categoryName, score })) }];
  const emitted = [];

  for (let t = 0; t <= 1600; t += 60) {
    const observation = pipeline.feed({
      t_ms: t,
      landmarks,
      blendshapes: blend([["jawOpen", 0.02], ["browInnerUp", 0.05]]),
      brightness: 130,
    });
    if (observation) emitted.push({ t, event: observation.event });
  }

  assert.equal(reports.length, 1, "校准应完成一次");
  const duringCalibration = emitted.filter((item) => item.t < 600);
  assert.equal(duringCalibration.length, 0, `校准期间不应发事件：${JSON.stringify(duringCalibration)}`);
  const turns = emitted.filter((item) => item.event === "head_turn" && item.phase !== "end");
  assert.equal(turns.length, 0, `静止不该报转头：${JSON.stringify(turns)}`);
});
