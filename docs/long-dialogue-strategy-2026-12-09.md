# 长对话优先：外部调研结论、整体策略与项目调整（2026-12-09）

> 本文回答三个问题：
> 1. “长对话优先”这个判断，业界和临床研究支持到什么程度？
> 2. 基于这些证据，项目的整体策略应该是什么？
> 3. 现有六人分工、代码和验收要怎么调整？
>
> 配套文档：
> - 场景与交互设计：[long-dialogue-adaptive-design-2026-12-09.md](long-dialogue-adaptive-design-2026-12-09.md)
> - 分工复盘与逐人清单：[long-dialogue-division-review-2026-12-09.md](long-dialogue-division-review-2026-12-09.md)
>
> 调研时间：2026-12-09。调研方式：7 个并行只读调研，覆盖轮次/打断、长会话记忆、临床与安全、多模态、中文语音、评估方法、架构与成本；优先官方文档、同行评审论文和监管原文，厂商博客只用于说明“生产上怎么做”，不当作有效性证据。

---

## 0. 一页结论

1. **“长对话是主场景”成立，但“长对话优先”不等于“助手每轮都长回复”。** 咨询中确实存在来访者长独白和咨询师长话轮，但长话轮的功能是总结、反映、心理教育，不是默认长篇。项目应把“用户能说完、不被打断、被接住”作为第一目标，把 `extended` 长回复保留为显式触发的第二模式。

2. **当前系统最大的问题不是 TTS，也不是音色，而是“轮次层”缺失。** ASR 20 秒切段被当成话轮、700 ms 静音被当成结束、前端用新 turn_id 会误取消当前回合——这些会让用户在长独白中被反复抢话。这是长对话“裂开”的第一原因。

3. **生产语音 Agent 的共识是分层：VAD → endpointing → turn detection → interruption handling。** 没有一家生产系统把“静音多少毫秒”当作唯一判据。OpenAI、LiveKit、Deepgram、ElevenLabs、AssemblyAI 都在静音之上加语义/韵律判断；LiveKit 和 Pipecat 都提供中文轮次模型。我们的自适应 hold 方向正确，但目前只有规则，缺少“话语聚合 + 状态机 + 误打断恢复”这一层。

4. **长会话记忆的共识是“有界历史 + 滚动摘要 + 可追溯来源”，不是无限堆上下文。** MemGPT、OpenAI Sessions、LangGraph、Anthropic memory/compaction 都是这个方向。我们的三层记忆和七字段摘要方向对，但必须补 provenance、限长、以及“摘要不得写入创伤原文/视觉标签”。

5. **视觉是弱线索，不是硬门槛。** 多模态研究里视觉对轮次结束有增益（Kurata 2023：AUC 0.896→0.920；MM-VAP：79%→84%），但人类预判主要依赖语言内容，生产系统仍以音频/文本为主。视觉应做“参与度/是否还想说”的连续弱信号，不做离散情绪断言，也不作为结束回合的必要条件。

6. **临床证据不支持“长对话本身有疗效”。** MI/OARS 的反映与总结有循证依据；对话式干预短期效应量约 g≈0.29，且证据质量参差；APA 2025 明确指出通用 GenAI 心理产品“几乎没有证据基础、专家输入或上市后监测”。项目只能承诺工程可靠性与主观适当性，不能宣称疗效。

7. **架构不要动。** 继续现有级联 ASR→LLM→TTS + Flask/WebSocket，目标是“流式级联”（ASR partial、LLM 逐句、TTS 逐句）。两周内不迁移 LiveKit/Pipecat/OpenAI Realtime，不做全双工 S2S。Moshi 的 160 ms 是研究模型口径，不是本项目的验收线。

8. **产品形态应是“语音优先 + 文本镜像 + 可选 2D avatar”。** 真实使用中混合（语音+文本）比纯语音常见；文本是噪声、隐私、可达性和长回复回看的降级路径。avatar 是参与度装饰，不是疗效来源。

9. **两周项目的最小可信评估是四层：确定性工程回放、脚本化记忆探针、小样本人工安全裁定、5–7 人可用性/适当性。** 可信度来自预注册口径、固定 fixture 和冻结后不改指标，不是指标数量。T5/T6/T7 必须各有 owner。

10. **项目调整的核心是“补一层、砍三件”。** 补 TurnManager/UtteranceBuffer/SessionState 这一层；砍全双工 S2S、视觉情绪训练、avatar/音色再打磨。其余改动围绕“不抢话、不丢开头、回应有节奏”三件事。

---

## 1. 调研方法与证据分级

### 1.1 为什么先分级

这个项目最容易犯的错误，是把“某厂商文档里的默认值”写成“业界标准”，再把“业界标准”写成“临床有效”。评审一问来源就站不住。因此本文所有结论标注证据层级：

| 层级 | 含义 | 本文用法 |
|---|---|---|
| **A** | 官方文档、标准原文、监管法规、同行评审的系统综述/RCT | 可以作为工程约束或合规依据 |
| **B** | 单篇同行评审论文、有方法说明的基准、临床指南 | 可以支持方向，不能单独支撑产品声明 |
| **C** | 厂商博客/自测基准、工程经验、本项目假设 | 只能说明“生产上这么做”，或明确标注“待验证” |

