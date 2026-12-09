# 长对话优先：项目级复盘、分工调整与逐人改动清单（2026-12-09）

> **当前有效的组内要求以 [team-requirements-update-2026-12-09.md](team-requirements-update-2026-12-09.md) 为准。** 本文保留复盘证据与逐人分析，供解释“为什么这样分工”；两文冲突时按更新文执行。

> 本文回答三个问题：
> 1. 按“长对话是主场景”重新审视，现有分工哪里不够？
> 2. 整个项目现在到底卡在哪？
> 3. 六个人分别改什么、谁和谁对接、怎么验收？
>
> 外部调研依据、整体策略与项目取舍见 [long-dialogue-strategy-2026-12-09.md](long-dialogue-strategy-2026-12-09.md)。本文负责“谁改什么”，策略文负责“为什么这么改、哪些有依据”。
>
> 结论先行：**不是人不够，是“长对话”这一层没有 owner。** 现有分工按文件和功能切，每一个人都在自己的模块里做了短对话的合理实现；但长对话需要一条跨语音、视觉、对话、传输、界面的状态链，这条链目前没有主责人、没有合同、没有测试。把它补成一条正式的分层，比让任何一个人“再努力一点”都重要。

---

## 0. 一句话结论

现有系统是**短对话优化的系统**：

- 用户说一句，助手回一句；
- 700 ms 没声音就认为说完了；
- 一轮最多 3 句、180 字；
- 只看最近 12 条历史、最近 24 条视觉观察；
- 视觉只服务“下一句怎么回”。

长对话不是这个系统的放大版。用户会连续说 3–10 分钟，助手也会连续说 1–2 分钟；判断“还想不想说”要同时看听觉、视觉、文本；接住情绪要跨几十轮记住“上次停在哪”。这些能力当前分别散落在六个人手里，但没有一张统一的表说明：

- 谁生产 `engagement / turn_end_prob / affect_trend`；
- 谁消费 `utterance.speech_ms / pause_history`；
- 谁保证 `listening / waiting` 真的发到前端；
- 谁负责 T5/T6/T7 的自动化验收。

所以本次调整的核心不是“加功能”，而是**加一层职责**：

```
SessionState（多模态会话状态）
        ↓
TurnManager（listening / waiting / thinking / speaking）
        ↓
ResponsePlanner（brief / extended；先接住再问一个）
```

这一层由**陈尧武主责、王杰和王皓供数、施孔烨消费**；`app/transport.py` 只保留一个 owner；T5/T6/T7 各自有测试 owner。下面逐项展开。

---

## 1. 审计方法与证据口径

本次为**只读审计**，没有改任何代码、没有调用 TTS/GPU、没有跑长任务。范围包括：

- 设计文档：`docs/long-dialogue-adaptive-design-2026-12-09.md`、`docs/voice-training-rationale-2026-12-09.md`、`docs/一周技术路线与验收方案.md`；
- 代码：`app/`、`conversation/`、`wanghao/voice/`、`vision/runtime/`、`vision/training/`、`web/avatar-preview/`、`contracts/`、`tests/`；
- 分工文档：`docs/demo-development-baseline.md`、`docs/weekend-modules.md`、`docs/weekend-wire.md`、`docs/text-integration.md`。

文中每条问题尽量带 `文件:行`。**P0 = 12-20 冻结前必须完成；P1 = 冻结前尽量完成，做不完要明确降级；P2 = 冻结后/答辩前。**

一个必须先说的发现：**实验室 TTS 输出 22050 Hz，但 v1 契约的 `output_rate` 只允许 16000/24000**。这意味着定稿音色链路在真实浏览器里可能“代码全绿、演示无声”。这是当前最高优先级的静默故障，已放在陈尧武 P0 第一项。

---

## 2. 现有分工为什么不够

### 2.1 六个人各自的“短对话假设”

| 人 | 现在的合理实现 | 隐含的短对话假设 | 长对话一来就失效的地方 |
|---|---|---|---|
| **王皓** | ASR 流式、700 ms 端点、20 s 切段、逐句 TTS、固定 120 ms 句间停顿 | 用户说一两句；一轮回复两三句 | 3 分钟独白被切成约 9 段，每段一个新 `input_id`；extended 长回复没有段间停顿与队列 |
| **施孔烨** | 15 条确定性路由、policy 3 句/60 字、最近 12 条历史 | 一轮内容很短；十几轮就够 | 长独白只能接住最后一点；第 15 轮就记不住开头；没有会话摘要 |
| **陈尧武** | transport 单回合、12 s 截止、history 24、observations 24、1.5 s TTL | 一轮一个 final；视觉只服务当前回合 | 每个 ASR final 建一个回合并取消上一个；长回复超时；视觉趋势被 TTL 清掉 |
| **王杰** | 4 Hz 逐帧表情、affect/regions 已透传、动作事件 | 视觉只回答“下一句怎么回” | 没有 2 s/10 s/60 s 聚合；在场被等同于“嘴在动”；视线/头向/嘴闭合被丢弃 |
| **郭子毅** | 8 类单标签图像管线、fixture 权重、可复现训练骨架 | 一张图一个标签 | 没有 clip 聚合、没有校准置信度、没有 VA 输出、没有浏览器可用 ONNX |
| **陈跃权** | 单页单角色、单条 `#caption`、七态文案已写 | 一次只显示一句 | 文字模式下 8 句长回复只剩最后一句；用户长独白字幕被覆盖；没有“在听/留白” |

### 2.2 四个结构性缺口

**缺口一：长对话是跨文件状态机，但分工按文件切。**

`turn_taking.py` 是王皓写的，`transport.py` 是陈尧武的，`service.py` 是施孔烨的，`live-session.mjs` 是陈跃权的。长对话的“一次话语”要跨这四个文件才能成立，但没有任何一个人的职责描述里写着“保证这条链成立”。

**缺口二：`app/transport.py` 的归属冲突。**

`docs/一周技术路线与验收方案.md:343` 要求施孔烨把 transport 的 history 从 24 改到 80；同一份文档 `:359` 又把 `app/transport.py` 列为陈尧武负责。结果是：施孔烨改不了 deque，陈尧武不知道要接 `turn_taking`，两边都以为对方会做。这是 P0 的单点故障。

**缺口三：协议里早有 `listening / waiting`，但从来没人发。**

`contracts/events.v1.json:81-90` 已定义 `listening` 和 `waiting`；`web/avatar-preview/preview.mjs:14` 也写了“倾听/留白”文案。但 `app/transport.py` 只发 `preparing / speaking / ready / interrupted`。协议、前端、实现三边各做了一半，没有 owner 收口。

**缺口四：T5/T6/T7 没有测试 owner。**

现有测试覆盖短回合、记忆、规则、媒体；没有 3 分钟独白、50 轮会话、12 句 extended、自回声。`docs/voice-training-rationale-2026-12-09.md` 已经写明“T1–T4 不能代替 T5/T6”，但没人认领 T5/T6/T7 的自动化用例。

### 2.3 关键路径也要改

原路线把关键路径写成：

```
王杰（视觉）→ 陈尧武（传输）→ 施孔烨（对话）→ 王皓（语音）
```

这在“视觉先行”的短对话版本里成立。长对话 P0 的真实顺序是：

