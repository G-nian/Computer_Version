### 视觉性能基线

| 指标 | 目标 | 实测 | 判定 |
| --- | --- | --- | --- |
| 事件起止延迟 P95 | ≤300 ms | 264 ms（P50 90 ms） | ✅ |
| 标签翻转率 | ≤1 次/2 s | 0.07 | ✅ |
| 静息后强度归零（口径 A） | ≤1500 ms | 10396 ms（静息地板 0.02） | ❌ |
| stop 之后的输出 | 0 条 | 0 条 | ✅ |

- 时长：614.9 s · 过程量 4136 条 · 事件 910 条
- 事件分布：gaze_aversion:start×92、lip_press:start×27、smile_onset:start×10、smile_onset:end×10、lip_press:end×26、gaze_aversion:end×91、blink:start×141、blink:end×141、head_shake:end×15、head_tilt:end×29、brow_flash:start×10、brow_flash:end×10、mouth_motion:start×179、mouth_motion:end×62、head_turn:start×34、head_turn:end×33
- 事件截断：93 条（单次活动超过 8 s 上限时自动分段）
- 状态复位（参考）：悬空 0 · 泄漏 0
- 标签变化：20 次（序列 neutral → neutral → neutral → neutral → neutral → neutral → neutral → neutral → neutral → neutral → neutral → happiness）

> 隐私：本报告只含**聚合指标**（延迟/翻转/归零/条数）与标签序列，不含 52 维原值、画面、会话 id 或时间戳；数据仅在本机生成与保存。

> ⚠️ 归零未达标属于**已知问题**，已移交（见 docs/open-issues/baseline-drift.md），确认前不计为通过。
