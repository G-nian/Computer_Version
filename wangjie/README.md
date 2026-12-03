# 王杰 · 实时 CV 接入（观察器 / 事件 / 对照）

这个目录是王杰这条线的工作总结与文档。**代码在仓库根的 `vision/`**，文档在这里：

- `vision/runtime/`、`vision/tests/`、`vision/evaluation/` 是 `docs/weekend-modules.md` §5 与交接单里
  已经写死的路径，陈跃权的页面按 `/vision/runtime/index.js` 接；
- `vision/training/` 按分工归郭子毅（扩类训练），不归这条线；
- 所以暂时不整体搬进 `wangjie/vision/`，等组里最后统一按人分目录时再迁（迁的时候要同步改文档与陈跃权的引用）。

```
wangjie/
  README.md            本文件：职责、跑法、交付入口、进度与未完成
  docs/
    research.md        前期调研：契约硬规则、MediaPipe API 事实、事件映射、24 段实验设计、风险
    environment.md     本机环境记录：3.11.11 基线、实测帧率与冷启动、参数冻结值、踩过的坑
    handoff-chenyuequan.md  交接单：startVision 挂载、四类样例帧、五个坑、验收 5 条
    collection-plan.md      24 段对照采集方案：分组、台词脚本、标注与打点、指标与交付物
    integration-audit.md    上下游接口对齐审计（2026-11-29，对照 main@01549a39）
```

代码侧（`vision/`）：

```
vision/
  runtime/  index.js（startVision）、signals.js（信号/阈值）、pipeline.js（共用流水线）、
            emit.js（补 seq 与协议头）、worker.classic.js（生成物）、demo.html、replay.html
  tests/    signals/emit/pipeline 三组共 22 项 + make_fixture（产帧过契约）
  evaluation/ metrics.py（抢话率/该接未接率/等待时长）+ 标注 schema + 样例日志
  tools/    serve.py（本地服务）、build_worker.mjs（生成 classic worker）
```

## 怎么跑

```powershell
# 本地起页面（必须走 http；这个服务器会给 wasm 正确的 MIME 并禁缓存）
.\.venv\python.exe vision/tools/serve.py --port 8421
#   http://127.0.0.1:8421/vision/runtime/demo.html    摄像头 + 三类样例
#   http://127.0.0.1:8421/vision/runtime/replay.html  同一 mp4 回放，做有无视觉对照

# 纯逻辑测试（不需要摄像头和模型）
node vision/tests/signals.test.mjs
node vision/tests/emit.test.mjs
node vision/tests/pipeline.test.mjs

# 观察器产出的帧能不能过团队契约
node vision/tests/make_fixture.mjs
.\.venv\python.exe tools/replay_contract.py --file vision/tests/fixtures/vision-events.json

# 对照实验指标
.\.venv\python.exe vision/evaluation/metrics.py --log vision/evaluation/samples/demo.jsonl --compare vision_off vision_on

# 改了 signals.js 或 pipeline.js 之后，必须重新生成 worker
node vision/tools/build_worker.mjs
```

## 我交付的四个入口

| 入口 | 签名 | 谁用 |
| --- | --- | --- |
| `vision/runtime/index.js` `startVision` | `(videoElement, onObservation, options?)` → `Promise<stop>` | 陈跃权（挂载/卸载） |
| `vision/runtime/attach.js` `attachVision` | `({video, send, sessionId, now})` → `{start, dispose, restore, seq}` | **陈跃权（一行接入，已封装 seq / 断线 / transport 门槛）** |
| `vision/runtime/emit.js` `toVisionFrame` + `createSeqCounter` | `(observation, {sessionId, seq})` → 合规 `vision.event` | 陈跃权（传输层，底层工具） |
| `vision/tools/model_result_adapter.py` | `check-manifest` / `emit` / `batch` | **郭子毅的 `predict.py` → `model_result`** |
| `vision/runtime/timeline.html` + `timeline.js` | 按 `t_ms` 依次发帧：只打印 / 直连 WebSocket | **陈尧武（没有摄像头时替代摄像头）** |
| `vision/tools/serve.py` | 本地静态服务：`application/wasm` + `no-store` + 多线程 | 组内联调 |
| `vision/tools/build_worker.mjs` | 由 `signals/pipeline/body` 生成 `worker.classic.js` | 自己维护 |

