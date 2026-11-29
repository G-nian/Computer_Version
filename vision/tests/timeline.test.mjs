import test from "node:test";
import assert from "node:assert/strict";

import { loadTimeline, playTimeline } from "../runtime/timeline.js";

const ITEMS = [
  { t_ms: 200, event: "mouth_motion", quality: "good", confidence: 0.68 },
  { t_ms: 640, event: "mouth_motion", quality: "good", confidence: 0.72 },
  { t_ms: 1080, event: "unavailable", quality: "unavailable", confidence: 0 },
];

function fakeTimers() {
  const queue = [];
  return {
    queue,
    setTimer(fn, ms) {
      queue.push({ fn, ms });
      return queue.length - 1;
    },
    clearTimer() {},
    fireAll() {
      for (const item of queue) item.fn();
    },
  };
}

test("loadTimeline 接受数组与 {items}", () => {
  assert.equal(loadTimeline(ITEMS).length, 3);
  assert.equal(loadTimeline({ items: ITEMS }).length, 3);
});

test("loadTimeline 拒绝空、非递增、缺 event", () => {
  assert.throws(() => loadTimeline([]), /为空/);
  assert.throws(() => loadTimeline([{ t_ms: 500, event: "a" }, { t_ms: 500, event: "b" }]), /严格递增/);
  assert.throws(() => loadTimeline([{ t_ms: 10 }]), /缺少 event/);
  assert.throws(() => loadTimeline([{ t_ms: -1, event: "a" }]), /非负数/);
});

test("playTimeline 按相对首帧的时间差调度", () => {
  const timers = fakeTimers();
  const played = [];
  const done = [];
  playTimeline(ITEMS, {
    onFrame: (item) => played.push(item.t_ms),
    onDone: () => done.push(true),
    setTimer: timers.setTimer,
    clearTimer: timers.clearTimer,
  });
  assert.deepEqual(timers.queue.map((q) => q.ms), [0, 440, 880], "第一个 0ms，后面是相对首帧的差");
  timers.fireAll();
  assert.deepEqual(played, [200, 640, 1080]);
  assert.equal(done.length, 1);
});

test("playTimeline 支持倍速", () => {
  const timers = fakeTimers();
  playTimeline(ITEMS, { onFrame: () => {}, speed: 2, setTimer: timers.setTimer, clearTimer: timers.clearTimer });
  assert.deepEqual(timers.queue.map((q) => q.ms), [0, 220, 440]);
});

test("stop 之后不再回调", () => {
  const timers = fakeTimers();
  const played = [];
  const handle = playTimeline(ITEMS, {
    onFrame: (item) => played.push(item.t_ms),
    setTimer: timers.setTimer,
    clearTimer: timers.clearTimer,
  });
  handle.stop();
  timers.fireAll();
  assert.deepEqual(played, []);
});

test("夹具 timeline-demo.json 合法且严格递增", async () => {
  const { readFile } = await import("node:fs/promises");
  const { fileURLToPath } = await import("node:url");
  const { dirname, join } = await import("node:path");
  const here = dirname(fileURLToPath(import.meta.url));
  const doc = JSON.parse(await readFile(join(here, "fixtures", "timeline-demo.json"), "utf8"));
  const items = loadTimeline(doc);
  assert.ok(items.length >= 5);
  for (let i = 1; i < items.length; i += 1) assert.ok(items[i].t_ms > items[i - 1].t_ms);
});