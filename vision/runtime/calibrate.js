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

export const DEFAULT_CALIBRATION = {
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

export function createCalibration(options = {}) {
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
export function summarize(samples, options = {}) {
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