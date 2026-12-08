# 陈尧武

## 角色

Flask / 集成 / 契约负责人。负责把视觉、语音、对话、页面接成可运行的端到端 Demo，并维护事件契约与联调工具。

## 代码与文档范围

- `app/`：Flask 入口、HTTP/WebSocket、媒体流、集成。
- `contracts/`：事件表与联调样例。
- `tools/`：`replay_contract.py` 等公共工具。
- `docs/text-integration.md`、`docs/weekend-wire.md`、`docs/weekend-modules.md`。
- 跨模块改动：先通知对应负责人，PR 里写清影响。

## 12.20 前交付

- [ ] 端到端可运行：页面 → 对话 → 语音 → 视觉事件 → 记忆/档案。
- [ ] 契约版本与事件字段稳定；`python tools/replay_contract.py` 通过。
- [ ] 审计日志：会话/轮次/句子/请求 ID 可追踪；不记录原始音视频。
- [ ] 失败降级：某一路（TTS/视觉/模型）失败时，页面有明确状态，不静默崩溃。
- [ ] 一键启动在 Windows 10/11 与 macOS 13+ 复现。
- [ ] 部署日志：`members/chenyaowu/logs/`。

## 依据与出处

- Flask、WebSocket、MediaPipe 等官方文档要给出链接与版本。
- 协议/事件字段改动必须说明兼容性；引用 `contracts/` 当前版本。
- 不编造联调结果、延迟数据、错误率；日志必须来自真实运行。
- 借用第三方中间件/代码必须写许可证。

## 本地部署与真实操作

按 [`../DEPLOY_LOG_TEMPLATE.md`](../DEPLOY_LOG_TEMPLATE.md) 记录：

1. 干净 clone，安装 `requirements-live.txt`；
2. 一键启动，确认端口；
3. 新建会话、发消息、开摄像头、关摄像头；
4. 检查事件日志中的 ID 是否贯通；
5. 日志脱敏后提交。

## 验收

- [ ] 干净环境可安装、可启动。
- [ ] 端到端至少一条真实会话完成。
- [ ] 契约回放通过；接口改动有兼容说明。
- [ ] 日志能回答“哪一轮、哪一句、哪个请求”。
- [ ] 没有提交密钥、个人音视频、`instance/`、`.venv/`。

## 对接

- 施孔烨：对话服务接口、`ApprovedReply`、记忆/档案。
- 王皓：语音后端、TTS 队列/取消、媒体流。
- 陈跃权：页面路由、事件订阅、视觉面板。
- 王杰/郭子毅：视觉事件与模型输出字段。
