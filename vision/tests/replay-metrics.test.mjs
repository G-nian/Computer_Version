import test from "node:test";
import assert from "node:assert/strict";

import { computeMetrics, metricsToMarkdown, summarizeStates } from "../runtime/metrics.js";

const REST = { jawOpen: 0.03, browInnerUp: 0.04, mouthSmileLeft: 0.02, mouthSmileRight: 0.02, eyeBlinkLeft: 0.02, eyeBlinkRight: 0.02 };

function frame(t, patch = {}, extras = {}) {
  return { t_ms: t, quality: "good", brightness: 130, faceRatio: 0.1, values: { ...REST, ...patch }, ...extras };
}

/** 前 1.6 s 静息（校准），随后 800 ms 微笑，再静息到 4 s。 */
function smileRecording() {
  const frames = [];
  for (let t = 0; t <= 4000; t += 80) {
    const smiling = t >= 1600 && t < 2400;
    frames.push(frame(t, smiling ? { mouthSmileLeft: 0.85, mouthSmileRight: 0.85 } : {}));
  }
  frames.push({ type: "stop" });
  return frames;
}

test("回放台：识别微笑事件并给出起止延迟", () => {
  const metrics = computeMetrics(smileRecording());
  assert.equal(metrics.events.byKind["smile_onset:start"], 1);
  assert.equal(metrics.events.byKind["smile_onset:end"], 1);
  assert.ok(metrics.events.latencyP95Ms <= 300, `P95=${metrics.events.latencyP95Ms}`);
  assert.equal(metrics.pass.latency, true);
  assert.ok(metrics.baselineFrames >= 3, `基线帧数 ${metrics.baselineFrames}`);
});

test("回放台：静息后强度归零，且标签翻转受控", () => {
  const metrics = computeMetrics(smileRecording());
  assert.equal(metrics.pass.zero, true);
  assert.ok(metrics.pass.flips, "翻转率应可判定");
  assert.ok(metrics.labels.flipsPer2s <= 1, `翻转率 ${metrics.labels.flipsPer2s}`);
});

test("回放台：stop 之后如果还有帧，会被计为违规", () => {
  const frames = smileRecording().filter((item) => item.type !== "stop");
  frames.push({ type: "stop" });
  // 故意在 stop 之后塞两帧，模拟"页面没停干净"
  frames.push(frame(4100));
  frames.push(frame(4200));
  const metrics = computeMetrics(frames);
  assert.ok(metrics.afterStopOutputs > 0, "应检测到 stop 之后的输出");
  assert.equal(metrics.pass.stop, false);
});

test("回放台：没有帧时不炸，pass 为 null", () => {
  const metrics = computeMetrics([]);
  assert.equal(metrics.durationMs, 0);
  assert.equal(metrics.pass.latency, null);
  assert.equal(metrics.pass.flips, null);
});

test("summarizeStates：页面记录的过程量也能直接出报告", () => {
  const states = [];
  for (let t = 0; t <= 4000; t += 80) {
    const smiling = t >= 1600 && t < 2400;
    states.push({
      t_ms: t,
      labels: smiling ? [{ label_id: "happiness", score: 0.8 }] : [],
      events: t === 1600 ? [{ kind: "smile_onset", state: "start", start_ms: 1500, peak_value: 0.85, end_ms: null }] : [],
      intensity: { overall: smiling ? 0.4 : 0, perRegion: {} },
    });
  }
  const metrics = summarizeStates(states);
  assert.equal(metrics.events.byKind["smile_onset:start"], 1);
  assert.equal(metrics.pass.latency, true, "P95=" + metrics.events.latencyP95Ms);
  assert.ok(metrics.pass.zero, "静息应归零");
  const md = metricsToMarkdown(metrics, "测试报告");
  assert.match(md, /测试报告/);
  assert.match(md, /事件起止延迟 P95/);
});

test("回放台：stop 之后的行为事件（mouth_motion）也必须计入 afterStopOutputs", () => {
  const frames = smileRecording().filter((item) => item.type !== "stop");
  frames.push({ type: "stop" });
  // stop 之后继续喂"明显张嘴"的帧：signals 流水线会产出 mouth_motion
  for (let i = 0; i < 6; i += 1) {
    frames.push(frame(4200 + i * 80, { jawOpen: 0.6, mouthClose: 0.02 }));
  }
  const metrics = computeMetrics(frames);
  assert.ok(metrics.afterStopOutputs > 0, `应计入手势/行为事件，实际 ${metrics.afterStopOutputs}`);
  assert.equal(metrics.pass.stop, false);
});
