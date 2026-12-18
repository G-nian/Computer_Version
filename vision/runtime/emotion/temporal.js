// 仅对默认规则打分。参数是工程初值，不是心理学诊断阈值。
// 每个模板要求主动作和另一组动作共同偏离静息值，避免单独张嘴/眨眼触发增强。
function actionPairs(m) {
  const pair = key => ((m[key + "Left"] ?? 0) + (m[key + "Right"] ?? 0)) / 2;
  const inner = m.browInnerUp ?? 0;
  const wide = pair("eyeWide");
  return {
    happiness: [pair("mouthSmile"), Math.max(pair("cheekSquint"), pair("eyeBlink") < 0.3 ? pair("eyeSquint") : 0)],
    sadness: [pair("mouthFrown"), Math.max(inner, pair("browDown"))],
    anger: [pair("browDown"), pair("mouthPress")],
    surprise: [pair("browOuterUp"), wide],
    fear: [wide, pair("mouthStretch")],
    disgust: [pair("noseSneer"), pair("mouthUpperUp")],
  };
}

export function createTemporalEvidence(baseline) {
  let reference;
  const history = [];
  const states = new Map();
  function reset() {
    history.length = 0;
    states.clear();
  }
  function calibrate(b) {
    reset();
    reference = b?.values ? actionPairs(b.values) : null;
  }
  calibrate(baseline);

  function update(map, t, speaking = false, lk = null) {
    const last = history.at(-1);
    const discontinuity = !!last && (t <= last.t || t - last.t > 450);
    if (discontinuity) reset();
    while (history.length && t - history[0].t > 20000) history.shift();
    const pairs = actionPairs(map);
    // Optional synchronized displacement / outer eye distance, positive upward.
    if (lk && lk.t_ms === t && [lk.mouth, lk.cheek].every(Number.isFinite)) {
      const w = lk.mode === "fusion" ? 0.35 : lk.mode === "flow" ? 1 : 0;
      pairs.happiness = [lk.mouth, lk.cheek].map((x, i) =>
        (1 - w) * pairs.happiness[i] + w * Math.max(0, Math.min(1, 5 * x)));
    }
    const evidence = {};
    const completed = [];
    // 未校准时取历史低分位，排除最近 200ms。事件期间冻结参考值。
    const past = reference ? [] : history.filter(x => t - x.t >= 200);
    for (const [id, values] of Object.entries(pairs)) {
      let s = states.get(id);
      // 短片可能从动作中段开始，冷启动使用保守参考，仍要求连续协同。
      const base = s?.base ?? reference?.[id] ?? values.map((_, i) => {
        const sorted = past.map(x => x.pairs[id][i]).sort((a,b) => a-b);
        return Math.min(0.10, sorted[Math.floor(sorted.length * 0.2)] ?? 0.08);
      });
      const a = values[0] - base[0], b = values[1] - base[1];
      if (speaking && id !== "surprise") {
        states.delete(id);
        continue;
      }
      if (!s) {
        if (a < 0.08) continue;
        s = { base, start: t, peak: a, peakAt: t, points: [], confirmed: false };
        states.set(id, s);
      }
      if (a < 0.04) {
        if (s.confirmed) completed.push({ label_id: id, start_ms: s.start, peak_ms: s.peakAt,
          peak: s.peak, end_ms: t, duration_ms: t - s.start, area: s.area, overlap_ms: s.overlap });
        states.delete(id);
        continue;
      }
      if (a > s.peak) { s.peak = a; s.peakAt = t; }
      const points = s.points;
      if (b >= 0.025 && s.secondaryAt == null) s.secondaryAt = t;
      const previous = points.at(-1);
      s.overlap = (s.overlap ?? 0) + (previous?.joint && b >= 0.025 && a >= 0.08 ? t - previous.t : 0);
      s.area = previous ? s.area + (previous.a + a) * (t - previous.t) / 2000 : 0;
      points.push({ t, a, joint: b >= 0.025 && a >= 0.08 });
      while (t - points[0].t > 2000) points.shift();
      let area = 0, overlap = 0;
      for (let i = 1; i < points.length; i++) {
        const p = points[i-1], q = points[i];
        const dt = q.t - p.t;
        area += (p.a + q.a) * dt / 2000;
        if (p.joint && q.joint) overlap += dt;
      }
      const recent = previous;
      const velocity = !recent || t <= recent.t ? 0 : 1000 * (a - recent.a) / (t - recent.t);
      if (points.length >= 3 && overlap >= 120 && area >= 0.025 && a >= 0.10 && b >= 0.025) {
        s.confirmed = true;
        s.lastJoint = t;
      }
      const fading = a < s.peak * 0.75;
      const phase = fading ? "offset" : t - s.start < 120 || velocity > 0.15 && a > points.at(-2)?.a
        ? "onset" : "apex";
      const hold = s.confirmed ? Math.max(0, 1 - (t - s.lastJoint) / 350) : 0;
      const boost = hold * Math.min(0.36, 0.24 + area * 1.5 + Math.min(a,b) * 0.7)
        * (fading ? a / s.peak : 1);
      evidence[id] = { phase, start_ms: s.start, peak: s.peak, peak_ms: s.peakAt,
        lag_ms: s.secondaryAt == null ? null : s.secondaryAt - s.start,
        duration_ms: t - s.start, velocity, area, overlap_ms: overlap, boost };
    }
    history.push({ t, pairs });
    return { evidence, completed, discontinuity };
  }
  return { reset, calibrate, update };
}
