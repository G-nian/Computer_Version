# 上游/下游接口对齐审计

时间：2026-11-29 ｜ 对照的上游：`main@01549a39`（`app/`、`web/avatar-preview/`、`vision/training/` 均已合入）
方法：把上游相关文件拉下来逐个读，再逐条比对我们的实现。**结论一律以代码原文为准，不按文档猜。**

---

## 1. 结论速览

| 接口 | 上游现状 | 我们的实现 | 结论 |
| --- | --- | --- | --- |
| `startVision(video, onObservation) → Promise<stop>` | 页面已按这个签名预留适配器（`devices.mjs`） | `vision/runtime/index.js` 完全一致 | ✅ 可直接接 |
| 事件形状 | 页面自己补 `v/type/session_id/seq` | 我们只产 `{t_ms,event,quality,confidence,labels?,model_version?}` | ✅ 不重复补头 |
| `seq` | 页面用 `visionSeq++` 自己维护 | —— | ⚠️ **页面接入时不要用 `attach.js`**（它会再补一次 seq） |
| `t_ms` | 页面自己的 `unavailable` 用 `performance.now()` | 默认已改成 `performance.now()`（`relativeTime:false`） | ✅ 已对齐 |
| 服务端消费门槛 | `quality=="good" && confidence>=0.5 && event∈{mouth_motion,head_turn}`，且 `seq > vision_seq` | 阈值 0.09/0.055 + 两帧消抖；说话时 confidence 0.55–0.74 | ✅ 已适配 |
| 视觉开关 | `VISION_ENABLED`（默认 True）→ `bootstrap.features.vision` | 页面 `canObserve` 依赖该字段 | ✅ 无需改，部署时确认开启 |
| 训练端 `predict.py` | `status=ok/unknown`，`labels[]`、`model_version` | `model_result_adapter.py` 转换，`unknown` 不发事件 | ✅ 已适配 |
| 真实权重 | `manifest.json` 仍是 `fixture-only` | `check-manifest` 可核对真实包 | ⏳ 等郭子毅 |

## 2. 下游：陈跃权的页面（关键发现）

`web/avatar-preview/devices.mjs` 已经写好了视觉接入，只是**没传适配器进来**：

```js
export function bindDevices(bootstrap, session, { startCapture, startVision }) {
  const canObserve = bootstrap.features.vision && Boolean(startVision) && Boolean(navigator.mediaDevices);
  ...
  const stop = await startVision(video, observe);      // ← 期望的就是契约签名
  ...
  function observe(event) {
    if (event.event === "unavailable" && unavailable) return;
    if (session.emit("vision.event", { ...event, seq: visionSeq++ })) { ... }
  }
}
```

`web/avatar-preview/preview.mjs` 目前只传了 `startCapture`：

```js
return mount(data, send, {
  startCapture,
  onEvent(event, result) { ... },
});
```

所以页面上「摄像头」勾选框是 `hidden` 的（`canObserve` 为 false）——这正是现在看起来"没有视觉"的原因。

### 需要陈跃权改的一处（3 行）

在 `preview.mjs` 的 `mount(data, send, { ... })` 里加：

```js
  startVision: async (video, onObservation) => {
    const { startVision } = await import("/vision/runtime/index.js");
    return startVision(video, onObservation);
  },
```

其他都不用动：页面自己开摄像头、自己补 `seq`、自己发 `session.ready`、自己处理 `unavailable` 去重。

> ⚠️ 这里**不要**用 `vision/runtime/attach.js`。`attach.js` 是给"还没有传输层的页面"（demo/timeline）用的，
> 它会自己补 `seq` 与协议头；在有 `live-session.emit` 的页面里用会产生**重复 seq**。

## 3. 上游：郭子毅的训练模块

`vision/training/predict.py` 输出：

```json
{"schema_version":1,"model_version":"fixture-only","label_version":"fixture-v1","status":"unknown","labels":[]}
```

`common.result()` 的具体规则：取最大概率，`>= manifest.threshold` 才 `status="ok"`，否则 `unknown` 且 `labels=[]`。
`load_bundle()` 会强校验：`kind=="resnet18"`、`preprocessing == PREPROCESS`、`threshold ∈ [0,1]`、
标签表 `label_version/label_order` 一致、权重文件 SHA-256 一致。

我们的 `vision/tools/model_result_adapter.py`：

