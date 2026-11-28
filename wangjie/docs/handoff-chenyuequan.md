# 视觉观察器 · 交接单

**交付方**：王杰（实时 CV 接入） ｜ **接收方**：陈跃权（页面/2D 角色）、陈尧武（Flask 集成）
**日期**：2026-11-28 ｜ **代码**：`vision/runtime/`（已实机跑通，未提交 PR）
**依据**：`docs/weekend-modules.md` §5（`startVision` 契约）、§4（页面 `dispose` 要调观察器 `stop`）

---

## 0. 一句话

观察器已经能用：**输入一个正在播放的 `<video>`，输出合规的 `vision.event` 观察值**；
本机实测 Worker/GPU **11 FPS**，冷启动 **200 ms**，三类事件（有效/低质/不可用）全部验过。
你只需要在页面里挂两个回调 + 在卸载时调一次 `stop()`。

## 1. 你立刻能用的三样东西

| 东西 | 位置 | 用途 |
| --- | --- | --- |
| 观察器 | `vision/runtime/index.js` → `startVision()` | 主入口 |
| 事件构造 | `vision/runtime/emit.js` → `toVisionFrame()` / `createSeqCounter()` | 补协议头与连续序号 |
| 页面样例 | `vision/runtime/demo.html`、`replay.html` | 可直接看真事件，也可回放片段做对照 |

本地起服务（**必须走 http，不能双击 HTML**）：

```powershell
.\.venv\python.exe vision/tools/serve.py --port 8421
# http://127.0.0.1:8421/vision/runtime/demo.html
```

## 2. 接口

```js
startVision(videoElement, onObservation, options?) -> Promise<stop>
```

- `videoElement`：**页面自己** `getUserMedia` 后已 `play()` 的视频元素。观察器不开摄像头、不释放轨道。
- `onObservation(observation)`：每产生一条观察值回调一次。形态：

```js
{ t_ms: 1200, event: "mouth_motion", quality: "good", confidence: 0.71 }
// event = "model_result" 时另带 model_version 与 labels
```

- 返回 `stop()`：停止观察、释放 Worker 与模型；**幂等**，可重复调；不触碰摄像头轨道。

### options（都有默认值，通常只需传 `now`）

| 键 | 默认 | 说明 |
| --- | --- | --- |
| `useWorker` | `true` | 推理在 classic worker 里（基线 §1.1 要求）；起不来会自动回退主线程并通过 `onError` 说明 |
| `delegate` | `"GPU"` | 可设 `"CPU"` 对照 |
| `fps` | `12` | 目标帧率，10–15 是基线区间 |
| `now` | `performance.now()` | **建议传会话时钟**：与 `input.audio` 的 `t_ms` 同源（基线 §5.1 要求，见第 6 节） |
| `modelUrl` / `wasmRoot` | CDN | 演示机断网时传本地：`models/face_landmarker.task`、`models/wasm` |
| `onStats` | `null` | 每秒一次 `{fps, processed, errors, delegate, useWorker}`，用来记实测帧率 |
| `onStage` | `null` | 加载阶段耗时，排查“加载很久”用 |
| `onError` | `null` | 运行时错误字符串 |

## 3. 挂载（你的页面已经写好了，只差传一个适配器）

我在 `web/avatar-preview/devices.mjs` 里看到你已经按契约预留了接口：

```js
const canObserve = bootstrap.features.vision && Boolean(startVision) && Boolean(navigator.mediaDevices);
...
const stop = await startVision(video, observe);   // video 你自己开、自己 play
function observe(event) {
  if (event.event === "unavailable" && unavailable) return;
  if (session.emit("vision.event", { ...event, seq: visionSeq++ })) { ... }
}
```

所以 `preview.mjs` 里只要多传一个适配器（**3 行**），摄像头勾选框就会出现：

```js
return mount(data, send, {
  startCapture,
  startVision: async (video, onObservation) => {
    const { startVision } = await import("/vision/runtime/index.js");
    return startVision(video, onObservation);
  },
  onEvent(event, result) { ... },
});
```

约定要点：

