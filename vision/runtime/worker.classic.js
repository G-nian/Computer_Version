/** 生成文件：不要直接编辑。源文件是 signals.js + calibrate.js + emotion.js + pipeline.js + worker.classic.body.js */
/* eslint-disable */
﻿/**
 * 纯逻辑：MediaPipe Face Landmarker 结果 → 可从单测验证的信号与事件。
 *
 * 约束来源：
 *   docs/weekend-modules.md  §5   回调只需 t_ms / event / quality / confidence
 *   docs/weekend-wire.md     §3   event ∈ mouth_motion|head_turn|model_result|unavailable
 *   contracts/events.v1.json      quality ∈ good|low|unavailable；unavailable ⇒ confidence=0
 *
 * 本文件不引用 DOM，因此能在 Node 里直接跑 `node --test`。
 */

/** 与 MediaPipe 的 52 个 ARKit 风格 blendshape 对齐；这里只取判断话轮需要的子集。 */
const MOUTH_KEYS = [
  "jawOpen",
  "mouthClose",
  "mouthFunnel",
  "mouthPucker",
  "mouthStretchLeft",
  "mouthStretchRight",
  "mouthUpperUpLeft",
  "mouthUpperUpRight",
  "mouthLowerDownLeft",
  "mouthLowerDownRight",
];

const BROW_KEYS = ["browInnerUp", "browDownLeft", "browDownRight"];
const EYE_KEYS = ["eyeBlinkLeft", "eyeBlinkRight", "eyeWideLeft", "eyeWideRight"];

/** 关键点索引（MediaPipe 478 点模型）。 */
const LM = {
  noseTip: 1,
  chin: 152,
  forehead: 10,
  leftEyeOuter: 33,
  leftEyeInner: 133,
  rightEyeInner: 362,
  rightEyeOuter: 263,
  leftIris: 468,
  rightIris: 473,
  leftEyeUpper: 159,
  leftEyeLower: 145,
  rightEyeUpper: 386,
  rightEyeLower: 374,
};

const DEFAULT_THRESHOLDS = {
  /** blendshape 归一化分值超过它才算活动（实测：静默时残余约 0.02–0.05，故起判点要抬高） */
  mouthOn: 0.09,
  mouthOff: 0.055,
  /** 连续多少帧超过 mouthOn 才认定"在动嘴"，压住单帧噪声 */
  mouthFramesToArm: 2,
  /** 头部偏航（弧度）超过它就算"转头/偏开" */
  yawOn: 0.42,
  yawOff: 0.28,
  /** 有效人脸面积占画面的下限 */
  minFaceRatio: 0.02,
  /** 亮度 0-255 的下限 */
  minBrightness: 38,
  /** 判定"画面不可用"前允许的无人脸时长（毫秒） */
  faceGraceMs: 1200,
  /** 同类事件的最小间隔（冷却），避免一帧一条刷屏 */
  cooldownMs: 320,
  /** EMA 平滑系数 */
  smooth: 0.35,
  /** M5：滑动窗口长度（基线要求 0.5–1 秒），用于给出可解释的窗口统计 */
  windowMs: 600,
  /** M3：视线代理的"看向镜头"阈值（归一化偏移） */
  gazeCenter: 0.3,
  gazeVertical: 0.4,
  /** 自适应基线：起判点 = 静息基线 + mouthRise；释放点比起判低 mouthHysteresis */
  mouthRise: 0.07,
  mouthHysteresis: 0.035,
  /** 基线最多把起判点抬高多少（防止抬到永远触发不了） */
  mouthFloorMax: 0.25,
  /** unavailable 的重复上报冷却：人脸检测抖动时不要刷屏 */
  unavailableCooldownMs: 1500,
  /** 人脸重新稳定这么久之后才允许再报一次 unavailable */
  faceStableMs: 600,
};

/** Categories[] → {name: score}；缺失值按 0 处理。 */
function blendshapeMap(faceBlendshapes) {
  const out = {};
  const first = Array.isArray(faceBlendshapes) ? faceBlendshapes[0] : null;
  const categories = first && Array.isArray(first.categories) ? first.categories : [];
  for (const item of categories) {
    if (item && typeof item.categoryName === "string") {
      out[item.categoryName] = Number.isFinite(item.score) ? item.score : 0;
    }
  }
  return out;
}

function sumScores(map, keys) {
  let total = 0;
  for (const key of keys) total += map[key] ?? 0;
  return total;
}

/**
 * 嘴部活动强度 0..1。
 * 说话时 jawOpen 与口型形变交替出现；静默时整组接近 0。
 * 注意 mouthClose 表示"唇闭合"，静默时也会很高，不能计入活动强度，
 * 它只作为"停声"的证据（见 mouthClosed）。
 */
function mouthActivity(map) {
  const open = (map.jawOpen ?? 0) + (map.mouthFunnel ?? 0) * 0.5;
  const shape =
    (map.mouthPucker ?? 0) +
    (map.mouthStretchLeft ?? 0) * 0.5 +
    (map.mouthStretchRight ?? 0) * 0.5 +
    (map.mouthUpperUpLeft ?? 0) * 0.25 +
    (map.mouthUpperUpRight ?? 0) * 0.25 +
    (map.mouthLowerDownLeft ?? 0) * 0.25 +
    (map.mouthLowerDownRight ?? 0) * 0.25;
  return clamp01(open + shape * 0.8);
}

/** 唇闭合程度 0..1，用于"停声/说完"的佐证。 */
function mouthClosed(map) {
  return clamp01((map.mouthClose ?? 0) + (map.mouthPressLeft ?? 0) * 0.5 + (map.mouthPressRight ?? 0) * 0.5);
}

