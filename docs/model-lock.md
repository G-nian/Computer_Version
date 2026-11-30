# 集成模型与验收记录

每次展示验收时，将 `git rev-parse HEAD`、`python --version`、`python -m pip freeze` 与浏览器版本一同记录。模型记录使用本次实际可加载的权重版本、来源、许可、文件 SHA-256 及预处理参数。云端模型记录服务标识、版本及音色，凭据留在本机。

| 模块 | 本机集成回归 | 展示版本待填写 |
| --- | --- | --- |
| 对话与审核 | 内置规则与固定回复 | 实际生成和审核模型 ID、服务版本、审核策略版本 |
| ASR | 仓库内置 FixtureBackend | Paraformer 模型版本、权重哈希及运行设备 |
| TTS | 固定 PCM 与 CosyVoice 回调替身 | 服务模型 ID、实际音色、采样率和首包延迟 |
| 视觉 | v1 可用/不可用事件替身 | 浏览器观察器、分类权重/标签版本与验证素材 |
| 数字人与场景 | Windows Edge 加载 PR #6 页面，使用固定 PCM 验证开场、练习场景、播放及取消 | 展示机素材提交、浏览器与音频设备 |

### 2026-11-29 本机实测（`feat/avatar-camera` + 未提交修改）

| 模块 | 实际使用 | 备注 |
| --- | --- | --- |
| 对话生成 | `qwen-plus`（DashScope compatible-mode） | 本机 125 项对话测试通过；实测 3 句回复、`对话决策：approved` |
| 对话审核 | `qwen-flash`、`temperature=0` | 独立请求；审核拒绝会带原因重写一次 |
| ASR | FunASR `paraformer-zh-streaming@v2.0.4`，16 kHz | 本机缓存权重；`VOICE_ASR_BACKEND=funasr` |
| TTS | `cosyvoice-v3.5-plus`；默认音色 **红红**（id `B` / `p35B`），可选小卡 `p351`、小U `v35p13`；24 kHz PCM | 语速 0.95/1.05/1.2；已去掉气声/耳语指令；2026-11-29 王皓确认默认红红 |
| 视觉 | `@mediapipe/tasks-vision@1.2.3` + `face_landmarker` float16 | 浏览器端；12 FPS；Worker 已能启动（修复 `createCalibration` 缺失） |
| 表情分类 | 规则版 `blendshape-au-v1` | **不是训练权重**；真权重待郭子毅交付后替换 |
| 视觉弱线索 | `expression_labels` + `affect.valence/arousal/trend` | 只影响语气/节奏，不能复述标签或数值 |

本轮未采集首包延迟与演示机浏览器版本；拿到后补在展示版本列。PR #12 仍停在 `7b0dec5`，本表新增项属于未提交修改。

实机验收尚未采集。用 [集成验收步骤](text-integration.md#回归与展示验收) 录入普通接话、打断、声画时差和故障恢复的实际结果后，再登记冻结提交。
