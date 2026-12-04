# Computer_Version
A Project Designed for Computer Version Course Coverd by Grade 2026 Group No.1 YunNan Normal University

## 郭子毅 · 片段采集与训练 v2

双击 `vision/training/collector/start-collection.cmd` 打开本地采集台（也可在仓库根运行 `python -m vision.training.v2.serve`）；摄像头画面只在浏览器处理，导出 52 维动作特征与独立标注。
完整步骤见 [采集、双人标注与训练说明](vision/training/v2/README.md)；环境与逐字节复现见 [训练环境记录](vision/training/training-environment.md)，效价→情绪的边界见 [效价到情绪](vision/training/valence-to-emotion.md)。新增四类为研究候选，尚无真实采集数据或真实识别成绩。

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

### 一键启动（Windows / macOS / Linux）

先安装依赖：

```bash
python -m pip install -r requirements-live.txt
```

然后任选一种：

- Windows：双击 `start-psyche.cmd`；
- macOS：双击 `start-psyche.command`；
- Linux：`./start-psyche.sh`；
- 任意系统：`python start-psyche.py`。

默认打开 `http://127.0.0.1:8421/web/avatar-preview/index.html?live=1`；端口被占用时会自动顺延。
完整说明见 [一键启动与部署](docs/one-click-start.md)。

也可以按 [开发环境说明](docs/development-environment.md) 准备 `.venv` 后手动运行：安装
`requirements.txt`，再执行 `python -m app`；Windows 的 `start-avatar.cmd` 调用同一入口。
默认监听 `127.0.0.1:8421`；跨设备演示使用 HTTPS/WSS，配置步骤见
[Flask 启动与验收](docs/text-integration.md)。

离线协议回放运行 `python tools/replay_contract.py`。数字人与固定样音的旧流程保留为独立的 [开发验收工具](docs/live-verification.md)。
