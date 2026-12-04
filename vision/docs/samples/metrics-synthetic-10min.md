### 视觉性能基线

| 指标 | 目标 | 实测 | 判定 |
| --- | --- | --- | --- |
| 事件起止延迟 P95 | ≤300 ms | 249 ms（P50 83 ms） | ✅ |
| 标签翻转率 | ≤1 次/2 s | 0.13 | ✅ |
| 静息后强度归零（口径 A） | ≤1500 ms | 4731 ms（静息地板 0） | ❌ |
| stop 之后的输出 | 0 条 | 0 条 | ✅ |

- 时长：599.9 s · 过程量 7209 条 · 事件 538 条
- 事件分布：smile_onset:start×19、smile_onset:end×19、brow_flash:start×19、brow_flash:end×19、blink:start×18、blink:end×18、gaze_aversion:start×18、gaze_aversion:end×18、head_shake:end×36、nod:end×18、mouth_motion:start×267、mouth_motion:end×19、head_turn:start×25、head_turn:end×25
- 事件截断：0 条（单次活动超过 8 s 上限时自动分段）
- 状态复位（参考）：悬空 0 · 泄漏 0
- 标签变化：38 次（序列 neutral → neutral → neutral → neutral → neutral → neutral → neutral → neutral → neutral → neutral → neutral → neutral）

> 隐私：本报告只含**聚合指标**（延迟/翻转/归零/条数）与标签序列，不含 52 维原值、画面、会话 id 或时间戳；数据仅在本机生成与保存。

> ⚠️ 归零未达标属于**已知问题**，已移交（见 docs/open-issues/baseline-drift.md），确认前不计为通过。
