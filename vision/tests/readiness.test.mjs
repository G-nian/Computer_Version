import test from "node:test";
import assert from "node:assert/strict";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { checkBundle } from "../tools/model_readiness.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const fixtures = join(here, "fixtures");
const training = join(here, "..", "training");

test("就绪体检：dry-run 夹具体检全绿，可直接推理", () => {
  const report = checkBundle(join(fixtures, "bundle-resnet"));
  assert.equal(report.ready, true, JSON.stringify(report.checks.filter((item) => !item.ok)));
  for (const name of ["manifest.json", "labels.json", "weights 文件", "结构校验", "io 名称", "推理链路（结构检查）", "归一化"]) {
    const item = report.checks.find((check) => check.name === name);
    assert.ok(item, `缺检查项 ${name}`);
    assert.equal(item.ok, true, `${name} 未通过：${item.detail}`);
  }
});

test("就绪体检：训练侧 fixture 包会明确报告还缺真实权重", () => {
  const report = checkBundle(training);
  assert.equal(report.ready, false, "fixture 包不能推理");
  const structural = report.checks.find((check) => check.name === "结构校验");
  assert.equal(structural.ok, true, "结构本身应通过");
  assert.ok(report.missing.some((item) => item.includes("真实权重")), JSON.stringify(report.missing));
});

test("就绪体检：缺 weights 文件时列出缺件，而不是崩", () => {
  const report = checkBundle(join(fixtures, "bundle-resnet", "__missing__"));
  assert.equal(report.ready, false);
  assert.equal(report.checks[0].ok, false);
  assert.match(report.checks[0].detail, /不存在/);
});