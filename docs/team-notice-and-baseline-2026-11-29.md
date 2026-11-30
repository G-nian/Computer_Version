# 普绪喀的回信 · 本轮通知、分工与开发基线（2026-11-29）

> 基线提交：`feat/avatar-camera` / `7b0dec5`；本文写作时工作区还有一批**未提交**修改（表情规则分类、TTS 调整、面板效价/唤醒度等）。PR #12 仍停在 `7b0dec5`，未包含这些新改动。

## 一、现在到底做到哪一步

| 能力 | 状态 | 说明 |
|---|---|---|
| 数字人页摄像头画面 | 已实现 | 勾选摄像头后显示本机画面；关闭即停止轨道并撤回同意 |
| 右侧微表情面板 | 已实现 | 识别事件、质量/置信度、嘴部/头部/视线/亮度、CV 参数、校准、事件记录 |
| 表情八类输出 | **规则版已实现** | `vision/runtime/emotion.js`：MediaPipe blendshape → FACS 常见动作单元组合 → 八类；`model_version=blendshape-au-v1`；主线程与 Worker 都调用 `pushModelResult` |
| 输出节奏/质量门槛 | 已实现 | 4 Hz；EMA 平滑 0.35；仅 `quality=good`；非中性概率 <0.4 不发；最多 3 个标签 |
| 效价 / 唤醒度 / 趋势 | 已实现 | 服务端 `_affect_from_labels` 与面板使用同一套权重；`affect={valence,arousal,trend}`，至少两帧才给趋势 |
| 视觉弱线索进对话 | 已实现 | `expression_labels` + `affect` 进入生成 context；审核禁止据此描述情绪、复述标签或数值 |
| 大模型对话 | 已实现 | qwen-plus 生成、qwen-flash 审核；2–3 句；失败/不合格重写一次；12 秒预算回退 |
| TTS 自然度 | 本轮调整 | 去掉气声/耳语指令；默认语速 `slow/normal/fast = 0.95/1.05/1.2`；prompt 增加语气起伏 |
| 真训练权重 | **未交付** | `vision/training/manifest.json` 仍是 fixture；仓库没有 `.pt/.onnx` 权重；不能对外宣称“训练模型已接入” |
| 标签冻结 | **未完成** | `labels.json` 仍是 FER+ 建议映射，需郭子毅签字确认八类与中文名 |
| 浏览器可部署模型 | **未完成** | 训练侧只有 `torch.save` 的 `.pt`，没有 ONNX/TF.js |
| 视觉改变接话时机 | **未完成** | 目前视觉只影响表情与 LLM 弱上下文；450 ms 停顿、等待延长 250 ms、交棒权重尚未实现 |

### 一句话口径

> 现在可以现场演示“摄像头 → 实时八类表情（规则版）→ 面板 + 弱线索影响对话语气”，但不能演示“训练模型识别”或“视觉决定谁先开口”。真权重与接话时机是下一阶段验收项。

## 二、每人要调整的地方

### 郭子毅（训练 / 分类器）

必须交付：

1. **冻结八类标签**：8 个 `label_id`、中文名、判定依据、标注单位、样本量；训练 `labels.json`、`manifest.label_order`、面板 `LABEL_LABEL` 三处一致；更换标签集必须升 `label_version`。
2. **真权重与可复现模型包**：稳定下载地址 + SHA-256 + `kind=resnet18` 的 manifest（含 threshold、label_order、weights）；`python -m vision.tools.model_result_adapter check-manifest` 返回 `ok=true, labels=8`。
3. **浏览器可部署产物**：导出 ONNX（或 TF.js），记录 SHA-256；同一批 ≥50 张保留样本上与 `predict.py` 对比：标签完全一致、最高分差 ≤0.02；给出文件大小、加载时间、推理耗时。
4. **评估报告**：逐类 P/R/F1、宏 F1、混淆矩阵、至少两例错误分析。

