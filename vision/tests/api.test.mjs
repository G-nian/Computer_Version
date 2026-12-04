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

test("transport v1：affect_state 被丢弃，其它事件照常转交", () => {
  const sent = [];
  const adapter = createTransportAdapter({ contractVersion: 1, send: (frame) => sent.push(frame) });

  assert.equal(adapter.sendObservation({ event: "model_result" }), true);
  assert.equal(adapter.sendObservation({ event: "affect_state" }), false);
  assert.equal(sent.length, 1);

  assert.equal(adapter.sendState(stateAt(), { sessionId: "S", seq: 1 }), false, "v1 不应发过程量");
  assert.equal(sent.length, 1);
});

test("transport v2：仅在服务端已支持时，才把过程量转成 affect_state 发出去", () => {
  const sent = [];
  const adapter = createTransportAdapter({
    contractVersion: 2,
    // 服务端没升版时发 affect_state 会被 validate_message 拒绝并回 session.error，
    // 所以必须显式声明"服务端已支持"，否则客户端应保持不发。
    serverSupportsAffectState: true,
    send: (frame) => sent.push(frame),
  });
  assert.equal(adapter.sendState(stateAt(), { sessionId: "S", seq: 7 }), true);
  assert.equal(sent.length, 1);
  assert.equal(sent[0].event, "affect_state");
  assert.equal(sent[0].seq, 7);
  assert.ok(sent[0].affect.source);
});

test("transport v2 但服务端未支持：不发 affect_state，也不误发到 sendObservation", () => {
  const sent = [];
  const adapter = createTransportAdapter({ contractVersion: 2, send: (frame) => sent.push(frame) });
  assert.equal(adapter.affectStateEnabled, false, "服务端未支持时不应启用");
  assert.equal(adapter.sendState(stateAt(), { sessionId: "S", seq: 1 }), false);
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