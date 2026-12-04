import test from "node:test";
import assert from "node:assert/strict";

import { metricsToMarkdown, summarizeStates } from "../runtime/metrics.js";

/** 造一组"带原始数据"的状态：报告里绝不能把这些原样带出去 */
function statesWithRawData() {
  const states = [];
  for (let t = 0; t <= 4000; t += 80) {
    const smiling = t >= 1600 && t < 2400;
    states.push({
      t_ms: t,
      labels: smiling ? [{ label_id: "happiness", score: 0.8765 }] : [],
      events: t === 1600
        ? [{ kind: "smile_onset", state: "start", start_ms: 1500, peak_value: 0.85, end_ms: null }]
        : [],
      intensity: { overall: smiling ? 0.4321 : 0, perRegion: { brow: 0.1234 } },
      // 以下是"原始数据"，报告里不应出现
      values: { jawOpen: 0.4321, mouthSmileLeft: 0.7654 },
      gaze: { gazeX: 0.98765, gazeY: -0.12345 },
      head: { yaw: 12.345, pitch: -0.6789, roll: 3.21 },
      sessionId: "S-should-not-appear",
    });
  }
  return states;
}

test("基线报告只含聚合指标，不含 52 维原值/视线/头姿/会话 id", () => {
  const metrics = summarizeStates(statesWithRawData());
  const markdown = metricsToMarkdown(metrics, "隐私检查");

  // 不含原始字段名与原始数值
  for (const banned of ["jawOpen", "mouthSmileLeft", "gazeX", "gazeY", "yaw", "pitch", "roll", "values", "S-should-not-appear"]) {
    assert.equal(markdown.includes(banned), false, `报告不应包含 ${banned}`);
  }
  for (const bannedNumber of ["0.4321", "0.7654", "0.98765", "12.345", "0.8765"]) {
    assert.equal(markdown.includes(bannedNumber), false, `报告不应包含原始数值 ${bannedNumber}`);
  }

  // 必须带隐私说明与四项判定
  assert.match(markdown, /隐私/);
  assert.match(markdown, /仅在本机生成与保存/);
  assert.match(markdown, /事件起止延迟 P95/);
  assert.match(markdown, /标签翻转率/);
});

test("基线报告可以包含聚合后的标签序列（但只有标签名，没有置信度原始值）", () => {
  const metrics = summarizeStates(statesWithRawData());
  const markdown = metricsToMarkdown(metrics, "隐私检查");
  assert.match(markdown, /happiness/);
  assert.equal(markdown.includes("0.87"), false, "不应带原始置信度");
});