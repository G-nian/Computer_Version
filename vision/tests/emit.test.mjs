import test from "node:test";
import assert from "node:assert/strict";

import { assertVisionFrame, createSeqCounter, restoreSeq, toVisionFrame } from "../runtime/emit.js";

test("toVisionFrame 补齐协议头，序号连续递增", () => {
  const seq = createSeqCounter(0);
  const observation = { t_ms: 850.4, event: "mouth_motion", quality: "good", confidence: 0.8216 };
  const first = toVisionFrame(observation, { sessionId: "S3", seq: seq.next() });
  const second = toVisionFrame({ ...observation, t_ms: 960 }, { sessionId: "S3", seq: seq.next() });

  assert.deepEqual(Object.keys(first).sort(), [
    "confidence",
    "event",
    "quality",
    "seq",
    "session_id",
    "t_ms",
    "type",
    "v",
  ]);
  assert.equal(first.v, 1);
  assert.equal(first.type, "vision.event");
  assert.equal(first.session_id, "S3");
  assert.equal(first.t_ms, 850, "t_ms 取整");
  assert.equal(first.seq, 0);
  assert.equal(second.seq, 1);
});

test("toVisionFrame 保留 labels 与 model_version", () => {
  const frame = toVisionFrame(
    {
      t_ms: 240,
      event: "model_result",
      quality: "good",
      confidence: 0.83,
      labels: [{ label_id: "fixture_action", score: 0.83 }],
      model_version: "fixture-v1",
      classification_status: "unknown",
    },
    { sessionId: "S3", seq: 1 }
  );
  assert.equal(frame.event, "model_result");
  assert.equal(frame.model_version, "fixture-v1");
  assert.equal(frame.labels.length, 1);
  assert.equal(frame.classification_status, "unknown");
});

test("unavailable 必须 quality=unavailable 且 confidence=0", () => {
  assert.throws(() =>
    toVisionFrame({ t_ms: 1, event: "unavailable", quality: "good", confidence: 0 }, { sessionId: "S", seq: 0 })
  );
  assert.throws(() =>
    toVisionFrame({ t_ms: 1, event: "unavailable", quality: "unavailable", confidence: 0.2 }, { sessionId: "S", seq: 0 })
  );
  const ok = toVisionFrame(
    { t_ms: 1, event: "unavailable", quality: "unavailable", confidence: 0 },
    { sessionId: "S", seq: 0 }
  );
  assert.equal(ok.confidence, 0);
});

test("model_result 缺 model_version 或空 labels 会立刻报错", () => {
  assert.throws(() =>
    toVisionFrame(
      { t_ms: 1, event: "model_result", quality: "good", confidence: 0.5, labels: [{ label_id: "a", score: 0.5 }] },
      { sessionId: "S", seq: 0 }
    )
  );
  assert.throws(() =>
    toVisionFrame(
      {
        t_ms: 1,
        event: "model_result",
        quality: "good",
        confidence: 0.5,
        model_version: "v1",
        labels: [],
      },
      { sessionId: "S", seq: 0 }
    )
  );
});

test("枚举与范围校验", () => {
  assert.throws(() =>
    assertVisionFrame({ v: 1, type: "vision.event", session_id: "S", seq: 0, t_ms: 1, event: "blink", confidence: 0.1, quality: "good" })
  );
  assert.throws(() =>
    assertVisionFrame({ v: 1, type: "vision.event", session_id: "S", seq: -1, t_ms: 1, event: "mouth_motion", confidence: 0.1, quality: "good" })
  );
  assert.throws(() =>
    assertVisionFrame({ v: 1, type: "vision.event", session_id: "S", seq: 0, t_ms: 1, event: "mouth_motion", confidence: 1.5, quality: "good" })
  );
  assert.throws(() =>
    assertVisionFrame({ v: 1, type: "vision.event", session_id: "S", seq: 0, t_ms: 1, event: "mouth_motion", confidence: 0.5, quality: "medium" })
  );
});

test("重连沿用序号：restoreSeq 从上次的值继续", () => {
  const seq = restoreSeq(17);
  assert.equal(seq.next(), 17);
  assert.equal(seq.value, 18);
});