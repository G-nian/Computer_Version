/**
 * 生成一份可交给 tools/replay_contract.py 校验的样例文件。
 *
 *   node vision/tests/make_fixture.mjs            # 写 vision/tests/fixtures/vision-events.json
 *   python tools/replay_contract.py --file vision/tests/fixtures/vision-events.json
 *
 * 这样"浏览器发出的帧"和"团队契约"之间有一条不依赖摄像头的双向校验链。
 */
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { createSeqCounter, toVisionFrame } from "../runtime/emit.js";
import { createSignalTracker } from "../runtime/signals.js";

const here = dirname(fileURLToPath(import.meta.url));
const outDir = join(here, "fixtures");
mkdirSync(outDir, { recursive: true });

const sessionId = "S-vision-fixture";
const seq = createSeqCounter(0);

function face(landmarks = {}) {
  const points = Array.from({ length: 478 }, () => ({ x: 0.5, y: 0.5 }));
  points[1] = { x: 0.5, y: 0.55 };
  points[10] = { x: 0.5, y: 0.3 };
  points[152] = { x: 0.5, y: 0.78 };
  points[33] = { x: 0.38, y: 0.45 };
  points[133] = { x: 0.46, y: 0.45 };
  points[362] = { x: 0.54, y: 0.45 };
  points[263] = { x: 0.62, y: 0.45 };
  for (const [index, point] of Object.entries(landmarks)) points[Number(index)] = point;
  return points;
}

const blend = (pairs) => [{ categories: pairs.map(([categoryName, score]) => ({ categoryName, score })) }];

/** 用稳定输入喂若干帧，让 EMA 收敛，得到接近真实的观察值。 */
function settle(tracker, base, frames, step = 40) {
  let last = null;
  for (let i = 1; i <= frames; i += 1) {
    const observation = tracker.push({ ...base, t_ms: base.t0 + i * step });
    if (observation) last = observation;
  }
  return last;
}

const tracker = createSignalTracker({ thresholds: { faceGraceMs: 400, cooldownMs: 0 } });

const talking = { landmarks: face(), blendshapes: blend([["jawOpen", 0.68]]), brightness: 132 };
const observations = [];
observations.push(settle(tracker, { ...talking, t0: 100 }, 6)); // 有效画面
observations.push(
  settle(tracker, { ...talking, t0: 400, brightness: 12 }, 6) // 低质量：太暗
);

// 画面不可用：必须超过 faceGraceMs（默认 400）才会报，所以往后推两帧保证确定性
const none = { landmarks: null, blendshapes: null, brightness: null };
let unavailable = null;
for (const t of [1000, 1200, 1400]) {
  const observation = tracker.push({ ...none, t_ms: t });
  if (observation) {
    unavailable = observation;
    break;
  }
}
observations.push(unavailable);

observations.push(
  tracker.pushModelResult({
    t_ms: 1600,
    labels: [{ label_id: "fixture_action", score: 0.83 }],
    model_version: "fixture-v1",
  })
);

const clean = observations.filter(Boolean);
if (clean.length !== 4) {
  throw new Error(`期望 4 条观察值，实际 ${clean.length}：${JSON.stringify(clean)}`);
}

const frames = clean.map((observation) => ({
  from: "client",
  expect: "handle",
  message: toVisionFrame(observation, { sessionId, seq: seq.next() }),
}));

const doc = [
  {
    id: "vision-runtime-fixture",
    title: "观察器产出的四类视觉事件（有效/低质/不可用/扩类）",
    frames,
  },
];

const outFile = join(outDir, "vision-events.json");
writeFileSync(outFile, JSON.stringify(doc, null, 2) + "\n", "utf8");
console.log("wrote", outFile, "frames:", frames.length);
for (const frame of frames) {
  console.log(" ", frame.message.seq, frame.message.event, frame.message.quality, frame.message.confidence);
}