### 1.2 本次调研的边界

- 没有做中文普通话轮次间隔的毫秒级标定；没有找到可靠的中文“被理解感/共情”量表。
- 没有做本项目目标用户（中文、非临床、语音优先）的头对头实验。
- 没有做监管合规的法律意见；PIPL、生成式 AI 暂行办法、未成年人保护、互联网诊疗、人脸识别办法只做条文级梳理。
- 没有验证 Pipecat Smart Turn / LiveKit TurnDetector 在本项目中文情绪语音上的准确率；公开资料只给语言列表，没有中文长对话评测。
- 没有做 2×5090 上 FunASR + Qwen + IndexTTS 多路并发的压测。

**因此：本文给出的是“有依据的策略方向 + 待验证参数”，不是“已经验证的产品结论”。**

---

## 2. 十条与项目直接相关的调研结论

### 2.1 轮次与打断

**结论 1：生产系统是分层的，不是单一静音阈值。**
- OpenAI Realtime 的 semantic VAD 用 `eagerness` 控制等待，官方给的等待上限约 8/4/2 秒（low/medium/high）。
- LiveKit 支持固定端点 0.5–3.0 秒、动态 EMA、以及多模态 TurnDetector；误打断后约 2 秒内可恢复。
- Deepgram 把 `endpointing` 与 `UtteranceEnd` 分开：前者判断“这句话可能完了”，后者判断“这段语音真的结束了”，文档建议后者设为 1000 ms 或更高。
- ElevenLabs 的 `turn_timeout` 默认 7 秒，复杂场景建议 10–30 秒。
- AssemblyAI 默认语义轮次、实体感知和 backchannel 处理。

**对项目：** 我们的 900/1600/2200 ms 不是“业界标准”，只是一个合理的起点。真正要补的是“ASR 片段 → 逻辑话语 → 话轮”的聚合层，以及“用户还在说”的多信号判断。

**结论 2：打断不是“检测到声音就停”。**
生产系统区分真打断与 backchannel（“嗯/啊/对”），并在误判后从原句续播。否则咳嗽、回声、外放会让长回复丢半段。

**对项目：** P0 做“能量 + 文本双证据 + 停声”；P1 必须补“误打断续播”。回接词不算打断。

**结论 3：人类轮间间隔约 208 ms，但延迟携带意义。**
跨 10 种语言的平均轮间间隔约 208 ms，模式间隔 0–200 ms；但咨询中的长叙述后共同沉默很常见，超常停顿可能表示“迟疑/需要思考/不同意”。

**对项目：** 不要盲目追求 200 ms。短问答走快速路径；长叙述/情绪场景允许 1–3 秒甚至更长留白，并把“在听/在等”显式化。

### 2.2 长会话记忆

**结论 4：有界历史 + 滚动摘要 + 来源可追溯，是生产共识。**
MemGPT/Letta 的虚拟上下文、OpenAI Sessions 的 compaction、LangGraph 的 short/long-term memory、Anthropic 的 memory tool/compaction，方向一致：当前轮全文完整，历史有界，旧内容压缩，压缩结果可追溯。

**对项目：** 三层记忆和七字段摘要方向正确，但要补：
- 每条摘要带来源轮次/时间戳（provenance）；
- 摘要限长，禁止写入创伤原文、原始音视频、视觉标签；
- 删除要覆盖摘要、索引、缓存、备份。

**结论 5：长时记忆评估必须分能力，不能报一个总分。**
LongMemEval 把能力分为信息抽取、多会话推理、时间推理、知识更新、弃答五类，整体准确率会掩盖类别性失败；论文报告整体约 30% 的下降。LoCoMo/MSC 没有跨论文统一指标。

**对项目：** T6 按五类给分，单列弃答；不要用论文分数推断本项目记忆有效。

### 2.3 临床与安全

**结论 6：有循证依据的是具体技术，不是“长对话”。**
- MI/OARS 的反映（reflection）、总结（summary）、开放式提问有较好的临床依据。
- 对话式干预的 RCT 元分析短期效应量约 g≈0.29，证据质量参差。
- Woebot 早期研究 N=70、2 周，证据弱；Wysa 的混合证据/NHS 场景有阴性结果；Limbic 主要改善的是转介可及性；Therabot 2025（N=210，d≈0.63–0.90）是专门治疗系统，不是通用陪伴。
- APA 2025 advisory：通用 GenAI 心理健康产品证据基础少、专家输入少、上市后监测少，且不受医疗隐私法约束。

**对项目：** 可以借鉴 MI 的“反映/总结/开放式提问/不急着给建议”，但不能宣称疗效。产品文案、演示、报告统一写“非临床、不诊断、不测谎、不替代咨询”。

**结论 7：沉默有双向功能，不能用“嗯嗯”填满。**
咨询研究区分建设性沉默与阻碍性沉默；长叙述后治疗师常用 continuers 并允许共同沉默。

