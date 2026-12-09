import assert from "node:assert/strict";
import { test } from "node:test";
import { mount } from "../../web/avatar-preview/live-session.mjs";

function setup({ tts = false } = {}) {
  let pose;
  const stopCalls = [];
  const session = mount(
    { session_id: "session", scene_id: "default", features: { tts } },
    () => true,
    {
      createPlayer() {
        return { queueAudio() {}, stopTurn(turn) { stopCalls.push(turn); }, dispose() {} };
      },
      onView(view) { pose = view; },
    },
  );
  session.ready();
  const event = (type, fields) =>
    session.applyEvent({ v: 1, session_id: "session", type, turn_id: fields.turn_id, ...fields });
  const startReply = (turn = "T1") => {
    event("turn.state", { turn_id: turn, state: "preparing", reason: "input" });
    event("reply.text", { turn_id: turn, sentence_id: "s1", text: "我在听。", voice_style: "neutral" });
    event("reply.playback", { turn_id: turn, sentence_id: "s1", state: "started" });
  };
  return { session, event, startReply, stopCalls, view: () => pose };
}

test("listening for a new utterance never cancels the reply that is still playing", (t) => {
  const { session, event, startReply, stopCalls, view } = setup();
  t.after(() => session.dispose());
  startReply("T1");
  event("turn.state", { turn_id: "T2", state: "listening", reason: "voice_started" });
  // 旧回复还在播时，界面不切走也不取消；等真正的 barge-in 才停声。
  assert.deepEqual(stopCalls, []);
  assert.equal(view().turn, "T1");
  assert.equal(view().state, "speaking");
  assert.equal(view().cancelled.has("T1"), false);
});

test("waiting and ready do not cancel either", (t) => {
  const { session, event, startReply, stopCalls } = setup();
  t.after(() => session.dispose());
  startReply("T1");
  event("turn.state", { turn_id: "T2", state: "waiting", reason: "silence" });
  event("turn.state", { turn_id: "T2", state: "ready", reason: "noop" });
  assert.deepEqual(stopCalls, []);
});

test("only a new preparing turn supersedes old audio", async (t) => {
  // features.tts 只是能力声明；要真正启用语音输出，旧句才会留在播放队列里。
  const { session, event, startReply, stopCalls, view } = setup({ tts: true });
  t.after(() => session.dispose());
  await session.setVoice(true);
  startReply("T1");
  event("turn.state", { turn_id: "T2", state: "preparing", reason: "voice_input" });
  assert.deepEqual(stopCalls, ["T1"]);
  assert.equal(view().cancelled.has("T1"), true);
});

test("listening after an explicit cancel is not dropped", (t) => {
  const { session, event, stopCalls, view } = setup();
  t.after(() => session.dispose());
  event("turn.cancel", { turn_id: "T1", reason: "barge_in" });
  event("turn.state", { turn_id: "T2", state: "listening", reason: "voice_started" });
  // 显式取消本身要停掉 T1；关键是随后的 listening 不能被丢掉。
  assert.deepEqual(stopCalls, ["T1"]);
  assert.equal(view().state, "listening");
});
