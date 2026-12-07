# 成员目录

这里放每位成员的个人材料，**不放第二份可运行代码**。代码仍在对应模块目录维护。

## 目录结构

```text
members/
├── README.md                    # 本文件
├── REFERENCES_TEMPLATE.md       # 依据与出处模板
├── DEPLOY_LOG_TEMPLATE.md       # 本地部署与真实操作日志模板
├── wanghao/
│   ├── README.md
│   ├── logs/
│   └── evidence/
├── chenyaowu/
├── shikongye/
├── chenyuequan/
├── wangjie/
└── guoziyi/
```

## 每个人的 README 要写什么

- 姓名、角色、负责模块；
- 主要代码目录与可改边界；
- 12.20 前交付物；
- 依赖的接口/成员；
- 必须提交的依据与出处；
- 本地部署与真实操作计划；
- 验收清单。

## 日志与证据

- `logs/`：按 [`DEPLOY_LOG_TEMPLATE.md`](DEPLOY_LOG_TEMPLATE.md) 填写的部署/操作日志；必须脱敏。
- `evidence/`：截图、录屏索引、指标表、来源核对记录；文件名带日期，例如 `2026-12-10-win11-deploy.md`。
- 不提交原始音视频、个人数据、数据集、模型权重、密钥。

## 命名

- 目录用姓名拼音全小写：`wanghao`、`chenyaowu`、`shikongye`、`chenyuequan`、`wangjie`、`guoziyi`。
- 日志/证据文件名：`YYYY-MM-DD-<系统或场景>-<简短说明>.md`。
- 一个文件只对应一次部署或一次操作，便于复核。

## 提交要求

每个 PR 至少包含：

1. 代码或文档改动；
2. 依据与出处（见 [`REFERENCES_TEMPLATE.md`](REFERENCES_TEMPLATE.md)）；
3. 本地部署与真实操作日志（见 [`DEPLOY_LOG_TEMPLATE.md`](DEPLOY_LOG_TEMPLATE.md)）；
4. 已知问题与未完成项。

完整规范见 [`docs/团队开发与提交规范-2026-12-08.md`](../docs/团队开发与提交规范-2026-12-08.md)。
