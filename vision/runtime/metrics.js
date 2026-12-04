/**
 * 性能基线指标（纯逻辑，浏览器与 Node 共用）。
 *
 * 两条入口：
 *   - computeMetrics(frames)：从**原始帧序列**跑完整流水线（回放台用，可复算历史）
 *   - summarizeStates(states)：从页面**已经产出的过程量**直接汇总（演示页用，零重复计算）
 *
 * 指标口径见《一周技术路线与验收方案》§3.5：
 *   事件起止延迟 P95 ≤300 ms、翻转 ≤1 次/2s、静息 1.5 s 内归零、关摄像头后不再输出。
 */

import { createEmotionTracker } from "./emotion.js";
import { createCalibration } from "./calibrate.js";

function percentile(values, p) {
  if (!values.length) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const index = Math.min(sorted.length - 1, Math.max(0, Math.round((sorted.length - 1) * p)));
  return Math.round(sorted[index]);
}

function round2(value) {
  return Math.round(value * 100) / 100;
}

function toBlendshapes(frame) {
  if (Array.isArray(frame.blendshapes)) return frame.blendshapes;
  const values = frame.values ?? frame.map;
  if (!values || typeof values !== "object") return null;
  return [{ categories: Object.entries(values).map(([categoryName, score]) => ({ categoryName, score })) }];
}

/** 从"帧序列"跑一遍流水线，得到指标（回放台用）。 */
export function computeMetrics(frames, options = {}) {
  const calibrateMs = options.calibrateMs ?? 1500;
  const tracker = createEmotionTracker({
    intervalMs: options.intervalMs ?? 250,
    stateIntervalMs: options.stateIntervalMs ?? 83,
    onlyOnChange: options.onlyOnChange ?? false,
  });
  const calibration = calibrateMs > 0 ? createCalibration({ durationMs: calibrateMs }) : null;

  const states = [];
  let stoppedAt = null;
  let afterStop = 0;
  let baseline = null;
  let firstT = null;
  let lastT = null;

  for (const frame of frames) {
    if (frame?.type === "stop") {
      stoppedAt = lastT;
      continue;
    }
    if (typeof frame?.t_ms !== "number") continue;
    if (firstT === null) firstT = frame.t_ms;
    lastT = frame.t_ms;

    const blendshapes = toBlendshapes(frame);
    if (!blendshapes) continue;
    const quality = frame.quality ?? "good";

    if (calibration && !calibration.done()) {
      calibration.add({
        t_ms: frame.t_ms,
        face: true,
        quality,
        faceRatio: frame.faceRatio ?? 0.1,
        brightness: frame.brightness ?? 130,
        yaw: frame.head?.yaw ?? 0,
        centerX: frame.centerX ?? 0.5,
        gazeX: frame.gaze?.gazeX ?? null,
        values: frame.values ?? null,
      });
      if (calibration.done()) {
        const result = calibration.result();
        baseline = result.baseline;
        if (baseline) tracker.setBaseline(baseline);
      }
      continue;
    }

    const state = tracker.update(blendshapes, frame.t_ms, quality, {
      gaze: frame.gaze ?? null,
      head: frame.head ?? null,
    });
    if (stoppedAt !== null && state) afterStop += 1;
    if (state) states.push({ ...state, quality });
  }

  const result = summarizeStates(states, { durationMs: firstT === null ? 0 : lastT - firstT });
  return {
    ...result,
    frames: frames.length,
    baselineFrames: baseline?.frames ?? 0,
    afterStopOutputs: afterStop,
    pass: { ...result.pass, stop: afterStop === 0 },
  };
}

/**
 * 从"已产出的过程量"汇总指标（演示页用）。
 * @param {object[]} states tracker 输出的状态序列（可带 quality）
 * @param {{durationMs?:number, restThreshold?:number}} [options]
 */
