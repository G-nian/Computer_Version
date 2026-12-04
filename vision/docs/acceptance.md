# 验收附件对照（视觉侧 FR1/FR2）

日期：2026-12-04　负责人：王杰　分支：`feat/vision-emotion-model`（PR #19）

| # | 验收项 | 状态 | 证据（可直接复跑） |
| --- | --- | --- | --- |
| 1 | v2 帧通过 `tools/replay_contract.py`，或明确「服务端未启用」 | **服务端未启用**（v2 帧必被拒） | `vision/tools/make_v2_frames.mjs` + `vision/tests/test_contract_v2_gate.py`（5 项） |
| 2 | v1 帧 key 集合的契约断言 | ✅ | `vision/tests/emit-contract.test.mjs`（4 项） |
| 3 | Node 测试命令与输出 | ✅ 142 项 / 19 文件 | 命令见下；完整输出见 PR #19 第十二节（折叠块） |
| 4 | 真实 ONNX 异步方案，或明确限制 + 显式失败测试 | **明确限制 + 显式失败** | `vision/tests/onnx-dryrun.test.mjs`（六/七）、`emotion-model.test.mjs`（tracker Promise） |
| 5 | 10 分钟真实录像的回放指标 | **3/4 达标；归零项已移交** | 真实 10.2 分钟：`vision/docs/samples/metrics-real-10min.md`；P95 264 ms ✅ / 翻转 0.07 ✅ / stop 0 ✅ / 归零 10.4 s ❌ → `docs/open-issues/baseline-drift.md`（负责人待指派） |

## 1. 契约版本：明确「服务端未启用」

`contracts/events.v1.json:55` 的 `vision_event` 枚举只有
`mouth_motion / head_turn / unavailable / model_result`；`app/transport.py:145-153` 的
`parse_frame` 会调 `validate_message`，未知 event 直接 `ValueError` → `session.error/INVALID_EVENT`。

跨语言验证（`vision/tests/test_contract_v2_gate.py`）：

| 用例 | 断言 |
| --- | --- |
| `affect_state` | `validate_message` 抛 `expected one of [...]` |
| `model_result` + 空 `labels` | 抛 `model_result requires model_version and labels` |
| 两帧走 `app.transport.parse_frame` | 均抛 `ValueError` |
| `mouth_motion` + 多余字段 | 通过（字段被忽略，事件名不被忽略） |

客户端因此默认 `serverSupportsAffectState: false`：未声明服务端已支持前，`sendState()` 直接返回 false。

## 2. v1 帧 key 集合的契约断言

`vision/tests/emit-contract.test.mjs` 直接读 `contracts/events.v1.json` 生成期望集合：

- v1 帧的 key 集合 **完全等于** `common + vision.event.required + optional`
  （`v/type/session_id` + `seq/t_ms/event/confidence/quality` + `labels/model_version/classification_status`）；
- v1 帧不出现 `regions/asym/intensity/affect/events/blink/gaze/head/emission_status/label_version`，
  也不出现生命周期字段 `phase/start_ms/peak_ms/peak_value/end_ms/duration_ms`；
- v2（`contractVersion>=2`）才写入这些字段。

## 3. Node 测试：命令与输出

```powershell
# 仓库根目录
node --version    # v24.18.0
Get-ChildItem vision/tests -Filter *.test.mjs | Sort-Object Name |
  ForEach-Object { "`n$ node vision/tests/$($_.Name)"; node $_.FullName }
```

结果：**19 个文件 / 142 项通过 / 0 项失败**（此前口头提到的 129 项是加入
`scheduler / emit-contract / onnx-dryrun / report-privacy / api 重写`之前的旧数字）。
完整输出（每个用例名与耗时）贴在 PR #19 第十二节的折叠块里。

## 4. 真实 ONNX：明确限制 + 显式失败

- `onnxruntime-web` 的 `InferenceSession.run()` 返回 **Promise**；当前 tracker 与帧循环是**同步**的；
- 为防止"接上了但不生效"，`createOnnxClassifier` 检测到 Promise **立即抛错**，
  注入的任意 classifier 返回 Promise 时 `emotion.update()` 也抛错；
- 输入/输出名不再写死：`inputName/outputName` → `manifest.io.input/output` → 否则报错；
- 测试：`onnx-dryrun.test.mjs` 第六项（Promise 必失败）、第七项（缺 io 报错且可用参数覆盖）、
  `emotion-model.test.mjs`（tracker 收到 Promise 必须抛错）。

**异步改造方案（接权重前执行）**：

1. `createClassifier` 的 `predict` 允许返回 `Promise<labels>`；tracker 增加 `pending` 槽位：
   发起推理时记录 `t_ms`，异步完成后若该帧仍是最新帧则按原节流/EMA 逻辑落库；
2. 帧循环不再阻塞：`emotion.update()` 返回"本帧尚未产出标签"，过程量照常同步输出；
   标签以 4 Hz 目标节流，慢一帧不影响体验；
3. Worker 路径：`postMessage` 的 `state` 里增加 `label_pending` 标记，主线程在标签到达后补发
   `model_result`；`onStats` 增加 `classifierLatencyMs` 观测；
4. 端到端测试：用假异步运行时（`run()` 返回 Promise）验证"标签延迟到达但仍会发出且 seq 单调"。

在完成上述改造前，**服务端与页面都不应注入真实 session**（会显式报错，不会静默）。

## 5. 10 分钟回放：合成样例已跑通，真机待补测

### 5.1 合成 10 分钟（工具链验证，非真机指标）

```powershell
node vision/tools/make_long_recording.mjs --minutes 10 --out vision/recordings/synthetic-10min.jsonl
node vision/tools/replay_metrics.mjs --input vision/recordings/synthetic-10min.jsonl \
  --md vision/docs/samples/metrics-synthetic-10min.md
