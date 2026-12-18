# PR #43 复核与集成交接

## 复核进度

[王杰已批准 f7e32139](https://github.com/XiaoBaner/Computer_Version/pull/43#pullrequestreview-6413692860)，[远程 contract #172](https://github.com/XiaoBaner/Computer_Version/actions/runs/50250690864) 已通过。#43 尚未合并。约定先合 #43，随后由王杰将会话分支 rebase 到包含 #43 的 main，再复跑集成测试并核对真机表现。

[合并后验收清单](./pr43-session-checklist.csv)

## 接口确认范围

王杰在 2026-12-18 的非作者评审中确认了以下行为。#43 本身与会话试合版本的能力分开记录。

- #43 的 emotionTemporal 只认布尔 true，默认关闭。主线程、Worker、直接创建 tracker 及回放保持同一口径。
- 会话试合版的 speechPolicy 默认 off。王杰已在主线程 extras 和 Worker 每帧消息中传入同源 speaking。此接线不属于独立 #43 的上线能力。
- emit.toVisionFrame 的 v1 和 v2 均不传 temporal、temporal_events，也不混入普通 events。area 与 overlap_ms 留作本地调试。
- Worker 沿用单一 WORKER_VERSION、LF/CRLF 归一化和 --check，temporal.js 先于 emotion.js 拼装。集成时已重建生成物。

## 证据归属与下一步

本次核对了 GitHub 的 APPROVED、#172 成功状态，并重新通过本地 Worker 校验。王杰报告 vision-node 与 contract 均成功。其 integration/pr43-session 试合解决了 6 个文件冲突，Node 290 项、pytest 35 项和 Worker 检查通过。此次未能从远端读取该试合分支，未独立复跑这两组测试。以上计数不能与 #43 单分支结果相加。

合并与 rebase 后，由王杰重跑集成和真机核对，郭子毅协助定位时序差异。记录实际提交号、设备、浏览器和匿名片段编号。未执行项目不得记作通过。若有冲突，先合源文件，再重建 Worker，勿手改生成物。

## 本地检查

Windows，Node 20.20.2。按 contract.yml 的三个目录展开测试文件，共 211 通过、0 失败。本段为此前本地结果。运行命令如下，通配符由 Bash 展开。

    node vision/tools/build_worker.mjs --check
    node --test vision/tests/*.test.mjs tests/*.test.mjs tests/web/*.test.mjs

## 离线实验不作为验收依据

A1 未接入摄像头。Python 3.12 安装 vision/tools/requirements-lk.txt 后，需额外取得本地授权的 model、data/features 和 tracks.jsonl。在含 tracks.jsonl 的工作目录运行 python vision/tools/lk_eval.py model --compare。原始视频提取是单独步骤，先前使用 MediaPipe 1.4.0、OpenCV 5.1.0 与 face_landmarker.task；缓存复跑不依赖这两项。未提供模型和特征时不能独立复现真人结果。

上次本地回放 120 段已缓存的 CREMA-D 特征，evidence/temporal_windows.json 每片生成 2、10、60 秒三个尾部窗口，只统计实际存在的帧，不代表视频达到 60 秒。窗口不参与投票。metrics.csv 与先前一致，SHA256 为 1dc31efd152a5aa9475786ef07d19ddb79284d3a51c956eaa45c293306f1daaa。未把派生特征或权重放入补丁。