```
陈尧武：UtteranceBuffer + listening/waiting + 2000 字/12 s 放开
        ↓
王皓：ASR SegmentInfo/on_speech + TTS 分段 + 回声弱信号
        ↓
施孔烨：ctx.utterance 消费 + brief/extended + 上下文分档
        ↓
陈跃权：状态/字幕/长回复日志
```

王杰的 30 s/5 min 聚合、郭子毅的 labels.v2/VA 规格可以并行，但**不能挡在 P0 前面**。如果先等视觉训练，T5/T7 一定来不及。

---

## 3. 能力缺口矩阵

| 能力 | 现状（证据） | 长对话需要 | 主 owner | 配合 | 级别 |
|---|---|---|---|---|---|
| 用户长独白 | 每个 ASR final 建回合；`app/transport.py:367-368`；`stream.py:96-97` 700 ms/20 s | 片段合并、自适应 hold、只提交一次 | 陈尧武 | 王皓 | P0 |
| 用户开口/留白状态 | `on_speech` 已实现但未接线；`transport.py:340`；从未发 `listening/waiting` | 开口即 listening，静音 waiting，hold 到期 preparing | 陈尧武 | 王皓、陈跃权 | P0 |
| 长独白输入上限 | `transport.py:244` >2000 字直接 `INVALID_EVENT` | 语音合并文本 6000–8000 字；键盘仍 2000 | 陈尧武 | 施孔烨 | P0 |
| 助手 extended | `policy.yml:5` 3 句；`deadline.py:6` 12 s；`provider.py:58` 非流式 | 6–12 句/300–600 字/60–120 s/逐句出包 | 施孔烨 | 陈尧武、王皓 | P0 |
| 多模态结束判定 | 只看静音 700 ms；视觉 24 条/1.5 s；`service.py:705-764` 不读 affect | 听觉+视觉+文本，至少两模态一致才动作 | 陈尧武（SessionState） | 王杰、王皓、施孔烨 | P1 |
| 长会话记忆 | history 24 / 取 12 / 长条截中段；无摘要表 | 40/150 分档 + 七字段摘要 + 三层记忆 | 施孔烨 | 陈尧武 | P1 |
| 回声/打断 | 播放时 ASR 全量收音；只过滤播放句文本；`transport.py:360-372` | 半双工/回声门控；能量+内容双判；回接词不算 | 陈尧武 | 王皓、陈跃权 | P0 |
| 视觉长时状态 | 4 Hz 逐帧；无聚合；在场=嘴动；gaze/head 丢弃 | 2 s/10 s/60 s 聚合；presence/motion 分离 | 王杰 | 陈尧武、施孔烨 | P1 |
| 视觉消费 | `service.py:695` 仍从 8 类标签反推效价 | 优先读 `item['affect']`，标签只回退 | 施孔烨 | 王杰、陈尧武 | P1 |
| 12 类扩展 | `transport.py:425` `labels[:8]`；`service.py:633` 8 类白名单 | labels.v2 + family；未知类降权不整包丢 | 郭子毅 | 陈尧武、施孔烨 | P1 |
| 前端长回复 | 单 `#caption`；文字模式逐句 shown 后删除 | 助手日志/分句进度；用户实时字幕 | 陈跃权 | 陈尧武 | P0 |
| 契约 | `output_rate` 无 22050；vision optional 缺过程字段；无 listening 样例 | 只增 optional/枚举；贯通回归 | 陈尧武 | 王杰、王皓、陈跃权 | P0 |
| 验收 | T1 CER `not_run`；T3 首包 1.3–4.7 s；T5/T6/T7 未跑 | 离线 T5/T6/T7 + 真机首包/打断 | 陈尧武/施孔烨/王皓 | 全员 | P0/P1 |

---

## 4. 建议的新分工

### 4.1 一张表看清 owner

| 职责 | 主 owner | 供数/配合 | 回归 owner |
|---|---|---|---|
| `conversation/turn_taking.py`：hold 参数、`merge_segments`、`Utterance` 语义 | **王皓** | 施孔烨 review | 王皓 |
| `app/transport.py`：UtteranceBuffer 接线、hold 定时器、`listening/waiting/preparing`、2000→语音上限、deadline 分档、TTS 队列、回声门控状态、history 24→80 | **陈尧武** | 王皓（ASR/TTS）、施孔烨（mode）、陈跃权（状态语义） | 陈尧武 |
| 对话策略：`response_mode`、`brief/extended`、提示词、审核、hold/reflect/practice plan、安全扫描 | **施孔烨** | 陈尧武（ctx）、王皓（utterance 元数据/语气） | 施孔烨 |
| 长会话：上下文分档、会话摘要、三层记忆、矛盾检查、trace | **施孔烨** | 陈尧武（history/summary 通道） | 施孔烨 |
| 视觉运行时：`aggregate.js`、presence/motion、gaze/head/mouth/blink、事件时序、`vision_state` | **王杰** | 郭子毅（labels/阈值）、陈尧武（契约/透传） | 王杰 |
| 分类规格：labels.v2、clip 聚合参考、校准/OOD、VA 规格、ONNX+manifest | **郭子毅** | 王杰（推理壳/回放） | 郭子毅 |
| UI：七态、助手日志、用户实时字幕、长回复进度、时间线、降级徽标 | **陈跃权** | 陈尧武/施孔烨/王杰 | 陈跃权 |
| **SessionState 合并与过期** | **陈尧武** | 王杰（视觉分量）、王皓（听觉分量）、施孔烨（消费） | 陈尧武 |
| 事件合同 v1 的 optional 扩展与回放 | **陈尧武** | 王杰/施孔烨/陈跃权签字 | 陈尧武 |
| T5 用户长独白 | **陈尧武** | 王皓（ASR fixture） | 陈尧武 |
| T6 长会话 | **施孔烨** | 陈尧武（history/summary） | 施孔烨 |
| T7 助手长回复 | **施孔烨 + 王皓** | 陈尧武（deadline/队列）、陈跃权（播放/打断） | 王皓 |

### 4.2 三条新纪律

1. **transport.py 只有一个 owner：陈尧武。** 施孔烨需要 history 变长，提接口；王皓需要状态/上限，提接口；不直接改。
2. **协议字段和内部字段分开。** `turn.state`、`reply.text`、`reply.audio` 是协议；`ctx.utterance`、`reply.mode`、`ctx.session_state` 是内部字段。内部字段不要求升版，但必须有生产者和消费者，写进本文件第 6 节。
3. **每个 P0 PR 标题带 owner 和测试名。** 例：`feat(transport): UtteranceBuffer + listening/waiting [chen][T5]`。没有测试名的 P0 不合。

---

## 5. 逐人改动清单

> 下面是“要改什么”，不是“已经改了什么”。每项都建议单独 PR，按 P0 顺序合。

### 5.1 王皓（语音线）

**P0-1 ASR 片段元数据（`wanghao/voice/asr/stream.py`）**

