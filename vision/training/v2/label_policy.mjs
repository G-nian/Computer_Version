/**
 * 浏览器侧镜像：12 类 -> 4 个 family，未知类降权保留。
 *
 * 与 `vision/training/v2/label_policy.py` 同一套策略，常量来自
 * `vision/training/label-policy.v1.json`，映射来自 `vision/training/labels.v2.json`。
 * 两边都由测试锁住：Python 在根 `pytest` 里跑，本文件用
 * `node --test vision/training/v2/label_policy.test.mjs` 跑。
 *
 * 这里不产出准确率；family 只是工程分组，不是心理结论。
 */
export function labelTableFrom(labelsDoc) {
  const table = {};
  for (const row of labelsDoc.labels) table[row.label_id] = row.family;
  return { table, families: labelsDoc.families.map((family) => family.id), label_version: labelsDoc.label_version };
}

export function applyLabelPolicy(labels, { policy, meta, sink = null }) {
  const forbidden = (policy.privacy?.forbidden_sinks ?? []).map((name) => String(name).toLowerCase());
  if (sink !== null && forbidden.includes(String(sink).trim().toLowerCase())) {
    throw new Error(`labels/confidence must not be written to a user fact sink: ${sink}`);
  }
  const weight = Number(policy.unknown.weight);
  const emission = policy.emission;
  const rows = [];
  const dropped = [];
  for (const item of labels ?? []) {
    const labelId = item?.label_id;
    const score = item?.score;
    if (typeof labelId !== 'string' || !labelId) { dropped.push({ label_id: labelId, reason: 'invalid_label_id' }); continue; }
    if (typeof score !== 'number' || Number.isNaN(score)) { dropped.push({ label_id: labelId, reason: 'invalid_score' }); continue; }
    const clamped = Math.min(1, Math.max(0, score));
    const known = Object.prototype.hasOwnProperty.call(meta.table, labelId);
    const effective = known ? clamped : clamped * weight;
    if (effective < emission.min_score) { dropped.push({ label_id: labelId, reason: 'below_min_score', score: clamped }); continue; }
    rows.push({ label_id: labelId, family: known ? meta.table[labelId] : policy.unknown.family,
                score: Number(effective.toFixed(4)), known, weight: known ? 1 : weight });
  }
  rows.sort((a, b) => b.score - a.score || a.label_id.localeCompare(b.label_id));
  for (const row of rows.slice(emission.max_labels)) dropped.push({ label_id: row.label_id, reason: 'beyond_max_labels' });
  rows.length = Math.min(rows.length, emission.max_labels);

  const families = Object.fromEntries([...meta.families, policy.unknown.family].map((name) => [name, 0]));
  for (const row of rows) families[row.family] = Math.min(1, Number((families[row.family] + row.score).toFixed(4)));
  const top = rows.find((row) => row.known);
  const unknownRows = rows.filter((row) => !row.known);
  return {
    schema_version: policy.schema_version,
    policy_version: policy.policy_version,
    label_version: meta.label_version,
    status: top && top.score >= emission.min_known_score ? 'ok' : 'uncertain',
    volatile: policy.privacy.volatile === true,
    ttl_ms: Number(policy.privacy.ttl_ms),
    labels: rows,
    families,
    unknown: { count: unknownRows.length, weight, max: Number(Math.max(0, ...unknownRows.map((row) => row.score / weight)).toFixed(4)) },
    dropped,
    counts: { input: (labels ?? []).length, kept: rows.length, dropped: dropped.length },
  };
}
