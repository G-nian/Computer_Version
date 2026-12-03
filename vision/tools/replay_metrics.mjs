/**
 * 性能基线回放台：把一份帧序列跑完整流水线，输出 §3.5 需要的指标。
 *
 * 输入：JSONL，每行一帧
 *   {"t_ms":0,"values":{"jawOpen":0.1,...},"gaze":{"gazeX":0.05},"head":{"yaw":0.02},"quality":"good"}
 * 也接受 MediaPipe 原生形态：
 *   {"t_ms":0,"blendshapes":[{"categories":[{"categoryName":"jawOpen","score":0.1}]}]}
 * 结束标记："{"type":"stop"}" 之后不应再有任何输出。
 *
 * 输出：
 *   - 事件数（按 kind/state）、起止延迟 P50/P95
 *   - 标签翻转次数与"每 2 秒翻转率"
 *   - 静息后强度归零耗时
 *   - stop 之后的输出条数（必须为 0）
 *
 * 用法：
 *   node vision/tools/replay_metrics.mjs --input vision/recordings/demo-30s.jsonl
 */

import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { createEmotionTracker } from "../runtime/emotion.js";
import { createCalibration } from "../runtime/calibrate.js";

const here = dirname(fileURLToPath(import.meta.url));

function toBlendshapes(frame) {
  if (Array.isArray(frame.blendshapes)) return frame.blendshapes;
  const values = frame.values ?? frame.map;
  if (!values || typeof values !== "object") return null;
  return [{ categories: Object.entries(values).map(([categoryName, score]) => ({ categoryName, score })) }];
}

function percentile(values, p) {
  if (!values.length) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const index = Math.min(sorted.length - 1, Math.max(0, Math.round((sorted.length - 1) * p)));
  return Math.round(sorted[index]);
}

/**
 * @param {object[]} frames 帧数组（已解析）
 * @param {{calibrateMs?:number, stateIntervalMs?:number, intervalMs?:number, restThreshold?:number}} [options]
 */
export function computeMetrics(frames, options = {}) {
  const calibrateMs = options.calibrateMs ?? 1500;
  const tracker = createEmotionTracker({
    intervalMs: options.intervalMs ?? 250,
    stateIntervalMs: options.stateIntervalMs ?? 83,
    onlyOnChange: options.onlyOnChange ?? false,
  });
  const calibration = calibrateMs > 0 ? createCalibration({ durationMs: calibrateMs }) : null;

  const events = [];
  const labelsSeen = [];
  const intensities = [];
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

    // 校准窗口：拿前 calibrateMs 的帧建基线（与页面行为一致）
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
    if (!state) continue;

    // 事件延迟：宣布时刻 − 真实首帧
    for (const event of state.events ?? []) {
      events.push({ ...event, announce_ms: state.t_ms, latency_ms: state.t_ms - event.start_ms });
    }
    if (state.labels?.length) labelsSeen.push({ t_ms: state.t_ms, label: state.labels[0].label_id });
    if (state.intensity) intensities.push({ t_ms: state.t_ms, overall: state.intensity.overall });
  }

  const durationMs = firstT === null ? 0 : lastT - firstT;
  const latency = events.filter((item) => item.state === "start").map((item) => item.latency_ms);

  // 标签翻转：相邻两次标签不同即一次
  let flips = 0;
  for (let i = 1; i < labelsSeen.length; i += 1) {
    if (labelsSeen[i].label !== labelsSeen[i - 1].label) flips += 1;
  }

  // 静息归零：最后一次强度 >0.05 之后，多久回到 ≤0.01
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
    frames: frames.length,
    baselineFrames: baseline?.frames ?? 0,
    outputStates: intensities.length,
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
    afterStopOutputs: afterStop,
    pass: {
      /** 事件 P95 ≤300 ms（文档 §3.5） */
      latency: latency.length === 0 ? null : (percentile(latency, 0.95) ?? 0) <= 300,
      /** 翻转 ≤1 次/2 s */
      flips: durationMs > 0 ? (flips / durationMs) * 2000 <= 1 : null,
      /** 静息 1.5 s 内强度归零 */
      zero: zeroAfterMs === null ? null : zeroAfterMs <= 1500,
      /** 关摄像头后不再有输出 */
      stop: afterStop === 0,
    },
  };
}

function round2(value) {
  return Math.round(value * 100) / 100;
}

/** 读 JSONL 文件；空行与注释行跳过。 */
export function readFrames(path) {
  return readFileSync(path, "utf8")
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line && !line.startsWith("#"))
    .map((line) => JSON.parse(line));
}

if (process.argv[1] && process.argv[1].endsWith("replay_metrics.mjs")) {
  const args = process.argv.slice(2);
  const inputIndex = args.indexOf("--input");
  const outIndex = args.indexOf("--json");
  if (inputIndex === -1) {
    console.error("用法: node vision/tools/replay_metrics.mjs --input <frames.jsonl> [--json out.json]");
    process.exit(2);
  }
  const input = args[inputIndex + 1];
  const frames = readFrames(input);
  const metrics = computeMetrics(frames);
  console.log(JSON.stringify(metrics, null, 2));
  if (outIndex !== -1) {
    const out = args[outIndex + 1] ?? join(here, "..", "recordings", "metrics.json");
    writeFileSync(out, JSON.stringify(metrics, null, 2), "utf8");
    console.log(`\n已写入 ${out}`);
  }
}