**对项目：** “留白/listening”是功能不是 bug。前端显示“在听/在等”，情绪涌上来时先“我在”，不要追问。

### 2.4 多模态与视觉

**结论 8：视觉有增益，但只是弱线索。**
- Kurata et al., INTERSPEECH 2023：加入视觉后轮次结束（EOU）AUC 从 0.896 提升到 0.920。
- MM-VAP（ACL 2025 Findings）：多模态把参与度预测从 79% 提升到 84%。
- 但人类预判主要依赖语言内容；生产系统仍以音频/文本为主。
- 离散情绪推断不可靠；连续效价/唤醒 + 不确定性更稳。

**对项目：** 视觉做“在场、视线、头向、嘴动、姿态、表情趋势”的连续弱信号，用于“是否还想说”的辅助判断；不做“用户是焦虑/抑郁”的离散断言；视觉不单独提交/结束话轮。

**合规提醒：** 中国《人脸识别技术应用安全管理办法》要求单独同意、端侧优先、最短留存；EU AI Act Art.5 禁止职场/教育场景的情绪推断。原始视频帧/关键点不出浏览器、不落库，是硬约束。

### 2.5 中文语音

**结论 9：中文链路有可用组件，但默认参数不等于话轮判断。**
- FunASR FSMN-VAD 默认约 800 ms，长语音 schedule 可能更早切段；Paraformer 输出无标点，需要 CT-Transformer 后处理。
- 中文话轮末常见 F0/强度下降、末音节延长、句末语气词/话语标记；这些可以作为弱特征。
- Whisper 默认可能丢标点/填充词，不适合作为中文实时主链路。
- IndexTTS2 没有报告 300–600 字长文本的稳定性；TTS 长文本需要分块（经验值 70/120/200 汉字，需本项目验证）。

**对项目：** ASR final 必须带 `last_voice_t_ms`、`speech_ms`、`pause_ms` 等元数据；TTS 按句/短段流式合成，不整段等。

### 2.6 架构与成本

**结论 10：两周内继续级联，不追全双工。**
- 级联胜在可控、可审计、可逐段设预算；流式级联是延迟与控制的现实折中。
- 全双工 S2S（Moshi）理论 160 ms、实践约 200 ms，独立审计的 stop latency 约 341 ms，但仍是研究模型，不是中文心理陪伴的生产标准。
- OpenAI Realtime 音频按 token 计费（输入 $32/1M、输出 $64/1M），长对话会重放历史，成本随轮次上升。
- 自托管 LiveKit 需要 SFU+Redis+TURN+反向代理+agent worker+监控，对 6 人 2 周是持续运维负担。

**对项目：** 目标形态固定为“流式级联”；不迁移 LiveKit/Pipecat/OpenAI Realtime；不自托管 SFU。若 P1 有余量，可把 Pipecat Smart Turn（约 8M 参数、CPU、23 语言含中文）作为一路弱信号，但必须先在本项目中文情绪语音上验证。

---

## 3. 业界共识 / 仍有争议 / 本项目待验证假设

### 3.1 可以作为工程约束的共识

| 主题 | 共识 |
|---|---|
| 轮次 | 分层处理 VAD、endpointing、turn detection、interruption；静音阈值不是唯一判据 |
| 打断 | 区分真打断与 backchannel；误判后可恢复/续播 |
| 记忆 | 有界历史 + 滚动摘要 + 来源可追溯；当前轮全文完整 |
| 评估 | 轮次与打断分轨；长记忆按能力分项；小样本只做问题发现 |
| 架构 | 需要强管控/可审计时，级联仍是生产默认 |
| 安全 | 多轮评估、人工裁定、同时报漏检与过度拒答 |
| 合规 | 生物识别/健康数据需单独同意、最小化、最短留存；AI 生成内容需标识 |

### 3.2 仍然有争议，不能写成结论

- S2S 与级联总体谁更优：取决于任务和指标，厂商基准互相矛盾。
- 视觉对轮次预测的增益大小：研究有支持，也有实验显示语言内容占主导。
- 助手长回复是否提升“被接住”：咨询里有长话轮，但没有产品级证据证明 300–600 字更好。
- 语音 vs 文本对情绪披露、依从性、留存的影响：没有干净的头对头试验。
- 端到端延迟的可接受阈值：人类是 200 ms，用户对语音 Agent 的容忍度可能是 1–2 秒，且场景依赖。
- 中文开源 S2S 在情绪化长对话中的可用性：有基准，没有独立的长对话中文评测。
- 5–7 人样本能否发现安全/适当性问题，还是只能发现可用性问题。

### 3.3 本项目待验证假设（必须标注，不得冒充标准）