- 新增 `SegmentInfo`：`input_id, text, is_final, start_t_ms, end_t_ms, last_voice_t_ms, voiced_ms, pause_ms, mean_rms, peak_rms, f0_*`。
- `_Segment` 累计 `voiced_samples / rms_sum / rms_peak / started_t_ms / last_voice_t_ms`；`_finalize` 通过可选 `on_segment(info)` 发出。
- `on_transcript(input_id, text, is_final)` 三参数旧签名保留，现有 11 项 ASR 测试必须全绿。
- `open_stream` 增加可选 `on_segment`；`end_silence_ms / max_segment_ms` 支持配置与运行时 setter。
- 验收：500 ms 语音 + 600 ms 静音，`voiced_ms` 480–520、`pause_ms` 580–620、`last_voice_t_ms` 等于最后一个 voiced 块；现有 `test_asr.py` 全绿。

**P0-2 `turn_taking.py` 定稿（`conversation/turn_taking.py`）**

- `Utterance` 补 `turn_id / last_voice_at / gaps / explicit_end`；`wait_ms` 用“最后一次发声”而不是 final 到达时刻。
- `hold_ms` 的参数只保留这一份；transport/service 不复制常量。
- 合并规则保持：去完全重复、≥2 字后缀/前缀重叠、中文补标点；保留用户原话，不润色。
- 验收：现有 8 条纯函数用例 + 新增“返回停顿”“明确结束”“片段 gap 不丢整段”用例。

**P0-3 TTS extended 节奏（`wanghao/voice/tts.py`、`app/media.py`）**

- `delivery_plan(texts, *, mode='brief', paragraph_starts=())`：brief 120 ms；extended 句间 120–200 ms、段间 300–500 ms。
- 句间停顿只通过 PCM 前补静音实现，不改 `seq/is_last` 语义。
- 与文档统一口径：代码 120 ms 起，叙述写 120–200 ms / 段间 300–500 ms；不再保留 250–450 ms 的旧说法。
- 验收：`test_media` 按 22050 Hz 精确断言静音长度；12 句样本段落边界与 `paragraph_starts` 一致。

**P0-4 回声弱信号与 T7 计时**

- 把 `on_speech(active, t_ms, level)` 接到 transport；播放期的能量作为回声门控的一路证据，不作为单独结论。
- 用 `tools/voice/stream_probe.py` 记录首包、打断停声的 P50/P95；T7 报告必须有样本数。
- 验收：外放回声脚本 0 次误打断；真实插话停声 P95 ≤300 ms；首包按 extended 第一句单独统计。

**P1**

- 长时听觉特征：`speech_rate_cps = 中文字符数 / voiced_ms`、停顿分布、能量趋势；写入 `ctx.acoustics`，不做情绪结论。
- 长独白积压：`max_backlog_ms` 4–6 s、溢出保留最新块、`AUDIO_GAP` 在未提交 utterance 内不向用户播“再说一次”。
- 自适应端点：`speech_ms > 10 s` 时 `end_silence_ms` 1000–1200，提交后恢复 700；20 s 切段仍保留。

### 5.2 施孔烨（对话/规则/记忆）

**P0-1 响应模式（`conversation/service.py`、`policy.yml`、`prompts/`）**

- 新增 `response_mode`：short（<80 字且 <15 s）、medium（80–300 字或 15–60 s）、long（>300 字或 >60 s）。
- 新增 `assistant_mode`：`brief` 默认；`extended` 只在“总结一下/教我/带我练/心理教育/收束”等明确触发时使用。
- `policy.yml` 增加两套 limits，**brief 不放松**：
  - brief：3 句、60 字/句、≤180 字、1 问；
  - extended：6–12 句、100 字/句、300–600 字、1 问、必须把话头交回用户、不允许建议/诊断。
- `generate.txt`：long 模式第一句概括 2–3 个具体点，第二句试探性命名感受，第三句只问一个开放问题；不逐条复述。
- `review.txt`：extended 检查结构完整、长度、只有 1 问、无诊断/用药/视觉推断；brief 仍按旧约束。
- 验收：1200 字三主题输入 → `response_mode='long'`，3 句含 ≥2 主题词、1 个问号；8 句/480 字 extended 保留全部句子；4 句或 2 问被拒；20 字输入仍是 short。

**P0-2 消费本轮元数据**

- `ctx['utterance']` 进入生成上下文：`speech_ms, pause_history_ms, segment_count, explicit_end, chars`。
- 长独白的安全扫描按**片段**做：`scan_fragment(text, recent_history, safety_flags)`，命中 `SAFETY_ROUTES` 时可在 hold 前插入一次预核准安全句；最终提交仍重新扫一遍合并文本。
- 验收：风险词只出现在第 2/3 段时，hold 前已返回 urgent、只插 1 次安全句、最终仍只提交 1 次；无风险独白 0 次插入。

**P0-3 接住情绪的最小计划**

- `_distress_cue` + `_response_plan` 返回 `hold / reflect / practice`。
- `hold`：≤2 句、0 问、不建议；仅文本线索命中，或 long 模式且至少两帧可靠低效价 + falling 才触发；单帧/单标签不触发。
- `policy.yml` 增加 `plans.hold` 的预核准 fallback（“我在。”“不用急着说完。”）。
- 验收：“一直想哭” → plan=hold、2 句、0 问、无“建议/应该”；单帧 sadness 仍只改 tone，不触发 hold。

**P1**

- 上下文分档：<40 轮全量；40–150 最近 40 + 摘要；>150 摘要 + 最近 20 + 检索。当前轮全文永远完整。
- 会话摘要：新增 `conv_summaries` 表与 `conversation/summary.py`，固定七字段：人物/事件/目标/承诺/禁忌/情绪走向/上次停在哪；每 10 轮更新；视觉标签、诊断、用药词禁止入库。
- 长条历史：头 300 + 尾 650 + `summary_ref`，不再静默“略去中段”。
- 视觉消费：`_observation_context` 优先读 `item['affect']`，标签只回退；regions/events 只做弱线索，不进 prompt 数值、不进记忆。
- 矛盾检查与 trace：`on_trace` 记录 route/mode/evidence/memory_ids/summary_ids；review 增加“与已确认事实矛盾”检查。
- 验收：第 50 轮能引用第 5 轮摘要；第 15 轮能复述开头；摘要七字段齐全；带 affect 的 model_result 不再走 `_affect_from_weights`。

### 5.3 陈尧武（Flask/传输/集成）

**P0-0 先修 22050 Hz 静默故障（最高优先）**

- `contracts/events.v1.json` 的 `output_rate` 增加 `22050`（只扩枚举，不改 version/required）。
- 同步 `examples.v1.json`、`tools/replay_contract.py`；`web/avatar-preview/connection.mjs` 增加 22050 的浏览器测试。
- 验收：lab 后端真实浏览器一轮，`reply.audio` 过校验并出声；16000/22050/24000 都接受；旧 24000 不回归。

**P0-1 UtteranceBuffer + 状态机（`app/transport.py`）**

