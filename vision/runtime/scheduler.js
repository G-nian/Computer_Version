/**
 * 分时调度：脸每帧、手势每 2–3 帧、姿态每 3–5 帧；掉帧时**先丢姿态、再丢手势**。
 *
 * 对应文档 4.1 第 3 条。当前运行时只有"脸"这一路（MediaPipe 一次给出 blendshape + 头姿 + 视线），
 * 手势与姿态分析尚未接入，所以这个模块**先把接口定下来**：
 *   - 未来接入手势/姿态分析时，把 `plan()` 的结果当作"这一帧要不要跑"的依据即可；
 *   - `degrade()` 在单帧耗时超预算时调用，按"姿态 → 手势"的顺序减负，脸永远不丢。
 *
 * 纯函数式状态机，不依赖计时器，方便单测。
 */

export const DEFAULT_SCHEDULE = Object.freeze({
  /** 脸：每帧都跑（FR1 要求 12–15 Hz，脸不能降频） */
  faceEvery: 1,
  /** 姿态：每 3 帧一次 */
  poseEvery: 3,
  /** 手势：每 2 帧一次 */
  gestureEvery: 2,
});

/** 降级顺序：0=正常，1=丢姿态，2=姿态+手势都丢 */
export const DROP_ORDER = Object.freeze(["pose", "gesture"]);

export function createFrameScheduler({ schedule = {}, maxLevel = DROP_ORDER.length } = {}) {
  const every = { ...DEFAULT_SCHEDULE, ...(schedule ?? {}) };
  let index = 0;
  let level = 0;

  function reset() {
    index = 0;
    level = 0;
  }

  /**
   * 这一帧要跑哪些分析。
   * @returns {{face:boolean, pose:boolean, gesture:boolean, level:number, index:number}}
   */
  function plan() {
    const current = index;
    index += 1;
    const pose = current % Math.max(1, every.poseEvery) === 0;
    const gesture = current % Math.max(1, every.gestureEvery) === 0;
    return {
      face: true,
      // 降级时按 DROP_ORDER 依次关掉
      pose: level >= 1 ? false : pose,
      gesture: level >= 2 ? false : gesture,
      level,
      index: current,
    };
  }

  /** 超预算：按姿态 → 手势的顺序减负（脸永远保留） */
  function degrade() {
    level = Math.min(maxLevel, level + 1);
    return level;
  }

  /** 恢复：反向逐级恢复 */
  function recover() {
    level = Math.max(0, level - 1);
    return level;
  }

  return {
    plan,
    degrade,
    recover,
    reset,
    get level() {
      return level;
    },
    /** 当前被丢掉的分析（供日志/答辩展示） */
    get dropped() {
      return DROP_ORDER.slice(0, level);
    },
  };
}