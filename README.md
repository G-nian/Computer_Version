# Computer_Version
A Project Designed for Computer Version Course Coverd by Grade 2026 Group No.1 YunNan Normal University

## 普绪喀的回信 · 周末开发入口

全组按 2026 年 11 月 28–29 日集中开发。先看[六人分工与两天联调时间表](docs/weekend-development.md)，再按自己的模块接接口。

- [浏览器和 Flask 的 HTTP / WebSocket 协议](docs/weekend-wire.md)
- [六人模块接口与交接样例](docs/weekend-modules.md)
- [效价与具体表情对应设计](docs/expression-valence-design.md)
- [语音 ASR 流式接口、离线工具与后端说明](wanghao/voice/asr/README.md)
- [可机读事件表](contracts/events.v1.json)与[离线联调样例](contracts/examples.v1.json)。仓库根目录运行 `python tools/replay_contract.py` 核对样例。
- [PyCharm 环境与依赖](docs/development-environment.md)及[完整 Demo 基线和验收](docs/demo-development-baseline.md)
- [Flask 启动、模块接入与联调验收](docs/text-integration.md)

## 启动普绪喀

安装 `requirements.txt` 后运行 `python -m app`。Windows 的 `start-avatar.cmd` 调用同一入口。默认监听本机 `127.0.0.1:8421`；跨设备演示使用 HTTPS/WSS，配置步骤见 [Flask 启动与验收](docs/text-integration.md)。

离线协议回放运行 `python tools/replay_contract.py`。数字人与固定样音的旧流程保留为独立的 [开发验收工具](docs/live-verification.md)。