- `LogicalSession` 增加 `utterance: Utterance|None`；首个 voiced 片段创建并绑定首个 ASR `input_id`；后续 final 只 `add()`，不再 `accept_text`。
- 主循环每 tick 检查 `utterance.wait_ms(monotonic())`；到期只调用一次 `accept_text(utterance.input_id, utterance.text, 'voice_input')`。
- 后续 ASR 片段 `input_id` 映射回 `utterance.input_id`；`transcript.is_final=false` 直到提交。
- 发 `turn.state`：首个 voiced → `listening`；静音未到 hold → `waiting`；提交 → `preparing`（THINKING 用 `preparing`，不新增枚举）。
- `turn_id` 复用 `last_turn_id`；避免 `live-session.mjs:191-199` 把新 turn_id 的 listening 当 next_turn 取消当前回合。
- 验收：3 分钟、9 个 final、5 次 0.6–1.5 s 停顿的回放，`accept_text` 恰好 1 次、`is_final=true` 恰好 1 次、状态序列含 `listening→waiting→preparing`、合并无重复。

**P0-2 长度、截止、队列**

- `accept_text` 区分来源：`voice_input` 上限 6000–8000 字；键盘 `input.text` 仍 2000。超长不截断，按句/块处理但保持同一 `turn_id`。
- `deadline.py` 增加 `turn_seconds(mode)`：brief 12 s，extended 60–120 s；`Turn.mode` 由 `reply.mode`/`ctx.response_mode` 决定。
- TTS 队列改为按句 in-flight：只对队首设首包 deadline（brief 3 s，extended 5–8 s），最多 2–3 句在途；`Queue(maxsize)` 按 12 句预算。
- `publish` 支持逐句/逐段：第一段先发 `reply.text` 并启动该句 TTS，不等待完整 JSON。
- 验收：12 句/600 字全链路 0 次 `TTS_UNAVAILABLE`、按序到达、首包 <2 s；brief 12 s 不回归。

**P0-3 回声门控**

- `Turn` 增加 `playing_text`（包含 pending 未播句）与 `echo_guard`；SPEAKING 期间 ASR partial/final 与播放文本做归一化相似度（≥0.6 或 ≥4 字连续子串）且能量不足 → 只计数，不 cancel、不 `accept_text`。
- 只有“前端 `turn.cancel(barge_in)`”或“连续 2 次非回声、非回接词、≥2 字”才进入新 utterance。
- 不做“播放中一律静音 ASR”，否则真打断丢失。
- 验收：外放回声脚本 0 次 accept/cancel；真人插话恰好 1 次 cancel + 1 个新 utterance；“嗯/好”不触发新回合。

**P0-4 history 与 SessionState 存储**

- `history` 24→80；assistant 按“轮”写一条（回合结束 join sentences），不按句写。
- 新增 `session_state`：`engagement / turn_end_prob / affect_trend / confidence / source / updated_at`；视觉/听觉分量合并，TTL 只降权不删窗口。
- `context()` 增加 `history_turn_count / summaries / session_state / utterance`（内部字段）。
- 验收：一次 12 句 extended 只新增 1 条 assistant history；60 s 回放后 SessionState 六字段齐全；重连后聚合仍在、原始人脸观察清空。

**P1**

- 契约 optional：`affect/regions/asym/intensity/events/gaze/head/mouth/blink`；`examples` 增加 listening/waiting 序列；`replay_contract` 校验已声明字段类型。
- `labels[:8]` 解除；未知 label 不整包丢。
- 已提交回合可撤回：preparing 且未 publish 时 barge-in，删除最后一条 user history，把 `committed_text` 重新放入新 Utterance。
- 重连/并发：utterance 带 generation/owner 校验；TTS 与生成分 executor；旧 tick 不得提交。

### 5.4 王杰（视觉运行时）

**P0-1 会话级聚合（`vision/runtime/aggregate.js` 新增）**

- `createSessionWindow({shortMs:2000, midMs:10000, longMs:60000})`，每帧喂 `{t_ms, facePresent, quality, gazeOn, mouthActive, affect}`，输出：
  `{engagement, affect_trend, presence_ratio, gaze_on_ratio, mouth_active_ratio, confidence, source:'vision-aggregate-v1', updated_at}`。
- 只发摘要，不存原始帧/关键点；固定环形缓冲，10 分钟内存不增长。
- 验收：30 s 静坐/说话/低头脚本，presence_ratio 与人工标注误差 ≤5%；30 s 无新 model_result 时 10 s/60 s 窗仍更新。

**P0-2 presence 与 motion 分离**

- 新增 `presence_at`（quality=good 且有人脸即刷新，1 Hz 心跳即可）与 `motion_at`（现有 mouth/head 语义）。
- `turn.state` 的 `expression=attentive` 改用 `presence_at`；关镜 1.5 s 内归零。
- 验收：静坐 30 s 不动嘴，presence 每秒刷新、expression 持续 attentive；关镜后 1.5 s 内归零；head_turn 不清空在场。

**P0-3 补齐 gaze/head/mouth/blink 并透传四处**

- 输出 `gaze:{on_screen,off_ms}`、`head:{yaw,pitch,roll}`、`mouth:{active,closed_ratio,silent_ms}`、`blink:{rate,last_ms}`；无虹膜关键点时 `gaze=null`，不编造。
- 同步四个重建点：`signals.pushModelResult` → `emit.toVisionFrame/assertVisionFrame` → `worker.classic.body.js` → `app/transport.py`；改完用 `tools/build_worker.mjs` 重新生成，不手改 `worker.classic.js`。
- 验收：同一录像两遍字段逐帧一致；视线看/不看与人工一致 >80%；事件 P95 ≤300 ms。

**P0-4 事件时序与质量心跳**

- 起止事件与 4 Hz 分类节流解耦；`pendingEvents` 加 `maxAgeMs`（约 400 ms），低质时 flush `phase:'end', reason:'quality_lost'`。
- quality 边沿/1 Hz 心跳带 `quality+reasons`，暗光/侧脸不动嘴也能报 low。
- `stop()` 自己发一条 `unavailable`，重复 stop 不双发。
- 验收：单次 lip_press 到事件 P95 ≤300 ms；低质 5 s 不产生 >1 个滞留事件；关镜后服务端 presence 归零。

**P1**

- 校准重采：亮度相对基线 >30% 或 |yaw| 持续 3 s 超阈值时重采 1.5 s；统一 `turnedYaw / yawOn / headPose` 量纲并加单测。
- 姿态：先显式 `posture_available:false`，不猜；中期接 Pose Landmarker 再发 `posture:{slump,still_ms}`。
- demo.html 增加 2 s/10 s/60 s 面板与“导出 60 s 摘要”，用于人工验收。

### 5.5 郭子毅（分类器/训练）

**P0-1 labels.v2 规格**

- 原八类为前缀，追加 `amusement / confusion / engagement / frustration`；每类含 `id/zh/family/definition/positive_example/confusable_with/au_evidence/emission_status/min_support`。
- `emission_status=active` 才进宏平均；`declared_unavailable` 单列，避免“声明但无数据”稀释指标。
- 验收：`label_ids()` 通过；八类前缀顺序不变；v2 仍兼容 `train.py --base-labels`。

**P0-2 clip 聚合参考实现**

- `aggregate(frames, windows_ms=[2000,10000,60000])`，每窗输出 `{window_ms,n_frames,valid_ratio,per_class{mean,max,persistence},affect,confidence,source}`。
- 单帧路径保持兼容；manifest 增 `unit:"clip"`、`window_ms`、`temporal_version`。
- 验收：30 帧 10 s 窗 sadness persistence≈0.33±0.07；旧单图/fixture 测试全绿。

**P0-3 置信度与 VA 规格**

