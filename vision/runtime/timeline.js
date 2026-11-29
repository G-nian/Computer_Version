/**
 * M1：固定时间轴替身。
 *
 * 分工表要求「给陈尧武固定时间轴，可先替代摄像头」——没有摄像头时，按录制好的时间点
 * 依次把 `vision.event` 交给传输层，服务端就能验证接话时序、seq 递增与降级路径。
 *
 * 设计成纯调度器：不碰 DOM、不碰 WebSocket，`onFrame` 与定时器都可注入，便于单测。
 */

/** 载入并校验时间轴文件：t_ms 必须非负且严格递增。 */
export function loadTimeline(doc) {
  const items = Array.isArray(doc) ? doc : doc?.items;
  if (!Array.isArray(items) || items.length === 0) {
    throw new Error("时间轴为空：需要非空数组或 {items:[...]}");
  }
  let previous = -1;
  return items.map((item, index) => {
    if (!item || typeof item !== "object") throw new Error(`第 ${index + 1} 项不是对象`);
    const t = item.t_ms;
    if (!Number.isFinite(t) || t < 0) throw new Error(`第 ${index + 1} 项的 t_ms 必须是非负数`);
    if (t <= previous) throw new Error(`第 ${index + 1} 项的 t_ms 必须严格递增（${t} <= ${previous}）`);
    previous = t;
    if (typeof item.event !== "string") throw new Error(`第 ${index + 1} 项缺少 event`);
    return { ...item };
  });
}

/**
 * 按 t_ms 差值依次回调。
 *
 * @param {object[]} items 已校验的时间轴项（含 t_ms/event/quality/confidence）
 * @param {object} options
 * @param {(item:object, index:number)=>void} options.onFrame 到点时调用
 * @param {number} [options.speed] 播放倍速（2 = 两倍速，便于快速回归）
 * @param {()=>void} [options.onDone]
 * @param {(fn:Function, ms:number)=>any} [options.setTimer]
 * @param {(handle:any)=>void} [options.clearTimer]
 * @param {()=>number} [options.now]
 * @returns {{stop:()=>void, get index():number}}
 */
export function playTimeline(items, options = {}) {
  const {
    onFrame,
    speed = 1,
    onDone,
    setTimer = (fn, ms) => setTimeout(fn, ms),
    clearTimer = (handle) => clearTimeout(handle),
    now = () => 0,
  } = options;
  if (typeof onFrame !== "function") throw new Error("playTimeline: onFrame 必须是函数");
  const timeline = loadTimeline(items);
  const rate = Math.max(0.1, Number(speed) || 1);
  const handles = [];
  let cursor = 0;
  let stopped = false;
  const origin = timeline[0].t_ms;

  timeline.forEach((item, index) => {
    const delay = Math.max(0, (item.t_ms - origin) / rate);
    handles.push(
      setTimer(() => {
        if (stopped) return;
        cursor = index + 1;
        onFrame(item, index);
        if (cursor === timeline.length) {
          stopped = true;
          onDone?.();
        }
      }, delay)
    );
  });

  return {
    stop() {
      stopped = true;
      handles.forEach((handle) => clearTimer(handle));
      handles.length = 0;
    },
    get index() {
      return cursor;
    },
    get length() {
      return timeline.length;
    },
    now,
  };
}