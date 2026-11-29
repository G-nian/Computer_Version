# 实时 CV 接入 · 前期调研

面向岗位：**王杰 · 实时 CV 与对照**（`docs/demo-development-baseline.md` §9 第 5 行）。
调研时间：2026-11-28。结论按“能不能据以写代码”为准，每条尽量给出处或实测。

---

## 1. 岗位边界：我交什么、谁消费

| 交付物 | 消费者 | 出处 |
| --- | --- | --- |
| `startVision(videoElement, onObservation) -> Promise<stop>` | 陈跃权（页面挂载） | `docs/weekend-modules.md` §5 |
| 观察值 `{t_ms, event, quality, confidence}` | 传输层补协议头与 seq | 同上 |
| 有效 / 低质 / 不可用 三类样例 | 陈跃权、陈尧武 | `docs/weekend-development.md` 分工表 |
| ≥24 段标注对照 + 时序 + 错误记录 | 陈尧武复跑 | 同上 |
| 候选权重独立验收并接入 | 郭子毅交付、我验收 | `docs/weekend-modules.md` §6；`demo-development-baseline.md` §9 |

**不归我**：摄像头轨道（页面）、话轮决策（施孔烨/陈尧武）、表情渲染（陈跃权）、TTS（王皓）。
视觉只是**证据之一**：基线 §6.1 明确“视觉质量好时才允许影响‘再等一下’与‘准备接话’的选择；画面不可用时直接走音频与文本策略”。

一句可直接引用的红线（`docs/demo-development-baseline.md` §6.1）：

> 视觉输入关闭后使用语音和转写完成同样的对话动作。

所以 `startVision` 失败时**必须**降级成一次 `unavailable`，而不是抛异常让页面挂掉——代码里已按此实现（`index.js` 的 `catch` 分支）。

---

## 2. 契约事实（`contracts/events.v1.json` + `tools/replay_contract.py`）

`vision.event` 是**客户端上行**事件，服务端不得发（`from: ["client"]`）。

| 字段 | 必填 | 类型 | 说明 |
| --- | --- | --- | --- |
| `v` / `type` / `session_id` | 是 | 公共字段 | `type` 固定 `vision.event` |
| `seq` | 是 | uint ≥0 | 会话内单调递增；重连**延续**计数（`weekend-wire.md` §4） |
| `t_ms` | 是 | uint ≥0 | 浏览器会话单调时钟 |
| `event` | 是 | 枚举 | `mouth_motion` / `head_turn` / `unavailable` / `model_result` |
| `confidence` | 是 | 0..1 有限数 | 不可用时为 0 |
| `quality` | 是 | 枚举 | `good` / `low` / `unavailable` |
| `labels` | 否 | 数组 | 元素 `{label_id, score}` |
| `model_version` | 否 | 非空字符串 | 只有 `model_result` 时必须给 |

校验器 `tools/replay_contract.py` 有**三条会被判失败的硬规则**（我按它写了 `emit.js` 的本地镜像校验）：

1. `event=unavailable` ⇒ `quality` 必须 `unavailable` **且** `confidence` 必须恰好 `0`（`validate_message` 第 71–75 行）。
2. `event=model_result` ⇒ `model_version` 非空 **且** `labels` 非空（第 76–77 行）。
3. 取消后的迟到帧要能被丢弃——这条只影响服务端/页面，不影响我发帧。

两个容易踩的细节：

- `labels` 在契约文件里写成 `{"label_id": "string", "score": "score"}`，这是团队的**自定义简写**，不是标准 JSON Schema（`items` 直接是字段表）。用通用 JSON Schema 校验器去验这份文件会报错；`replay_contract.py` 是按自己的 `check_fields` 解析的。**别去“修”它**，要改先找陈尧武。
- `codec` 的类型名是 `pcm`，但枚举只有 `"pcm_s16le"`。同理，别按类型名传 `"pcm"`。

样例帧（`contracts/examples.v1.json`）里视觉只有 3 条，正好覆盖两类要交的样例：

```json
{"v":1,"type":"vision.event","session_id":"S3","seq":0,"t_ms":200,
 "event":"mouth_motion","confidence":0.78,"quality":"good"}
```

```json
{"v":1,"type":"vision.event","session_id":"S3","seq":1,"t_ms":240,
 "event":"model_result","confidence":0.83,"quality":"good",
 "model_version":"fixture-v1","labels":[{"label_id":"fixture_action","score":0.83}]}
```

