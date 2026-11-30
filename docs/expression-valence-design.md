# 效价与具体表情的对应设计

## 页面输出

数字人右侧面板显示「可见表情、效价、判断依据」。第一版标签为微笑、皱眉、嘴角下垂、惊讶样、未见明显表情、未判定。允许同时展示两个动作，例如「微笑 · 皱眉」。效价同时显示原值及来源，例如「−0.50 · 模型估计」。画面清楚但没有明显动作时显示「未见明显表情」。画面太暗、遮挡、证据冲突或缺少关键动作时显示「未判定」。

目前 `vision/runtime` 已采集 MediaPipe 的面部形变系数；训练清单提供的仍是只返回 `unknown` 的测试占位。面板现有的置信度、嘴部活动、眉眼特征是不同信号。接入时先核实现有效价值的生成处、范围、方向及模型版本，缺少来源或有效数值时显示「效价未接入」。先上线可见动作，再叠加有效的效价评分。[视觉运行时](../vision/runtime/index.js) · [信号处理](../vision/runtime/signals.js) · [模型清单](../vision/training/manifest.json)

表情解释采用两类证据：效价影响排序，眉、眼、嘴的动作决定候选能否成立。数据中不同表情的效价与唤醒度分布有重叠，微笑也可能出现在不同语境。输出只描述镜头中的可见动作。[CAGE 图 4](https://openaccess.thecvf.com/content/CVPR2024W/ABAW/papers/Wagner_CAGE_Circumplex_Affect_Guided_Expression_Inference_CVPRW_2024_paper.pdf) · [AffectNet](https://arxiv.org/abs/1708.03985)

## 分类规则

每项形变系数的工作分为当前值相对个人中性基线的变化。缺失或非有限的系数使依赖该系数的动作无法判断。基线取 1.5 秒清晰、正脸、安静画面的各项中位数。窗口取最近 400 毫秒内的有效帧，各动作分数取窗口中位数。用下式将动作增量调整到 0–1：

```text
motion = clamp((current - baseline) / max(0.15, 1 - baseline), 0, 1)
bilateral = min(left_motion, right_motion)
```

| 页面标签 | 成立所需的动作 | 动作分 |
| --- | --- | --- |
| 微笑 `smile` | 双侧 `mouthSmileLeft/Right` 上升 | 双侧较小值 |
| 皱眉 `brow_furrow` | 双侧 `browDownLeft/Right` 上升 | 双侧较小值 |
| 嘴角下垂 `mouth_corners_down` | 双侧 `mouthFrownLeft/Right` 上升 | 双侧较小值 |
| 惊讶样 `surprise_like` | `browInnerUp` 或双侧 `browOuterUp` 上升，且双侧 `eyeWide` 和 `jawOpen` 同时上升 | 眉、眼、嘴三组取最小值 |
| 未见明显表情 | 基线可用、画面清楚，以上四组的动作分均低于退出阈值 | 不参与排序 |
| 未判定 | 基线未完成、有效帧不足、画质不佳，或缺少定类证据 | 不参与排序 |

以下数值用于启动联调，验收后再锁定阈值。进入阈值为 0.30，退出阈值为 0.20；需要至少 5 个有效帧且窗口跨度达到 250 毫秒。惊讶样的三组动作须在同一时间窗口内重合。讲话时允许眉眼动作继续判断，但仅有张嘴、睁眼或抬眉中的单项变化时不输出惊讶样。正常讲话、眨眼和转头都要进入反例集。[MediaPipe 系数列表](https://github.com/google-ai-edge/mediapipe/blob/master/mediapipe/tasks/cc/vision/face_landmarker/face_blendshapes_graph.cc)

效价统一到 −1～+1，正向为正。若上游明确提供 0–1 且 0.5 是中点，可用 `2 * raw - 1`。供应方范围未知，或输入是置信度时，不做换算。第一版只给通过动作条件的候选加权：

```text
微笑       score = motion + 0.10 * max(0, valence)
皱眉       score = motion + 0.10 * max(0, -valence)
嘴角下垂   score = motion + 0.10 * max(0, -valence)
惊讶样     score = motion
```

效价缺失时只按动作分排序。领先分差小于 0.10 时，保留两个独立成立的动作；互相冲突时显示「未判定」。例如同样是 −0.50，双侧眉部动作分为 0.55、嘴角下垂为 0.08 时显示「皱眉」；两个动作分互换时显示「嘴角下垂」。只有 −0.50 且没有有效动作时，仍显示「未判定」。面板可显示动作证据，规则分数作为排序值使用。

如果某个设备只能提供效价，后续可用同一时间窗的「设备实际效价、人工表情标签」训练一张候选频率表。先按 0.2 宽度分箱，按参与者等权统计前两类；少于 30 个独立片段的箱并入相邻箱后再评估。只有主体隔离验证表明候选稳定时，才在界面上标为「可能表情」。数值相近仍有多种标签时同时保留候选。[效价与表情的概率映射研究](https://openaccess.thecvf.com/content/CVPR2023W/ABAW/papers/Neo_Large-Scale_Facial_Expression_Recognition_Using_Dual-Domain_Affect_Fusion_for_Noisy_CVPRW_2023_paper.pdf)

## 接入位置

1. 在 `vision/runtime` 加入确定性的表情分类器，接收 `t_ms`、`quality`、形变系数和可选效价。窗口缓存与个人基线在分类器实例中，Worker 和主线程复用同一份逻辑。
2. 通过现有本地调试回调送到 `web/avatar-preview/vision-panel.mjs`。每次显示以同一时间窗的动作证据和效价为准。关闭摄像头、收到 `unavailable` 或超过 1 秒没有有效帧时清空显示；重新启用时重新校准。
3. 第一版只更新面板，现有 `vision.event` 合同和服务端对话保持原语义。已有 `model_result.labels` 仍保留训练模型的表情分类含义。验证成熟后，再评审是否增加独立的线协议字段。

供分类器与面板联调的本地对象示例。数值只用于测试：

```json
{
  "t_ms": 1240,
  "quality": "good",
  "valence": { "value": -0.5, "source": "example-provider", "version": "example-v1" },
  "expressions": [{ "label_id": "brow_furrow", "score": 0.6, "evidence": ["browDownLeft", "browDownRight"] }],
  "classification": "detected",
  "classifier_version": "visible-expression-rules-v1"
}
```

`classification` 取 `detected`、`no_visible_expression`、`undetermined`。未判定时 `expressions` 为空。效价缺失时用 `null`。已关闭摄像头时面板状态为「不可用」。

## 验收

- 自动测试覆盖同一效价输出不同表情、无效价仍能判动作、单侧变化、讲话张嘴、短暂抖动、多个动作并存及关闭后清空。主线程与 Worker 对同一输入序列应给出相同结果。
- 小样本试录覆盖至少 10 人，每人每种目标动作至少 3 段，另录无动作、说话、转头、遮挡。两人独立标注可见动作，分歧保留为未判定。校准与验收按人拆分；素材经同意后使用，默认只保留用于复现的标签与特征。
- 验收报告给出每类精确率、召回率和混淆矩阵，同时写清样本数、未判定比例、说话误报率和从动作开始到界面稳定的 P95。第一轮暂以每类精确率 ≥ 80%、清晰样本输出覆盖率 ≥ 70%、说话误报率 ≤ 10%、P95 ≤ 800 毫秒为演示门槛。样本与测试条件随结果记录，未实测时保留「待验收」。
