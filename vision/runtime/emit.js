/**
 * 传输层辅助：把观察值补齐协议头与连续序号。
 *
 * 依据 docs/weekend-modules.md §5：
 *   "回调提供观察字段，传输层补协议头和连续序号。"
 * 依据 docs/weekend-wire.md §4：
 *   "上行音频与视觉在同一逻辑会话内分别递增，重连延续计数。"
 */

export const VISION_EVENTS = new Set(["mouth_motion", "head_turn", "model_result", "unavailable"]);
export const QUALITIES = new Set(["good", "low", "unavailable"]);

/** 会话内单调递增的序号；重连时由调用方保留实例继续计数。 */
export function createSeqCounter(start = 0) {
  let seq = start;
  return {
    next() {
      const value = seq;
      seq += 1;
      return value;
    },
    get value() {
      return seq;
    },
    /** 重连沿用计数，不重置为 0 */
    set(value) {
      seq = value;
    },
  };
}

/**
 * @param {{t_ms:number,event:string,quality:string,confidence:number,labels?:object[],model_version?:string,classification_status?:string}} observation
 * @param {{sessionId:string, seq:number, v?:number}} context
 */
export function toVisionFrame(observation, context) {
  const frame = {
    v: context.v ?? 1,
    type: "vision.event",
    session_id: context.sessionId,
    seq: context.seq,
    t_ms: Math.round(observation.t_ms),
    event: observation.event,
    confidence: observation.confidence,
    quality: observation.quality,
  };
  if (observation.labels !== undefined) frame.labels = observation.labels;
  if (observation.model_version !== undefined) frame.model_version = observation.model_version;
  if (observation.classification_status !== undefined) frame.classification_status = observation.classification_status;
  return assertVisionFrame(frame);
}

/**
 * 与 tools/replay_contract.py 的校验规则保持一致，提前在浏览器里报错，
 * 免得把不合规的帧发到服务端才被拒。
 */
export function assertVisionFrame(frame) {
  const fail = (msg) => {
    throw new Error(`vision.event 不合规: ${msg}`);
  };
  if (frame.v !== 1) fail("v 必须为 1");
  if (frame.type !== "vision.event") fail("type 必须为 vision.event");
  if (typeof frame.session_id !== "string" || frame.session_id.length === 0) fail("session_id 不能为空");
  if (!Number.isInteger(frame.seq) || frame.seq < 0) fail("seq 必须是非负整数");
  if (!Number.isInteger(frame.t_ms) || frame.t_ms < 0) fail("t_ms 必须是非负整数");
  if (!VISION_EVENTS.has(frame.event)) fail(`event 不在枚举内: ${frame.event}`);
  if (!QUALITIES.has(frame.quality)) fail(`quality 不在枚举内: ${frame.quality}`);
  if (!Number.isFinite(frame.confidence) || frame.confidence < 0 || frame.confidence > 1) fail("confidence 必须在 0..1");
  if (frame.classification_status !== undefined &&
      (frame.event !== "model_result" || !["ok", "unknown"].includes(frame.classification_status))) {
    fail("classification_status 仅用于 model_result，取 ok 或 unknown");
  }
  if (frame.event === "unavailable") {
    if (frame.quality !== "unavailable") fail("unavailable 事件的 quality 必须为 unavailable");
    if (frame.confidence !== 0) fail("unavailable 事件的 confidence 必须为 0");
  }
  if (frame.event === "model_result") {
    if (typeof frame.model_version !== "string" || frame.model_version.length === 0) {
      fail("model_result 必须带非空 model_version");
    }
    if (!Array.isArray(frame.labels) || frame.labels.length === 0) fail("model_result 必须带非空 labels");
    for (const item of frame.labels) {
      if (typeof item.label_id !== "string" || item.label_id.length === 0) fail("labels[].label_id 不能为空");
      if (!Number.isFinite(item.score) || item.score < 0 || item.score > 1) fail("labels[].score 必须在 0..1");
    }
  }
  return frame;
}

/** 重连时把 seq 从服务端回执或本地持久化里恢复出来。 */
export function restoreSeq(stored, frame) {
  const counter = createSeqCounter(Number.isInteger(stored) ? stored : 0);
  if (frame) assertVisionFrame(frame);
  return counter;
}