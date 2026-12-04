/**
 * 对外接口层：把"别人接进来"和"我们接出去"都收在这一处。
 *
 * 三个插槽（现在就能用，等对方交付后直接替换实现，不用改业务代码）：
 *   1. classifier  —— 表情/扩类模型（郭子毅）
 *   2. transport   —— 契约适配（陈尧武）：服务端未升版时 affect_state **不能发**
 *      （`validate_message` 会把未知 event 直接判为非法 → `session.error/INVALID_EVENT`），
 *      所以默认不发；只有显式声明服务端已支持时才发。
 *   3. analysis    —— 姿态/手势分析（未来的手势模块）
 *
 * transport 负责**组帧**：调用方给 observation，适配器补 v/type/session_id/seq
 * 并按 contractVersion 裁剪字段。这样不会出现"传了裸 observation 就发出去"的错。
 *
 * 另外提供一个门面 createVisionSystem()，页面/其他模块只依赖它，
 * 不直接依赖 startVision 的内部选项。
 */

import { startVision } from "./index.js";
import { VISION_EVENTS_V2, assertVisionFrame, createSeqCounter, toAffectStateFrame, toVisionFrame } from "./emit.js";

/** 接口版本：插槽语义变化时 +1，接入方据此判断兼容性 */
export const VISION_API_VERSION = 1;

/** 三个插槽的最小契约（文档与运行期校验共用） */
export const ADAPTER_CONTRACTS = {
  classifier: {
    required: ["modelVersion", "predict"],
    optional: ["labelVersion", "labelIds"],
    description: "predict({blendshapes, source, box, t_ms}) → [{label_id, score}]；modelVersion 会写进 model_result",
  },
  transport: {
    required: ["send"],
    optional: ["contractVersion", "serverSupportsAffectState", "sessionId", "seq"],
    description: "send(frame) 收到的是**已组好的帧**（适配器负责补 v/type/session_id/seq 并按契约裁剪）",
  },
  analysis: {
    required: ["id", "run"],
    optional: ["everyN"],
    description: "run({landmarks, matrix, t_ms}) → 事件数组；everyN 控制每隔几帧跑一次",
  },
};

function requireFields(slot, value) {
  const contract = ADAPTER_CONTRACTS[slot];
  if (!contract) throw new Error(`未知插槽：${slot}`);
  if (!value || typeof value !== "object") throw new Error(`${slot} 必须是对象`);
  for (const key of contract.required) {
    if (value[key] === undefined || value[key] === null) {
      throw new Error(`${slot} 缺少必填字段：${key}（${contract.description}）`);
    }
  }
  return value;
}

function isFrame(value) {
  return Boolean(value) && value.type === "vision.event" && Number.isInteger(value.seq);
}

/** 把 seq 参数统一成"取下一个序号"的函数；支持 number / counter / function */
function nextSeqFactory(seq) {
  if (typeof seq === "function") return seq;
  if (seq && typeof seq.next === "function") return () => seq.next();
  if (Number.isInteger(seq)) {
    let current = seq;
    return () => {
      const value = current;
      current += 1;
      return value;
    };
  }
  return null;
}

/**
 * 契约适配器：负责**组帧 + 版本裁剪 + 发布门禁**。
 *
 * @param {object} options
 * @param {number} [options.contractVersion=1] 1 只发契约声明字段；>=2 才带过程量
 * @param {Function} options.send 收到组好的 frame
 * @param {boolean} [options.serverSupportsAffectState=false] 服务端是否已支持 affect_state
 * @param {string} [options.sessionId] 组帧所需的会话 id
 * @param {number|Function|{next:Function}} [options.seq] 序号来源（number / counter / 函数）
 */