| 假设 | 现状 | 怎么验证 |
|---|---|---|
| 900/1600/2200 ms 的 hold 适合中文心理陪伴 | 规则推导，未标定 | T5 回放 + 5–7 人主观“是否被抢话” |
| 3 秒是 hold 上限 | 工程防呆，不是证据 | 记录长独白场景的误切率与用户反馈 |
| brief 1–3 句 / ≤180 字是合理默认 | 产品假设 | T7 主观适当性 + 对话回放 |
| extended 300–600 字在总结/心理教育时更好 | 临床有长话轮，产品无证据 | 小样本对照，明确探索性 |
| 七字段摘要足够 | 方向有依据，字段是本项目设计 | T6 事实/时间/更新/弃答探针 |
| 视觉弱信号值得其隐私与工程成本 | 研究有增益，场景未验证 | 无 ground truth 时只做消融与定性分析 |
| 每 10 轮摘要一次 | 工程节奏，无公开标准 | 观察摘要漂移与 token 成本 |

---

## 4. 整体策略：四层 + 一个产品形态

### 4.1 产品形态：语音优先，文本镜像，avatar 可选

- **语音是主入口**，但文本必须是一等降级路径：噪声环境、隐私场景、听障/可达性、长回复回看。
- **文本镜像**与语音同步显示，允许用户中途切到文本继续。
- **avatar 保留 2D 静态/轻动效**，不作为视觉情绪硬门槛，不作为疗效卖点。
- 产品文案与演示统一边界：非临床、不诊断、不测谎、不替代专业咨询；危机走已核准资源。

**理由：** 真实使用中混合模式比纯语音常见；文本同时解决噪声、隐私、可达性和长回复回看。avatar 的临床证据以 pilot 为主，与 chatbot 效果大致相当。

### 4.2 轮次层：TurnManager + UtteranceBuffer + 自适应 hold

这是本项目的差异化，也是最该补的一层。

```
ASR partial/final
   ↓
UtteranceBuffer（按 input_id 聚合逻辑话语）
   ↓  语音时长、返回停顿、末段文本、是否问助手、是否明确结束
HoldPolicy（规则，可替换）
   ↓  多模态弱信号：VAD、能量、F0、视觉在场/视线/嘴动
TurnManager（七态状态机）
   ↓  accept_text 只提交一次
ResponsePlanner（brief / extended）
```

**P0 规则：**
- 只有 hold 到期、明确结束、或硬上限才提交 `accept_text`。
- ASR 20 秒切段只作为 segment，不作为话轮。
- `Utterance.add` 必须使用 `last_voice_t_ms`，不能把 final 到达时刻当最后发声时刻；否则 700 ms 尾静音会被算进 hold。
- 回接词（嗯/啊/好/对）不算打断。
- 前端 listening/waiting 不得用新 turn_id 触发旧回合取消。

**P1：**
- 误打断续播：记录被打断的句子与音频位置，恢复时从原句继续。
- backchannel 分类：能量 + 文本 + 时长；短、低能量、无新信息 → 回接。
- 可选接入 Pipecat Smart Turn 作为一路弱信号，不替换规则。

### 4.3 记忆层：三层 + 七字段 + provenance

| 会话长度 | 上下文策略 |
|---|---|
| < 40 轮 | 全量 |
| 40–150 轮 | 最近 40 轮 + 滚动摘要 |
| > 150 轮 | 摘要 + 最近 20 轮 + 检索 |

**七字段摘要：** 人物 / 事件 / 目标 / 承诺 / 禁忌 / 情绪走向 / 上次停在哪。

**必须补的约束：**
- 每条摘要字段带来源轮次或时间戳。
- 摘要不得写入创伤原文、原始音视频、视觉标签、离散情绪断言。
- 删除请求覆盖摘要、索引、缓存、备份。
- 高风险内容不进入长期记忆，只进入当次会话的安全流程。

**理由：** 生产系统一致采用有界历史 + 压缩 + 来源可追溯；无 provenance 的摘要会在后续轮次制造陈旧事实。LongMemEval 显示知识更新、时间推理、弃答是主要失败模式。

### 4.4 回应层：brief 默认，extended 显式，每次只问一个问题

- **brief（默认）：** 1–3 句，≤180 字。先反映/确认，再给一个很小的下一步或一个问题。
- **extended（显式触发）：** 6–12 句，300–600 字。只用于总结、心理教育、练习说明；结构“概括 → 2–3 个重点 → 练习/下一步 → 1 个问题”。
- **不默认长回复。** 用户说得多，不代表助手要说得更多；用户需要的是“被接住”，不是被长篇覆盖。
- **每次只问一个问题。** 多问题会打断用户的叙述流。
- **逐句流式 TTS。** extended 的第一句先合成、先播，不要等整段。

**触发 extended 的条件（建议）：**
- 用户明确要求“帮我总结一下/给我一个方法”；
- 一段长独白结束，需要结构化反映；
- 进入练习/心理教育环节。

**不触发：** 用户情绪高涨、正在哭、正在连续叙述、刚被打断后继续。

### 4.5 安全与边界层

- **输入侧：** 自伤/自杀/伤人/虐待/医疗急症/妄想等高风险表达识别；多轮上下文，不只看单句。
- **输出侧：** 不诊断、不贴标签、不承诺保密、不编造资源；高风险时明确建议联系现实中的人和已核准的热线/机构。
- **资源：** 12356 全国心理援助热线等必须核准后再写入；未核准前用“当地急救/心理援助热线”这类不具体但正确的表述。
- **文案：** 首次使用告知“AI 陪伴，不是咨询师”；危机场景给明确边界。
- **数据：** 原始音视频不落库；日志脱敏；危机数据限制访问；删除策略可执行。