- `check-manifest`：把这六项逐个核对（就是基线 §9「复跑两套权重并核对类别顺序」）；
- `emit` / `batch`：只在 `status=="ok"` 时产出 `model_result`（模块 §5「未知结果不触发分类反馈」）；
- 已经用上游 fixture 端到端跑过：`predict.py` → `unknown` → 适配器退出 0、不发帧。

## 4. 我们对齐时改了什么

| 改动 | 原因 |
| --- | --- |
| `vision/runtime/index.js` 增加 `relativeTime`（默认 `false`） | 页面自己的事件用 `performance.now()`，我们的 `t_ms` 必须同源 |
| 交接单纠正挂载方式 | 原来写的是 `attachVision`，在页面自建传输层的情况下会重复补 seq |
| 阈值维持 0.09/0.055 + 两帧消抖 | 实机静默残余 0.02–0.05；同时保证说话时 confidence ≥ 0.5 能过 transport 门槛 |

## 5. 仍未闭合（不归我或等交付）

| 项 | 卡在 | 备注 |
| --- | --- | --- |
| 页面挂 `startVision` | 陈跃权（3 行） | 改完摄像头勾选框就会出现 |
| 真实权重 | 郭子毅 | `manifest.json` 当前是 fixture |
| `t_decision_ms` 打点 | 陈尧武 | 24 段指标的前提 |
| CI 首次批准 | 王皓 | fork PR 需要维护者点 Approve and run workflows |

## 6. 复验方式（改完之后）

```powershell
# 1) 起服务（注意：页面在 /web/ 下，视视觉模块在 /vision/ 下，同一个根目录即可）
.\.venv\python.exe vision/tools/serve.py --port 8421
# 打开 http://127.0.0.1:8421/web/avatar-preview/index.html

# 2) 勾选「摄像头」，看浏览器 DevTools → Network → WS 里是否出现 vision.event
# 3) 用 timeline.html 也能在不开摄像头时验证服务端消费
```

---

## 6. 端到端验证（2026-11-29，rebase 到 main@01549a3 之后）

工具：`vision/tools/e2e_transport.py`（真实 cookie 会话 + 真实 WebSocket，不 mock 服务端）。
环境：`python -m app`（Flask + Flask-Sock，127.0.0.1:8421），`features = {asr: false, tts: false, vision: true, memory: true}`。

### 6.1 事件被接受

```
→ mouth_motion seq 0 conf 0.72
→ mouth_motion seq 1 conf 0.31
→ head_turn    seq 1 conf 0.55   ← 重复 seq，应被丢弃
→ unavailable  seq 2 conf 0
← reply.text / turn.state …      错误数 0
```

服务端没有任何 `session.error`，说明：协议头、枚举、`unavailable` 的 quality/confidence 配套、
`seq` 严格递增（重复 seq 被静默丢弃）都符合 `app/transport.py` 的预期。

### 6.2 视觉确实改变了角色表情（关键证据）

`app/transport.py` 的规则：最近 1.5 s 内有可用视觉帧时，`turn.state` 会带 `expression="attentive"`。
用同一会话做对照：

| 组 | 视觉帧 | 收到的 `turn.state` | 结论 |
| --- | --- | --- | --- |
| 对照 | `confidence=0.31`（低于 0.5 门槛） | `{state: preparing, reason: input}` **无 expression** | ✓ 弱证据不驱动表情 |
| 实验 | `confidence=0.85` | `{state: preparing, reason: input, expression: attentive}` | ✓ 强证据驱动表情 |

这一条同时验证了三件事：我们的 `confidence` 语义、transport 的 0.5 门槛、以及 1.5 s 窗口。

### 6.3 复现命令

```powershell
# 终端 A：起 Flask（占用 8421，所以不要再起 vision/tools/serve.py）
.venv\python.exe -m app

# 终端 B：跑端到端
.venv\python.exe vision/tools/e2e_transport.py
# 需要测试客户端：.venv\python.exe -m pip install websocket-client
```

### 6.4 附带发现

- `requirements.txt` 已包含 `Flask-Sock==0.7.0` 与 `simple-websocket==1.1.0`（rebase 前本地环境缺这两个包，
  是环境旧了，不是仓库问题）；
- `websocket-client` 只是本地测试客户端，**不是**运行时依赖，所以没有写进 `requirements.txt`。
