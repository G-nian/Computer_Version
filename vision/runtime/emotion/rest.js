/**
 * 滚动静息参考：从最近一段时间的区域峰值里取低分位，作为"这个人此刻的静息水平"。
 *
 * 为什么需要：一次性校准基线会在长会话里漂移（光照、坐姿、疲劳都会让静息 blendshape 变化）。
 * 实测 10 分钟数据里，校准 1.2 s 得到的基线让后期静息强度仍停在 0.09 左右，
 * 导致"静息归零"指标失真（P95 31.9 s）。
 *
 * 用低分位（默认 p20）而不是均值：均值会被微笑/说话片段抬高。
 */

/**
 * @param {{t:number, regions:Record<string,{mean:number,peak:number}>}[]} history 就地维护的历史
 * @param {{windowMs?:number, quantile?:number, now?:number}} [options]
 * @returns {Record<string,{peak:number}>|null}
 */
export function rollingRestReference(history, { windowMs = 20000, quantile = 0.2, now = null } = {}) {
  if (!Array.isArray(history) || history.length === 0) return null;
  const cutoff = (now ?? history[history.length - 1].t) - windowMs;
  // 就地裁剪，避免数组无限增长
  while (history.length && history[0].t < cutoff) history.shift();
  if (history.length < 5) return null;

  const names = Object.keys(history[history.length - 1].regions ?? {});
  const reference = {};
  for (const name of names) {
    const values = history
      .map((item) => item.regions?.[name]?.peak)
      .filter((value) => Number.isFinite(value))
      .sort((a, b) => a - b);
    if (!values.length) continue;
    const index = Math.min(values.length - 1, Math.max(0, Math.floor((values.length - 1) * quantile)));
    reference[name] = { peak: values[index], mean: values[index] };
  }
  return Object.keys(reference).length ? reference : null;
}