- 验证集拟合 temperature scaling，manifest 写 `{method,T,ece_before,ece_after,n_val}`；输出 raw `score` 与 calibrated `confidence` 分离。
- 阈值与 `weak_candidate_min_score` 全部从 manifest 读，删除 `common.py:81` 字面量。
- OOD gate（人脸质量 + entropy/energy）判 `unknown`；evaluate 输出 ECE/Brier/reliability。
- 多任务 VA 头（CCC）输出 `affect{valence,arousal,confidence,source,version}`；adapter 透传，service 优先消费。
- 验收：10 bin ECE ≤0.05；60 张 OOD unknown ≥90%；同域 coverage ≥70%；affect 透传不丢。

**P1**

- 跨人/跨设备：annotations 增 `device_id/resolution/lighting/face_scale/crop_bbox`；`evaluate --group-by`；5-fold subject-disjoint；无 subject_id 时写 `generalization:not_estimable`。
- ONNX 导出 + manifest SHA + PyTorch↔ONNX 数值一致性；Worker 加载同一 manifest。
- 评估补 operating point、说话误报率、clip recall、端到端时延 P50/P95。

**边界**

- 当前没有真实图片、没有 subject_id、没有权重。只能交付规范、管道与合成/回放用例；**不得报告任何准确率**。
- 视觉能力边界写进 README：可见面部动作候选，不是真实情绪、不是诊断、不是测谎。演示口径不得称“训练模型已上线”。

### 5.6 陈跃权（2D 角色/前端）

**P0-1 助手长回复日志（`web/avatar-preview/*`）**

- `index.html` 的舞台面板增加 `#assistant-log`（`<ol role="log">`）；`reply.text` 到达即 append，`complete()` 只更新高亮、不删 DOM。
- 文字模式/TTS 降级时不再递归“立即 shown 下一句”；`#caption` 显示“第 n/共 N 句”，用户可回看。
- 验收：8 条 reply.text、audioOutput=false，DOM 有 8 行、8 句全在、每句 shown 恰好 1 次；TTS_UNAVAILABLE 后仍保留 8 行。

**P0-2 `listening / waiting` 端到端**

- 服务端发 `listening/waiting/preparing`；前端 `applyEvent` 只允许 `preparing/speaking` 且 turn 更新时取消旧播放；`listening/waiting/ready/closing` 不触发取消。
- `/integration` 页增加七态映射；`contracts/examples.v1.json` 增加 listening/waiting 回放样例。
- 验收：3 分钟回放，首个 voiced 后 300 ms 内 `data-state=listening` 且文案含“倾听”；静音后“留白”；hold 到期只提交 1 次；期间旧回复不被取消。

**P0-3 用户实时字幕**

- `drafts: Map<input_id,{text,updated}>`，partial 按 input_id 累积/合并；主字幕区显示“你：…”，`#transcript` 改 append-only `role=log`。
- final 后只追加 1 条用户消息；迟到旧 input_id 不覆盖当前字幕。
- 验收：9 个 partial + 1 final，文本长度单调增长、含首段和末段、无重复。

**P0-4 长会话时间线（可先占位）**

- 新增 `#session-timeline`：摘要卡七字段 + 最近轮次；数据源为 `session.summary` 可选事件或 `GET /api/sessions/{id}/summary`；bootstrap 增加可选 summary。
- 摘要未生成时显示“暂无摘要，聊几轮后生成”，不报错。
- 验收：50 轮回放后显示七字段与“上次停在哪”；刷新同 session 内容一致。

**P1**

- 状态防抖：`complete()` 前算 `remaining`，只有 `remaining===0` 才回 `listening`；8 句 extended 状态翻转 ≤2 次。
- 首句等待 ≥6 s 或由服务端下发 `audio_deadline_ms`；等待期显示“语音准备中…”，不要提前标 shown。
- 打断裁定默认移服务端：本地 VAD 只 advise，显式“打断”按钮才立即停声；20 次外放/耳机实测 0 次回接/回声误停。
- 视觉降级徽标：`#stage-status` 显示“视觉：正常/低质量/不可用·仅听觉与文字”，`aria-live=polite`。
- 长思考：`#thinking` 三点动画 + 5 s 后“还在想，可以打断”；`prefers-reduced-motion` 下只显示文字。

---

## 6. 接口与合同：谁产出、谁消费

### 6.1 内部字段（不改事件合同）

| 字段 | 生产者 | 消费者 | 说明 |
|---|---|---|---|
| `SegmentInfo{voiced_ms,pause_ms,last_voice_t_ms,mean_rms,peak_rms,f0_*}` | 王皓 ASR | 陈尧武 transport | 通过 `on_segment`；旧 `on_transcript` 保持 |
| `ctx['utterance']{input_id,speech_ms,pause_history_ms,chars,segments,gaps,explicit_end}` | 陈尧武 | 施孔烨 | 决定 response_mode/assistant_mode/安全扫描 |
| `ctx['acoustics']{utterance,recent}` | 陈尧武 | 施孔烨 | 语速/停顿/能量趋势，不做情绪结论 |
| `reply['mode']='brief'|'extended'` | 施孔烨 | 陈尧武、王皓 | 决定 deadline、TTS 停顿、队列预算 |
| `reply['paragraph_starts']` | 施孔烨 | 王皓 media | extended 段间 300–500 ms |
| `ctx['session_state']{engagement,turn_end_prob,affect_trend,confidence,source,updated_at}` | 陈尧武合并 | 施孔烨 | 王杰供视觉、王皓供听觉 |
| `ctx['vision_state']{presence_ratio,gaze_on_ratio,mouth_active_ratio,...}` | 王杰聚合 | 陈尧武、施孔烨 | 只存摘要，不存原始帧 |
| `ctx['summaries']` / `ctx['profile']` | 施孔烨 memory | 施孔烨 service | 三层记忆；视觉标签不入库 |
| `turn.state{turn_id,state,reason}` | 陈尧武 | 陈跃权 | `listening/waiting/preparing` 复用现有枚举 |

### 6.2 协议（`contracts/events.v1.json`，只增 optional/枚举）

| 变更 | owner | 同步 |
|---|---|---|
| `output_rate` 增加 22050 | 陈尧武 | `examples.v1.json`、`replay_contract.py`、`connection.mjs` 测试 |
| `vision.event.optional` 增加 `affect/regions/asym/intensity/events/gaze/head/mouth/blink` | 陈尧武 + 王杰 | 四处重建点 + `replay_contract` 类型校验 |
| `turn.state` 增加 listening/waiting 样例 | 陈尧武 | `examples.v1.json`、前端测试 |
| `reply.text` 可选 `sentence_index/sentence_count`（如果前端需要） | 陈尧武 + 陈跃权 | 旧客户端忽略 |
| `session.summary` 可选事件（如果选事件而非 HTTP） | 陈尧武 + 施孔烨 | bootstrap/前端 |

### 6.3 不能破的线

