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

    // 正常情况（level 0）：每帧全跑。
    // 原因是文档同时要求「姿态每 3–5 帧」和「事件 P95 ≤300 ms」——
    // 按 3 帧节奏转头要两帧才触发，延迟会超 300 ms，所以只在降级时才抽帧。
    if (level === 0) {
      return { face: true, pose: true, gesture: true, level, index: current };
    }
    if (level === 1) {
      // 一级降级：优先丢姿态 → 姿态改为每 3 帧
      const pose = current % Math.max(1, every.poseEvery) === 0;
      return { face: true, pose, gesture: true, level, index: current };
    }
    // 二级：姿态和手势都丢，只剩脸（脸永远不丢）
    return { face: true, pose: false, gesture: false, level, index: current };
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

/**
 * 预算调节器：根据每帧耗时决定是否降级。
 *
 * 为什么需要它：文档同时要求「姿态每 3–5 帧」与「事件 P95 ≤300 ms」。
 * 按 3 帧节奏，转头要连续 2 帧才触发，延迟会超过 300 ms。
 * 所以正常情况**每帧都跑**（保延迟），只有在持续超预算时才按 DROP_ORDER 减负：
 * 先丢姿态（降到每 3 帧），再丢手势，脸永远不丢。
 */
export function createBudgetGovernor({ budgetMs = 90, degradeAfter = 6, recoverAfter = 30 } = {}) {
  let level = 0;
  let slowStreak = 0;
  let fastStreak = 0;

  return {
    /** 喂一帧的耗时（毫秒），返回当前降级级别 0..2 */
    sample(elapsedMs) {
      if (elapsedMs > budgetMs) {
        slowStreak += 1;
        fastStreak = 0;
        if (slowStreak >= degradeAfter) {
          level = Math.min(DROP_ORDER.length, level + 1);
          slowStreak = 0;
        }
      } else if (elapsedMs < budgetMs * 0.6) {
        fastStreak += 1;
        slowStreak = 0;
        if (fastStreak >= recoverAfter) {
          level = Math.max(0, level - 1);
          fastStreak = 0;
        }
      } else {
        slowStreak = 0;
        fastStreak = 0;
      }
      return level;
    },
    get level() {
      return level;
    },
    get dropped() {
      return DROP_ORDER.slice(0, level);
    },
    reset() {
      level = 0;
      slowStreak = 0;
      fastStreak = 0;
    },
  };
}