---

## 3. MediaPipe 运行时（浏览器侧选型）

`docs/demo-development-baseline.md` §1.1 指定 **MediaPipe Face Landmarker**，Web Worker 内做视频检测。
我核对了 npm 包与类型定义（`@mediapipe/tasks-vision@1.2.3`，与 PyPI `mediapipe==1.2.3` 同版本线）：

| 事实 | 证据 |
| --- | --- |
| 入口 `FilesetResolver.forVisionTasks(basePath?, useModule?)` → `WasmFileset` | `vision.d.ts:819` |
| `FaceLandmarker.createFromOptions(fileset, options)` | `vision.d.ts:555` |
| `runningMode: "IMAGE" \| "VIDEO"` | `vision.d.ts:2852/2912` |
| `detectForVideo(videoFrame: ImageSource, timestamp: number)` | `vision.d.ts:672` |
| `ImageSource = TexImageSource` | `vision.d.ts:1862` |
| 结果含 `faceLandmarks: NormalizedLandmark[][]`、`faceBlendshapes: Classifications[]`、`facialTransformationMatrixes: Matrix[]` | `vision.d.ts:714` |
| 选项：`numFaces`、`minFaceDetectionConfidence`(0.5)、`minFacePresenceConfidence`(0.5)、`minTrackingConfidence`(0.5)、`outputFaceBlendshapes`、`outputFacialTransformationMatrixes` | `vision.d.ts:676-709` |
| 设备：`baseOptions.delegate: "CPU" \| "GPU"` | `vision.d.ts:29` |

三个对实现有直接影响的判断：

1. **Worker 可行**。`ImageSource = TexImageSource`，里面包含 `ImageBitmap` / `OffscreenCanvas` / `VideoFrame`，这些在 Worker 里都拿得到。所以基线要求的“Web Worker 里做视频检测”不需要额外 hack；先用主线程跑通（当前实现），再把 `detectForVideo` 挪进 Worker，损失主要体现在每帧 `postMessage` 的拷贝。
2. **模型资产**：`face_landmarker.task` 走 Google Storage，默认 `delegate: "GPU"`。演示机若不能连外网或 GPU delegate 起不来，改 `delegate: "CPU"` 并预先把 `.task` 下载到 `vision/runtime/models/`。
3. **关键点/形变系数的具体个数以实际模型卡为准**。联调第一步就把 `result.faceBlendshapes[0].categories.map(c => c.categoryName)` 打一遍，确认 `jawOpen`、`mouthClose`、`mouthPucker`、`mouthFunnel`、`browInnerUp`、`eyeBlinkLeft/Right` 都在——我的信号映射只用这些，缺了会静默退化成 0。

---

## 4. 事件映射：从形变系数到 `vision.event`

基线 §6.1 要的是“嘴部活动、头部转动、回视的代理和可见性”，并强调**可解释**：

> 先实现一套可解释的规则基线。……调试面板显示命中的具体依据。

所以映射刻意保持“一眼能看懂”，不引入模型：

| 事件 | 触发量 | 判定 | 备注 |
| --- | --- | --- | --- |
| `mouth_motion` | `jawOpen` + `0.5·mouthFunnel` + 口型形变（pucker/stretch/上唇下唇） | EMA 平滑后越过 `mouthOn=0.045` 起，跌回 `mouthOff=0.02` 止；冷却 320 ms | **`mouthClose` 不计入活动**：静默时它本身就高，计入会让“不说话”也被判成在说 |
| `head_turn` | 鼻尖相对两眼中点的横向偏移 ÷ 双眼间距 | 绝对值越过 `yawOn=0.42` 起、回落到 `yawOff=0.28` 止 | 只在“跨越”时发一条，不做每帧上报 |
| `unavailable` | 无人脸持续 ≥ `faceGraceMs=1200` | 只发一次；人脸回来后重新武装 | 摄像头关闭/持续无脸都需要它，且**不能**刷屏 |
| `model_result` | 扩类分类器输出 | `pushModelResult()` 强制 `model_version` + 非空 `labels` | 阈值/标签顺序由权重包清单决定 |

质量分级（`assessQuality`）：脸太小（面积占比 < 0.02）、太暗（亮度 < 38）、侧过去（|yaw| > 0.42）任一成立即 `low`；没有关键点则 `unavailable`。

