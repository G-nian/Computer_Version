import assert from "node:assert/strict";
import { test } from "node:test";
import { mount } from "../../web/avatar-preview/live-session.mjs";

test("mouth opens gradually, holds through small volume changes and closes on interruption", async (t) => {
  let callbacks;
  let pose;
  let change;
  let views = 0;
  const session = mount({ session_id: "session", scene_id: "default", features: { tts: true } }, () => true, {
    createPlayer(options) {
      callbacks = options;
      return { queueAudio() {}, stopTurn() {}, dispose() {} };
    },
    onView(view, update) {
      pose = view;
      change = update;
      views += 1;
    },
  });
  t.after(() => session.dispose());

  const event = (type, fields) =>
    session.applyEvent({ v: 1, session_id: "session", type, turn_id: "turn", ...fields });
  session.ready();
  await session.setVoice(true);
  event("turn.state", { state: "preparing", reason: "input" });
  event("reply.text", { sentence_id: "sentence", text: "你好", voice_style: "neutral" });
  const beforeAudio = views;
  event("reply.audio", {
    sentence_id: "sentence", seq: 0, is_last: false, sample_rate: 24000, codec: "pcm_s16le", data: "AAA=",
  });
  assert.equal(views, beforeAudio);

  let time = 1000;
  callbacks.onPlayback("turn", "sentence", "started", time);
  const initialOpening = pose.mouthLevel;
  time += 16;
  callbacks.onLevel("turn", "sentence", 0.65, time);
  assert.equal(change, "mouth");
  assert.equal(pose.mouth, "slightly_open");
  assert.ok(pose.mouthLevel > initialOpening && pose.mouthLevel < 1);
  const intermediateOpening = pose.mouthLevel;

  for (const level of [0.65, 0.46, 0.51, 0.46, 0.51]) {
    time += 16;
    callbacks.onLevel("turn", "sentence", level, time);
    assert.equal(pose.mouth, "wide");
  }
  assert.ok(pose.mouthLevel > intermediateOpening && pose.mouthLevel < 1);
  callbacks.onLevel("turn", "sentence", 0, time + 16);
  assert.ok(pose.mouthLevel > 0);

  session.interrupt();
  assert.equal(pose.mouth, "closed");
  assert.equal(pose.mouthLevel, 0);
  callbacks.onLevel("turn", "sentence", 0.7, time + 32);
  assert.equal(pose.mouth, "closed");
  assert.equal(pose.mouthLevel, 0);
});