验收：拿固定样例帧跑 `predict.py` 返回 `status=ok` 且 labels 非空；`manifest` 不再是 fixture。未满足前面板与所有通知必须写“规则版/未接入训练模型”。

### 王杰（实时 CV / runtime）

1. **替换规则分类器**：保留 `emotion.js` 的输出接口（`labels/model_version/t_ms`），把规则打分换成可注入的 ONNX 分类器；主线程和 Worker 都要走通。
2. **预处理对齐训练**：用 MediaPipe 关键点算人脸 bbox（含 margin）→ 224×224 RGB → ImageNet mean/std；与 `vision.training.common.image_tensor` 做像素级/预测级对比；无人脸或裁剪失败不发 `model_result`。
3. **适配器收紧**：演示/上线模式拒绝 fixture；`to_event` 校验 `label_id` 属于当前标签表；事件带 `label_version`（新增字段或写进 `model_version`）；补“标签表外 label_id 必须失败”测试。
4. **契约与测试**：`label_version` 承载方式写进 `contracts/events.v1.json` 或命名规范；回放样例增加正常/unknown 两类；补 runtime→WS→context 自动化链路。
5. **性能与降级**：记录推理耗时、丢帧、delegate；新增分类器后仍满足 10–15 FPS；失败时明确不发标签而不是发假标签。
6. **本轮已代为修复**：`worker.classic.js` 之前缺 `createCalibration` 导致 Worker 永远回退主线程；已把 `calibrate.js`、`emotion.js` 拼进生成物并重新生成。请复核 Worker 路径，不要手工改生成文件。

### 施孔烨（对话 / 审核）

1. **阈值统一**：训练 0.5、对话硬编码 0.4、runtime 无门槛，三处不一致。阈值应从模型包 manifest/标签包读取，或明确派生关系并写文档；补 0.39/0.40/0.50/0.51 边界测试。
2. **unknown 语义**：明确“发 `label_id=unknown`”还是“不发”，并让面板显示“不确定/本次无可靠标签”，不能显示成“未接入模型”。
3. **affect 使用边界**：`affect.valence/arousal/trend` 只允许影响语气和节奏；生成/审核提示已加约束，请再抽检候选是否复述标签或数值。
4. **多轮质量抽检**：建立抽检集与验收门槛（回答边界、记忆、打断后接续）；不要只看单轮是否通顺。
5. **句数口径**：policy 允许 `max_sentences: 3`，文档仍有 1–2/2–3 混用，统一成“2–3 句”。

### 陈跃权（网页 / 2D 角色）

1. **面板状态**：本轮已加 `model_result` 1.5 秒保质期、事件名“表情标签”、效价/唤醒度；继续补打开摄像头到模型就绪之间的空态（视频仍被占位层遮住）。
2. **模型版本与隐私**：面板已注明“blendshape-au-v1 规则版，不是训练权重”；真权重接入后同步文案。
3. **摄像头路径**：非安全上下文、Worker/推理错误要上报 `unavailable`，不能只 `console.warn`；否则服务端会继续用最多 12 秒旧观察。
4. **自动获取与持久化**：实现“已授权且上次未关闭则自动开启 / 上次主动关闭则保持关闭”。
5. **无障碍与调试**：动态摘要/指标加 `aria-live`，视频加可访问名称；按基线 §7 补教师调试时间轴与脱敏导出。

### 陈尧武（Flask / 总集成）

1. **唯一启动入口**：收敛启动脚本与环境变量，启动时打印“对话提供方/视觉/TTS 是否就绪”；8422 旧进程这类问题不能再靠猜端口。
2. **预算与错误**：12 秒总时限可配置、可强制兑现；provider 首次调用就超时的情况要给出明确 `MODEL_TIMEOUT`，不能只靠后续轮询。
3. **局域网 HTTPS/WSS**：当前只绑 127.0.0.1，跨设备无法安全获取摄像头；演示机按基线补证书/启动方式。
4. **合并**：PR #12 先评审再合并；本轮未提交修改需要单独提交/评审，不要直接混进 7b0dec5 的 PR 描述。