视觉在这套系统里是**证据方**：出嘴部/头部/画面质量判断，交给话轮决策；不写库、不替模型做事实判断
（`docs/demo-development-baseline.md` §5.3、§6.1）。摄像头不可用时降级为 `unavailable`，语音与文字照常走。

## 进度

| 项 | 状态 | 证据 |
| --- | --- | --- |
| `startVision` 接口与 `stop()` 语义 | 完成 | 实机：关摄像头后无新帧、指示灯灭 |
| Web Worker 推理（基线 §1.1） | 完成 | classic worker + `importScripts`；实测 11 FPS（Worker/GPU）、冷启动 200 ms（6.3 节） |
| 四类事件语义 | 完成 | `mouth_motion`/`head_turn`/`unavailable`（仅 1 条）/`low` 遮光触发全部实机验过 |
| 阈值标定 | 完成 | 修掉静默误触发：起判 0.09/0.055 + 连续两帧消抖；静默残余 0.02–0.05 不再出事件 |
| 契约对接 | 完成 | 自产 4 帧过 `tools/replay_contract.py`；交接单里的样例也机器校验过 |
| 本地资产（断网可跑） | 完成 | 模型 3.59 MB（SHA-256 `64184e22…c9ff`）、wasm 28.6 MB、UMD bundle 156 KB |
| 单元测试 | 完成 | 43 项（15 信号 / 6 事件 / 6 流水线 / 4 接入 / 6 时间轴 / 6 校准）+ 6 项 python（适配器），全绿 |
| 接上家（郭子毅 `predict.py`） | 完成 | `model_result_adapter.py`：权重包核对（M6）+ 结果转 `model_result`；`unknown` 不发事件；已用上游 fixture 端到端跑通 |
| 端到端联调（Flask transport） | 完成 | 2026-11-29：真 WebSocket + 真 cookie 会话；高置信视觉把 `turn.state` 置为 `expression=attentive`，低置信不触发；无 `session.error` |
| 给下家（陈跃权页面） | 完成 | `attach.js` 一行接入；已内置 `transport.py` 的 `quality=good && confidence≥0.5 && seq 严格递增` 门槛 |
| M7 24 段采集方案 | 完成 | wangjie/docs/collection-plan.md：4 组×6 段、台词脚本、标注流程、打点分工 |
| M2 加载期校准 | 完成 | `calibrate.js` + `onCalibration`；6 项单测 |
| M3 回视/视线代理 | 完成 | `eyeGaze()` + `lookingAtCamera`；含单测 |
| M5 滑窗口径 | 完成 | `windowMs=600`，`window.mean/activeRatio` 进调试快照 |
| M1 固定时间轴替身 | 完成 | `runtime/timeline.js` + `timeline.html` + `tests/fixtures/timeline-demo.json`；6 项单测；支持只打印 / 直连 WebSocket |
| M4 调试依据输出 | 完成 | `onDebug` / `vision.lastDebug`：raw、smoothed、yaw、quality、reasons、brightness、faceRatio；含 1 项单测 |
| 24 段对照的指标与格式 | 完成 | `evaluation/metrics.py` 可出四类指标；样例日志跑通 |
| 文档 | 完成 | `wangjie/docs/` 三份 |

| 表情分类器可注入（接郭子毅权重） | 进行中 | emotion-model.js 提供 validateBundle + createOnnxClassifier；preprocess.js 对齐训练规格并有跨语言测试；真实权重未到，ONNX 运行时由页面注入 |

| FR1/FR2 过程量（区域/左右差/强度/事件/效价） | 进行中 | 第 1 步完成：emotion 拆 features/affect/events 三模块，返回值新增 regions/asym/intensity/affect/events/blink/emission_status；worker 已重生成 |