/** 眨眼/瞪眼等眼部证据，用于"看回屏幕"这类代理信号，不单独发事件。 */
function eyeActivity(map) {
  return clamp01((map.eyeBlinkLeft ?? 0) + (map.eyeBlinkRight ?? 0) + (map.eyeWideLeft ?? 0) * 0.5 + (map.eyeWideRight ?? 0) * 0.5);
}

function browActivity(map) {
  return clamp01((map.browInnerUp ?? 0) + (map.browDownLeft ?? 0) * 0.5 + (map.browDownRight ?? 0) * 0.5);
}

function pick(landmarks, index) {
  const point = landmarks?.[index];
  if (!point || !Number.isFinite(point.x) || !Number.isFinite(point.y)) return null;
  return point;
}

/** 人脸外接框（归一化坐标）。点不足时返回 null。 */
function faceBox(landmarks) {
  if (!Array.isArray(landmarks) || landmarks.length === 0) return null;
  let x0 = 1;
  let y0 = 1;
  let x1 = 0;
  let y1 = 0;
  let count = 0;
  for (const point of landmarks) {
    if (!point || !Number.isFinite(point.x) || !Number.isFinite(point.y)) continue;
    x0 = Math.min(x0, point.x);
    y0 = Math.min(y0, point.y);
    x1 = Math.max(x1, point.x);
    y1 = Math.max(y1, point.y);
    count += 1;
  }
  if (count === 0) return null;
  return {
    x0,
    y0,
    x1,
    y1,
    width: x1 - x0,
    height: y1 - y0,
    area: Math.max(0, x1 - x0) * Math.max(0, y1 - y0),
    centerX: (x0 + x1) / 2,
    centerY: (y0 + y1) / 2,
  };
}

const dist = (a, b) => (a && b ? Math.hypot(a.x - b.x, a.y - b.y) : NaN);

/**
 * 头部姿态的几何代理（不用矩阵求逆，便于在日志里解释）：
 *   yaw   = 鼻尖相对两眼中点的横向偏移 / 双眼间距
 *   pitch = 鼻尖到"眼线"与"下巴"的距离比例
 * 返回弧度近似值；缺关键点时返回 null。
 */
function headPose(landmarks) {
  const nose = pick(landmarks, LM.noseTip);
  const lIn = pick(landmarks, LM.leftEyeInner);
  const rIn = pick(landmarks, LM.rightEyeInner);
  const lOut = pick(landmarks, LM.leftEyeOuter);
  const rOut = pick(landmarks, LM.rightEyeOuter);
  const chin = pick(landmarks, LM.chin);
  if (!nose || !lIn || !rIn || !chin) return null;

  const eyeMidX = (lIn.x + rIn.x) / 2;
  const eyeMidY = (lIn.y + rIn.y) / 2;
  const eyeSpan = dist(lOut ?? lIn, rOut ?? rIn) || dist(lIn, rIn);
  if (!Number.isFinite(eyeSpan) || eyeSpan <= 0) return null;

  const yaw = clamp((nose.x - eyeMidX) / eyeSpan, -1, 1) * 1.2;
  const chinDx = Math.abs(chin.y - eyeMidY) || 1;
  const pitch = clamp((nose.y - eyeMidY) / chinDx, 0, 1) * 2 - 1;
  return { yaw, pitch, eyeSpan };
}

/**
 * M3：回视/视线代理（基线 §1.2「嘴部、头部和视线代理信号」、§6.1「回视的代理」）。
 *
 * 用虹膜中心相对眼框中心的偏移做代理：**不表示真实视点**，只表示"眼睛可能朝哪边"。
 * gazeX > 0 表示虹膜整体偏向画面右侧，gazeY > 0 表示偏下（范围 -1..1）。
 * 缺虹膜关键点时返回 null（低分辨率或模型差异会出现）。
 */
function eyeGaze(landmarks) {
  const lOut = pick(landmarks, LM.leftEyeOuter);
  const lIn = pick(landmarks, LM.leftEyeInner);
  const rIn = pick(landmarks, LM.rightEyeInner);
  const rOut = pick(landmarks, LM.rightEyeOuter);
  const lIris = pick(landmarks, LM.leftIris);
  const rIris = pick(landmarks, LM.rightIris);
  if (!lOut || !lIn || !rIn || !rOut || !lIris || !rIris) return null;

  const leftWidth = Math.abs(lIn.x - lOut.x);
  const rightWidth = Math.abs(rOut.x - rIn.x);
  const halfWidth = (leftWidth + rightWidth) / 4; // 两只眼的"半宽"均值
  if (!Number.isFinite(halfWidth) || halfWidth <= 0) return null;

  const leftCenterX = (lOut.x + lIn.x) / 2;
  const rightCenterX = (rIn.x + rOut.x) / 2;
  const offsetX = (lIris.x - leftCenterX + (rIris.x - rightCenterX)) / 2;
  const gazeX = clamp(offsetX / halfWidth, -1, 1);

  const lUp = pick(landmarks, LM.leftEyeUpper);
  const lDown = pick(landmarks, LM.leftEyeLower);
  const rUp = pick(landmarks, LM.rightEyeUpper);
  const rDown = pick(landmarks, LM.rightEyeLower);
  let gazeY = null;
  if (lUp && lDown && rUp && rDown) {
    const leftHeight = Math.abs(lDown.y - lUp.y);
    const rightHeight = Math.abs(rDown.y - rUp.y);
    const halfHeight = (leftHeight + rightHeight) / 4;
    if (halfHeight > 0) {
      const leftCenterY = (lUp.y + lDown.y) / 2;
      const rightCenterY = (rUp.y + rDown.y) / 2;
      const offsetY = (lIris.y - leftCenterY + (rIris.y - rightCenterY)) / 2;
      gazeY = clamp(offsetY / halfHeight, -1, 1);
    }
  }

  return { gazeX: round3(gazeX), gazeY: gazeY === null ? null : round3(gazeY) };
}