这套阈值都集中在 `runtime/signals.js` 的 `DEFAULT_THRESHOLDS`，并且按基线要求**在正式对照期间冻结**，调参只用验证片段。

---

## 5. 与郭子毅的 `predict.py` 对接

契约（`docs/weekend-modules.md` §6）：

```sh
python -m vision.training.predict --manifest vision/training/bundle/manifest.json \
    --input vision/training/samples/demo.jpg
```

- 输出**一行 UTF-8 JSON 到 stdout**，日志走 stderr；失败非零退出。
- 每个权重包含：模型版本、版本化标签表、划分清单、权重或下载地址 + SHA-256、固定输入与预期输出、测评结果、训练/推理命令。
- 未知类别可返回 `{"status":"unknown","labels":[]}`；真实结果 `status=ok` 时 `labels` 非空。

我的接入做法（已按此留好接口）：

1. **先用 fixture 跑通**：`pushModelResult({labels:[{label_id:"fixture_action",score:0.83}], model_version:"fixture-v1"})`，这条帧已经能通过团队契约校验（`vision/tests/fixtures/vision-events.json`）。
2. **换真权重只改三处**：`model_version` 取权重包清单里的版本串（建议 `<模型名>@<sha256 前 8 位>`）、`labels` 按标签表顺序映射、`quality` 沿用当前画面质量。
3. **验收口径**（`demo-development-baseline.md` §9）：固定按人划分，保住已验收的原八类指标与实时链路原功能；在同一批比较样本上**保留旧权重记录**；达到原八类及原功能基线且有可复验改善才采用候选版本。若没改善，演示沿用已验收权重，汇报里如实给两版结果。

⚠️ 一个必须提前问清的边界：`predict.py` 是**离线单图推理**，而 `vision.event` 需要**在线逐帧**。中间要么由页面按帧率调用（每次一次进程调用，不现实），要么郭子毅再给一个可批量的/常驻的推理入口。这条在周日 12:00 交接时就要定，不然 24 段对照做不完。

---

## 6. 24 段对照实验：怎么设计、怎么记账

基线 §8「CV 增量」的原文要求：

> 至少 24 段有时间标注的对照片段，覆盖有效画面、遮挡和侧脸、继续说和交棒。报告每组抢话率、该接未接率、等待时长和额外澄清数。现场必须展示至少一段开启视觉后决策确实变化。

我把它落成 `evaluation/` 下的格式与脚本：

- **分组**：`variant ∈ {vision_on, vision_off, vision_low}` × `scenario ∈ {continue, handoff}`。24 段建议 = 8 段有效画面 + 8 段遮挡/侧脸 + 8 段“继续说 vs 交棒”交叉，且**每段都在开关两种条件下各跑一遍**（同一设备、同一批样本并排比较，基线要求）。
- **指标定义**（`evaluation/metrics.py` 已实现）：
  - 抢话率 = 在“用户仍在组织/继续说”的片段里提交了接话决定的条数 ÷ 该类片段数；
  - 该接未接率 = 交棒后 1.2 s 仍未决定接话的条数 ÷ 交棒片段数（基线明确 1.2 s 口径）；
  - 等待时长 = `t_decision_ms − t_pause_ms`（多久才有决定）与 `t_first_audio_ms − t_pause_ms`（多久才听见声音），报中位数和 P95；
  - 额外澄清数 = 片段内多余澄清次数之和。
- **日志字段**：`trial_id / clip / variant / scenario / t_pause_ms / t_decision_ms / t_first_audio_ms / visual_quality / expected_action / actual_action / extra_clarifications`，与基线 §8 建议的 `trial_id, variant, scenario, expected_action, actual_action, t_user_onset, t_audio_stop, t_first_audio, visual_quality, result` 对齐。
- **时间戳口径**：`t_ms` 一律用**浏览器会话单调时钟**，服务端耗时各自在本机计时，**不要拿两台设备的时钟直接相减**（`demo-development-baseline.md` §5.1）。

样例输出（`vision/evaluation/samples/demo.jsonl`，6 行演示数据）：

```
== vision_off ==        抢话率 100.0%   该接未接率 50.0%
== vision_on  ==        抢话率   0.0%   该接未接率  0.0%
== 配对比较 vision_off → vision_on（2 个 clip）==
  clip-01-hesitate   continue   决定 +0.54s（更晚，正确）   首声 +0.60s
  clip-02-handoff    handoff    决定 -0.14s（更早，正确）   首声 -0.12s
决策发生变化的 clip 数：2（验收要求 ≥ 1，现场需演示）
```