- `events.v1.json` 的 `version` 保持 1；不新增必填字段；`turn_state` 七枚举不改义，THINKING 用 `preparing`。
- `input_id` 在整段话语内稳定；`is_final=true` 只在 hold 到期/明确结束时发一次；合并文本不润色。
- `reply.text` 先于同句 `reply.audio`；`seq` 每句从 0 单调递增、`is_last` 恰好一次；22050 必须先被合同接受。
- `turn.cancel` 双向语义不变：取消后不再发 `reply.text/audio/scene.set`；迟到结果丢弃。
- 安全句只来自 `policy.yml` 的 `SAFETY_ROUTES`；审核 fail-closed；视觉标签/分数/来源不进用户文案或记忆。
- 原始帧/关键点不出浏览器、不落库；视觉推断只进当前会话；摘要不写创伤原文与视觉标签。
- 现有 Python/前端测试全绿；任何字段/状态改动带一条贯通回归。

---

## 7. 全项目审视：单点、风险与边界

### 7.1 五个单点

1. **22050 Hz 契约缺口**：最高优先级，静默无声，必须先在真实浏览器验。
2. **`transport.py` 归属冲突**：UtteranceBuffer、history、状态机三处会互相等待。
3. **回声门控无 owner**：过滤太弱自打断，太强吃真打断；必须能量+内容双证据。
4. **SessionState 无实现**：没有它，“至少两模态一致才动作”只是文档。
5. **T5/T6/T7 无自动化**：改完无法证明没退化，答辩当天才暴露。

### 7.2 四个项目级风险

- **关键路径顺序错了**：先等视觉训练会拖死 T5/T7。正确顺序是 transport → 语音元数据 → 对话策略 → 前端；视觉聚合并行。
- **M4 并发**：ASR + Qwen + TTS + Chrome/MediaPipe 同时跑，RTF 可能 >1；3–10 分钟连续输入会放大 2 s 积压。先做 1.3× 慢后端压测，再定 `max_backlog`。
- **首包口径矛盾**：实验室 TTS 实测 1.3–4.7 s，验收写 <900 ms。extended 逐句流水线能改善“第一句开口”，但单句首包预算必须实测后统一写。
- **摘要与隐私**：会话摘要可能把创伤原文或视觉标签写进跨会话档案；必须固定七字段、限长、禁用词、来源、删除与同意策略。

### 7.3 伦理与能力边界

- 不做诊断、不做测谎、不读心、不替代专业咨询。
- 视觉是概率性弱线索，必须带 `confidence/source`；与用户自述冲突时以自述为准。
- `affect/engagement` 不写记忆、不进摘要、不作为诊断依据。
- 高风险走已核准安全流程；热线/资源未核准前不编造。
- 长对话原文默认不落库；先摘要，原文按同意与用途管理。

---

## 8. 验收：T5/T6/T7 与冻结线

### 8.1 三组必须自动化的测试

| 测试 | owner | 断言 |
|---|---|---|
| `tests/integration/test_long_dialogue.py`（T5） | 陈尧武 | 3 分钟/9 final/5 次停顿：`accept_text` 恰好 1 次；提交前 0 条 `reply.text`；状态含 `listening→waiting→preparing`；合并无 ≥4 字重复、无中段丢失；`AUDIO_GAP` 不向用户播“再说一次” |
| `tests/conversation/test_long_session.py`（T6） | 施孔烨 | 50 轮：第 15 轮复述开头；第 50 轮引用第 5 轮摘要；每 10 轮重复提问 ≤1；摘要七字段齐全；跨重启可读；无来源句 0 |
| `tests/integration/test_extended.py`（T7） | 施孔烨 + 王皓 | 6–12 句/300–600 字；结构“概括→2–3 重点→练习/下一步→1 问”；首包 <2 s；段间 300–500 ms；打断停声 P95 ≤300 ms；自回声误打断 0；>600 字被拒 |

全部离线运行：假 ASR、stub provider、stub TTS；不依赖真人录音/GPU/TTS 服务。

### 8.2 冻结线（2026-12-20）

必须同时满足：

- [ ] 22050 Hz 在真实浏览器出声；16000/22050/24000 契约测试全绿。
- [ ] T5/T6/T7 离线全绿；现有 Python/前端测试不回归。
- [ ] 3 分钟独白只提交 1 次；`listening/waiting` 前端可见。
- [ ] extended 300–600 字可用，首包 <2 s，打断停声 P95 ≤300 ms，回声 0。
- [ ] `history` 80 + 摘要七字段可用；第 50 轮能引用第 5 轮。
- [ ] 关摄像头/低质量时主舞台有降级提示；视觉不可用退回听觉+文本。
- [ ] 文档口径统一：observations 24、句间 120–200 ms、段间 300–500 ms、打断 300 ms（演示 500 ms）。

### 8.3 答辩前（2026-12-28）

- 3 分钟演示脚本：正常短对话 → 3 分钟长独白（只回一次）→ extended 总结/练习 → 打断 → 关摄像头降级 → 长会话“上次停在哪”。
- 每条演示路径都有降级：无网/无摄像头/无 TTS 凭据。
- 报告分两栏：工程验收（可测数字）与心理适当性验收（小样本主观评分），不混写。

---

## 9. 排期建议（12-09 → 12-20）

| 日期 | 主线（P0） | 并行 |
|---|---|---|
| 12-09 ~ 12-11 | 接口冻结：`SegmentInfo`、`ctx.utterance`、`reply.mode`、`session_state` 字段表；22050 契约修复；`UtteranceBuffer` 骨架 | 王杰 `aggregate.js`；陈跃权助手日志；郭子毅 labels.v2 草案 |
| 12-12 ~ 12-15 | T5 跑通：合并、hold、listening/waiting、2000→6000、只提交一次；brief 不回归 | extended policy/提示词；王杰 presence/motion；前端用户字幕 |
| 12-15 ~ 12-18 | T7 跑通：extended 6–12 句、逐句 TTS、60–120 s、回声门控；T6 摘要/分档 | 视觉 affect 消费；labels 不截断；合同 optional/replay |
| 12-18 ~ 12-20 | 冻结：T5/T6/T7 全绿、真机首包/打断、浏览器 22050、文档口径 | 只修 bug，不加功能 |
| 12-21 ~ 12-28 | 演示脚本、降级路径、报告两栏、答辩彩排 | 视觉长窗口 demo、分类边界说明 |

**不建议在 P0 期间做**：T2/T4 主观实验、GPU 重训、音色再验证、全量 12 类训练。它们会挤占冻结前最稀缺的联调时间。

---

## 10. 不做什么

- 不把 `max_sentences` 全局放宽到 12；brief 的 3 句/180 字不放松，extended 必须 mode-scoped。
- 不把“长对话”做成“助手默认长篇”；extended 只在用户明确需要时出现，且必须把话头交回用户。
- 不在播放时全局静音 ASR；那会吃掉真实打断。用能量+内容双证据。
- 不把视觉标签、分数、`model_version` 写进用户文案、记忆或摘要。
- 不为了“接住”逐条复述用户全部内容；那像客服工单。
- 不在用户哭/沉默时急着填满；沉默是陪伴的一部分。
- 不在没有真实数据/权重时报告分类准确率；规则输出不叫“训练模型”。
- 不把长独白原文默认落库；先摘要，原文按同意与用途管理。

---

## 11. 需要拍板的三件事