### 王皓（语音 / TTS / 验收）

1. **TTS 本轮已改**：`STYLE_PROMPT` 去掉气声、耳语；`SPEECH_RATE_FACTORS` 改为 0.95/1.05/1.2；`live_server` 默认 0.9 → 1.0。默认音色已确认 **红红**（id `B` / `p35B`），小卡、小U 保留为可选音色。
2. **模型锁定**：把本轮 qwen-plus/qwen-flash、CosyVoice v3.5-plus、MediaPipe 1.2.3、`blendshape-au-v1` 写进 `docs/model-lock.md`。
3. **验收记录**：补 20+20 接话/打断的时延、首包、失败回退记录；TTS 失败必须保留字幕。
4. **口径**：对外只说“规则版表情 + 弱线索”，不把规则版写成训练模型。

## 三、开发基线（接口与验收）

### 3.1 数据流

```
摄像头 video
  → vision/runtime（MediaPipe FaceLandmarker，12 FPS）
  → pipeline.feed：嘴部/转头/质量/unavailable
  → emotion.update：blendshape → 八类概率（4 Hz、EMA、good 才发）
  → pipeline.pushModelResult：{event:"model_result", labels, model_version, quality}
  → onObservation → web/avatar-preview/vision-panel.mjs（本页显示）
  → vision.event（WebSocket）→ app/transport.py 留存最近 24 条/12 秒
  → conversation/service.py：expression_labels + affect 弱线索
  → qwen-plus 生成 → qwen-flash 审核 → 2–3 句字幕 + TTS
```

### 3.2 固定字段

- `vision.event`：`t_ms/event/quality/confidence/seq`；`model_result` 额外要求非空 `labels` 与 `model_version`。
- 标签：`neutral/happiness/surprise/sadness/anger/disgust/fear/contempt`，与 `vision/training/labels.json` 一致。
- 质量：`good/low/unavailable`；`unavailable` 必须 `confidence=0`，服务端清空观察缓存。
- 规则版模型版本：`blendshape-au-v1`；训练版接入后不得复用这个名字。
- affect：`valence ∈ [-1,1]`，`arousal ∈ [0,1]`，`trend ∈ rising|falling|steady`（至少两帧）。

### 3.3 质量门槛（当前）

| 环节 | 门槛 |
|---|---|
| 行为事件 | `quality=good` 且 `confidence≥0.5` 才算视觉可用 |
| 表情标签 | `quality=good`；非中性概率 ≥0.4；最多 3 个标签 |
| 对话消费 | `quality=good`；`score≥0.4`；只取最近 12 秒 |
| 关闭摄像头 | 立即发 `unavailable`，服务端清空，面板清空 |

### 3.4 验收清单（明天现场）

- [ ] 打开摄像头 3 秒内面板出现画面、帧率 10–15、质量/亮度有值
- [ ] 做笑、惊讶、皱眉，面板标签随之变化；移开脸 1.5 秒后标签消失
- [ ] 面板显示效价/唤醒度；对话回复语气随负向/高唤醒变化，但**不说**“我看见你……”
- [ ] 关闭摄像头：面板清空、服务端不再带旧标签进下一轮
- [ ] 对话连续 3 轮 2–3 句、不重复开场、每轮最多一个问句
- [ ] TTS 首包 <1 秒、吐字清楚、语速可接受；失败保留字幕
- [ ] PR #12 评审通过；本轮修改单独提交；`docs/model-lock.md` 已更新

### 3.5 明确不做/不能宣称

- 不宣称八类是“训练模型识别结果”；真权重未交付前只写规则版。
- 不把效价/唤醒度当诊断，不据此推断性格、病名、动机。
- 不用视觉决定抢话/该接未接；450 ms 停顿与等待延长 250 ms 仍未实现。
- 不把试听样本里的音色当成已授权商用音色；上线前按团队确认的授权范围使用。
