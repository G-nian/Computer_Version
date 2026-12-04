import test from "node:test";
import assert from "node:assert/strict";

import { DROP_ORDER, createBudgetGovernor, createFrameScheduler } from "../runtime/scheduler.js";
import { createEmotionTracker } from "../runtime/emotion.js";

const blend = (pairs) => [{ categories: pairs.map(([categoryName, score]) => ({ categoryName, score })) }];

test("调度：正常时每帧全跑（保延迟）；降级后才按姿态每 3 帧抽帧", () => {
  const scheduler = createFrameScheduler();
  const normal = Array.from({ length: 4 }, () => scheduler.plan());
  assert.ok(normal.every((item) => item.face && item.pose && item.gesture), JSON.stringify(normal));

  scheduler.degrade();
  const degraded = [];
  for (let i = 0; i < 6; i += 1) degraded.push(scheduler.plan());
  // level=1：姿态按每 3 帧抽，手势照常，脸每帧
  assert.equal(degraded.filter((item) => item.pose).length, 2, JSON.stringify(degraded.map((item) => item.pose)));
  assert.ok(degraded.every((item) => item.face && item.gesture), "脸和手势都不该丢");

  scheduler.degrade();
  const deep = Array.from({ length: 3 }, () => scheduler.plan());
  assert.ok(deep.every((item) => item.face && !item.pose && !item.gesture), JSON.stringify(deep));
});

test("调度：掉帧时先丢姿态、再丢手势，脸永远不丢", () => {
  const scheduler = createFrameScheduler();
  assert.deepEqual(scheduler.dropped, []);

  scheduler.degrade();
  assert.deepEqual(scheduler.dropped, ["pose"], "第一次降级只丢姿态");
  assert.equal(scheduler.level, 1);

  scheduler.degrade();
  assert.deepEqual(scheduler.dropped, ["pose", "gesture"], "第二次才是姿态+手势");
  const plan = scheduler.plan();
  assert.equal(plan.pose, false);
  assert.equal(plan.gesture, false);
  assert.equal(plan.face, true);

  scheduler.degrade();
  assert.equal(scheduler.level, DROP_ORDER.length, "到顶后不再下降");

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

test("预算调节器：持续超预算才降级，持续富余才恢复", () => {
  const governor = createBudgetGovernor({ budgetMs: 100, degradeAfter: 3, recoverAfter: 4 });

  // 单帧超预算不降级
  assert.equal(governor.sample(200), 0);
  assert.equal(governor.sample(200), 0);
  // 连续第 3 帧才降
  assert.equal(governor.sample(200), 1);
  assert.equal(governor.level, 1);
  assert.deepEqual(governor.dropped, ["pose"]);

  // 持续超预算 → 再降一级
  for (let i = 0; i < 3; i += 1) governor.sample(200);
  assert.equal(governor.level, 2);

  // 富余帧数不够时保持
  for (let i = 0; i < 3; i += 1) governor.sample(10);
  assert.equal(governor.level, 2, "恢复需要连续富余帧");
  governor.sample(10);
  assert.equal(governor.level, 1, "连续富余后恢复一级");
});

test("调度真的生效：plan.gesture=false 时手势事件被跳过", () => {
  const tracker = createEmotionTracker({ intervalMs: 0, stateIntervalMs: 0 });
  const head = { pitch: -0.25, yaw: 0, roll: 0 };
  let hadEvents = false;
  for (let t = 0; t <= 400; t += 80) {
    const state = tracker.update(blend([["jawOpen", 0.05]]), t, "good", { head, plan: { face: true, pose: true, gesture: false } });
    if (state?.events?.length) hadEvents = true;
  }
  assert.equal(hadEvents, false, "手势被调度器关掉时不应产出事件");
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
  assert.ok(states.length >= 6 && states.length <= 7, `过程量次数 ${states.length}`);
  assert.ok(modelResults.length >= 2 && modelResults.length <= 3, `model_result 次数 ${modelResults.length}`);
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
  assert.ok(sent.length <= 2, `应尽快收敛，实际发了 ${sent.length} 次：${sent}`);
  assert.equal(sent[0], 0);
});