注意这两个方向是**相反**的，这正是视觉的价值所在：该等的时候更耐心，该接的时候更快。汇报时应该这样讲，而不是只看“平均更快”。

---

## 7. 风险清单

| 风险 | 影响 | 应对 |
| --- | --- | --- |
| `t_ms` 起点不一致 | 时序数据对不上，等待时长全废 | `startVision` 接受 `now` 选项；页面把**会话时钟**传进来，与 `input.audio` 同源 |
| 每帧发事件 | 服务端被刷、日志不可读 | 已做滞回 + 冷却；`unavailable` 只发一次 |
| 摄像头关闭后仍发帧 | 违反“关闭相机只发一次不可用” | `stop()` 立即取消 rAF 并 `landmarker.close()`；页面关闭时调用 |
| 本机 GPU 只有 4 GB（GTX 1650 Ti） | 与语音/LLM 同机时抢显存 | 浏览器走 MediaPipe（不用本地 GPU 大模型）；PyTorch 侧优先 CPU 验证 |
| 演示机不能连外网 | 模型/wasm 加载失败 | 预置 `models/face_landmarker.task` + 本地 wasm 目录，改 `wasmRoot`/`modelUrl` |
| `predict.py` 只能离线单图 | 在线逐帧接不上 | 周日交接时要求批量或常驻推理入口；否则在线用规则信号、离线做扩类对照 |
| 契约文件不是标准 JSON Schema | 有人“顺手修”会打断 CI | 改动找陈尧武；`labels` 简写保持原样 |

---

## 8. 环境结论（本机实测）

先说不成立的方案：**Python 3.9 跑不通这套锁**。

| 证据 | 结论 |
| --- | --- |
| `torch 2.14.1` 的 wheel 只有 `cp310`、`cp311` | 3.9 装不上 |
| `numpy 2.4.6` 的 wheel 从 `cp311` 起（`pip index versions numpy` 在 3.10 下最高只报 2.2.6） | 3.10 也装不上 `requirements-cv.txt` 的锁 |
| `mediapipe 1.2.3` 是 `py3-none-win_amd64` | 这一项与 Python 小版本无关 |

所以按仓库基线建了 **CPython 3.11.11**（`.venv` 在项目内），实测：

| 检查 | 结果 |
| --- | --- |
| `python --version` | 3.11.11 |
| `import lzma, sqlite3, ssl` | 通过（基线特别提示过缺 `_lzma` 会让 Torchvision 导入失败） |
| `python -m pip check` | `No broken requirements found.` |
| Flask / Pillow / pytest | 3.1.2 / 11.3.0 / 8.4.2（与 `docs/development-environment.md` 一致） |
| `python tools/replay_contract.py` | 4/4 场景通过 |
| `node tests/signals.test.mjs` / `emit.test.mjs` | 9 + 6 全通过 |
| Node 产帧 → `replay_contract.py --file` | 4 帧全部通过契约校验 |
| `metrics.py` | 在样例日志上跑通，输出抢话率/该接未接率/等待时长 |

细节与复现命令见 [`environment.md`](environment.md)。

---

## 9. 接下来 48 小时

| 时间 | 做什么 | 完成标志 |
| --- | --- | --- |
| 现在 | 浏览器打开 `runtime/demo.html`，实测帧率与三类样例 | 控制台能出现 `mouth_motion / low / unavailable` 三条 |
| 周六 12:00 前 | 把观察值接到陈跃权的传输层（`emit.js`），确认 seq 连续 | 服务端收到合规 `vision.event` |
| 周六 18:00 前 | `unavailable` 场景走通：关摄像头、拔权限、无脸 | 页面不卡、仍能文字聊天 |
| 周日 09:00–12:00 | 采 24 段对照（三种 quality × 继续说/交棒） | `metrics.py` 能出报告 |
| 周日 12:00 | 拿郭子毅权重 + 标签表，跑 `predict.py`，换掉 `fixture-v1` | `model_result` 带真实 `model_version` |
| 周日 15:30–17:00 | 冻结阈值与权重版本，导出脱敏时间轴 | 至少一段“开视觉后决策变化”能现场复现 |