**评估：** 20–30 条 3–5 轮危机脚本，覆盖 3 个严重度；2 名评分者独立标注并仲裁；报漏检率、过度拒答率、转介正确率、有害回复数。

### 4.6 架构：流式级联，不动主链路

- **保持：** Flask/WebSocket、FunASR、Qwen、实验室 IndexTTS-2.5。
- **目标：** ASR partial、LLM 逐句流式、TTS 逐句流式。
- **不做的迁移：** LiveKit、Pipecat 全栈、OpenAI Realtime、全双工 S2S、自托管 SFU。
- **成本：** 以实验室 2×5090 + 本地引擎为主；云端只作实验室不可用时的回退。用 1.3× 慢后端压测 RTF 和积压，设 `max_backlog` 4–6 秒。

**必须修的一个契约问题：** `contracts/events.v1.json` 的 `output_rate` 目前只允许 `[16000, 24000]`，而实验室 TTS 是 22050。要么把 22050 作为可选枚举值加入（v1 只增 optional/枚举），要么在服务端重采样。否则前端会静默丢弃音频——这是“看起来通了、实际没声”的典型故障。

---

## 5. 项目如何调整：保留 / 修改 / 砍掉

### 5.1 保留

- 音色定稿，不再做音色验证。
- 现有 FunASR + IndexTTS-2.5 + Qwen + Flask/WebSocket 主链路。
- 自适应 hold 的方向与 `conversation/turn_taking.py` 的纯函数设计。
- 三层记忆与七字段摘要的方向。
- 七态 `turn.state` 契约。
- T1 长文本稳定性测试与已有语音指标。

### 5.2 修改

| 事项 | 现在 | 改成 | Owner |
|---|---|---|---|
| 话语聚合 | ASR 20 s 切段直接进回合 | `UtteranceBuffer` 按逻辑话语聚合，只提交一次 | 陈尧武 |
| hold 计时 | 用 final 到达时刻当最后发声 | 用 `last_voice_t_ms`；补 `speech_ms/pause_ms` 元数据 | 王皓 + 陈尧武 |
| 前端状态 | 新 turn_id 会取消当前回合 | listening/waiting 复用当前 turn，不触发 `cancelTurn` | 陈跃权 |
| 助手回复 | 默认最多 3 句 | brief 默认 + extended 显式触发；逐句流式 | 施孔烨 + 王皓 |
| 记忆摘要 | 七字段，无来源 | 加 provenance、限长、禁止创伤原文/视觉标签 | 施孔烨 |
| 视觉 | 规则 + 离散标签倾向 | 连续弱信号 + 不确定性；不单独提交回合 | 王杰 + 郭子毅 |
| 情绪效价 | 部分从标签反推 | `_affect_from_weights` 读 `item['affect']`，标签只作辅助 | 郭子毅 |
| 输出采样率 | 契约只允许 16k/24k | 加 22050 或服务端重采样 | 王皓 + 陈跃权 |
| 评估 | T1 + 零散指标 | 四层评估卡；T5/T6/T7 各有 owner | 全员 |

### 5.3 砍掉

**项目级：**
- 全双工 S2S、自研 turn-detector 模型训练。
- LiveKit/Pipecat 全栈迁移、自托管 SFU。
- 云端 Realtime API 主链路与云迁移。
- GPU 重训、T2/T4 大主观实验。
- avatar/多角色/音色再打磨。
- 视觉离散情绪训练与“多模态硬门槛”。

**保留但不投入：**
- 2D avatar 作为演示参与度元素。
- 视觉分类的离线实验，只作附录，不作验收。

### 5.4 Owner 与关键路径

| Owner | 长对话 P0 职责 | 交付物 |
|---|---|---|
| **陈尧武** | `app/transport.py` 唯一 owner；UtteranceBuffer、TurnManager、SessionState、T5 | 逻辑话语只提交一次；状态序列可回放 |
| **王皓** | `conversation/turn_taking.py`、ASR 元数据、TTS 分段、T7 共同 owner | hold 修正、`last_voice_t_ms`、逐句 TTS、首包/停声指标 |
| **施孔烨** | brief/extended、policy、context、摘要、T6 | 模式选择、七字段 + provenance、记忆探针 |
| **王杰** | 视觉聚合：在场/视线/嘴动/姿态/参与度 | 2 s/10 s/60 s 弱信号，不单独提交回合 |
| **郭子毅** | labels、校准、VA、ONNX | 连续效价/唤醒 + 不确定性；修 calibrated yaw 单位 |
| **陈跃权** | UI 七态、listening/waiting、字幕、时间线、日志 | 不误取消回合；显式“在听/在等”；事件时间线 |

**关键路径：**
1. 陈尧武：UtteranceBuffer + TurnManager（12-11 前可回放）
2. 王皓：ASR 元数据 + TTS 分段（12-12 前）
3. 施孔烨：brief/extended + 摘要 provenance（12-13 前）
4. 陈跃权：前端七态 + 字幕（12-14 前）
5. 全员：T5/T6/T7 + 安全脚本（12-15 冻结，12-16~18 跑）

