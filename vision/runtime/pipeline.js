/**
 * 主线程与 Worker 共用的流水线：一帧原始结果 → 零或一条观察值。
 *
 * 抽出来的原因：docs/demo-development-baseline.md §1.1 要求视觉检测在 Web Worker 里做，
 * 而 docs/weekend-modules.md §5 的回调形态与线程无关。两条路径必须产出**完全相同**的事件，
 * 所以判定逻辑只留这一份。
 *
 * 这里还负责"加载期校准"的生命周期：
 *   采样 1.5 s → 产出 52 维个人基线 → 之后持续检测条件漂移（光照/姿态/取景），
 *   漂移持续若干帧就自动重采一次基线（只留内存，不落库）。
 */

import { createSignalTracker, blendshapeMap } from "./signals.js";
import { createCalibration, isDrifted } from "./calibrate.js";

export function createPipeline(options = {}) {
  const tracker = createSignalTracker({ thresholds: options.thresholds });

  // M2：加载期校准——复用同一条流水线采样，不额外加载模型
  const calibrationOptions = { durationMs: options.calibrateMs, thresholds: options.thresholds };
  let calibration = options.calibrateMs > 0 ? createCalibration(calibrationOptions) : null;
  let calibrationReported = false;
  let calibrationSummary = null;
  let driftStreak = 0;
  const driftFrames = Math.max(1, options.driftFrames ?? 5);

  function driftSample(snapshot) {
    return {
      brightness: snapshot.brightness,
      yawSigned: snapshot.yawSigned,
      faceRatio: snapshot.faceRatio,
    };
  }

  /** 漂移持续 driftFrames 帧 → 重新采一次基线（旧基线先留用，新基线到了再替换） */
  function checkDrift(snapshot) {
    if (!calibration || !calibrationReported || !calibrationSummary) return;
    const drift = isDrifted(driftSample(snapshot), calibrationSummary, options.driftThresholds);
    driftStreak = drift.stale ? driftStreak + 1 : 0;
    if (driftStreak < driftFrames) return;
    driftStreak = 0;
    calibration = createCalibration(calibrationOptions);
    calibrationReported = false;
    calibrationSummary = null;
    options.onCalibrationStale?.(drift.reasons);
  }

  return {
    /**
     * @param {{t_ms:number, landmarks:object[]|null, blendshapes:object[]|null, brightness:number|null}} frame
     * @returns {{t_ms:number,event:string,quality:string,confidence:number}|null}
     */
    feed(frame) {
      // 校准窗口内不对外发事件：此时还没有个人基线，"没动"也可能被判成转头
      const calibrating = Boolean(calibration && !calibrationReported);
      const observation = tracker.push(frame);
      const snapshot = tracker.debug();

      if (calibration && !calibrationReported) {
        calibration.add({
          t_ms: frame.t_ms,
          face: snapshot.face,
          quality: snapshot.quality,
          faceRatio: snapshot.faceRatio,
          brightness: snapshot.brightness,
          yaw: snapshot.yawSigned ?? snapshot.yaw,
          centerX: snapshot.centerX,
          gazeX: snapshot.gazeX,
          // 52 维原值：基线靠它才存在（没有 blendshape 时退化为只做画质校准）
          values: frame.blendshapes ? blendshapeMap(frame.blendshapes) : null,
        });
        if (calibration.done()) {
          calibrationReported = true;
          calibrationSummary = calibration.result();
          // 校准结束：先清掉校准期间的内部状态（否则"校准中已经在转头"会残留），
          // 再应用个人偏航基线。正脸不等于 0 度，这是每个人的差异。
          tracker.reset();
          tracker.setYawBaseline(
            calibrationSummary?.yawBaseline?.signed ??
            calibrationSummary?.baseline?.yaw?.signed ??
            0
          );
          options.onCalibration?.(calibrationSummary);
        }
      } else if (calibration) {
        checkDrift(snapshot);
      }

      if (calibrating) {
        // 判据照常回传（页面要显示"校准中"），但不发事件
        if (options.onDebug) options.onDebug(snapshot, null);
        return null;
      }
      if (observation && options.onObservation) options.onObservation(observation);
      // M4：每帧都回调判据快照（与是否发事件无关），供调试面板展示依据
      if (options.onDebug) options.onDebug(snapshot, observation);
      return observation;
    },

    /** 扩类/表情结果：label 与 model_version 的约束见 contracts/events.v1.json */
    pushModelResult(payload) {
      // 校准还没结束就拿到了表情标签：此时还没有个人基线，先不对外发，
      // 否则开局会先冒一条 model_result（neutral），看着像"系统自己判断了情绪"
      if (calibration && !calibrationReported) return null;
      const observation = tracker.pushModelResult(payload);
      if (options.onObservation) options.onObservation(observation);
      return observation;
    },

    /** 提前结束校准（例如用户提前关闭摄像头） */
    finishCalibration() {
      if (calibration && !calibrationReported) {
        calibrationReported = true;
        calibrationSummary = calibration.result();
        tracker.reset();
        tracker.setYawBaseline(
          calibrationSummary?.yawBaseline?.signed ??
          calibrationSummary?.baseline?.yaw?.signed ??
          0
        );
        options.onCalibration?.(calibrationSummary);
      }
    },

    /** 当前的 52 维基线（可能为 null） */
    /** 是否还在校准窗口内（此时不应发任何事件，包括 model_result） */
    get calibrating() {
      return Boolean(calibration && !calibrationReported);
    },

    get baseline() {
      return calibrationSummary?.baseline ?? null;
    },

    /** 偏航基线（只要校准期间看到过脸就有） */
    get yawBaseline() {
      return calibrationSummary?.yawBaseline ?? null;
    },

    /** 最近一帧的判据快照 */
    debug() {
      return tracker.debug();
    },

    reset() {
      tracker.reset();
    },

    get state() {
      return tracker.state;
    },
  };
}