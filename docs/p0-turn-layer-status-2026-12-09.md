# P0 长对话轮次层落地状态（2026-12-09）

对应 `docs/long-dialogue-strategy-2026-12-09.md` 的 P0 七项。本文只记录“已经落地什么、怎么验证、还缺什么”，不改变策略结论。

## 已完成

| P0 | 实现 | 关键文件 |
|---|---|---|
| 1. UtteranceBuffer | ASR 片段按 `input_id` 聚成逻辑话轮；hold 到期、明确结束或 5 分钟硬上限才提交一次；能量 VAD 仍报有声时不提前提交 | `conversation/turn_taking.py`、`app/transport.py` |
| 2. 七态与前端不误取消 | 服务端发 `listening/waiting/preparing/speaking/ready/interrupted/closing`；只有新 `preparing` 才允许顶掉旧回合，`listening/waiting/ready/closing` 不再触发取消 | `app/transport.py`、`web/avatar-preview/live-session.mjs`、`web/avatar-preview/replay.mjs` |
| 3. hold 使用真实末次发声 | `SegmentInfo.last_voice_t_ms` + `last_voice_at_from_media()`；700 ms endpoint 尾静音不再算作用户说话 | `wanghao/voice/asr/stream.py`、`conversation/turn_taking.py` |
| 4. brief / extended | brief 默认（1–3 句、≤180 字）；明确总结/方法/练习请求或 ≥260 字长独白才 extended（6–12 句、300–600 字）；两种模式都最多一个问题；extended 使用 2000 token、60 s 单请求超时、90 s 回合预算 | `conversation/policy.yml`、`conversation/service.py`、`conversation/provider.py`、`conversation/deadline.py`、`conversation/prompts/` |
| 5. 七字段摘要 + provenance | 人物/事件/目标/承诺/禁忌/情绪走向/上次停在哪；每条带 `turn_ids` 与 `ts`；按 40/150 分层；创伤、诊断、用药、视觉推断整轮排除；摘要不新增 v1 事件 | `conversation/summary.py`、`conversation/memory.py`、`conversation/fixture_memory.py` |
| 6. 22050 Hz | 契约 `output_rate` 增加 22050，播放端同步接受 | `contracts/events.v1.json`、`web/avatar-preview/player.mjs`、`tests/integration/test_media.py` |
| 7. T5/T6/T7 | 固定回放夹具、确定性驱动、三类 pytest 标记与命令行脚本 | `tests/fixtures/`、`tests/support/live_driver.py`、`tests/integration/test_t5_replay.py`、`tests/conversation/test_long_session.py`、`tests/conversation/test_extended.py`、`tools/replay_long_dialogue.py` |

## 验证结果

```bash
python -m pytest -q --ignore=wanghao/tests/voice/test_long_text_metrics.py
# 367 passed

python tools/replay_long_dialogue.py --set t5
# 7 cases, 8 commits, all passed

python tools/replay_long_dialogue.py --set t6
# early-goal / late-update / no-source / abstain-medication 全 PASS

python tools/replay_long_dialogue.py --set t7
# 8 sentences, 320 chars, 1 question, PASS

python tools/replay_contract.py
# 5 个 v1 回放用例全 OK
```

T5 当前覆盖：3 分钟独白只提交 1 次、边说边想 700 ms 停顿不切分、明确结束立即提交、明确结束后继续说算新一轮、回接词不切分、纯回声不开启回合、两段真正分开的话提交 2 次。`EOT` 按“最后有声时刻 → 提交时刻”计算，当前样例 P95 ≤ 2.2 s（配置 hold + 500 ms 内）。

## 独立评审后的修复（同日）

三路独立评审（轮次/记忆/回复）返回 11 条可复现问题，已逐条核对并修复：

| 问题 | 修复 |
|---|---|
| 真实 ASR 先发 final 文本再发 segment，连接后的第一段会被兜底提交一次、segment 再提交一次，生成两条回复 | `accept_segment` 按 `input_id` 去重；兜底提交时清空空的逻辑话轮；新增“final 先于 segment”的回归测试 |
| ASR 在 final 后报 `ASR_UNAVAILABLE` 且不再发 `speech(False)`，已识别的话被 `speech_active` 卡住 5 分钟 | 错误事件同时释放 `speech_active`；新增断连回归测试 |
| 回声过滤用无长度下限的子串匹配，用户复述句中几个字（“工作很累”）会被静默丢弃 | 整句相同仍判回声；子串要求 ≥8 字且覆盖播出句 60% 以上 |
| 用药词区分大小写，`5MG`、`胰岛素`、`吃的药` 可绕过摘要隐私过滤 | `HARD_DENY` 加 `re.IGNORECASE`，补齐常见用药表述与剂量单位 |
| 长独白可能让摘要自身超过 4096 字节，`save_summary` 整次拒绝、摘要永远落不了盘 | `_trim` 按字节预算丢弃最旧条目，保留“上次停在哪”；写入边界与存储都按紧凑 JSON 计量 |
| extended 一轮 6–12 句，80 条历史在两次摘要刷新之间可能挤掉用户刚说的目标 | 历史 deque 提到 240 条；模型侧仍按 80/40/20 分层截断 |
| `怎么调整/教我/给我建议` 的陈述句被误判 extended；`带我练` 反而没进 extended | 触发词要求请求语境；补 `带我练/陪我练/我们练习`；正反例进测试 |
| extended 的审核请求仍用 5 秒 brief 超时，生成花完后审核被砍、退回固定短句 | extended 审核使用 `extended_timeout` |
| T5 回放驱动把话轮间静音算成句内停顿；显式结束后又说的话被并回同一轮 | 提交后重置末次发声时间；显式结束当场结算；新增“结束后继续”用例 |

## 未完成 / 未验证

- **JS 测试未在本机运行**：环境里没有 `node`，`tests/web/turn-lifecycle.test.mjs` 和 `avatar-mouth.test.mjs` 只做了静态检查。需要在有 Node 的机器上跑 `node --test tests/web/*.mjs`。
- **`test_long_text_metrics.py` 未收集**：测试用的 `/tmp/psyche-test-venv` 来自 `requirements.txt`，没有 `requirements-cv.txt` 里的 numpy；按文件忽略，未改测试本身。
- **摘要目前是确定性抽取，不是模型摘要**：P0 保证来源、限长和禁用内容；摘要质量（改述、跨句概括）仍应由施孔烨侧的模型摘要替换，T6 探针已固定口径。
- **删除路径只到存储层**：`delete_summary()` 已具备，但 v1 没有 `session.end`，还没有页面/会话关闭的 HTTP 或管理入口触发它；“删除覆盖摘要”尚未端到端闭环。
- **extended 的真实首包/停声未测**：需要实验室 IndexTTS 与浏览器耳端时间戳；本轮只修了服务端模式、预算、逐句文本与契约，未声称 P95 < 2 s 或 ≤ 300 ms。
- **未提交**：本轮改动没有 `git commit` / `git push` / 开 PR。