export function summarizeStates(states, options = {}) {
  const events = [];
  const labelsSeen = [];
  const intensities = [];
  for (const state of states) {
    for (const event of state.events ?? []) {
      events.push({ ...event, announce_ms: state.t_ms, latency_ms: state.t_ms - event.start_ms });
    }
    if (state.labels?.length) labelsSeen.push({ t_ms: state.t_ms, label: state.labels[0].label_id });
    if (state.intensity) intensities.push({ t_ms: state.t_ms, overall: state.intensity.overall });
  }

  const firstT = states.length ? states[0].t_ms : null;
  const lastT = states.length ? states[states.length - 1].t_ms : null;
  const durationMs = options.durationMs ?? (firstT === null ? 0 : lastT - firstT);
  const latency = events.filter((item) => item.state === "start").map((item) => item.latency_ms);

  let flips = 0;
  for (let i = 1; i < labelsSeen.length; i += 1) {
    if (labelsSeen[i].label !== labelsSeen[i - 1].label) flips += 1;
  }

  const restThreshold = options.restThreshold ?? 0.05;
  let zeroAfterMs = null;
  for (let i = intensities.length - 1; i >= 0; i -= 1) {
    if (intensities[i].overall > restThreshold) {
      const next = intensities.slice(i + 1).find((item) => item.overall <= 0.01);
      zeroAfterMs = next ? next.t_ms - intensities[i].t_ms : null;
      break;
    }
  }

  return {
    durationMs,
    outputStates: states.length,
    events: {
      total: events.length,
      byKind: events.reduce((acc, item) => {
        const key = `${item.kind}:${item.state}`;
        acc[key] = (acc[key] ?? 0) + 1;
        return acc;
      }, {}),
      latencyP50Ms: percentile(latency, 0.5),
      latencyP95Ms: percentile(latency, 0.95),
      truncated: events.filter((item) => item.truncated).length,
    },
    labels: {
      changes: labelsSeen.length,
      flips,
      flipsPer2s: durationMs > 0 ? round2((flips / durationMs) * 2000) : 0,
      sequence: labelsSeen.slice(0, 12).map((item) => item.label),
    },
    intensity: {
      zeroAfterRestMs: zeroAfterMs,
      peak: intensities.reduce((max, item) => Math.max(max, item.overall), 0),
    },
    pass: {
      latency: latency.length === 0 ? null : (percentile(latency, 0.95) ?? 0) <= 300,
      flips: durationMs > 0 ? (flips / durationMs) * 2000 <= 1 : null,
      zero: zeroAfterMs === null ? null : zeroAfterMs <= 1500,
    },
  };
}

/** 把指标渲染成可直接贴进文档/答辩的 Markdown 表。 */
export function metricsToMarkdown(metrics, title = "视觉性能基线") {
  const cell = (value) => (value === true ? "✅" : value === false ? "❌" : "—");
  const rows = [
    ["事件起止延迟 P95", "≤300 ms", `${metrics.events.latencyP95Ms ?? "—"} ms（P50 ${metrics.events.latencyP50Ms ?? "—"} ms）`, cell(metrics.pass.latency)],
    ["标签翻转率", "≤1 次/2 s", `${metrics.labels.flipsPer2s}`, cell(metrics.pass.flips)],
    ["静息后强度归零", "≤1500 ms", `${metrics.intensity.zeroAfterRestMs ?? "—"} ms`, cell(metrics.pass.zero)],
    ["stop 之后的输出", "0 条", `${metrics.afterStopOutputs ?? 0} 条`, cell(metrics.pass.stop)],
  ];
  const lines = [
    `### ${title}`,
    "",
    "| 指标 | 目标 | 实测 | 判定 |",
    "| --- | --- | --- | --- |",
    ...rows.map((row) => `| ${row[0]} | ${row[1]} | ${row[2]} | ${row[3]} |`),
    "",
    `- 时长：${(metrics.durationMs / 1000).toFixed(1)} s · 过程量 ${metrics.outputStates ?? "—"} 条 · 事件 ${metrics.events.total} 条`,
    `- 事件分布：${Object.entries(metrics.events.byKind).map(([key, count]) => `${key}×${count}`).join("、") || "无"}`,
    `- 标签变化：${metrics.labels.flips} 次（序列 ${metrics.labels.sequence.join(" → ") || "无"}）`,
    "",
    "> 隐私：本报告只含**聚合指标**（延迟/翻转/归零/条数）与标签序列，"
    + "不含 52 维原值、画面、会话 id 或时间戳；数据仅在本机生成与保存。",
  ];
  return lines.join("\n");
}