/**
 * 画面质量分级。画面很暗、脸太小或被侧过去时给 low；
 * 完全看不到脸由 tracker 走 unavailable，不在这里判。
 */
function assessQuality({ landmarks, brightness = null, thresholds = DEFAULT_THRESHOLDS }) {
  const reasons = [];
  const box = faceBox(landmarks);
  if (!box) return { quality: "unavailable", reasons: ["no_landmarks"], box: null };

  if (box.area < thresholds.minFaceRatio) reasons.push("face_too_small");
  if (typeof brightness === "number" && brightness < thresholds.minBrightness) reasons.push("too_dark");

  const pose = headPose(landmarks);
  if (pose && Math.abs(pose.yaw) > thresholds.yawOn) reasons.push("turned_away");

  const low = reasons.length > 0;
  return { quality: low ? "low" : "good", reasons, box, pose };
}

/**
 * 事件跟踪器：把逐帧信号变成离散的 vision.event 观察值。
 *
 * push(frame) 返回 null 或 {t_ms, event, quality, confidence}；
 * 需要 model_result 的场合由外部调用 pushModelResult()。
 */
function createSignalTracker(options = {}) {
  const thresholds = { ...DEFAULT_THRESHOLDS, ...(options.thresholds ?? {}) };
  let smoothedMouth = 0;
  let mouthActive = false;
  let mouthAbove = 0;
  let headTurned = false;
  let lastFaceMs = -Infinity;
  let faceSince = null;
  let unavailableSent = false;
  let lastEmit = { mouth_motion: -Infinity, head_turn: -Infinity, unavailable: -Infinity };
  let firstMs = null;

  /** M4：最近一帧的判据快照，供调试面板显示"为什么这么判"。 */
  let lastDebug = {
    t_ms: 0,
    face: false,
    raw: 0,
    smoothed: 0,
    mouthActive: false,
    mouthAbove: 0,
    yaw: 0,
    headTurned: false,
    quality: "unavailable",
    reasons: ["no_face"],
    brightness: null,
    faceRatio: 0,
    centerX: 0.5,
    gazeX: null,
    gazeY: null,
    lookingAtCamera: false,
    window: { ms: thresholds.windowMs, frames: 0, mean: 0, activeRatio: 0 },
  };

  /** M5：最近 windowMs 内的原始嘴部活动，用来给出可解释的窗口统计。 */
  const windowBuffer = [];

  function updateWindow(t, raw) {
    windowBuffer.push({ t, raw });
    const cutoff = t - thresholds.windowMs;
    while (windowBuffer.length && windowBuffer[0].t < cutoff) windowBuffer.shift();
    const count = windowBuffer.length || 1;
    const total = windowBuffer.reduce((sum, item) => sum + item.raw, 0);
    const active = windowBuffer.filter((item) => item.raw >= thresholds.mouthOn).length;
    return {
      ms: thresholds.windowMs,
      frames: windowBuffer.length,
      mean: round3(total / count),
      activeRatio: round3(active / count),
      floor: round3(quantile(windowBuffer.map((item) => item.raw), 0.25)),
    };
  }

  /**
   * 自适应基线：静息时 blendshape 本身就有非零值（不同人差异很大，实测可到 0.1–0.2）。
   * 用最近窗口的 25% 分位当作"这个人静息时的水平"，起判点抬到基线以上，
   * 避免不动也在报 mouth_motion。上限封顶，防止把阈值抬到永远触发不了。
   */
  function mouthGate() {
    const floor = quantile(windowBuffer.map((item) => item.raw), 0.25);
    const cap = thresholds.mouthOn + thresholds.mouthFloorMax;
    const on = Math.min(cap, Math.max(thresholds.mouthOn, floor + thresholds.mouthRise));
    const off = Math.max(thresholds.mouthOff, on - thresholds.mouthHysteresis);
    return { floor: round3(floor), on: round3(on), off: round3(off) };
  }

  function quantile(values, q) {
    if (!values.length) return 0;
    const sorted = [...values].sort((a, b) => a - b);
    const index = Math.min(sorted.length - 1, Math.max(0, Math.floor(q * (sorted.length - 1))));
    return sorted[index];
  }

  function reset() {
    smoothedMouth = 0;
    mouthActive = false;
    mouthAbove = 0;
    headTurned = false;
    lastFaceMs = -Infinity;
    unavailableSent = false;
    lastEmit = { mouth_motion: -Infinity, head_turn: -Infinity, unavailable: -Infinity };
    firstMs = null;
    windowBuffer.length = 0;
    lastDebug = { ...lastDebug, face: false, reasons: ["no_face"], quality: "unavailable" };
  }

  /** 只读快照：不参与判定，纯给调试面板/日志用。 */
  function debug() {
    return { ...lastDebug };
  }

  /**
   * @param {object} frame
   * @param {number} frame.t_ms        浏览器单调时钟（毫秒）
   * @param {object[]|null} frame.landmarks  第一张脸的关键点
   * @param {object[]|null} frame.blendshapes MediaPipe 的 Classifications[]
   * @param {number|null} frame.brightness 0-255
   */
  function push(frame) {
    const t = frame.t_ms;
    if (firstMs === null) firstMs = t;
    const hasFace = Array.isArray(frame.landmarks) && frame.landmarks.length > 0;

    if (!hasFace) {
      faceSince = null;
      // 从未见过脸时从第一帧开始计时，避免一开页面就报不可用
      const base = lastFaceMs === -Infinity ? firstMs : lastFaceMs;
      const gap = t - base;
      lastDebug = {
        t_ms: t,
        face: false,
        raw: 0,
        smoothed: round3(smoothedMouth),
        mouthActive: false,
        mouthAbove: 0,
        yaw: 0,
        headTurned: false,
        quality: "unavailable",
        reasons: ["no_face"],
        brightness: frame.brightness ?? null,
        faceRatio: 0,
        centerX: 0.5,
        gazeX: null,
        gazeY: null,
        lookingAtCamera: false,
        window: updateWindow(t, 0),
      };
      if (!unavailableSent && gap >= thresholds.faceGraceMs && t - lastEmit.unavailable >= thresholds.unavailableCooldownMs) {
        unavailableSent = true;
        lastEmit.unavailable = t;
        return { t_ms: t, event: "unavailable", quality: "unavailable", confidence: 0 };
      }
      return null;
    }

    lastFaceMs = t;
    // 只有人脸稳定存在一段时间后，才允许重新武装 unavailable：
    // 检测偶尔丢一两帧很常见，否则会反复上报
    if (faceSince === null) faceSince = t;
    if (unavailableSent && t - faceSince >= thresholds.faceStableMs) unavailableSent = false;

    const map = blendshapeMap(frame.blendshapes);
    const raw = mouthActivity(map);
    smoothedMouth = smoothedMouth + (raw - smoothedMouth) * thresholds.smooth;

    const { quality, reasons, box } = assessQuality({
      landmarks: frame.landmarks,
      brightness: frame.brightness,
      thresholds,
    });
    const pose = headPose(frame.landmarks);
    const gaze = eyeGaze(frame.landmarks);
    const windowStats = updateWindow(t, raw);

    // 嘴部：起判点按"这个人静息时的基线"自适应抬高，再用「原始值连续 N 帧超阈」消抖。
    // 释放用 EMA 回落 + 原始值同时低，避免在阈值附近抖动。
    const gate = mouthGate();
    if (!mouthActive) {
      if (raw >= gate.on) {
        mouthAbove += 1;
        if (mouthAbove >= thresholds.mouthFramesToArm) mouthActive = true;
      } else {
        mouthAbove = 0;
      }
    } else if (smoothedMouth <= gate.off && raw <= gate.off) {
      mouthActive = false;
      mouthAbove = 0;
    }

    // 头部：只在"从回正到偏开"的跨越时刻发一条
    const yaw = pose ? Math.abs(pose.yaw) : 0;
    if (!headTurned && yaw >= thresholds.yawOn) headTurned = true;
    else if (headTurned && yaw <= thresholds.yawOff) headTurned = false;

    // M4：每帧都更新调试快照（含命中的具体依据），与是否发事件无关
    lastDebug = {
      t_ms: t,
      face: true,
      raw: round3(raw),
      smoothed: round3(smoothedMouth),
      mouthActive,
      mouthAbove,
      yaw: round3(yaw),
      headTurned,
      quality,
      reasons: reasons.length ? reasons : [],
      brightness: typeof frame.brightness === "number" ? Math.round(frame.brightness) : null,
      faceRatio: box ? round3(box.area) : 0,
      centerX: box ? round3(box.centerX) : 0.5,
      // M3：视线代理（不是真实视点，只表示"眼睛可能朝哪边"）
      gazeX: gaze ? gaze.gazeX : null,
      gazeY: gaze ? gaze.gazeY : null,
      lookingAtCamera: gaze
        ? Math.abs(gaze.gazeX) <= thresholds.gazeCenter &&
          (gaze.gazeY === null || Math.abs(gaze.gazeY) <= thresholds.gazeVertical)
        : false,
      // M5：最近 windowMs 的窗口统计
      window: windowStats,
      // 自适应基线：静息水平与当前起判点，便于解释"为什么没触发/为什么触发了"
      mouthFloor: gate.floor,
      mouthGateOn: gate.on,
      mouthGateOff: gate.off,
    };

    if (mouthActive && t - lastEmit.mouth_motion >= thresholds.cooldownMs) {
      lastEmit.mouth_motion = t;
      return {
        t_ms: t,
        event: "mouth_motion",
        quality,
        confidence: round3(clamp01(Math.max(raw, smoothedMouth))),
      };
    }

    if (headTurned && t - lastEmit.head_turn >= thresholds.cooldownMs) {
      lastEmit.head_turn = t;
      return {
        t_ms: t,
        event: "head_turn",
        quality,
        confidence: round3(clamp01(yaw / (thresholds.yawOn * 2))),
      };
    }

    return null;
  }

  /**
   * 扩类分类器给出结果时调用（郭子毅的 predict.py 或浏览器端分类器）。
   * labels 必须非空，model_version 必须来自权重包清单。
   */
  function pushModelResult({ t_ms, labels, model_version, quality = "good", classification_status }) {
    if (!Array.isArray(labels) || labels.length === 0) {
      throw new Error("model_result requires non-empty labels");
    }
    if (typeof model_version !== "string" || model_version.length === 0) {
      throw new Error("model_result requires model_version");
    }
    if (labels.some((item) => !item || typeof item.label_id !== "string" || !item.label_id ||
        !Number.isFinite(item.score) || item.score < 0 || item.score > 1)) {
      throw new Error("model_result requires non-empty label ids and raw scores in 0..1");
    }
    if (classification_status !== undefined && !["ok", "unknown"].includes(classification_status)) {
      throw new Error("model_result requires classification_status ok or unknown");
    }
    return {
      t_ms,
      event: "model_result",
      quality,
      confidence: Math.max(...labels.map(({ score }) => score)),
      labels: labels.map(({ label_id, score }) => ({ label_id, score })),
      model_version,
      ...(classification_status === undefined ? {} : { classification_status }),
    };
  }

  return {
    push,
    pushModelResult,
    reset,
    /** M4：最近一帧的判据快照（含 reasons），供调试面板显示“为什么这么判” */
    debug,
    get state() {
      return { smoothedMouth, mouthActive, headTurned, unavailableSent };
    },
  };
}