- 你的页面自己补 `v/type/session_id/seq`，我只产 `{t_ms, event, quality, confidence}`（`model_result` 另带 `labels/model_version`）；
- 你的页面自己开摄像头、自己释放轨道；`stop()` 只停观察；
- `t_ms` 我默认用 `performance.now()`，与你 `cameraUnavailable()` 里的一致；
- `unavailable` 的去重由你负责（你已经写了 `unavailable` 标志），我不会重复刷。

> ⚠️ **不要**在这种页面里用 `vision/runtime/attach.js`。那是给"自己还没有传输层"的页面（demo / timeline）用的，
> 它会自己补 `seq` 和协议头，在你这里会变成重复 seq。

如果你要一个不依赖 `devices.mjs` 的最小示例，`vision/runtime/demo.html` 里有完整的开摄像头 + 观察 + 卸载流程。

`attachVision` 仍提供 `countsAsUsable(observation)` 这类纯函数，可以放心用于调试面板显示“这条算不算数”。

## 3.1 transport 的隐形门槛（比契约更严，务必对齐）

`app/transport.py` 里判定“视觉可用”的原文：

```python
usable = (frame["quality"] == "good" and frame["confidence"] >= 0.5
          and frame["event"] in {"mouth_motion", "head_turn"})
logical.vision_at = monotonic() if usable else 0.0
```

- 只有 `quality=good` **且** `confidence ≥ 0.5` 才算数，命中后 1.5 s 内角色表情被置为 `attentive`；
- `seq` 必须**严格递增**（`frame["seq"] > logical.vision_seq`），所以重连不能归零；
- 因此我这边的阈值定成：`mouth_motion` 的 confidence 就是嘴部活动量（说话时 0.55–0.74），
  `head_turn` 刚好过阈时约 0.5；弱活动（<0.5）会被服务端忽略——这是**设计意图**，不驱动表情；
- `model_result` 目前 transport 不消费，用于离线对照与课程汇报。

## 3.2 调试依据（你的调试面板可以直接显示）

`attachVision` 的 `options.onDebug` 每帧回调一次判据快照（不影响发帧）：

```js
const vision = attachVision({
  video, send, sessionId, now: () => sessionNow(),
  options: { onDebug: (d) => showDebugPanel(d) },   // d = 下面这个对象
});

// 或者随时读最近一帧
vision.lastDebug;
```

字段：`{ t_ms, face, raw, smoothed, mouthActive, mouthAbove, yaw, headTurned, quality, reasons, brightness, faceRatio, centerX, gazeX, gazeY, lookingAtCamera, window }`

- `reasons` 是命中的具体原因：`no_landmarks` / `no_face` / `face_too_small` / `too_dark` / `turned_away`；
- `gazeX/gazeY`（M3）是虹膜相对眼框的偏移代理（-1..1，**不是真实视点**），`lookingAtCamera` 表示眼睛大致对着镜头；
- `window`（M5）是最近 600 ms 的滑动窗口：`{ms, frames, mean, activeRatio}`，用来解释“用户还在续说”；
- 演示时可以直接念：“这一帧判成 low，是因为 `too_dark` 且 `faceRatio=0.011`”。

对照基线 §6.1「调试面板显示命中的具体依据」，这条正好补上。

## 3.2.1 加载期校准（M2，页面开场时用）

`onCalibration` 在进入页面后约 1.5 s 回调一次，给你**开场前的画面结论**：

```js
attachVision({
  video, send, sessionId,
  options: {
    calibrateMs: 1500,
    onCalibration: (c) => {
      // c.verdict: "good" | "low" | "unavailable"
      // c.guidance: { distance, lighting, lookAt, headPose, gaze, initialGaze, engageFromFirstTurn }
      setInitialGaze(c.guidance.initialGaze);          // 角色开场看左/中/右
      if (!c.guidance.engageFromFirstTurn) fallbackToAudioOnly();
    },
  },
});
```

对应基线 §2 的“相机约 1–2 秒可用画面中的人脸可见性、取景、侧脸和光照”，以及 §10 演示脚本第 1 步的“用已获权限的摄像头校准”。

## 3.3 固定时间轴（给陈尧武：没有摄像头也能联调）

