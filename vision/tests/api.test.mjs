import test from "node:test";
import assert from "node:assert/strict";

import {
  ADAPTER_CONTRACTS,
  VISION_API_VERSION,
  assertClassifier,
  createAnalysisProvider,
  createTransportAdapter,
} from "../runtime/api.js";
import { createEmotionTracker } from "../runtime/emotion.js";
import { createSeqCounter } from "../runtime/emit.js";

const blend = (pairs) => [{ categories: pairs.map(([categoryName, score]) => ({ categoryName, score })) }];

function stateAt(t = 1000) {
  const tracker = createEmotionTracker({ intervalMs: 0, minScore: 0.2 });
  return { ...tracker.update(blend([["mouthSmileLeft", 0.9], ["mouthSmileRight", 0.9]]), t, "good"), quality: "good" };
}

test("接口版本与插槽契约是显式声明的", () => {
  assert.equal(VISION_API_VERSION, 1);
  for (const slot of ["classifier", "transport", "analysis"]) {
    assert.ok(ADAPTER_CONTRACTS[slot], `缺插槽 ${slot}`);
    assert.ok(ADAPTER_CONTRACTS[slot].required.length > 0);
    assert.ok(ADAPTER_CONTRACTS[slot].description);
  }
});

test("transport：裸 observation 会被组帧（v/type/session_id/seq 齐全）", () => {
  const sent = [];
  const adapter = createTransportAdapter({
    contractVersion: 1,
    sessionId: "S-frame",
    seq: createSeqCounter(0),
    send: (frame) => sent.push(frame),
  });

  assert.equal(adapter.sendObservation({ t_ms: 850, event: "mouth_motion", quality: "good", confidence: 0.72 }), true);
  assert.equal(sent.length, 1);
  const frame = sent[0];
  assert.equal(frame.v, 1);
  assert.equal(frame.type, "vision.event");
  assert.equal(frame.session_id, "S-frame");
  assert.equal(frame.seq, 0);
  assert.equal(frame.event, "mouth_motion");
  assert.equal(frame.confidence, 0.72);
  // v1 不应带过程量
  assert.deepEqual(
    Object.keys(frame).sort(),
    ["confidence", "event", "quality", "seq", "session_id", "t_ms", "type", "v"].sort()
  );
});

test("transport：seq 可用数字、计数器或函数", () => {
  const frames = [];
  const send = (frame) => frames.push(frame);

  const numeric = createTransportAdapter({ sessionId: "S", seq: 10, send });
  numeric.sendObservation({ t_ms: 1, event: "mouth_motion", quality: "good", confidence: 0.6 });
  numeric.sendObservation({ t_ms: 2, event: "mouth_motion", quality: "good", confidence: 0.6 });

  const fn = createTransportAdapter({ sessionId: "S", seq: () => 42, send });
  fn.sendObservation({ t_ms: 3, event: "unavailable", quality: "unavailable", confidence: 0 });

  assert.deepEqual(frames.map((item) => item.seq), [10, 11, 42]);
});

test("transport：没给 sessionId/seq 又要发裸 observation → 明确报错（不静默发半成品）", () => {
  const adapter = createTransportAdapter({ contractVersion: 1, send: () => {} });
  assert.throws(
    () => adapter.sendObservation({ t_ms: 1, event: "mouth_motion", quality: "good", confidence: 0.6 }),
    /sessionId\/seq|组帧/
  );
});

test("transport v1：affect_state 一律不发（服务端未支持）", () => {
  const sent = [];
  const adapter = createTransportAdapter({ contractVersion: 1, sessionId: "S", seq: 0, send: (f) => sent.push(f) });
  assert.equal(adapter.sendObservation({ event: "affect_state" }), false);
  assert.equal(adapter.sendState(stateAt(), { sessionId: "S", seq: 1 }), false);
  assert.equal(sent.length, 0);
});

test("transport v2：仅在服务端已支持时，才把过程量转成 affect_state 发出去", () => {
  const sent = [];
  const adapter = createTransportAdapter({
    contractVersion: 2,
    serverSupportsAffectState: true,
    sessionId: "S",
    seq: 0,
    send: (frame) => sent.push(frame),
  });
  assert.equal(adapter.sendState(stateAt(), { sessionId: "S", seq: 7 }), true);
  assert.equal(sent.length, 1);
  assert.equal(sent[0].event, "affect_state");
  assert.equal(sent[0].seq, 7);
  assert.equal(sent[0].session_id, "S");
  assert.ok(sent[0].affect.source);
});

test("transport v2 但服务端未支持：不发 affect_state，也不误发到 sendObservation", () => {
  const sent = [];
  const adapter = createTransportAdapter({ contractVersion: 2, sessionId: "S", seq: 0, send: (f) => sent.push(f) });
  assert.equal(adapter.affectStateEnabled, false);
  assert.equal(adapter.sendState(stateAt()), false);
  assert.equal(adapter.sendObservation({ event: "affect_state" }), false);
  assert.equal(sent.length, 0);
});

test("transport 缺 send 直接报错（避免静默丢帧）", () => {
  assert.throws(() => createTransportAdapter({}), /send/);
});

test("analysis 插槽：缺 id/run 报错，合法时保留 everyN", () => {
  assert.throws(() => createAnalysisProvider({ run: () => [] }), /id/);
  assert.throws(() => createAnalysisProvider({ id: "gesture" }), /run/);
  const provider = createAnalysisProvider({ id: "gesture", run: () => [], everyN: 2 });
  assert.equal(provider.id, "gesture");
  assert.equal(provider.everyN, 2);
  assert.equal(provider.kind, "analysis");
});

test("classifier 插槽：缺 modelVersion/predict 报错", () => {
  assert.throws(() => assertClassifier({ predict: () => [] }), /modelVersion/);
  assert.throws(() => assertClassifier({ modelVersion: "v1" }), /predict/);
  const ok = assertClassifier({ modelVersion: "fer8-v2", predict: () => [] });
  assert.equal(ok.modelVersion, "fer8-v2");
});