function clamp(value, low, high) {
  return Math.min(high, Math.max(low, value));
}

function clamp01(value) {
  if (!Number.isFinite(value)) return 0;
  return Math.min(1, Math.max(0, value));
}

function round3(value) {
  return Math.round(value * 1000) / 1000;
}

/**
 * M2：加载期视觉校准（docs/demo-development-baseline.md §2）。
 *
 * 页面加载时取相机约 1–2 秒画面，回答四个问题，供页面设定角色初始注视与构图：
 *   1. 人脸可见性（有多少帧真的看到脸）
 *   2. 取景（脸在画面里的位置与占比 → 太远 / 太近 / 偏左偏右）
 *   3. 侧脸（头部偏航的均值与最大值）
 *   4. 光照（平均亮度 → 太暗 / 正常 / 过曝）
 *
 * 纯逻辑，不碰 DOM；采样由 index.js 的逐帧循环喂进来（复用同一个模型，不额外加载）。
 */

const DEFAULT_CALIBRATION = {
  /** 采样窗口，落在基线要求的 1–2 秒内 */
  durationMs: 1500,
  /** 少于此帧数就判“没采到” */
  minFrames: 6,
  /** 与 signals.js 的阈值保持一致 */
  minFaceRatio: 0.02,
  minBrightness: 38,
  maxBrightness: 210,
  /** 偏航超过它算侧脸（弧度） */
  turnedYaw: 0.35,
};