分工表要求「给陈尧武固定时间轴，可先替代摄像头」，已实现：

```
http://127.0.0.1:8421/vision/runtime/timeline.html
```

- 两种模式：**只打印**（不联网，把帧复制走）与 **连 WebSocket 直接发**（默认 `ws://127.0.0.1:5050/ws/session`）；
- WS 模式会先发一条 `session.ready`（`audio_output=false`），再按 `t_ms` 依次发视觉事件；
  `session_id` 必须是服务端已知会话（先 `GET /api/session/bootstrap`）；
- 内置时间轴 `vision/tests/fixtures/timeline-demo.json` 覆盖：说话→转头→低质→不可用→`model_result`，7 条 / 约 4.2 s；
- 也可以上传自己的 JSON；格式 `{items:[{t_ms,event,quality,confidence,...}]}`，`t_ms` 必须严格递增（不合法会当场报错）。

这样服务端能验证：`seq` 递增、`quality=good && confidence≥0.5` 才开 attentive 窗口、`unavailable` 只来一次。

## 4. 责任边界

| 事项 | 谁做 |
| --- | --- |
| `getUserMedia` / 释放轨道 / 权限提示 | 页面（陈跃权） |
| 观察、事件判定、模型版本 | 王杰 |
| 协议头 `v/type/session_id`、`seq` | 传输层（陈跃权），用 `emit.js` 的两个工具 |
| 话轮决策（是否接话、留白） | 施孔烨 / 陈尧武 —— 视觉只是证据，不直接决定 |
| `vision.event` 落库、幂等 | 陈尧武（服务端只消费事件，不写个人事实） |

## 5. 事件语义与两类样例

| event | 何时发 | 约束（`tools/replay_contract.py` 会强制） |
| --- | --- | --- |
| `mouth_motion` | 嘴部活动连续两帧超阈 | `confidence` 是活动量 0–1 |
| `head_turn` | 偏航角跨越阈值（只发一次） | — |
| `unavailable` | 无人脸超 1.2 s / 关相机 | **必须** `quality="unavailable"` 且 `confidence===0`；**只发一次**，脸回来才重新武装 |
| `model_result` | 扩类分类器给出结果 | **必须**带非空 `model_version` 与非空 `labels` |

`quality` 只有 `good / low / unavailable`；`low` 由“太暗 / 脸太小 / 侧过去”触发，`reasons` 可在调试面板展示。

**四个样例按 `seq` 顺序排列**（`vision/tests/fixtures/vision-events.json` 里就是这四条，已过契约校验；
文件里的 `session_id` 是 `S-vision-fixture`，换成你实际的会话 ID 即可）。

| seq | 事件 | 是否必交 | 什么时候会看到 |
| --- | --- | --- | --- |
| 0 | `mouth_motion` / `good` | **必交** | 用户在说话 |
| 1 | `mouth_motion` / `low` | 可选 | 遮光、脸太小或侧脸 |
| 2 | `unavailable` / `unavailable` | **必交** | 关相机或持续无人脸 |
| 3 | `model_result` / `good` | 可选 | 扩类分类器出结果（等郭子毅权重） |

```json
{"v":1,"type":"vision.event","session_id":"S2","seq":0,"t_ms":340,
 "event":"mouth_motion","quality":"good","confidence":0.68}
```

```json
{"v":1,"type":"vision.event","session_id":"S2","seq":1,"t_ms":640,
 "event":"mouth_motion","quality":"low","confidence":0.68}
```

```json
{"v":1,"type":"vision.event","session_id":"S2","seq":2,"t_ms":1200,
 "event":"unavailable","quality":"unavailable","confidence":0}
```

```json
{"v":1,"type":"vision.event","session_id":"S2","seq":3,"t_ms":1600,
 "event":"model_result","quality":"good","confidence":0.83,
 "model_version":"fixture-v1","labels":[{"label_id":"fixture_action","score":0.83}]}
```

## 6. 两个容易写错的地方

**① `seq` 是会话级连续序号**，重连**延续**不归零（`docs/weekend-wire.md` §4）。
用 `createSeqCounter(start)`，重连时用上次的值 `restoreSeq(lastSeq)`。

