import test from "node:test";
import assert from "node:assert/strict";

import { rollingRestReference } from "../runtime/emotion/rest.js";

function history(points) {
  return points.map(([t, peak]) => ({ t, regions: { brow: { mean: peak, peak } } }));
}

test("滚动静息参考：取窗口内的低分位，不被大幅动作抬高", () => {
  const points = [];
  for (let i = 0; i < 20; i += 1) points.push([i * 100, 0.05]); // 静息
  for (let i = 20; i < 30; i += 1) points.push([i * 100, 0.6]); // 一段强动作
  const reference = rollingRestReference(history(points), { windowMs: 20000, quantile: 0.2, now: 2900 });
  assert.ok(reference?.brow, "应返回参考值");
  assert.ok(reference.brow.peak <= 0.1, `参考值应贴近静息，实际 ${reference.brow.peak}`);
});

test("滚动静息参考：窗口外的旧数据会被裁掉", () => {
  const points = [[0, 0.05], [100, 0.05], [200, 0.05], [300, 0.05], [400, 0.05]];
  const list = history(points);
  rollingRestReference(list, { windowMs: 300, now: 400 });
  assert.ok(list.length <= 4, `窗口外的点应被裁掉，实际 ${list.length}`);
});

test("滚动静息参考：样本太少时返回 null（不硬给一个值）", () => {
  assert.equal(rollingRestReference(history([[0, 0.05], [100, 0.05]]), { now: 100 }), null);
  assert.equal(rollingRestReference([], {}), null);
});

test("createEmotionTracker 支持注入 restReferenceProvider（接手人不用改核心代码）", async () => {
  const { createEmotionTracker } = await import("../runtime/emotion.js");
  const calls = [];
  const tracker = createEmotionTracker({
    intervalMs: 0,
    stateIntervalMs: 0,
    restReferenceProvider: ({ regions }) => {
      calls.push(regions);
      return { brow: { peak: 0.5 }, eye: { peak: 0.5 }, mouth: { peak: 0.5 }, jaw: { peak: 0.5 } };
    },
  });
  const blend = (pairs) => [{ categories: pairs.map(([categoryName, score]) => ({ categoryName, score })) }];
  const state = tracker.update(blend([["jawOpen", 0.4]]), 1000, "good");
  assert.ok(state, "应产出状态");
  assert.ok(calls.length >= 1, "注入的 provider 必须被调用");
  // 参考值被抬高后，同一帧的强度应更低
  assert.ok(state.intensity.overall < 0.5, String(state.intensity.overall));
});