function createCalibration(options = {}) {
  const settings = { ...DEFAULT_CALIBRATION, ...(options ?? {}) };
  const samples = [];
  let startedAt = null;
  let finished = false;

  function add(sample) {
    if (finished) return;
    if (!sample || typeof sample.t_ms !== "number") return;
    if (startedAt === null) startedAt = sample.t_ms;
    samples.push({
      t_ms: sample.t_ms,
      face: Boolean(sample.face),
      faceRatio: Number.isFinite(sample.faceRatio) ? sample.faceRatio : 0,
      brightness: Number.isFinite(sample.brightness) ? sample.brightness : null,
      yaw: Number.isFinite(sample.yaw) ? sample.yaw : 0,
      centerX: Number.isFinite(sample.centerX) ? sample.centerX : 0.5,
      gazeX: Number.isFinite(sample.gazeX) ? sample.gazeX : null,
    });
    if (sample.t_ms - startedAt >= settings.durationMs) finished = true;
  }

  function done() {
    if (finished) return true;
    // 兜底：调用方明确结束（例如只有 3 帧但已经超时）
    return samples.length >= settings.minFrames && startedAt !== null &&
      samples[samples.length - 1].t_ms - startedAt >= settings.durationMs;
  }

  function result() {
    return summarize(samples, settings);
  }

  return {
    add,
    done,
    result,
    get frames() {
      return samples.length;
    },
    /** 采样窗口用满或被显式结束 */
    finish() {
      finished = true;
    },
  };
}

function mean(values) {
  if (!values.length) return null;
  return values.reduce((sum, value) => sum + value, 0) / values.length;
}

/** 把采样序列汇总成页面可用的结论。 */
function summarize(samples, options = {}) {
  const settings = { ...DEFAULT_CALIBRATION, ...(options ?? {}) };
  const total = samples.length;
  if (total === 0) {
    return { ok: false, verdict: "unavailable", reason: "no_frames", frames: 0 };
  }

  const faces = samples.filter((sample) => sample.face);
  const visibility = faces.length / total;
  // 要求 60% 以上的采样帧能看到脸：一半时间看不到，说明取景或光照有问题，不能作为"可用"结论
  if (visibility < 0.6) {
    return {
      ok: false,
      verdict: "unavailable",
      reason: "face_missing",
      frames: total,
      visibility: round3(visibility),
      advice: "确认摄像头对着人、光线足够，再重新打开页面；期间角色仍可只用文字/语音开场。",
    };
  }

  const ratios = faces.map((sample) => sample.faceRatio);
  const brightnesses = faces.map((sample) => sample.brightness).filter((value) => value !== null);
  const yaws = faces.map((sample) => Math.abs(sample.yaw));
  const centers = faces.map((sample) => sample.centerX);
  const gazes = faces.map((sample) => sample.gazeX).filter((value) => value !== null);

  const faceRatio = { mean: round3(mean(ratios) ?? 0), min: round3(Math.min(...ratios)), max: round3(Math.max(...ratios)) };
  const brightness = brightnesses.length ? round3(mean(brightnesses)) : null;
  const yaw = { mean: round3(mean(yaws) ?? 0), max: round3(Math.max(...yaws)) };
  const centerX = round3(mean(centers) ?? 0.5);
  const gazeX = gazes.length ? round3(mean(gazes)) : null;

  const reasons = [];
  if (brightness !== null && brightness < settings.minBrightness) reasons.push("too_dark");
  if (brightness !== null && brightness > settings.maxBrightness) reasons.push("too_bright");
  if (faceRatio.mean < settings.minFaceRatio) reasons.push("face_too_small");
  if (yaw.mean > settings.turnedYaw) reasons.push("turned_away");

  const verdict = reasons.length === 0 ? "good" : reasons.includes("face_too_small") || reasons.includes("turned_away") ? "unavailable" : "low";

  /** 给页面的动作建议（角色初始注视与构图） */
  const guidance = {
    distance: faceRatio.mean < 0.03 ? "far" : faceRatio.mean > 0.28 ? "near" : "ok",
    lighting: brightness === null ? "unknown" : brightness < settings.minBrightness ? "dark" : brightness > settings.maxBrightness ? "bright" : "ok",
    lookAt: centerX < 0.42 ? "right_of_frame" : centerX > 0.58 ? "left_of_frame" : "center",
    headPose: yaw.mean > settings.turnedYaw ? "turned" : "front",
    gaze: gazeX === null ? "unknown" : Math.abs(gazeX) <= 0.3 ? "at_camera" : "away",
    /** 角色开场时的初始注视方向（页面可直接用） */
    initialGaze: centerX < 0.42 ? "left" : centerX > 0.58 ? "right" : "center",
    /** 是否建议从首轮就让视觉参与话轮判定 */
    engageFromFirstTurn: verdict === "good",
  };

  return {
    ok: verdict === "good",
    verdict,
    reasons,
    frames: total,
    faceFrames: faces.length,
    visibility: round3(visibility),
    faceRatio,
    brightness,
    yaw,
    centerX,
    gazeX,
    guidance,
    advice:
      verdict === "good"
        ? "画面可用，可从首轮起让视觉参与话轮判定。"
        : "画面质量不足，建议先按音频与文本策略开场，等用户调整后再让视觉参与。",
  };
}

