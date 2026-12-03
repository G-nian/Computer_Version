# 契约升级提案 v2：视觉过程量（FR1/FR2）

> 提出：王杰（`vision/runtime`）　目标读者：陈尧武（`contracts/`、`app/transport.py`）
> 目的：把已经算出来的「过程数据」无损送到服务端，替换目前"只收 8 类标签、1.5 s 过期"的口径。
> 兼容性：**纯增量**。服务端忽略未知字段即可，v1 客户端不受影响。

## 1. 现在的问题（代码事实）

| 位置 | 现状 |
| --- | --- |
| `contracts/events.v1.json` | `model_result` 只允许 `labels` + `model_version`（+ 可选 `classification_status`） |
| `app/transport.py:425` | `labels[:8]` 截断；`model_result` 只保留 1.5 s |
| `conversation/service.py:685` | 效价由 8 类标签按固定权重反推 —— 文档 §8 已点名这是循环论证 |

客户端侧已经产出、但**发不出去**的字段（`vision/runtime/emotion.js` 返回）：

```
regions   {brow,eye,mouth,jaw} 各 {mean,peak}
asym      {brow,mouth,cheek}   |L−R|
intensity {overall, perRegion} 相对个人基线 0–1
affect    {valence(-1..1), arousal(0..1), confidence, source, evidence[], consistency}
events    [{kind, state:"start|end", start_ms, peak_ms, peak_value, end_ms, duration_ms}]
blink     {level,left,right,unilateral}
gaze      {gazeX,gazeY}
head      {yaw,pitch,roll}
emission_status  "ok" | "unknown"
baseline_frames  本次强度所依据的基线帧数
```

## 2. 提案 A：新增 `affect_state` 事件（12–15 Hz）

```json
{
  "v": 1,
  "type": "vision.event",
  "session_id": "…",
  "seq": 42,
  "t_ms": 123456,
  "event": "affect_state",
  "quality": "good",
  "confidence": 0.62,
  "affect": {
    "valence": -0.21,
    "arousal": 0.48,
    "confidence": 0.62,
    "source": "blendshape-au-v2"
  },
  "regions": { "brow": {"mean": 0.18, "peak": 0.41}, "eye": {"mean": 0.05, "peak": 0.12},
               "mouth": {"mean": 0.22, "peak": 0.55}, "jaw": {"mean": 0.02, "peak": 0.04} },
  "asym": { "brow": 0.03, "mouth": 0.11, "cheek": 0.0 },
  "intensity": { "overall": 0.27, "perRegion": {"brow": 0.3, "eye": 0.1, "mouth": 0.6, "jaw": 0.05} },
  "blink": { "level": 0.05, "left": 0.05, "right": 0.05, "unilateral": false },
  "gaze": { "gazeX": 0.04, "gazeY": -0.02 },
  "head": { "yaw": 0.06, "pitch": -0.03, "roll": 0.01 },
  "events": [ { "kind": "brow_flash", "state": "start", "start_ms": 123400, "peak_ms": 123400,
                "peak_value": 0.41, "end_ms": null } ],
  "baseline_frames": 18
}
```

必填：`seq, t_ms, event, quality, confidence, affect`（affect 内部 `valence/arousal/confidence/source`）。
可选：`regions, asym, intensity, blink, gaze, head, events, baseline_frames`。
约束：`quality="unavailable"` 时**不发** `affect_state`；`confidence` 低于 0.3 建议不发（由客户端保证）。

## 3. 提案 B：`model_result` 放宽 + 透传过程量

- `labels` 允许为空 **当且仅当** `emission_status="unknown"`（"没看清"是合法输出，见 §0.6 第 7 条）；
- 新增可选字段：`regions, asym, intensity, affect, events, blink, gaze, head, emission_status, label_version, baseline_frames`；
- 旧客户端不传这些字段 → 行为不变。

## 4. 提案 C：服务端存储与消费（`transport.py` / `service.py`）

| 项 | 建议 |
| --- | --- |
| `affect_state` 缓存 | 与 `vision_at` 同款：只留最近 1.5 s 的"当前值"，过期即视为"现在没有视觉" |
| `affect_history` | 保留最近 24 条（约 2 s @12 Hz）供"过程摘要"，**不落库**（隐私硬约束） |
| 效价来源 | 直接用 `affect.valence/arousal`，**不再由标签反推**；标签只做一致性对照（`affect.consistency`） |
| 截断 | `labels[:8]` 可保留；`affect` 字段不要截断 |
| 未知事件 | 保持忽略（向前兼容） |

## 5. 验收口径（与 §3.5 对齐）

| 指标 | 目标 | 客户端现状 |
| --- | --- | --- |
| 事件起止延迟 P95 | ≤300 ms | 事件需持续 ≥80–200 ms 才宣布 start，`start_ms` 记真实首帧 |
| 翻转率 | ≤1 次 / 2 s | `onlyOnChange` + EMA 0.35 + 4 Hz 标签 |
| 静息 1.5 s 归零 | 强度回 0 | 强度是相对基线的即时量，静止即 0 |
| 关摄像头后不再发状态 | 0 条 | 停流即停发；`unavailable` 只发一次（1500 ms 冷却） |

## 6. 客户端开关（已实现）

`vision/runtime/emit.js` 已提供 v2 帧构造与校验，但**默认仍走 v1**：

```js
import { toAffectStateFrame, VISION_EVENTS_V2 } from "./emit.js";
const frame = toAffectStateFrame(state, { sessionId, seq: seq.next() });
```

接入方式：`startVision(..., { contractVersion: 2 })` 时由调用方把 `affect_state` 一起送出；
服务端升版前不要打开，否则会被 `transport.py` 丢弃（不会报错，但也没用）。