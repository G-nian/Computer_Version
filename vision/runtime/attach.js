/**
 * 给页面（陈跃权）的一行接入封装：startVision → 补协议头 → 交给 send。
 *
 * 为什么需要它：`app/transport.py` 的消费规则比契约本身更严，页面很容易漏掉其中一条：
 *   - `seq` 必须严格递增（`frame["seq"] > logical.vision_seq`），重连要延续；
 *   - 只有 `quality === "good" && confidence >= 0.5 && event ∈ {mouth_motion, head_turn}`
 *     才会被算作"视觉可用"，并在之后 1.5 s 内把表情置为 attentive；
 *   - `t_ms` 要与音频同源（基线 §5.1）。
 * 这些都在这里统一处理，页面不用记。
 *
 * 用法（页面里三行）：
 *
 *   import { attachVision } from "/vision/runtime/attach.js";
 *   const vision = attachVision({ video, send, sessionId, now: () => sessionNow() });
 *   await vision.start();          // dispose 时调用 vision.dispose()
 *
 * 依赖注入 `starter` 只用于测试（默认就是 startVision）。
 */

import { startVision as defaultStarter } from "./index.js";
import { createSeqCounter, toVisionFrame } from "./emit.js";

/** transport 判定"视觉可用"的门槛，与 app/transport.py 保持一致。 */
export const TRANSPORT_GATE = { minConfidence: 0.5, quality: "good", events: ["mouth_motion", "head_turn"] };

export function attachVision({
  video,
  send,
  sessionId,
  now,
  seqStart = 0,
  options = {},
  starter = defaultStarter,
  /** 契约版本：1 只发契约声明的字段；2 才带过程量（需服务端已升版） */
  contractVersion = 1,
} = {}) {
  if (!video) throw new Error("attachVision: 需要页面已获准并播放中的 video 元素");
  if (typeof send !== "function") throw new Error("attachVision: send 必须是函数");
  if (typeof sessionId !== "string" || sessionId.length === 0) throw new Error("attachVision: sessionId 不能为空");

  const counter = createSeqCounter(seqStart);
  const sessionNow = typeof now === "function" ? now : () => performance.now();
  let stopVision = null;
  let disposed = false;
  let lastError = null;
  let lastDebug = null;
  let delivered = 0;

  const debugHook =
    typeof options.onDebug === "function"
      ? (snapshot) => {
          lastDebug = snapshot;
          options.onDebug(snapshot);
        }
      : (snapshot) => {
          lastDebug = snapshot;
        };

  async function start() {
    if (disposed) throw new Error("attachVision: 已 dispose");
    if (stopVision) return;
    stopVision = await starter(
      video,
      (observation) => {
        if (disposed) return;
        try {
          const frame = toVisionFrame(observation, { sessionId, seq: counter.next() }, { contractVersion });
          // send 返回 false 表示页面已断开：停止观察，等重连后由页面重新 attach
          const ok = send(frame);
          if (ok === false) {
            stop();
            return;
          }
          delivered += 1;
        } catch (error) {
          // 单帧不合规不该让整条链路崩掉，记下来交给调试面板
          lastError = error;
        }
      },
      { now: sessionNow, ...options, onDebug: debugHook }
    );
  }

  function stop() {
    if (stopVision) {
      try {
        stopVision();
      } finally {
        stopVision = null;
      }
    }
  }

  function dispose() {
    disposed = true;
    stop();
  }

  return {
    start,
    stop,
    dispose,
    /** 重连时把序号恢复到上次的值（基线要求延续计数） */
    restore(nextSeq) {
      counter.set(nextSeq);
    },
    get seq() {
      return counter.value;
    },
    get delivered() {
      return delivered;
    },
    get lastError() {
      return lastError;
    },
    /** M4：最近一帧的判据快照（面/嘴/头/质量/reasons），调试面板直接读 */
    get lastDebug() {
      return lastDebug;
    },
    gate: TRANSPORT_GATE,
  };
}

/**
 * 按 transport 的规则判断一条观察值是否会被算作"视觉可用"。
 * 页面的调试面板可以直接用它显示"这条算不算数"。
 */
export function countsAsUsable(observation) {
  return (
    observation?.quality === TRANSPORT_GATE.quality &&
    typeof observation.confidence === "number" &&
    observation.confidence >= TRANSPORT_GATE.minConfidence &&
    TRANSPORT_GATE.events.includes(observation.event)
  );
}