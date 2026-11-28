# Flask 文字联调

在仓库根目录用项目虚拟环境启动。

```powershell
python -m pip install -r requirements.txt
python -X utf8 -m app
```

打开 [本机联调页](http://127.0.0.1:8421/)。看到普绪喀开场后，输入「今天想练一下开场」可收到项目内置规则回复。用两个独立的浏览器配置打开页面可以建立两个匿名测试身份。刷新会建立新的页面会话，浏览器原来的身份仍有效。

网页先取得签名 Cookie，再携同页的 `X-Page-ID` 调用 `GET /api/session/bootstrap`。连接 `/ws/session` 后送 `session.ready`，将 `audio_output` 设置为 `false`。同页重连沿用逻辑会话并跳过开场。完成文字展示后发 `reply.playback` 的 `shown` 回执。使用同一 `input_id` 重发相同文字会收到最终转写回执，重复的回复会被抑制。

默认在 Flask 的 `instance/` 保存会话签名密钥和 SQLite 文件。可用环境变量 `PSYCHE_SECRET_KEY` 与 `PSYCHE_MEMORY_DB` 指定其值或路径。此入口供单进程本机联调。记忆 HTTP 路由接入现有 SQLite 模块，聊天中的记忆草稿与直接保存留待下一轮接线。

此阶段使用内置规则回复与文字回执。正式数字人页面、模型服务、ASR/TTS、视觉输入和展示机声画验收仍待接入。

```powershell
python -X utf8 tools/replay_contract.py
python -X utf8 -m pytest -q tests/integration
```