function round3(value) {
  return Math.round(value * 1000) / 1000;
}

/**
 * 表情八类输出：MediaPipe 的 52 个 ARKit 风格 blendshape → FER+ 八类概率。
 *
 * 为什么先做规则版：
 *   vision/training 目前只有 fixture（manifest 写明 "No trained facial-expression
 *   weights are available"），现场不能拿假权重冒充分类器。MediaPipe 已经给出
 *   眼、眉、嘴、鼻的动作单元强度，可以先把「动作单元 → 八类」的规则链路跑通，
 *   让面板和对话真正收到 model_result；郭子毅交付真权重后，只需把这里换成
 *   ONNX/XGBoost 推理，事件字段和下游完全不变。
 *
 * 因此 model_version 固定为 blendshape-au-v1，绝不写成训练模型的名字。
 * 标签 id 与 vision/training/labels.json、web/avatar-preview/vision-panel.mjs 一致。
 *
 * 本文件不引用 DOM，可在 Node 里直接跑 `node --test`。
 */


const EMOTION_MODEL_VERSION = "blendshape-au-v1";
const EMOTION_LABEL_IDS = [
  "neutral", "happiness", "surprise", "sadness",
  "anger", "disgust", "fear", "contempt",
];

const avg = (map, ...keys) => keys.reduce((sum, key) => sum + (map[key] ?? 0), 0) / keys.length;

/**
 * 单帧 blendshape → 八类概率（已归一化，按分数降序）。
 * 纯函数，方便用固定动作单元做回归测试。
 */
function scoreEmotions(faceBlendshapes) {
  const map = blendshapeMap(faceBlendshapes);
  if (Object.keys(map).length === 0) return [];

  const smileLeft = map.mouthSmileLeft ?? 0;
  const smileRight = map.mouthSmileRight ?? 0;
  const smile = (smileLeft + smileRight) / 2;
  const dimple = avg(map, "mouthDimpleLeft", "mouthDimpleRight");
  const squint = avg(map, "eyeSquintLeft", "eyeSquintRight",
    "cheekSquintLeft", "cheekSquintRight");
  const frown = avg(map, "mouthFrownLeft", "mouthFrownRight");
  const lowerDown = avg(map, "mouthLowerDownLeft", "mouthLowerDownRight");
  const innerUp = map.browInnerUp ?? 0;
  const browDown = avg(map, "browDownLeft", "browDownRight");
  const browUp = avg(map, "browOuterUpLeft", "browOuterUpRight");
  const press = avg(map, "mouthPressLeft", "mouthPressRight");
  const sneer = avg(map, "noseSneerLeft", "noseSneerRight");
  const upperUp = avg(map, "mouthUpperUpLeft", "mouthUpperUpRight");
  const jaw = map.jawOpen ?? 0;
  const wide = avg(map, "eyeWideLeft", "eyeWideRight");
  const stretch = avg(map, "mouthStretchLeft", "mouthStretchRight");

  // 每类先算 0..1 的动作单元证据强度；系数来自 FACS 的常见组合，
  // 没做人群校准，所以下游只当弱线索。
  const raw = {
    happiness: 0.9 * smile + 0.2 * dimple + 0.15 * squint,
    sadness: 0.55 * innerUp + 0.5 * frown + 0.15 * lowerDown,
    anger: 0.7 * browDown + 0.35 * press + 0.25 * sneer + 0.15 * upperUp,
    surprise: 0.5 * jaw + 0.3 * wide + 0.35 * browUp,
    fear: 0.4 * wide + 0.35 * innerUp + 0.25 * stretch + 0.2 * jaw,
    disgust: 0.6 * sneer + 0.45 * upperUp + 0.15 * press,
    contempt: 0.8 * Math.abs(smileLeft - smileRight) + 0.1 * dimple,
  };
  // 静息脸不是“七类都很低、概率全零”，要有明确的中性先验。
  const peak = Math.max(...Object.values(raw));
  raw.neutral = clamp01(1 - 1.7 * peak);

  // 温度越低越果断；0.16 让 0.5 以上的证据能压过中性先验，
  // 又不会把 0.1 的噪声放大成 90%。
  const temperature = 0.16;
  const exps = {};
  let total = 0;
  for (const [label, score] of Object.entries(raw)) {
    const value = Math.exp(clamp01(score) / temperature);
    exps[label] = value;
    total += value;
  }
  return EMOTION_LABEL_IDS
    .map((label_id) => ({ label_id, score: exps[label_id] / total }))
    .sort((a, b) => b.score - a.score);
}

