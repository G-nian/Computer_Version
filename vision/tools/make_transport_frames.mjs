/**
 * 用**真实的适配器代码**生成一组上行帧，交给 Python 的 validate_message 做跨语言校验。
 *
 *   node vision/tools/make_transport_frames.mjs
 *   → vision/tests/fixtures/transport-frames.jsonl
 *
 * 目的：证明"照文档接"产出的帧能被 v1 契约接受（v/type/session_id/seq 齐全、字段不越界）。
 */

import { writeFileSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { createTransportAdapter } from "../runtime/api.js";
import { createSeqCounter } from "../runtime/emit.js";

const here = dirname(fileURLToPath(import.meta.url));
const outDir = join(here, "..", "tests", "fixtures");
mkdirSync(outDir, { recursive: true });

const frames = [];
const adapter = createTransportAdapter({
  contractVersion: 1,
  sessionId: "S-transport-check",
  seq: createSeqCounter(0),
  send: (frame) => frames.push(frame),
});

// 三类典型上行：行为事件 / 不可用 / 标签结果
adapter.sendObservation({ t_ms: 800, event: "mouth_motion", quality: "good", confidence: 0.72 });
adapter.sendObservation({ t_ms: 1200, event: "unavailable", quality: "unavailable", confidence: 0 });
adapter.sendObservation({
  t_ms: 1600,
  event: "model_result",
  quality: "good",
  confidence: 0.81,
  labels: [{ label_id: "happiness", score: 0.81 }],
  model_version: "blendshape-au-v1",
});

const target = join(outDir, "transport-frames.jsonl");
writeFileSync(target, frames.map((frame) => JSON.stringify(frame)).join("\n") + "\n", "utf8");
console.log(`wrote ${target}  (${frames.length} frames)`);