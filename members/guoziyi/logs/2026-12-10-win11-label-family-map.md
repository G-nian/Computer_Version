# 本地部署与真实操作日志：labels v2 → family 映射与未知类降权

> 按 `members/DEPLOY_LOG_TEMPLATE.md` 填写。本 PR 只改 `vision/training/**`（训练侧），不改 `app/`、`conversation/`、`vision/runtime/` 的运行时代码路径，所以第 3、4 节记录的是本模块 CLI 的真实执行，而不是 Flask 会话。

## 1. 环境

| 项 | 值 |
| --- | --- |
| 成员 | 郭子毅 |
| 日期 | 2026-12-10 |
| 操作系统 | Windows 10 专业版 10.0.19044（x64） |
| CPU / 内存 | Intel Core i5-10200H（4 核 / 8 线程）/ 16 GB |
| GPU（如有） | 无（本模块 CPU 即可，未用 GPU） |
| Python | 3.12.10（训练依赖环境；根测试环境另建，见第 2 节） |
| Node（如用到前端构建） | v26.13.1 |
| 浏览器 | 本 PR 不含浏览器路径，未使用 |
| 仓库分支 | `feat/training-label-family`（基于 `main` 9a3c211） |
| commit SHA | 见 PR 顶部（推送后回填） |

## 2. 干净安装

```powershell
# 本 PR 的 Python 代码只用标准库（json / pathlib / argparse），不需要新增依赖。
# 两个环境都复用同一条安装路径：
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt          # 根环境（CI 口径）
.venv\Scripts\python -m pip install -r vision/training/v2/requirements.txt   # 训练环境（torch 等）
```

- 安装耗时：本 PR 未新增依赖，未重新计时；
- 是否报错：否；
- 报错原文（脱敏）：不适用；
- 解决方式：不适用。

## 3. 启动

```powershell
# 本 PR 不改运行时；为了给“干净环境跑得起来”留证据，只跑模块自带的 CLI。
python -m vision.training.v2.label_policy validate
```

- 实际端口：不适用（未启动服务）；
- 打开地址：不适用；
- 启动是否成功：CLI 正常退出（exit 0）；
- 启动日志中的关键行（脱敏）：`{"ok": true, "labels": 12, "families": 4, "per_family": {"resting": 1, "positive": 2, "tension": 6, "orienting": 3}}`

## 4. 真实操作

| # | 操作 | 预期 | 实际 | 结果 |
| --- | --- | --- | --- | --- |
| 1 | `python -m vision.training.v2.label_policy validate` | 12 类 / 4 family / 版本号一致 | `ok: true`，per_family 1/2/6/3 | 通过 |
| 2 | `python -m vision.training.v2.label_policy replay` | 17 例全过，未知类不导致空输出 | `passed True, cases 17`；`unknown-only` 输出 `excitement/unknown 0.39` | 通过 |
| 3 | `apply --labels-json '[{"label_id":"excitement","score":0.78}]'` | 降权 0.5 保留，`uncertain` | 输出 1 条 `unknown`、分数 0.39、`status=uncertain` | 通过 |
| 4 | `apply(--labels-json ... , sink="memory")` 的反例 | 直接报错，不落库 | `ValueError: labels/confidence must not be written to a user fact sink: memory` | 通过 |
| 5 | `node --test vision/training/v2/label_policy.test.mjs` | 5 项通过 | 5 pass / 0 fail | 通过 |

其他操作：`python tools/replay_contract.py`（5 例 OK，未改契约，仅回归）。

## 5. 测试与契约

```powershell
python tools/replay_contract.py       # 5 例 OK
python -m pytest -q vision/training/v2   # 38 passed（原有 28 + 新增 10）
node --test vision/training/v2/label_policy.test.mjs   # 5 pass
```

- 结果：全部通过；
- 失败项：无；
- 是否与本次改动相关：不适用。

## 6. 日志与证据

- 终端日志路径：本文件内联（脱敏）；
- 浏览器控制台日志路径：不适用；
- 截图 / 录屏：不适用（CLI 输出即证据）；
- 脱敏说明：只保留了本机 CPU/内存规格与命令输出；无姓名、无路径、无密钥、无个人音视频。

## 7. 已知问题与复现

- 已知问题：family 映射尚未接入 `vision/runtime/` 实时链路（王杰的目录）；`vision/training/v2/README.md` 已写明这一点。
- 复现步骤：见第 4 节表格，命令可直接复制执行。
- 影响范围：仅训练侧策略与文档；不影响现有实时演示。
- 是否阻塞合并：否。

## 8. 结论

- [x] 干净环境可安装（未新增依赖）
- [ ] 可一键启动 —— 本 PR 不涉及服务启动，见第 3 节说明
- [x] 至少一条真实操作通过（第 4 节 5 条）
- [x] 日志已脱敏并提交
- [x] 没有提交密钥、个人音视频、数据集、模型权重、`instance/`、`.venv/`
