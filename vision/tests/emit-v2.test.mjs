import test from "node:test";
import assert from "node:assert/strict";

import {
  VISION_EVENTS,
  VISION_EVENTS_V2,
  assertVisionFrame,
  toAffectStateFrame,
} from "../runtime/emit.js";
import { createEmotionTracker } from "../runtime/emotion.js";

const blend = (pairs) => [{ categories: pairs.map(([categoryName, score]) => ({ categoryName, score })) }];

function stateAt(t = 1000) {
  const tracker = createEmotionTracker({ intervalMs: 0, minScore: 0.2 });
  return {
    ...tracker.update(blend([["mouthSmileLeft", 0.9], ["mouthSmileRight", 0.9]]), t, "good"),
    quality: "good",
  };
}

test("v2 事件集合包含 affect_state，v1 不包含（默认不越界）", () => {
  assert.equal(VISION_EVENTS.has("affect_state"), false, "v1 不应认识 affect_state");
  assert.equal(VISION_EVENTS_V2.has("affect_state"), true);
});

test("toAffectStateFrame：构造合法 v2 帧并带过程量", () => {
  const frame = toAffectStateFrame(stateAt(), { sessionId: "S-test", seq: 7 });
  assert.equal(frame.event, "affect_state");
  assert.equal(frame.seq, 7);
  assert.equal(frame.session_id, "S-test");
  assert.ok(frame.affect.source);
  assert.ok(frame.regions && frame.asym && frame.intensity);
  // 过程量不能带分数进"用户可见"层，但契约字段本身可以有
  assert.ok(Number.isFinite(frame.affect.valence));
});

test("v1 校验会拒绝 affect_state（防止未升版就发）", () => {
  const frame = toAffectStateFrame(stateAt(), { sessionId: "S-test", seq: 1 });
  assert.throws(() => assertVisionFrame(frame), /不在枚举内/);
});

test("toAffectStateFrame：缺 affect / 数值越界 / unavailable 都要报错", () => {
  assert.throws(() => toAffectStateFrame({ t_ms: 1 }, { sessionId: "S", seq: 0 }), /需要带 affect/);

  const bad = stateAt();
  bad.affect = { ...bad.affect, valence: 2 };
  assert.throws(() => toAffectStateFrame(bad, { sessionId: "S", seq: 0 }), /valence/);

  const unavailable = stateAt();
  unavailable.quality = "unavailable";
  assert.throws(() => toAffectStateFrame(unavailable, { sessionId: "S", seq: 0 }), /unavailable/);
});