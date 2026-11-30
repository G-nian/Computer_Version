/**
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
export const MOUTH_KEYS = [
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

export const BROW_KEYS = ["browInnerUp", "browDownLeft", "browDownRight"];
export const EYE_KEYS = ["eyeBlinkLeft", "eyeBlinkRight", "eyeWideLeft", "eyeWideRight"];

/** 关键点索引（MediaPipe 478 点模型）。 */
export const LM = {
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

export const DEFAULT_THRESHOLDS = {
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
};

/** Categories[] → {name: score}；缺失值按 0 处理。 */
export function blendshapeMap(faceBlendshapes) {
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

export function sumScores(map, keys) {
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
export function mouthActivity(map) {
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
export function mouthClosed(map) {
  return clamp01((map.mouthClose ?? 0) + (map.mouthPressLeft ?? 0) * 0.5 + (map.mouthPressRight ?? 0) * 0.5);
}

/** 眨眼/瞪眼等眼部证据，用于"看回屏幕"这类代理信号，不单独发事件。 */
export function eyeActivity(map) {
  return clamp01((map.eyeBlinkLeft ?? 0) + (map.eyeBlinkRight ?? 0) + (map.eyeWideLeft ?? 0) * 0.5 + (map.eyeWideRight ?? 0) * 0.5);
}

export function browActivity(map) {
  return clamp01((map.browInnerUp ?? 0) + (map.browDownLeft ?? 0) * 0.5 + (map.browDownRight ?? 0) * 0.5);
}

function pick(landmarks, index) {
  const point = landmarks?.[index];
  if (!point || !Number.isFinite(point.x) || !Number.isFinite(point.y)) return null;
  return point;
}

/** 人脸外接框（归一化坐标）。点不足时返回 null。 */
export function faceBox(landmarks) {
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
export function headPose(landmarks) {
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
export function eyeGaze(landmarks) {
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
export function assessQuality({ landmarks, brightness = null, thresholds = DEFAULT_THRESHOLDS }) {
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
export function createSignalTracker(options = {}) {
  const thresholds = { ...DEFAULT_THRESHOLDS, ...(options.thresholds ?? {}) };
  let smoothedMouth = 0;
  let mouthActive = false;
  let mouthAbove = 0;
  let headTurned = false;
  let lastFaceMs = -Infinity;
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
    };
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
      if (!unavailableSent && gap >= thresholds.faceGraceMs && t - lastEmit.unavailable >= thresholds.cooldownMs) {
        unavailableSent = true;
        lastEmit.unavailable = t;
        return { t_ms: t, event: "unavailable", quality: "unavailable", confidence: 0 };
      }
      return null;
    }

    lastFaceMs = t;
    unavailableSent = false;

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

    // 嘴部：消抖用「原始值连续 N 帧超阈」判定，避免单帧尖峰被 EMA 拖长而误触发；
    // 释放用 EMA 回落 + 原始值同时低，避免在阈值附近抖动。
    if (!mouthActive) {
      if (raw >= thresholds.mouthOn) {
        mouthAbove += 1;
        if (mouthAbove >= thresholds.mouthFramesToArm) mouthActive = true;
      } else {
        mouthAbove = 0;
      }
    } else if (smoothedMouth <= thresholds.mouthOff && raw <= thresholds.mouthOff) {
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

export function clamp(value, low, high) {
  return Math.min(high, Math.max(low, value));
}

export function clamp01(value) {
  if (!Number.isFinite(value)) return 0;
  return Math.min(1, Math.max(0, value));
}

export function round3(value) {
  return Math.round(value * 1000) / 1000;
}