| FR1 频率与调度 | 进行中 | 第 3 步：过程量 12 Hz、model_result 4 Hz 且只在变化时发；scheduler.js 提供脸/姿态/手势分时与“先丢姿态再丢手势”接口 |

| 性能基线（翻转率/起止延迟） | 进行中 | 第 5 步：回放台 replay_metrics.mjs + 合成样例；demo 可录制 12 Hz 帧序列；等待 10 分钟真实录像复算 |

| 基线报告进页面 | 完成 | 开摄像头即记录、关摄像头后可一键生成/下载 Markdown 报告；页面只留 `window.visionDemo` 一个对外接口 |

| 双向接口层 | 完成 | `api.js` 声明三个插槽（模型/契约/分析）+ 门面 `createVisionSystem`；`docs/integration.md` 写明对方交付后改哪一行 |

| 真实模型就绪演练 | 完成 | 假运行时跑通 224×224 NCHW 推理；`model_readiness.mjs` 一条命令列出还缺什么；两份夹具（fixture / 结构齐全）对照 |

| §4.1-3 分时调度（真接入） | 完成 | 预算调节器驱动降级：正常每帧、超预算先丢姿态再丢手势，脸不丢；onStats.level 可观测 |

## 还没做完

- **24 段标注对照**（W5/W7）：素材、标注流程、指标脚本都就绪，缺陈尧武集成层的
  `t_decision_ms` 打点，否则“抢话率/该接未接率”算不出来。
- **真实权重接入**（W6/W8）：接口已接通并验证——`vision/training/manifest.json` 目前是
  `fixture-only`（`predict.py` 恒返回 `unknown`，按模块 §5 不发 `model_result`）；等真实 `resnet18`
  权重到位后，`model_result_adapter.py check-manifest` 会逐项核对（预处理/阈值/标签顺序/SHA-256），
  再跑 `emit`/`batch` 即可，不需要改代码。
- **候选权重验收与部署**（W8）：同上，依赖郭子毅交付物。
- **自查遗漏**（2026-11-28 对照 docs 逐条比对后补记，详见进度报告 §6.1）：
  - ~~M1 固定时间轴替身~~：**已完成**（`timeline.js` + `timeline.html`，可只打印或直连 WebSocket）；
  - ~~M2 加载期视觉校准~~：**已完成**（`calibrate.js`，`calibrateMs` 默认 1500，回调 `onCalibration`）；
  - ~~M3 回视/视线代理~~：**已完成**（`eyeGaze()` 用虹膜偏移给方向代理，进调试快照）；
  - ~~M4 调试依据输出~~：**已完成**（`onDebug` / `vision.lastDebug` 暴露 reasons 等判据）；
  - ~~M5 0.5–1 秒滑动窗口~~：**已完成口径**（`windowMs` 默认 600 ms，调试快照给窗口均值与活跃占比）；
  - ~~M6 权重包验收脚本~~：**已完成**（`check-manifest`，6 项 python 测试覆盖）；
  - ~~M7 24 段采集方案~~：**已完成**（collection-plan.md，含 A/B/C/D 分组、24 条台词、标注与打点分工）。
- **演示第 5 步**（W10）：回放有无视觉结果 + 扩类类别表与混淆矩阵，需要 W5/W8 的先决数据。
- **浏览器口径**：基线写的是 Chrome 158.0.8127.36，本机没装 Chrome，实测用 **Edge 158.0.4370.45**
  （同 Chromium 158）；需团队确认验收记录写 Edge 还是补装 Chrome。
- **冷启动逐阶段数字**：缓存后 200 ms，首次（编译 14 MB wasm）未逐阶段留数。
- **`<video>` 黑屏这条坑**：已在本机绕过（改 canvas 出图）并写进交接单，但还没确认是这台机器独有
  还是驱动通病——陈跃权的正式页面若用 `<video>` 显示，需要在演示机上复验。