1. **是否按本文重划 owner**：`app/transport.py` 归陈尧武；`turn_taking.py` 归王皓；SessionState 归陈尧武；T5/T6/T7 分别归陈尧武/施孔烨/施孔烨+王皓。
2. **是否接受“合同只增 optional/枚举”**：22050、视觉过程字段、listening/waiting 样例；不升 v2、不改必填。
3. **P0 范围是否就按第 9 节**：先 T5，再 T7，最后 T6；视觉聚合并行但不挡主链。

这三件事定了，六个人就可以按第 5 节各自开工；没有定之前，最容易发生的是“每个人都改了自己那一段，但链路上还是断的”。

---

## 12. 业界依据与本文的边界（2026-12-09 补）

### 12.1 先坦白

上一版是**代码审计 + 项目设计**，不是外部调研。它回答的是“按长对话目标，当前代码缺什么”，不是“业界已经证明应该这么做”。这次补做了一轮公开资料核对，结论分三层：

- **A 层：有明确生产系统/官方文档依据。** 主要是自适应端点、语义轮次检测、打断/回声、长会话记忆。
- **B 层：有论文或临床规范依据，但不是“业界标准产品”。** 主要是咨询中的长话轮、总结/反映、多模态轮次线索。
- **C 层：没有外部依据，属于本项目的工程假设。** 所有具体毫秒数、字数、阈值、七字段摘要，都是待验证参数，不能写成“业界最佳实践”。

### 12.2 A 层：生产系统已经在做的事

| 能力 | 业界做法（官方文档） | 和本文的对应 | 要注意的差异 |
|---|---|---|---|
| 自适应端点 | OpenAI Realtime 的 **Semantic VAD** 用轮次检测模型判断“是否说完”，`eagerness` 低/中/高对应最长等待约 8/4/2 秒；**Server VAD** 的 `silence_duration_ms` 默认 500 ms | 本文的 900/1600/2200 ms、按话语长度和停顿习惯调整 | 我们的上限 3000 ms 比 OpenAI `low` 的 8 s 更保守；我们用的是规则函数，不是语义模型 |
| 动态端点 | LiveKit 的 **dynamic endpointing** 用会话内“轮间/话轮间停顿”的指数移动平均，在 `min_delay/max_delay` 内自适应；默认 `min_delay=0.5 s` | 本文的“本段有过 >800 ms 停顿又继续 → +300 ms” | 业界用会话统计，我们目前只用单段 `pause_history`，样本更少 |
| 语义轮次检测 | Pipecat 的 **Smart Turn** 用模型读语调/语言线索，而不是只看 VAD；默认配 Silero VAD、`stop_secs≈0.2 s` | 本文的“句尾话语标记 + 文本 + 停顿” | 我们没有专门的 turn-detector 模型，规则只能算轻量替代 |
| 两级结束 | Deepgram 建议 `endpointing` 300–500 ms 用于快速出字，`utterance_end_ms` 约 1000 ms 作为“这句话真的结束”的兜底；另有 `SpeechStarted` 事件用于即时打断 | 本文的“短句快速路径 + 长独白 hold” | 业界把“转写分段”和“话轮结束”分开；本文也是这么设计的 |
| 静音阈值 | Gemini Live API 的自动活动检测有 `silence_duration_ms`、起止灵敏度；Firebase 文档给出约 800 ms 的默认值 | 本文把长独白的端点从 700 ms 调到 1000–1200 ms | 800 ms 已经是业界常见默认，700 ms 偏快 |
| 轮次耐心 | ElevenLabs Agents 有 `turn_timeout`（默认 7 s）、`turn_eagerness`（patient/normal/eager）、打断忽略词 | 本文的“长独白多等、短问答快回、回接词不算打断” | 业界把“耐心”做成产品参数；我们的参数应可配置，不应写死 |
| 打断与误打断恢复 | LiveKit 区分真实打断与 backchannel（“mm-hmm/yeah”），并有 `resume_false_interruption`：误判后从原处继续；Gemini 用 `START_OF_ACTIVITY_INTERRUPTS` 控制 barge-in | 本文的“能量+内容双判、回接词不算、停声 P95≤300 ms” | 本文目前只做“停声”，没有做“误打断后续播”；这是可以补的 |
| 全双工 | Moshi 用双流语音模型同时听和说，支持重叠说话与打断，理论延迟 160 ms | 证明“边听边说/自然打断”技术上可行 | 它是研究模型，不是本项目可直接落地的生产方案；我们仍是 ASR→LLM→TTS |
| 长会话记忆 | MemGPT/Letta 用分层记忆管理长对话；OpenAI Agents SDK 的 session 支持历史持久化与 compaction；LangGraph 区分短期 thread memory 与长期 store，并提供 running summary；Anthropic 的 memory tool 配 compaction/context editing | 本文的三层记忆、每 10 轮摘要、七字段 | “分层/摘要”有依据；**具体七字段是我们定的**，不是业界标准 |
| 咨询微技能 | 动机式访谈（MI）的 OARS：Open questions、Affirming、Reflecting、Summarizing；总结被定义为“把多次来访者陈述提炼成要点”的反映性倾听 | 本文的“先概括 2–3 点，再试探性命名感受，只问一个开放问题” | 这是临床沟通依据，不是语音产品指标；不能把它等同于“长回复越多越好” |

### 12.3 B 层：有研究/临床依据，但不是产品标准

- **咨询里确实存在长话轮。** 对真实心理治疗会话的计算语言学研究观察到：治疗师在会话后段使用更长的话轮、语速更快；治疗师与来访者的话轮时长/语速会随时间收敛。这说明“助手偶尔长输出”在咨询语境里不是异常，但**没有**研究给出“300–600 字”这个产品参数。
- **总结/反映是循证微技能。** MI 的 OARS 把 summarizing 作为核心技能，用于提炼内容、处理矛盾、标记阶段转换。本文的 extended 结构（概括→重点→练习/下一步→一个问题）借用了这个思路，但具体句式和长度仍需小样本验证。
- **多模态轮次线索有研究支持。** Kurata 等（INTERSPEECH 2023）把视线、嘴部、头部视觉特征与声学/语言特征结合，端到端轮次预测 AUC 从 0.896 提到 0.920，其中眼动贡献大于嘴/头；ACL 2025 的 MM-VAP 也报告视觉线索（表情、头姿、视线）能提升预测；Holler 等（2023）发现注视和手势参与话轮转换协调。**但研究也有张力**：Jachmann & Staudte 的实验发现人类预判话轮结束主要靠语言内容，代理的注视方向/时机影响不大。所以视觉应作为**加权弱线索**，不宜做成硬门槛。
- **对话式心理干预有初步 RCT，但边界很清楚。** Woebot 2017 的 RCT（N=70，2 周）报告 PHQ-9 下降和满意度提升；但样本小、周期短、有利益冲突。APA 2025 健康 advisory 明确说这类产品整体“证据基础很少、缺乏专家输入和上市后监测、不受医疗隐私法约束”。这支持我们保留“不诊断、不替代咨询、危机转介”的边界，**不支持**“长对话本身有疗效”的强主张。

### 12.4 C 层：没有外部依据、必须自己验证的参数

以下都是本项目的工程假设，不应在报告里写成“业界标准”：

