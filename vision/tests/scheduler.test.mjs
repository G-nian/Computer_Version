import test from "node:test";
import assert from "node:assert/strict";

import { DROP_ORDER, createFrameScheduler } from "../runtime/scheduler.js";
import { createEmotionTracker } from "../runtime/emotion.js";

const blend = (pairs) => [{ categories: pairs.map(([categoryName, score]) => ({ categoryName, score })) }];

test("调度：脸每帧、姿态每 3 帧、手势每 2 帧", () => {
  const scheduler = createFrameScheduler();
  const plans = Array.from({ length: 6 }, () => scheduler.plan());
  assert.deepEqual(plans.map((p) => p.face), [true, true, true, true, true, true]);
  assert.deepEqual(plans.map((p) => p.pose), [true, false, false, true, false, false]);
  assert.deepEqual(plans.map((p) => p.gesture), [true, false, true, false, true, false]);
});

test("调度：掉帧时先丢姿态、再丢手势，脸永远不丢", () => {
  const scheduler = createFrameScheduler();
  assert.deepEqual(scheduler.dropped, []);

  scheduler.degrade();
  assert.deepEqual(scheduler.dropped, ["pose"]);
  assert.equal(scheduler.plan().pose, false);
  assert.equal(scheduler.plan().face, true);

  scheduler.degrade();
  assert.deepEqual(scheduler.dropped, ["pose", "gesture"]);
  const plan = scheduler.plan();
  assert.equal(plan.pose, false);
  assert.equal(plan.gesture, false);
  assert.equal(plan.face, true);

  // 到顶后不再下降
  scheduler.degrade();
  assert.equal(scheduler.level, DROP_ORDER.length);

  scheduler.recover();
  scheduler.recover();
  assert.equal(scheduler.level, 0);
});

test("调度：reset 后从第 0 帧重新开始", () => {
  const scheduler = createFrameScheduler();
  scheduler.plan();
  scheduler.plan();
  scheduler.reset();
  const plan = scheduler.plan();
  assert.equal(plan.index, 0);
  assert.equal(plan.pose, true);
  assert.equal(plan.gesture, true);
});

test("双速率：过程量 12 Hz、model_result 4 Hz", () => {
  const tracker = createEmotionTracker({ intervalMs: 250, stateIntervalMs: 83, smooth: 0, onlyOnChange: false });
  const face = blend([["mouthSmileLeft", 0.8], ["mouthSmileRight", 0.8]]);

  const states = [];
  const modelResults = [];
  for (let t = 0; t <= 500; t += 83) {
    const result = tracker.update(face, t, "good");
    if (result) states.push(result);
    if (result?.emit_model_result) modelResults.push(result);
  }
  // 0..498 每隔 83ms → 约 7 次过程量
  assert.ok(states.length >= 6 && states.length <= 7, `过程量次数 ${states.length}`);
  // 4 Hz：帧间隔 83 ms，500 ms 内落在标签节拍上的约 2 次（t=0 与 t≈332）
  assert.ok(modelResults.length >= 2 && modelResults.length <= 3, `model_result 次数 ${modelResults.length}`);
  // 过程量里始终带 region/affect
  assert.ok(states[0].regions && states[0].affect);
});

test("onlyOnChange：标签稳定时不再重复发 model_result", () => {
  const tracker = createEmotionTracker({ intervalMs: 250, stateIntervalMs: 250, smooth: 0, onlyOnChange: true });
  const face = blend([["mouthSmileLeft", 0.8], ["mouthSmileRight", 0.8]]);
  const sent = [];
  for (let t = 0; t <= 3000; t += 250) {
    const result = tracker.update(face, t, "good");
    if (result?.emit_model_result) sent.push(t);
  }
  // 第一次发，之后同样标签且置信度稳定 → 只在 2 秒兜底时再发
  assert.ok(sent.length <= 2, `应尽快收敛，实际发了 ${sent.length} 次：${sent}`);
  assert.equal(sent[0], 0);
});