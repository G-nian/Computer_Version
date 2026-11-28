/**
 * 主线程与 Worker 共用的流水线：一帧原始结果 → 零或一条观察值。
 *
 * 抽出来的原因：docs/demo-development-baseline.md §1.1 要求视觉检测在 Web Worker 里做，
 * 而 docs/weekend-modules.md §5 的回调形态与线程无关。两条路径必须产出**完全相同**的事件，
 * 所以判定逻辑只留这一份。
 */

import { createSignalTracker } from "./signals.js";

export function createPipeline(options = {}) {
  const tracker = createSignalTracker({ thresholds: options.thresholds });

  return {
    /**
     * @param {{t_ms:number, landmarks:object[]|null, blendshapes:object[]|null, brightness:number|null}} frame
     * @returns {{t_ms:number,event:string,quality:string,confidence:number}|null}
     */
    feed(frame) {
      const observation = tracker.push(frame);
      if (observation && options.onObservation) options.onObservation(observation);
      // M4：每帧都回调判据快照（与是否发事件无关），供调试面板展示依据
      if (options.onDebug) options.onDebug(tracker.debug(), observation);
      return observation;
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