```

结果（7230 帧 / 599.9 s / 12 Hz，覆盖静息、说话、微笑、抬眉、眨眼、视线偏离、转头、点头、摇头）：

| 指标 | 目标 | 实测 | 判定 |
| --- | --- | --- | --- |
| 事件起止延迟 P95 | ≤300 ms | **249 ms**（P50 83 ms） | ✅ |
| 标签翻转率 | ≤1 次/2s | **0.13** | ✅ |
| 静息后强度归零 | ≤1500 ms | **83 ms** | ✅ |
| stop 之后输出 | 0 条 | **0 条** | ✅ |

事件共 538 条（含 `mouth_motion` 267 次起、`head_turn` 25 对、表情 5 类各 ~19 对、手势若干），
`truncated` 为 0。样例报告已入库：`vision/docs/samples/metrics-synthetic-10min.md`。

> 这套数字**只说明工具链在 10 分钟规模上可用**，不代表真人指标；真机指标仍需按 5.2 补测。

### 5.2 真机实测结果（2026-12-04，4150 帧 / 614.9 s / 11.2 Hz / quality 全 good）

素材：`demo.html` 导出（`vision-recording-2026-12-04-06-45-53.jsonl`，只含动作值，无画面）。

| 指标 | 目标 | 实测 | 判定 |
| --- | --- | --- | --- |
| 事件起止延迟 P95 | ≤300 ms | **264 ms**（P50 90 ms） | ✅ |
| 标签翻转率 | ≤1 次/2s | **0.07** | ✅ |
| 静息后强度归零（口径 A） | ≤1500 ms | **10396 ms**（静息地板 0.02） | ❌ 已知问题，已移交 |
| stop 之后输出 | 0 条 | **0 条** | ✅ |

事件共 910 条（gaze 92 对、blink 141 对、mouth 179 起 / 62 结束、head_turn 34/33、表情 4 类各 10 对、手势若干），
`truncated` 93 条（单次活动超过 8 s 上限自动分段）。

**归零项按口径 A（强度回落到静息地板）判定，未达标，已作为已知问题移交**

| 项 | 值 |
| --- | --- |
| 当前结果 | P95 **10396 ms**（目标 ≤1500 ms），静息地板 0.02、静息强度中位数 0.094 |
| 已做的改进 | 一次性校准基线 → 滚动静息参考（20 s p20），P95 从 31.9 s 降到 10.4 s |
| 事件侧状态 | 悬空 0 / 泄漏 0（状态机是干净的，问题仅在强度归一化口径） |
| 移交文档 | `docs/open-issues/baseline-drift.md`（现象、复现、根因、四个候选方案、验收标准） |
| 接口 | `createEmotionTracker({ restReferenceProvider })` —— 接手人实现一个函数即可替换，不改核心 |
| 负责人 | **待指派**（建议：训练/基线负责人） |

> 说明：期间曾评估"口径 B（事件状态复位）"，其在真机数据上 0 悬空 / 0 泄漏。
> 但按负责人决定，验收仍以口径 A 为准，因此该项保持 ❌；
> 复位指标保留在报告里作为参考信息（`reset.dangling/stale`）。

### 5.3 真机补测的负责人与日期

| 项 | 值 |
| --- | --- |
| 负责人 | 王杰 |
| 补测日期 | **2026-12-06** |
| 素材 | 10 分钟真实会话（`demo.html` 录制后点「导出录像 JSONL」，只含动作值无画面） |
| 复算 | `node vision/tools/replay_metrics.mjs --input vision/recordings/<file>.jsonl --md <out>.md` |
| 产出 | 事件 P95 / 翻转率 / 静息归零 / stop 后输出，与合成样例对照 |

补测完成后把 `metrics-*.md` 附到 PR #19 评论，并同步本节状态。

录制脚本与环境检查见 `vision/docs/recording-guide.md`（10 分钟脚本、导出方式、交付方式、隐私说明）。


| 项 | 值 |
| --- | --- |
| 负责人 | 王杰 |
| 补测日期 | **2026-12-06** |
| 素材 | 10 分钟真实会话录像（通过 `demo.html` 的录制按钮导出 JSONL，含 52 维原值） |
| 复算命令 | `node vision/tools/replay_metrics.mjs --input vision/recordings/<file>.jsonl --md <out>.md` |
| 产出 | 事件 P95、翻转率、静息归零、stop 后输出 四项，与合成样例对照 |
| 现状 | 合成样例（`vision/tests/fixtures/replay-demo.jsonl`）：P95 249 ms、翻转 0.25 次/2s、归零 83 ms、stop 后 0 条——**仅代表工具可用，不代表真机指标** |

补测完成后把 `metrics-*.md` 附到 PR #19 评论，并同步本节状态。