**② `t_ms` 必须与 `input.audio` 同一个时钟源**（基线 §5.1：不要拿两台设备的时钟相减）。
所以把页面的会话时钟传进来：

```js
startVision(video, onObservation, { now: () => Math.round(performance.now() - sessionStart) })
```

不传的话用的是观察器自己的起点，和音频对不上，24 段对照里的“等待时长”会整体偏移。

## 7. 本机实测（供你对照，别当承诺）

| 项 | 值 |
| --- | --- |
| 浏览器 / 机器 | Edge 158.0.4370.45 · GTX 1650 Ti 4 GB |
| 帧率 | **11 FPS**（Worker + GPU，目标 10–15） |
| 冷启动 | umd 14 ms + wasm/模型 186 ms ≈ **200 ms**（资产已缓存；首次会明显更久） |
| 摄像头 | USB2.0 HD UVC WebCam，640×480 @30fps，画面亮度 145 |
| 阈值（已冻结） | `mouthOn 0.09 / mouthOff 0.055`，连续两帧起判，`cooldownMs 320` |

## 8. 四个坑（我都踩过，你八成也会遇到）

1. **`<video>` 渲染成黑块**。本机这台就是：`drawImage` 采到的亮度 145、事件正常，但屏幕上全黑。
   解法：`video` 保持 `opacity:0` 只当帧源，画面用 canvas 每帧 `drawImage` 画出来。
   我已在 `demo.html` 这么做了，**你的正式页面建议同样处理**。
2. **wasm 的 MIME 必须是 `application/wasm`**。用 `python -m http.server` 会给 `text/plain`，
   加载会走慢路径甚至卡住。用 `vision/tools/serve.py`（已设好 MIME 与 `no-store`）。
3. **MediaPipe 只能跑在 classic worker**。module worker 里它没有 `importScripts`，会抛
   `ModuleFactory not set.`。我的 `worker.classic.js` 已处理，你要自己起 worker 时注意别加 `{type:"module"}`。
4. **必须走 http(s)**。`file://` 打开时 Worker、ES module、`getUserMedia` 全部不可用。

## 9. 你接完的判定标准（5 条）

- [ ] 页面能拿到 `startVision` 返回的 `stop`，并在 `dispose()` 里调用
- [ ] 服务端能收到 `type=vision.event` 且 `session_id/seq/t_ms/event/quality/confidence` 齐全
- [ ] 关摄像头后，只收到**一条** `unavailable`，之后不再有视觉帧
- [ ] 用户继续打字/说话时，视觉缺失不影响对话（降级路径可走）
- [ ] `seq` 在重连后从上次值继续，不归零

## 10. 我这边还没做的（别等你）

| 项 | 状态 |
| --- | --- |
| `model_result` 用真实权重 | 等郭子毅的 `predict.py` 与标签表；目前只有 `fixture-v1` 替身 |
| 24 段对照 | 需要你的页面能打 `t_decision_ms`（或由陈尧武在集成层打） |
| 本地模型资产入库 | `models/` 在 `.gitignore` 里，每台机器自己下（见 `vision/README.md` 的“本地资产”） |

---

## 附：可直接粘到群里的摘要

> 视觉观察器可以接了。入口 `vision/runtime/index.js` 的 `startVision(videoEl, onObservation, {now})`，
> 返回 `stop()`，**只停观察不动你的摄像头轨道**，dispose 里调一次即可。
> 观察值 `{t_ms, event, quality, confidence}`，用 `emit.js` 的 `toVisionFrame` + `createSeqCounter` 补头和连续序号（重连要延续）。
> 两类样例在 `vision/tests/fixtures/vision-events.json`，已过团队契约校验。
> 本机实测 11 FPS（Worker/GPU）、冷启动 200 ms。
> 三个提醒：①`<video>` 在某些机器上渲染黑块，画面请用 canvas `drawImage` 画；②wasm 的 MIME 要 `application/wasm`，用 `vision/tools/serve.py`；③MediaPipe 只能跑 classic worker。
> 未完成：`model_result` 等郭子毅的权重，24 段对照等决策打点。