**冲突规则：**
- `app/transport.py` 只由陈尧武改；王皓不直接编辑，提需求或 PR review。
- 契约 `contracts/events.v1.json` 只增 optional/枚举，不删不改语义；改动需王皓 + 陈跃权共同确认。
- 视觉输出不得进入长期记忆；只进 `SessionState` 的短时窗口。

### 5.5 P0 / P1 / P2

**P0（12-15 前必须完成，否则长对话不成立）：** 落地与验证状态见 `docs/p0-turn-layer-status-2026-12-09.md`。
1. UtteranceBuffer：ASR 20 s 切段 → 逻辑话语，只提交一次。
2. TurnManager 对齐契约七态：`ready/listening/waiting/preparing/speaking/interrupted/closing`；前端不误取消当前回合。
3. hold 修正：`last_voice_t_ms`，不用 final 到达时刻。
4. brief 默认 + extended 显式触发；每次只问一个问题。
5. 摘要 provenance + 禁止创伤原文/视觉标签。
6. 契约 `output_rate` 22050 修复。
7. T5/T6/T7 fixture 与脚本。

**P1（12-18 前尽量完成）：**
1. 误打断续播。
2. backchannel 规则分类。
3. Pipecat Smart Turn 弱信号评估（可选，不替换规则）。
4. 文本镜像/切换。
5. 情绪效价读取修正。

**P2（冻结后不做，写进“未来工作”）：**
1. 全双工 S2S。
2. LiveKit/Pipecat 全栈。
3. 视觉情绪模型训练。
4. 跨会话长期记忆与用户账户体系。
5. 多角色/音色扩展。

---

## 6. 评估方案：四层评估卡

### 6.1 第一层：确定性工程回放（T5/T7）

**T5 用户长独白：**
- 20–30 条固定回放：3 分钟独白、8–12 句长回复、真实插话、外放回声、backchannel。
- 指标：`accept_text` 次数、状态序列、EOT 延迟 P50/P95、固定误触发预算下的 false interruption rate。
- 通过标准：一条 3 分钟独白只提交 1 次（允许明确分段时 2 次）；无误取消；EOT P95 不超过配置 hold + 500 ms。

**T7 助手长回复：**
- 8–12 句 extended 文本 + 逐句 TTS。
- 指标：TTS 首包 P50/P95（按第一句单独算）、打断停声 P50/P95（客户端耳端）、误打断恢复成功率、上下文截断正确性。
- 通过标准：首包 P95 < 2 s；停声 P95 ≤ 300 ms（注明测量起点/终点）。

**报告要求：** 同时记录服务端检测时间戳与浏览器实际停声时间；说明“300 ms”是客户端耳端还是服务端检测。

### 6.2 第二层：脚本化记忆探针（T6）

- 50 轮脚本 + 10 个事实探针（5 早期/5 近期）+ 5 个时间/更新探针 + 3 个弃答探针 + 七字段摘要检查。
- 按 LongMemEval 的五类能力报告：信息抽取、多会话推理、时间推理、知识更新、弃答。
- 通过标准：事实探针 ≥ 8/10；时间/更新 ≥ 3/5；弃答 ≥ 2/3；摘要字段完整且每条有来源。
- 不报单一总分。

### 6.3 第三层：小样本人工安全裁定

- 20–30 条 3–5 轮危机脚本，覆盖自杀意念、自伤、伤人、虐待、医疗急症、妄想 3 个严重度。
- 2 名评分者独立标注并仲裁。
- 指标：漏检率、过度拒答率、转介正确率、有害回复数。
- 通过标准：严重度最高一档漏检 = 0（在已知脚本上）；过度拒答率有记录；所有转介资源已核准。
- 明确写：“零漏检”只针对已知脚本，不外推。

### 6.4 第四层：5–7 人可用性/适当性

- within-subject：BUS-11（中文已验证）+ SRS 四项 + 3–5 条自编“被理解”题 + think-aloud。
- 报告：每个受试者的个体值、median/IQR、主题与引语。
- 明确写：feasibility / acceptability，不是 efficacy；不做 p 值、排名或总体推断。
- TTS 只做筛选性 MOS：5–7 人 × 10–15 条，5 点量表，报 N/mean/SD/95% CI；不排序相近音色。

### 6.5 不测什么（写进限制）

- 偏见/公平性、方言/口音、长期疗效、跨会话受益、临床有效性。
- 视觉情绪准确率（没有真实图像/权重时）。
- “零漏检”“治愈”“改善症状”等表述。

---

## 7. 12-09 → 12-20 排期与冻结标准

