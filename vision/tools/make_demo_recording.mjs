/**
 * 生成一份 8 秒的合成录制，用来跑通回放台（真实录制见 vision/docs/recordings-format.md）。
 *
 *   node vision/tools/make_demo_recording.mjs
 *   → vision/tests/fixtures/replay-demo.jsonl
 *
 * 脚本段的目的是覆盖 7 类事件里的 5 类（眨眼、抬眉、微笑、视线偏离、转头），
 * 以及"静息 → 动作 → 静息"的强度归零过程。
 */

import { writeFileSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const outDir = join(here, "..", "tests", "fixtures");
mkdirSync(outDir, { recursive: true });

const STEP = 83; // 12 Hz
const DURATION = 8000;
const frames = [];

function push(t, patch, extras = {}) {
  frames.push({
    t_ms: Math.round(t),
    quality: "good",
    brightness: 132,
    faceRatio: 0.11,
    values: {
      jawOpen: 0.04,
      browInnerUp: 0.05,
      browOuterUpLeft: 0.03,
      browOuterUpRight: 0.03,
      mouthSmileLeft: 0.03,
      mouthSmileRight: 0.03,
      cheekSquintLeft: 0.02,
      cheekSquintRight: 0.02,
      eyeBlinkLeft: 0.02,
      eyeBlinkRight: 0.02,
      eyeWideLeft: 0.02,
      eyeWideRight: 0.02,
      mouthPressLeft: 0.02,
      mouthPressRight: 0.02,
      ...patch,
    },
    ...extras,
  });
}

for (let t = 0; t < DURATION; t += STEP) {
  // 注意：前 1.5 s 会被校准窗口吃掉，动作必须排在校准之后
  if (t < 1600) {
    // 静息：建立基线
    push(t, {});
  } else if (t < 2400) {
    // 微笑
    push(t, { mouthSmileLeft: 0.82, mouthSmileRight: 0.82, cheekSquintLeft: 0.4, cheekSquintRight: 0.4 });
  } else if (t < 2700) {
    push(t, {});
  } else if (t < 2950) {
    // 抬眉（brow_flash）
    push(t, { browInnerUp: 0.85, browOuterUpLeft: 0.6, browOuterUpRight: 0.6 });
  } else if (t < 3200) {
    push(t, {});
  } else if (t < 3450) {
    // 眨眼
    push(t, { eyeBlinkLeft: 0.85, eyeBlinkRight: 0.85 });
  } else if (t < 3800) {
    push(t, {});
  } else if (t < 4400) {
    // 视线偏离（需要 gaze）
    push(t, {}, { gaze: { gazeX: 0.85, gazeY: 0.05 } });
  } else if (t < 5000) {
    // 转头（需要 head）
    push(t, {}, { head: { yaw: 0.8, pitch: 0.05, roll: 0.02 } });
  } else {
    // 静息收尾（强度应归零）
    push(t, {});
  }
}

frames.push({ type: "stop" });

const target = join(outDir, "replay-demo.jsonl");
writeFileSync(target, frames.map((frame) => JSON.stringify(frame)).join("\n") + "\n", "utf8");
console.log(`wrote ${target}  (${frames.length} frames, ${(DURATION / 1000).toFixed(0)} s @12 Hz)`);