/**
 * 连续帧的节流 + EMA。模型结果上限 4 Hz；同一 2 秒窗口内标签抖动明显时，
 * 分数会先被平滑掉，不会一帧一个标签刷进对话。
 *
 * `classifier` 可注入：默认是规则版（blendshape → 八类），传入真实模型分类器
 * （见 emotion-model.js 的 createOnnxClassifier）即可整体替换，事件字段不变。
 * 注意：本文件必须保持"只依赖 signals.js"，因为它会被拼进 classic worker。
 */
function createEmotionTracker({
  intervalMs = 250,
  smooth = 0.35,
  minScore = 0.4,
  classifier = null,
} = {}) {
  const active = classifier ?? {
    modelVersion: EMOTION_MODEL_VERSION,
    labelVersion: "blendshape-au",
    labelIds: EMOTION_LABEL_IDS,
    predict: ({ blendshapes }) => scoreEmotions(blendshapes),
  };
  const labelIds = active.labelIds ?? EMOTION_LABEL_IDS;

  let smoothed = null;
  let lastEmit = -Infinity;

  function reset() {
    smoothed = null;
    lastEmit = -Infinity;
  }

  /**
   * @param {any} faceBlendshapes MediaPipe 的 Classifications[]
   * @param {number} t_ms
   * @param {string} quality
   * @param {{source?:any, box?:object}} [extras] 真实模型需要原图与脸框
   * @returns {{t_ms:number, labels:{label_id:string, score:number}[], model_version:string, label_version?:string}|null}
   */
  function update(faceBlendshapes, t_ms, quality = "good", extras = {}) {
    if (quality !== "good") return null;
    if (!(t_ms - lastEmit >= intervalMs)) return null;
    const scores = active.predict({ blendshapes: faceBlendshapes, t_ms, quality, ...extras });
    if (!Array.isArray(scores) || scores.length === 0) return null;

    const byId = new Map(scores.map((item) => [item.label_id, item.score]));
    smoothed = smoothed === null
      ? Object.fromEntries(byId)
      : Object.fromEntries(Array.from(byId, ([id, score]) => [
        id,
        smooth * (smoothed[id] ?? score) + (1 - smooth) * score,
      ]));

    // 顺序以分类器声明的标签表为准，确保与训练侧 label_order 一致
    const sorted = labelIds
      .filter((id) => smoothed[id] !== undefined)
      .map((label_id) => ({ label_id, score: smoothed[label_id] }))
      .sort((a, b) => b.score - a.score);
    if (sorted.length === 0) return null;

    const top = sorted[0];
    // 非中性标签低于阈值时宁可不发，面板显示"没有明确表情"，
    // 而不是编一个标签；这条对规则版与真实模型同样适用。
    if (top.label_id !== "neutral" && top.score < minScore) return null;
    lastEmit = t_ms;
    return {
      t_ms,
      labels: sorted.filter((item) => item.score >= 0.05).slice(0, 3),
      model_version: active.modelVersion,
      // 只用于本地校验与调试展示；契约的 model_result 没有这个字段
      label_version: active.labelVersion ?? undefined,
    };
  }

  return { update, reset, classifier: active };
}

/**
 * 主线程与 Worker 共用的流水线：一帧原始结果 → 零或一条观察值。
 *
 * 抽出来的原因：docs/demo-development-baseline.md §1.1 要求视觉检测在 Web Worker 里做，
 * 而 docs/weekend-modules.md §5 的回调形态与线程无关。两条路径必须产出**完全相同**的事件，
 * 所以判定逻辑只留这一份。
 */



function createPipeline(options = {}) {
  const tracker = createSignalTracker({ thresholds: options.thresholds });
  // M2：加载期校准——复用同一条流水线采样，不额外加载模型
  const calibration =
    options.calibrateMs > 0
      ? createCalibration({ durationMs: options.calibrateMs, thresholds: options.thresholds })
      : null;
  let calibrationReported = false;

  return {
    /**
     * @param {{t_ms:number, landmarks:object[]|null, blendshapes:object[]|null, brightness:number|null}} frame
     * @returns {{t_ms:number,event:string,quality:string,confidence:number}|null}
     */
    feed(frame) {
      const observation = tracker.push(frame);
      const snapshot = tracker.debug();

      if (calibration && !calibrationReported) {
        calibration.add({
          t_ms: frame.t_ms,
          face: snapshot.face,
          faceRatio: snapshot.faceRatio,
          brightness: snapshot.brightness,
          yaw: snapshot.yaw,
          centerX: snapshot.centerX,
          gazeX: snapshot.gazeX,
        });
        if (calibration.done()) {
          calibrationReported = true;
          options.onCalibration?.(calibration.result());
        }
      }

      if (observation && options.onObservation) options.onObservation(observation);
      // M4：每帧都回调判据快照（与是否发事件无关），供调试面板展示依据
      if (options.onDebug) options.onDebug(snapshot, observation);
      return observation;
    },

    /** 提前结束校准（例如用户提前关闭摄像头） */
    finishCalibration() {
      if (calibration && !calibrationReported) {
        calibrationReported = true;
        options.onCalibration?.(calibration.result());
      }
    },

    /** 最近一帧的判据快照 */
    debug() {
      return tracker.debug();
    },

    /** 扩类分类器结果；label 与 model_version 的约束见 contracts/events.v1.json */
    pushModelResult(payload) {
      const observation = tracker.pushModelResult(payload);
      if (options.onObservation) options.onObservation(observation);
      return observation;
    },

    reset() {
      tracker.reset();
    },

    get state() {
      return tracker.state;
    },
  };
}

/**
 * classic worker 的主体（被 tools/build_worker.mjs 拼到 signals.js + pipeline.js 之后）。
 *
 * 为什么必须是 classic worker：
 *   MediaPipe 的 FilesetResolver 用 self.importScripts() 载 wasm 胶水代码；
 *   module worker 里没有 importScripts、classic worker 里不能用动态 import，
 *   所以两边合起来的解只有「classic worker + 静态拼接」。
 *
 * 本文件不是模块，不要写 import / export。
 */

