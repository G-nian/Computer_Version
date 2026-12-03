/**
 * 性能基线回放台（命令行）：读帧序列 → 跑流水线 → 输出 §3.5 指标。
 *
 * 指标计算在 `vision/runtime/metrics.js`（浏览器也用同一份），本文件只负责读文件与打印。
 *
 * 输入：JSONL，每行一帧
 *   {"t_ms":0,"values":{"jawOpen":0.1,...},"gaze":{...},"head":{...},"quality":"good"}
 * 也接受 MediaPipe 原生形态：{"t_ms":0,"blendshapes":[{"categories":[...]}]}
 * 结束标记：{"type":"stop"} 之后不应再有帧。
 *
 * 用法：
 *   node vision/tools/replay_metrics.mjs --input vision/tests/fixtures/replay-demo.jsonl
 */

import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { computeMetrics, metricsToMarkdown } from "../runtime/metrics.js";

const here = dirname(fileURLToPath(import.meta.url));

/** 读 JSONL 文件；空行与注释行跳过。 */
export function readFrames(path) {
  return readFileSync(path, "utf8")
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line && !line.startsWith("#"))
    .map((line) => JSON.parse(line));
}

export { computeMetrics };

if (process.argv[1] && process.argv[1].endsWith("replay_metrics.mjs")) {
  const args = process.argv.slice(2);
  const inputIndex = args.indexOf("--input");
  const jsonIndex = args.indexOf("--json");
  const mdIndex = args.indexOf("--md");
  if (inputIndex === -1) {
    console.error("用法: node vision/tools/replay_metrics.mjs --input <frames.jsonl> [--json out.json] [--md out.md]");
    process.exit(2);
  }
  const frames = readFrames(args[inputIndex + 1]);
  const metrics = computeMetrics(frames);
  console.log(JSON.stringify(metrics, null, 2));

  if (jsonIndex !== -1) {
    const out = args[jsonIndex + 1] ?? join(here, "..", "recordings", "metrics.json");
    writeFileSync(out, JSON.stringify(metrics, null, 2), "utf8");
    console.log(`\n已写入 ${out}`);
  }
  if (mdIndex !== -1) {
    const out = args[mdIndex + 1] ?? join(here, "..", "recordings", "metrics.md");
    writeFileSync(out, metricsToMarkdown(metrics) + "\n", "utf8");
    console.log(`已写入 ${out}`);
  }
}