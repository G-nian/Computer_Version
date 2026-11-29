# Computer_Version
A Project Designed for Computer Version Course Coverd by Grade 2026 Group No.1 YunNan Normal University

## 普绪喀的回信 · 周末开发入口

全组按 2026 年 11 月 28–29 日集中开发。先看[六人分工与两天联调时间表](docs/weekend-development.md)，再按自己的模块接接口。

- [浏览器和 Flask 的 HTTP / WebSocket 协议](docs/weekend-wire.md)
- [六人模块接口与交接样例](docs/weekend-modules.md)
- [语音 ASR 流式接口、离线工具与后端说明](wanghao/voice/asr/README.md)
- [可机读事件表](contracts/events.v1.json)与[离线联调样例](contracts/examples.v1.json)。仓库根目录运行 `python tools/replay_contract.py` 核对样例。
- [PyCharm 环境与依赖](docs/development-environment.md)及[完整 Demo 基线和验收](docs/demo-development-baseline.md)
- [Flask 启动、模块接入与联调验收](docs/text-integration.md)

## 2D 数字人本地运行

按 [开发环境说明](docs/development-environment.md) 准备并启用项目的 `.venv`，然后在仓库根目录运行以下命令。

### 离线预览

```sh
python tools/avatar_preview.py --open
```

在浏览器打开 [离线预览](http://127.0.0.1:5051/)，可手动切换表情、眼睑、嘴型和场景，也可回放四个联调样例。Windows 可双击 `start-avatar.cmd` 启动。

### 实时演示

```sh
python -m pip install -r requirements-live.txt
python tools/avatar_preview.py --live --open
```

打开 [实时演示](http://127.0.0.1:5052/)。勾选「对白声音」后，发送文字可播放固定中文样音，播报中可点「打断」。勾选「环境声」后，发送「我想练习怎么开场」可检查灯光和环境声过渡。Windows 安装依赖后也可在 PowerShell 运行 `.\start-avatar.cmd --live`。

运行 `python tools/replay_contract.py` 可检查四个协议样例。实时服务启动后，可用 Node.js 22 或更高版本及 Edge 或 Chromium 运行 `node tools/verify_live.mjs`，复跑本机浏览器验收。素材和团队接入方式见 [2D 素材说明](docs/avatar-artwork.md) 与 [接入和本机实测记录](docs/live-verification.md)。