- `hold` 的 900/1600/2200 ms、`min 600 / max 3000`、返回停顿 +300、话语标记 +600、问助手 −400。
- “持续 20–30 秒无人脸/无动作/无语音才算离开”。
- extended 的 6–12 句、300–600 字、60–120 秒回合截止。
- 摘要七字段（人物/事件/目标/承诺/禁忌/情绪走向/上次停在哪）。
- “至少两个模态一致才动作”。
- 视觉聚合的 2 s/10 s/60 s 窗口、`engagement/turn_end_prob` 的具体阈值。
- 回声相似度 ≥0.6、连续 2 次非回声、≥2 字等判定。
- 11 类/12 类标签的具体集合与 `min_support`。

这些参数的正确性只能靠 T5/T7 的脚本化回放、真实设备计时、5–7 人小样本主观评分来定；不能靠引用厂商文档来证明。

### 12.5 这些依据对设计的三个实际修正

1. **长独白的 `max_hold` 不应死卡 3 秒。** OpenAI Semantic VAD 在 `low` 下可等约 8 秒；我们的 3 秒上限会让“用户停 4 秒想事情”仍被提交。建议：短/中对话保持 3 秒上限；`speech_ms>60 s` 或检测到“话语标记+返回停顿”时，允许 4–6 秒；更好的做法是 P1 接一个轻量 turn-detector（文本/韵律），而不是无限加规则。
2. **打断不要只靠文本子串。** LiveKit/Pipecat 的做法是 VAD/能量 + 轮次模型 + 误打断恢复；本文的“播放句相似度过滤”只是最低成本版本。P0 先做能量+文本双证据；P1 补“误打断后从原处续播”，否则用户一声咳嗽就会丢掉半段长回复。
3. **视觉不要做成硬门槛。** 研究支持视觉提升轮次预测，但生产系统大多仍以音频+文本为主，且视觉可能不可用。本文的“至少两个模态一致”应降级为“一个强模态 + 一个佐证模态，按 confidence 加权”；摄像头不可用时，听觉+文本仍可提交，只是置信度降低。
4. **extended 仍然是例外，不是默认。** 业界语音助手的主流优化方向是短、快、可打断；咨询语境才需要偶尔长输出。本文保留“显式触发 + 必须交回话头”是对的，不能因为引用了 MI 就把长回复做成默认。

### 12.6 依据分级怎么读

- **A 层（官方文档）** 能证明“这个能力在生产系统里存在、参数大致怎么设”，不能证明“它对心理陪伴有效”。
- **B 层（论文/临床规范）** 能证明“咨询里有长话轮、总结/反映是循证微技能、多模态线索有预测价值”，不能证明“我们的具体实现会有效”。
- **C 层（本项目假设）** 必须通过 T5/T6/T7 和小样本主观评分验证；验证前只能叫“设计假设”，不能叫“业界最佳实践”。

### 参考来源

**语音轮次/端点/打断**

- OpenAI, *Voice activity detection (VAD)*: https://developers.openai.com/api/docs/guides/realtime-vad
- OpenAI, *Realtime client events*（`turn_detection` / `semantic_vad` / `eagerness`）: https://developers.openai.com/api/reference/resources/realtime/client-events
- LiveKit, *Turns overview*: https://docs.livekit.io/agents/logic/turns/
- LiveKit, *Turn detector*（dynamic endpointing / `min_delay`）: https://docs.livekit.io/agents/logic/turns/turn-detector/
- LiveKit, *Turn-taking tuning*（adaptive interruption / false interruption）: https://docs.livekit.io/agents/logic/turns/tuning/
- Pipecat, *Smart Turn overview*: https://github.com/pipecat-ai/docs/blob/main/api-reference/server/utilities/turn-detection/smart-turn-overview.mdx
- Pipecat, *User turn strategies*: https://github.com/pipecat-ai/docs/blob/main/api-reference/server/utilities/turn-management/user-turn-strategies.mdx
- Google, *Gemini Live API reference*（automatic activity detection / `silence_duration_ms` / `START_OF_ACTIVITY_INTERRUPTS`）: https://docs.cloud.google.com/gemini-enterprise-agent-platform/reference/models/live-api
- Firebase, *Configuration options for the Live API*（约 800 ms 默认静音）: https://firebase.google.com/docs/ai-logic/live-api/configuration
- Deepgram, *Endpointing*: https://developers.deepgram.com/docs/endpointing
- Deepgram, *End of speech detection*（`utterance_end_ms`）: https://developers.deepgram.com/docs/understanding-end-of-speech-detection
- Deepgram, *Speech Started*（`vad_events`）: https://developers.deepgram.com/docs/speech-started
- ElevenLabs, *Conversation flow*（`turn_timeout` / `turn_eagerness` / interruption）: https://elevenlabs.io/docs/eleven-agents/customization/conversation-flow

**长会话记忆**

- Packer et al., *MemGPT: Towards LLMs as Operating Systems* (arXiv:2310.08560): https://arxiv.org/abs/2310.08560
- OpenAI, *Reuse memory and history across sessions*: https://developers.openai.com/api/docs/guides/agents-api/sessions/memory-and-history
- OpenAI Cookbook, *Context Engineering — Short-Term Memory Management with Sessions*: https://developers.openai.com/cookbook/examples/agents_sdk/session_memory
- LangGraph, *Memory overview*: https://langchain-ai.github.io/langgraph/concepts/memory/
- LangGraph, *Add summary conversation history*: https://langchain-ai.github.io/langgraph/how-tos/memory/add-summary-conversation-history/
- Anthropic, *Memory tool*: https://platform.claude.com/docs/en/agents-and-tools/tool-use/memory-tool

**咨询/心理依据**

- NIDA, *Motivational Interviewing — The OARS Model*: https://nida.nih.gov/sites/default/files/oarsessentialcommunicationtechniques.pdf
- NCBI Bookshelf, *Motivational Interviewing as a Counseling Style* (Miller & Rollnick): https://www.ncbi.nlm.nih.gov/books/NBK571068/
- Pacella et al., *A computational approach to measure the linguistic characteristics of psychotherapy timing, responsiveness, and consistency*: https://www.nature.com/articles/s44184-022-00020-9
- Fitzpatrick et al., *Woebot RCT*, JMIR Mental Health 2017: https://mental.jmir.org/2017/2/e19/
- APA, *Health advisory: Use of generative AI chatbots and wellness applications for mental health* (2025): https://www.apa.org/topics/artificial-intelligence-machine-learning/health-advisory-chatbots-wellness-apps

**多模态轮次/全双工**

- Kurata et al., *Multimodal Turn-Taking Model Using Visual Cues for End-of-Utterance Prediction*, INTERSPEECH 2023: https://www.isca-archive.org/interspeech_2023/kurata23_interspeech.html
- Lee & Deng, *Online Multimodal End-of-Turn Prediction for Three-party Conversations*, ICMI 2024: https://graphics.cs.uh.edu/wp-content/papers/2024/2024-ICMI-OnlineTurnPrediction.pdf
- Holler et al., *Turn-taking in human face-to-face interaction is multimodal*, Phil. Trans. R. Soc. B 2023: https://pmc.ncbi.nlm.nih.gov/articles/PMC9985971/
- Kyutai, *Moshi: a speech-text foundation model for real-time dialogue* (arXiv:2410.00037): https://arxiv.org/abs/2410.00037