/* global self, createPipeline, OffscreenCanvas */

var visionLandmarker = null;
var visionPipeline = null;
var visionEmotion = null;
var visionProbe = null;
var visionProbeCtx = null;
var visionConfig = null;

function visionEstimateBrightness(source) {
  try {
    if (!visionProbeCtx) return null;
    visionProbeCtx.drawImage(source, 0, 0, visionProbe.width, visionProbe.height);
    var data = visionProbeCtx.getImageData(0, 0, visionProbe.width, visionProbe.height).data;
    var total = 0;
    for (var i = 0; i < data.length; i += 4) {
      total += 0.2126 * data[i] + 0.7152 * data[i + 1] + 0.0722 * data[i + 2];
    }
    return total / (data.length / 4);
  } catch (e) {
    return null;
  }
}

function visionStage(name, from, t0) {
  var now = performance.now();
  self.postMessage({
    type: "stage",
    name: name,
    ms: Math.round(now - from),
    totalMs: Math.round(now - t0),
  });
}

/** 先试本地 vendor，再退回 CDN。importScripts 是同步的，失败用 try/catch 切。 */
function visionLoadUmd(config, t0) {
  var local = config.umdUrlLocal || "models/vendor/vision_bundle.js";
  try {
    self.importScripts(local);
  } catch (e1) {
    if (config.umdUrlRemote) self.importScripts(config.umdUrlRemote);
    else throw e1;
  }
  if (!self.Vision) throw new Error("vision_bundle.js 加载后没有暴露 Vision 全局对象");
  visionStage("umd(importScripts)", t0, t0);
}

async function visionInit(config) {
  visionConfig = config;
  var t0 = performance.now();

  visionProbe = new OffscreenCanvas(config.probeSize || 32, config.probeSize || 32);
  visionProbeCtx = visionProbe.getContext("2d", { willReadFrequently: true });

  var t = performance.now();
  visionPipeline = createPipeline({
    thresholds: config.thresholds,
    calibrateMs: config.calibrateMs || 0,
    onCalibration: function (result) {
      self.postMessage({ type: "calibration", result: result });
    },
    onObservation: function (observation) {
      self.postMessage({ type: "observation", observation: observation });
    },
  });
  // 表情规则分类和主线程共用 emotion.js（已拼进本脚本）；真权重接入后换这里即可。
  visionEmotion = config.emotion === false ? null : createEmotionTracker({
    intervalMs: config.emotionIntervalMs,
    minScore: config.emotionMinScore,
  });
  visionStage("pipeline", t, t0);

  t = performance.now();
  visionLoadUmd(config, t0);
  visionStage("umd", t, t0);

  t = performance.now();
  var fileset = await self.Vision.FilesetResolver.forVisionTasks(config.wasmRoot);
  visionStage("fileset", t, t0);

  t = performance.now();
  visionLandmarker = await self.Vision.FaceLandmarker.createFromOptions(fileset, {
    baseOptions: { modelAssetPath: config.modelUrl, delegate: config.delegate },
    runningMode: "VIDEO",
    numFaces: config.numFaces || 1,
    outputFaceBlendshapes: true,
    outputFacialTransformationMatrixes: true,
    minFaceDetectionConfidence: 0.5,
    minFacePresenceConfidence: 0.5,
    minTrackingConfidence: 0.5,
  });
  visionStage("createFromOptions(wasm编译+模型)", t, t0);

  self.postMessage({ type: "ready", totalMs: Math.round(performance.now() - t0) });
}

self.onmessage = async function (event) {
  var message = event.data;
  if (!message || typeof message !== "object") return;

  if (message.type === "init") {
    try {
      await visionInit(message.config);
    } catch (error) {
      self.postMessage({
        type: "error",
        message: String(error && error.message ? error.message : error),
      });
    }
    return;
  }

  if (message.type === "close") {
    try {
      if (visionLandmarker && visionLandmarker.close) visionLandmarker.close();
    } catch (e) {
      /* 忽略 */
    }
    visionLandmarker = null;
    self.close();
    return;
  }

  if (message.type === "frame") {
    var bitmap = message.bitmap;
    var tMs = message.t_ms;
    if (!visionLandmarker || !visionPipeline) {
      if (bitmap && bitmap.close) bitmap.close();
      self.postMessage({ type: "tick", t_ms: tMs });
      return;
    }
    try {
      var result = visionLandmarker.detectForVideo(bitmap, tMs);
      var face = result && result.faceLandmarks && result.faceLandmarks[0] ? result.faceLandmarks[0] : null;
      var frame = {
        t_ms: tMs,
        landmarks: face,
        blendshapes: result ? result.faceBlendshapes : null,
        brightness: face ? visionEstimateBrightness(bitmap) : null,
      };
      visionPipeline.feed(frame);
      if (visionEmotion && frame.blendshapes) {
        var snapshot = visionPipeline.debug();
        var model = visionEmotion.update(frame.blendshapes, tMs, snapshot.quality);
        if (model) visionPipeline.pushModelResult({
          t_ms: model.t_ms,
          labels: model.labels,
          model_version: model.model_version,
          quality: snapshot.quality,
        });
      }
      // M4：页面开了调试面板时才回传判据快照
      if (visionConfig && visionConfig.debug) {
        self.postMessage({ type: "debug", debug: visionPipeline.debug() });
      }
    } catch (error2) {
      self.postMessage({
        type: "error",
        message: String(error2 && error2.message ? error2.message : error2),
      });
    } finally {
      if (bitmap && bitmap.close) bitmap.close();
      self.postMessage({ type: "tick", t_ms: tMs });
    }
  }
};