export function createTransportAdapter({
  contractVersion = 1,
  send,
  serverSupportsAffectState = false,
  sessionId = null,
  seq = null,
} = {}) {
  if (typeof send !== "function") throw new Error("transport 缺少必填字段：send");
  const version = Number(contractVersion) || 1;
  const canSendState = version >= 2 && Boolean(serverSupportsAffectState);
  const nextSeq = nextSeqFactory(seq);

  function frameOf(observation) {
    // 已经是完整帧：校验后直接发（允许调用方自己用 toVisionFrame 组帧）
    if (isFrame(observation)) {
      return assertVisionFrame(observation, {
        allowedEvents: version >= 2 ? VISION_EVENTS_V2 : undefined,
      });
    }
    // 裸 observation：适配器负责补协议头 + 按契约裁剪
    if (!sessionId || !nextSeq) {
      throw new Error(
        "transport 收到裸 observation，但未提供 sessionId/seq，无法组帧；" +
        "请传入 sessionId + seq（number/counter/函数），或自行用 toVisionFrame 组好后传入"
      );
    }
    return toVisionFrame(observation, { sessionId, seq: nextSeq() }, { contractVersion: version });
  }

  return {
    contractVersion: version,
    /** 当前是否允许发送 affect_state（供页面显示/日志用） */
    affectStateEnabled: canSendState,

    /** 行为/标签事件：裸 observation 会自动组帧；已组好的帧原样校验后转发 */
    sendObservation(observation) {
      if (!observation) return false;
      // affect_state 必须走 sendState：这里拦一道，避免误发导致服务端报错
      if (observation.event === "affect_state") return false;
      send(frameOf(observation));
      return true;
    },

    /** 12 Hz 过程量：只有"契约已升版 + 服务端已支持"才发 */
    sendState(state, context = {}) {
      if (!canSendState || !state?.affect) return false;
      const stateSessionId = context.sessionId ?? sessionId;
      const stateSeq = context.seq ?? (nextSeq ? nextSeq() : null);
      if (!stateSessionId || stateSeq === null) {
        throw new Error("transport.sendState 需要 sessionId 与 seq（可由适配器构造参数提供）");
      }
      send(toAffectStateFrame(state, { sessionId: stateSessionId, seq: stateSeq }));
      return true;
    },
  };
}

/** 姿态/手势插槽：每 everyN 帧跑一次，返回的事件由调用方合并进事件流 */
export function createAnalysisProvider({ id, run, everyN = 1 } = {}) {
  requireFields("analysis", { id, run });
  if (typeof run !== "function") throw new Error("analysis.run 必须是函数");
  return {
    kind: "analysis",
    id,
    everyN: Math.max(1, Math.floor(everyN)),
  };
}

/** 表情/扩类模型插槽的最小校验（真正的权重校验在 emotion-model.js） */
export function assertClassifier(classifier) {
  requireFields("classifier", classifier);
  if (typeof classifier.predict !== "function") throw new Error("classifier.predict 必须是函数");
  return classifier;
}

/**
 * 门面：页面或其他模块只需要这一个对象。
 *
 * @param {HTMLVideoElement} video
 * @param {{onObservation?:Function, onState?:Function, onCalibration?:Function, onError?:Function}} callbacks
 * @param {object} options 透传给 startVision（classifier / thresholds / contract 等）
 */
export function createVisionSystem(video, callbacks = {}, options = {}) {
  let stop = null;
  let running = false;
  let lastState = null;
  let lastCalibration = null;
  const listeners = new Set();

  return {
    apiVersion: VISION_API_VERSION,
    /** 能力声明：接入方据此决定走哪条路径 */
    capabilities: {
      processState: true,          // 12 Hz 过程量（regions/asym/intensity/affect/events）
      affectState: "gated",        // 到服务端需契约 v2 + 服务端已支持
      realModel: "classifier-slot", // 等郭子毅权重（且需异步改造）
      gestures: "analysis-slot",   // 等手势模块
    },

    async start(extra = {}) {
      if (running) return this;
      const merged = { ...options, ...extra };
      stop = await startVision(video, callbacks.onObservation ?? (() => {}), {
        ...merged,
        onEmotion: (state) => {
          lastState = state;
          callbacks.onState?.(state);
          for (const listener of listeners) listener(state);
        },
        onCalibration: (result) => {
          lastCalibration = result;
          callbacks.onCalibration?.(result);
        },
        onError: (message) => callbacks.onError?.(message),
      });
      running = true;
      return this;
    },

    async stop() {
      running = false;
      const current = stop;
      stop = null;
      await current?.();
    },

    get running() {
      return running;
    },
    get state() {
      return lastState;
    },
    get calibration() {
      return lastCalibration;
    },
    /** 订阅 12 Hz 过程量，返回取消函数 */
    subscribe(handler) {
      listeners.add(handler);
      return () => listeners.delete(handler);
    },
  };
}