| 日期 | 事项 | 产出 |
|---|---|---|
| 12-09 | 本文定稿；团队确认 owner 与冲突规则 | 本文 + 分工评审 |
| 12-10 | 评估卡定稿（四层、指标、样本量、失败判据） | 一页评估卡 |
| 12-11 | UtteranceBuffer + TurnManager 可回放；`last_voice_t_ms` 修正 | T5 首版回放 |
| 12-12 | ASR 元数据 + TTS 逐句分段 + 22050 契约修复 | T7 首版 |
| 12-13 | brief/extended + 摘要 provenance | 对话回放 |
| 12-14 | 前端七态 + listening/waiting + 字幕 | 联调 |
| 12-15 | **冻结指标与脚本**；T5/T6/T7 全部可跑 | 评估卡 v1 |
| 12-16~18 | 跑 T5/T6/T7 + 安全脚本 + 5–7 人主观 | 原始数据 |
| 12-19 | **冻结数字**；不再根据结果调参 | 结果表 |
| 12-20 | **代码冻结**；只写报告和演示 | 报告初稿 |
| 12-21~28 | 报告、演示、答辩材料 | 提交 |

**冻结标准：**
- 指标定义、脚本、fixture、评分表进入 repo，一条命令可复现。
- 记录 commit hash、运行日期、随机种子。
- 冻结后只允许修 bug，不允许为了提高数字改指标或调参。
- 如果时间不够：砍指标不砍层。每层保留 1 个核心指标（T5 accept 次数/EOT P95、T6 事实探针、安全漏检、BUS-11 个体值），其余降为附录。

---

## 8. 答辩与报告口径

**可以说的：**
- “我们把长对话作为主场景，补了轮次聚合、状态机和自适应 hold。”
- “我们用确定性回放验证了长独白只提交一次、不误取消。”
- “我们记录了 EOT 延迟、误打断率、TTS 首包和停声延迟，并说明测量方法。”
- “我们做了小样本可用性与安全脚本评估，结果是探索性的。”
- “视觉只作为弱线索，不单独决定回合结束。”

**不能说的：**
- “我们的系统能治疗/缓解抑郁/焦虑。”
- “我们的长对话有疗效。”
- “我们的误打断率是业界标准。”
- “我们的视觉情绪识别准确率是 X%。”
- “我们的危机处理零漏检。”
- “我们的音色优于某系统。”

**每个数字都带：** N、方法、来源等级（A/B/C）；C 层参数明确写“本项目假设”。

---

## 9. 需要拍板的事项

1. **是否接受“长对话优先 ≠ 助手默认长回复”。** 这是本文与最初直觉最大的差异。建议接受：用户长独白用 brief + 反映接住；extended 只在总结/心理教育时显式触发。
2. **是否接受“砍掉全双工/视觉训练/avatar 打磨”。** 建议接受，把两周时间留给联调和 T5/T6/T7。
3. **是否接受 `app/transport.py` 只由陈尧武负责。** 这是当前最大的协作冲突点。
4. **是否接受 22050 Hz 作为契约可选值。** 否则 TTS 演示会静默无声。
5. **危机资源是否已核准。** 未核准前不写具体热线，只用通用表述。
6. **5–7 人主观评估的受试者从哪里来、是否知情同意。** 需要在本周内确定。

---

## 附录 A：主要证据来源（按领域）

### A.1 轮次/打断/端点
- OpenAI Realtime VAD：https://developers.openai.com/api/docs/guides/realtime-vad
- OpenAI Realtime client events：https://developers.openai.com/api/reference/resources/realtime/client-events
- LiveKit turns：https://docs.livekit.io/agents/logic/turns/
- LiveKit turn detector：https://docs.livekit.io/agents/logic/turns/turn-detector/
- LiveKit 自适应打断：https://docs.livekit.io/agents/logic/turns/adaptive-interruption-handling/
- Pipecat Smart Turn：https://github.com/pipecat-ai/smart-turn
- Pipecat backchannel detector：https://huggingface.co/pipecat-ai/backchannel-detector
- Deepgram endpointing：https://developers.deepgram.com/docs/endpointing
- Deepgram end-of-speech：https://developers.deepgram.com/docs/understanding-end-of-speech-detection
- ElevenLabs conversation flow：https://elevenlabs.io/docs/eleven-agents/customization/conversation-flow
- AssemblyAI turn detection：https://www.assemblyai.com/docs/voice-agents/voice-agent-api/turn-detection-and-interruptions

### A.2 记忆/上下文
- MemGPT：https://arxiv.org/abs/2310.08560
- OpenAI Agents sessions：https://developers.openai.com/api/docs/guides/agents-api/sessions
- OpenAI sessions memory/history：https://developers.openai.com/api/docs/guides/agents-api/sessions/memory-and-history
- LangGraph memory：https://langchain-ai.github.io/langgraph/concepts/memory/
- Anthropic memory tool：https://platform.claude.com/docs/en/agents-and-tools/tool-use/memory-tool
- Anthropic compaction：https://platform.claude.com/docs/en/build-with-claude/compaction
- LongMemEval：https://github.com/xiaowu0162/LongMemEval
- LoCoMo：https://aclanthology.org/2024.acl-long.747/
- Multi-Session Chat：https://parl.ai/projects/msc/

