/**
 * 对外接口层：把"别人接进来"和"我们接出去"都收在这一处。
 *
 * 三个插槽（现在就能用，等对方交付后直接替换实现，不用改业务代码）：
 *   1. classifier  —— 表情/扩类模型（郭子毅）
 *   2. transport   —— 契约适配（陈尧武）：v1 丢弃 affect_state，v2 原样发出
 *   3. analysis    —— 姿态/手势分析（未来的手势模块）
 *
 * 另外提供一个门面 createVisionSystem()，页面/其他模块只依赖它，
 * 不直接依赖 startVision 的内部选项。
 */

import { startVision } from "./index.js";
import { toAffectStateFrame } from "./emit.js";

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
    optional: ["contractVersion"],
    description: "send(frame) 负责把一帧交给服务端；contractVersion<2 时 affect_state 会被丢弃",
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

/**
 * 契约适配器：把"我们算出来的过程量"翻译成"当前契约允许的帧"。
 * 陈尧武升版前 contractVersion=1：affect_state 直接丢弃，其余原样转交。
 * 升版后只把 contractVersion 改成 2，调用方一行不用改。
 */
export function createTransportAdapter({ contractVersion = 1, send } = {}) {
  if (typeof send !== "function") throw new Error("transport 缺少必填字段：send");
  const version = Number(contractVersion) || 1;
  return {
    contractVersion: version,
    /** 行为/标签事件：v1 与 v2 都原样转交 */
    sendObservation(observation) {
      if (!observation) return false;
      if (observation.event === "affect_state" && version < 2) return false;
      send(observation);
      return true;
    },
    /** 12 Hz 过程量：只有 v2 才转成 affect_state 帧发出去 */
    sendState(state, context) {
      if (version < 2 || !state?.affect) return false;
      send(toAffectStateFrame(state, context));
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
      affectState: "gated",        // 到服务端需契约 v2
      realModel: "classifier-slot", // 等郭子毅权重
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