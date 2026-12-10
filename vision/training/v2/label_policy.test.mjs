import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { applyLabelPolicy, labelTableFrom } from './label_policy.mjs';

const training = fileURLToPath(new URL('..', import.meta.url));
const policy = JSON.parse(readFileSync(`${training}label-policy.v1.json`, 'utf8'));
const meta = labelTableFrom(JSON.parse(readFileSync(`${training}labels.v2.json`, 'utf8')));
const fixture = JSON.parse(readFileSync(new URL('./fixtures/labels-v2-replay.json', import.meta.url), 'utf8'));

test('12 个已知类映射到稳定 family', () => {
  assert.deepEqual(meta.families.sort(), ['orienting', 'positive', 'resting', 'tension']);
  assert.equal(Object.keys(meta.table).length, 12);
  assert.equal(meta.table.happiness, 'positive');
  assert.equal(meta.table.frustration, 'tension');
});

test('未知类降权保留，且不挤掉已知类', () => {
  const result = applyLabelPolicy([{ label_id: 'happiness', score: 0.55 }, { label_id: 'excitement', score: 0.61 }], { policy, meta });
  assert.deepEqual(result.labels.map((row) => row.label_id), ['happiness', 'excitement']);
  assert.equal(result.labels[1].family, 'unknown');
  assert.equal(result.labels[1].score, 0.305);
  assert.equal(result.status, 'ok');
});

test('只有未知类时仍有输出（不是整轮无视觉）', () => {
  const result = applyLabelPolicy([{ label_id: 'excitement', score: 0.78 }], { policy, meta });
  assert.equal(result.labels.length, 1);
  assert.equal(result.status, 'uncertain');
  assert.equal(result.families.unknown, 0.39);
});

test('空输入合法，写入事实库被拒绝', () => {
  const empty = applyLabelPolicy([], { policy, meta });
  assert.deepEqual(empty.labels, []);
  assert.equal(empty.volatile, true);
  assert.throws(() => applyLabelPolicy([{ label_id: 'anger', score: 0.9 }], { policy, meta, sink: 'memory' }), /user fact sink/);
});

test('回放样例与 Python 侧结论一致', () => {
  for (const item of fixture.cases) {
    const result = applyLabelPolicy(item.labels, { policy, meta });
    const expect = item.expect;
    if ('status' in expect) assert.equal(result.status, expect.status, item.case_id);
    if ('min_labels' in expect) assert.ok(result.labels.length >= expect.min_labels, item.case_id);
    if ('family' in expect) assert.equal(result.labels[0]?.family ?? null, expect.family, item.case_id);
    if ('unknown_kept' in expect) assert.equal(result.labels.some((row) => !row.known), expect.unknown_kept, item.case_id);
  }
});