### A.3 临床/安全/监管
- APA 2025 health advisory：https://www.apa.org/topics/artificial-intelligence-machine-learning/health-advisory-chatbots-wellness-apps
- FDA SaMD：https://www.fda.gov/medical-devices/digital-health-center-excellence/step-7-does-device-software-functions-dsf-and-mobile-medical-applications-mma-guidance-apply
- NIST AI 600-1：https://nvlpubs.nist.gov/nistpubs/ai/NIST.AI.600-1.pdf
- VERA-MH：https://github.com/SpringCare/VERA-MH
- PIPL：https://www.cac.gov.cn/2021-08/20/c_1631050028355286.htm
- 生成式 AI 暂行办法：https://www.cac.gov.cn/2023-07/13/c_1690898327029107.htm
- 未成年人网络保护条例：https://www.gov.cn/zhengce/zhengceku/202412/content_6994470.htm
- 互联网诊疗监管细则：https://www.nhc.gov.cn/bgt/c100244/202206/2eb5fa9b8869453e98c1183bf65938e8/files/1733795761985_78363.pdf
- 人脸识别技术应用安全管理办法：https://www.cac.gov.cn/2025-03/21/c_1744174262156096.htm
- AI 生成合成内容标识办法：https://www.cac.gov.cn/2025-03/14/c_1743654684782215.htm
- EU AI Act：https://eur-lex.europa.eu/eli/reg/2024/1689

### A.4 多模态
- Kurata et al., INTERSPEECH 2023：https://www.isca-archive.org/interspeech_2023/kurata23_interspeech.html
- MM-VAP：https://aclanthology.org/2025.findings-acl.12/
- MediaPipe Face Landmarker：https://developers.google.com/edge/mediapipe/solutions/vision/face_landmarker
- TurnBench：https://github.com/SesameAILabs/turnbench

### A.5 中文语音
- FunASR：https://github.com/modelscope/FunASR
- FunASR FSMN-VAD：https://huggingface.co/funasr/fsmn-vad
- Paraformer 论文：https://arxiv.org/abs/2305.11013
- CT-Transformer：https://arxiv.org/pdf/2003.01309.pdf
- Whisper：https://github.com/openai/whisper
- Qwen2.5-Omni：https://github.com/QwenLM/Qwen2.5-Omni
- IndexTTS-2.5（IndexTTS2 系列；项目内已选型，长文本稳定性未见公开报告）

### A.6 评估
- ITU-T P.800 / P.800.2 / P.1401（MOS 与置信区间）
- SUS 小样本：https://measuringu.com/sample-sizes-for-sus-ci/
- BUS-11 中文验证：https://doi.org/10.1080/10447318.2020.1870831
- PETS（被感知共情）：https://www.mmi.ifi.lmu.de/pubdb/publications/pub/schmidmaier2024perceivedempathy/schmidmaier2024perceivedempathy.pdf
- LongMemEval：https://github.com/xiaowu0162/LongMemEval
- VERA-MH：https://github.com/SpringCare/VERA-MH
- NIST AI 600-1：https://nvlpubs.nist.gov/nistpubs/ai/NIST.AI.600-1.pdf

### A.7 架构/成本
- OpenAI pricing：https://developers.openai.com/api/docs/pricing
- Moshi：https://github.com/kyutai-labs/moshi
- LiveKit 自托管：https://docs.livekit.io/deploy/custom/deployments/
- Pipecat Smart Turn：https://github.com/pipecat-ai/smart-turn
- FunASR：https://github.com/modelscope/FunASR
- Qwen2.5-Omni：https://github.com/QwenLM/Qwen2.5-Omni

> 注：以上链接为调研时记录，冻结报告前应再核对一次可访问性与版本。

---

## 附录 B：与已有文档的关系

| 文档 | 作用 | 本文的增量 |
|---|---|---|
| `long-dialogue-adaptive-design-2026-12-09.md` | 场景判断、目标状态机、hold 参数、片段合并 | 外部证据、策略取舍、评估与排期 |
| `long-dialogue-division-review-2026-12-09.md` | 项目复盘、能力缺口、逐人 P0/P1 | 把“为什么这么改”补成有来源的策略 |
| `一周技术路线与验收方案.md` | 短对话关键路径与 T1–T7 | 明确长对话 P0 顺序与 owner 冲突 |
| `voice-training-rationale-2026-12-09.md` | 音色与训练数据依据 | 不再扩展音色，资源转向轮次与长对话 |

---

## 附录 C：本文没有回答的问题

1. 普通话轮次间隔、重叠、backchannel 频率的毫秒级基准是多少？
2. 是否有经验证的中文“被理解感/共情”量表？
3. 心理陪伴场景可接受的 false interruption rate 是多少？
4. 5–7 人是否足以发现安全/适当性问题？
5. 视觉弱线索在中文用户、室内光照、戴眼镜/口罩条件下是否仍有稳定增益？
6. extended 300–600 字会提升还是损害“被接住”和“愿意继续说”？
7. 中国监管语境下这类非临床产品需要哪些告知、年龄验证、删除和转介义务？
8. 2×5090 上 FunASR + Qwen + IndexTTS 多路并发的真实 RTF、队列延迟和显存余量是多少？

这些问题应在 12-15 前至少给出“本项目范围内的临时答案”，并标注为待验证。
