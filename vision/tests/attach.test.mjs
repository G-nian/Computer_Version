import test from "node:test";
import assert from "node:assert/strict";

import { attachVision, countsAsUsable } from "../runtime/attach.js";

function fakeVideo() {
  return { readyState: 4, videoWidth: 640, videoHeight: 480 };
}

test("attachVision 把观察值补成合规帧，序号从 0 递增", async () => {
  const frames = [];
  let emit = null;
  let stopped = false;
  const starter = async (video, onObservation) => {
    emit = onObservation;
    return () => {
      stopped = true;
    };
  };

  const vision = attachVision({
    video: fakeVideo(),
    send: (frame) => frames.push(frame),
    sessionId: "S1",
    starter,
  });
  await vision.start();

  emit({ t_ms: 850, event: "mouth_motion", quality: "good", confidence: 0.72 });
  emit({ t_ms: 960, event: "unavailable", quality: "unavailable", confidence: 0 });

  assert.equal(frames.length, 2);
  assert.equal(frames[0].seq, 0);
  assert.equal(frames[1].seq, 1);
  assert.equal(frames[0].type, "vision.event");
  assert.equal(frames[0].session_id, "S1");
  assert.deepEqual(Object.keys(frames[1]).sort(), [
    "confidence",
    "event",
    "quality",
    "seq",
    "session_id",
    "t_ms",
    "type",
    "v",
  ]);

  vision.dispose();
  assert.equal(stopped, true);
});

test("attachVision 在 send 返回 false 时自动停观察", async () => {
  let stopped = false;
  let emit = null;
  const starter = async (video, onObservation) => {
    emit = onObservation;
    return () => {
      stopped = true;
    };
  };
  const vision = attachVision({
    video: fakeVideo(),
    send: () => false,
    sessionId: "S1",
    starter,
  });
  await vision.start();
  emit({ t_ms: 10, event: "mouth_motion", quality: "good", confidence: 0.6 });
  assert.equal(stopped, true, "断线时应停掉观察，等重连重新 attach");
});

test("attachVision 重连恢复序号", async () => {
  const frames = [];
  let emit = null;
  const vision = attachVision({
    video: fakeVideo(),
    send: (frame) => frames.push(frame),
    sessionId: "S1",
    starter: async (video, onObservation) => {
      emit = onObservation;
      return () => {};
    },
  });
  await vision.start();
  emit({ t_ms: 1, event: "head_turn", quality: "good", confidence: 0.6 });
  vision.restore(17);
  emit({ t_ms: 2, event: "head_turn", quality: "good", confidence: 0.6 });
  assert.deepEqual(frames.map((f) => f.seq), [0, 17]);
});

test("countsAsUsable 与 transport 的门槛一致（quality=good 且 confidence>=0.5）", () => {
  assert.equal(countsAsUsable({ event: "mouth_motion", quality: "good", confidence: 0.5 }), true);
  assert.equal(countsAsUsable({ event: "mouth_motion", quality: "good", confidence: 0.49 }), false);
  assert.equal(countsAsUsable({ event: "mouth_motion", quality: "low", confidence: 0.9 }), false);
  assert.equal(countsAsUsable({ event: "unavailable", quality: "good", confidence: 0.9 }), false);
  assert.equal(countsAsUsable({ event: "head_turn", quality: "good", confidence: 0.55 }), true);
});