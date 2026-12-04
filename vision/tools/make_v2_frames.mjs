/**
 * 生成"契约 v2 帧"样例，用于跨语言验证：这些帧在**当前 v1 服务端**上必须被拒绝。
 *
 *   node vision/tools/make_v2_frames.mjs
 *   → vision/tests/fixtures/v2-frames.jsonl
 *
 * 目的：把"客户端已就绪、服务端未启用"这句话变成可执行的证据，
 * 避免文档里出现"服务端会忽略/不会报错"这种与代码不符的说法。
 */

import { writeFileSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { createEmotionTracker } from "../runtime/emotion.js";
import { toAffectStateFrame } from "../runtime/emit.js";

const here = dirname(fileURLToPath(import.meta.url));
const outDir = join(here, "..", "tests", "fixtures");
mkdirSync(outDir, { recursive: true });

const blend = (pairs) => [{ categories: pairs.map(([categoryName, score]) => ({ categoryName, score })) }];
const tracker = createEmotionTracker({ intervalMs: 0, minScore: 0.2 });
const state = {
  ...tracker.update(blend([["mouthSmileLeft", 0.9], ["mouthSmileRight", 0.9]]), 1000, "good"),
  quality: "good",
};

const frames = [
  // 1) affect_state：v1 契约的 vision_event 枚举里没有它 → validate_message 抛 ValueError
  toAffectStateFrame(state, { sessionId: "S-v2-check", seq: 0 }),
  // 2) model_result + 空 labels + emission_status=unknown → 触发 "requires model_version and labels"
  {
    v: 1,
    type: "vision.event",
    session_id: "S-v2-check",
    seq: 1,
    t_ms: 1080,
    event: "model_result",
    quality: "good",
    confidence: 0.9,
    labels: [],
    model_version: "blendshape-au-v1",
    emission_status: "unknown",
    classification_status: "unknown",
  },
];

const target = join(outDir, "v2-frames.jsonl");
writeFileSync(target, frames.map((frame) => JSON.stringify(frame)).join("\n") + "\n", "utf8");
console.log(`wrote ${target}  (${frames.length} frames)`);