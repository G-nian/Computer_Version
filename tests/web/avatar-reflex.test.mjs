import assert from "node:assert/strict";
import { test } from "node:test";
import { buildTrend } from "../../web/avatar-preview/affect-trend.mjs";
import { audienceStatus, createReflex, mapAffectToExpression } from "../../web/avatar-preview/reflex.mjs";

test("trend captions never leak percentages or emotion words", () => {
  const samples = [
    { time: 1000, valence: -0.4 },
    { time: 2500, valence: 0.2 },
    { time: 5000, valence: 0.6 },
  ];
  const recent = buildTrend(samples, { label: "最近 12 秒" });
  const whole = buildTrend(samples, { label: "整段" });
  assert.match(recent.path, /^M/);
  assert.equal(recent.caption, "最近 12 秒 · 3 个样本");
  assert.equal(whole.caption, "整段 · 3 个样本");
  for (const text of [recent.caption, whole.caption, buildTrend([]).caption]) {
    assert.doesNotMatch(text, /[%％]/);
    assert.doesNotMatch(text, /高兴|悲伤|愤怒|情绪标签/);
  }
});

test("local reflex drives blink, nod and mirrored gaze, and records paint latency", () => {
  let now = 1000;
  const latencies = [];
  const reflex = createReflex({ now: () => now, onLatency: (mark) => latencies.push(mark) });
  const mark = reflex.observe({
    t_ms: 950, event: "model_result", quality: "good", confidence: 0.8,
    events: ["blink", "nod"], affect: { valence: -0.6, arousal: 0.7 },
  }, 1000);
  assert.deepEqual(mark.actions.sort(), ["affect", "blink", "nod"]);
  assert.equal(mark.mark, 950);

  let pose = reflex.pose(1010);
  assert.equal(pose.eyelid, "closed");
  assert.equal(pose.nod, true);
  assert.equal(pose.expression, "concern");

  pose = reflex.pose(1800);
  assert.equal(pose.eyelid, "open");
  assert.equal(pose.nod, false);

  reflex.debug({ t_ms: 1200, gazeX: 0.5, gazeY: 0.2, lookingAtCamera: false }, 1200);
  const gazePose = reflex.pose(1205);
  assert.ok(gazePose.gazeX < 0);
  assert.equal(reflex.pose(2600).expression, null);

  now = 1030;
  assert.equal(reflex.recordPaint(950), 80);
  assert.equal(latencies.length, 1);
  assert.equal(latencies[0].ms, 80);
  assert.equal(mapAffectToExpression({ valence: 0.5, arousal: 0.6 }), "relief");
});

test("audience status contains no scores, jargon or emotion words", () => {
  const text = audienceStatus({ state: "waiting", expression: "concern", scene: "quiet" });
  assert.equal(text, "留白一会儿");
  assert.doesNotMatch(text, /[%％]|置信度|效价|唤醒度|高兴|悲伤/);
});

test("local mouth pause nods once and an unavailable frame breaks the transition", () => {
  const reflex = createReflex();
  const frame = { face: true, quality: "good" };
  reflex.debug({ ...frame, mouthActive: true }, 100);
  assert.deepEqual(reflex.debug({ ...frame, mouthActive: false }, 180).actions, ["nod", "mouth_pause"]);
  assert.equal(reflex.debug({ ...frame, mouthActive: false }, 200), null);
  reflex.debug({ ...frame, mouthActive: true }, 700);
  reflex.debug({ face: false, quality: "unavailable" }, 780);
  assert.equal(reflex.debug({ ...frame, mouthActive: false }, 900), null);
  reflex.observe({ quality: "good", events: ["blink"] }, 1000);
  assert.equal(reflex.nextChange(1000), 1145);
  assert.equal(reflex.pose(1145).eyelid, "open");
});
