# PR #43 本地修订与联调交接

基于 4c05d74e，Codex 协助修改与测试。尚未推送、合并、部署或取得人工签核。

## 顺序与分工

先让王杰核对接口，待 #43 新提交的远程检查与人工评审通过后，先合 #43。王杰随后在包含 #43 的最新 main 上 rebase 会话分支，用 integration/pr43-session 解决冲突。先合 index.js 与 build_worker.mjs，再处理 emotion.js 和 worker.classic.body.js，最后统一生成 worker.classic.js。不要手工拼接生成物或覆盖任一方的整份运行时。

- 网页、Worker 和 metrics 只接受 emotionTemporal === true，直接调用 tracker 对应 temporal === true，默认均关闭。保留校准、心跳、低质处理、标签过滤、事件冷却和错误回调。旧适配器对象不启用时序。
- speechPolicy 属于会话侧，建议默认 off。后续由两条采集路径同帧传入 extras.speaking。时序侧清除除 surprise 外的候选，不叠加 jaw 降权。本次未验证会话分支。
- temporal 和 temporal_events 留在本地。完成事件的 area、overlap_ms 按整个候选累计，实时证据只计近两秒。速度取最近相邻有效帧。两版 toVisionFrame 均不发送这些时序字段。
- Worker 临时版本为标准化 LF 后源码的 SHA256 前 16 位。合并时与王杰的版本约定统一，只保留一处定义。集成后检查默认关闭、开启、低质丢脸重置、说话恢复、关镜迟到回调、主线程与 Worker 一致性及 OFF/GOOD/LOW 对照。

## 本地检查

Windows，Node 20.20.2。按 contract.yml 的三个目录展开测试文件，共 211 通过、0 失败。不是新提交的远程 CI。运行命令如下，通配符由 Bash 展开。

    node vision/tools/build_worker.mjs --check
    node --test vision/tests/*.test.mjs tests/*.test.mjs tests/web/*.test.mjs

## 离线实验不作为验收依据

A1 未接入摄像头。Python 3.12 安装 vision/tools/requirements-lk.txt 后，需额外取得本地授权的 model、data/features 和 tracks.jsonl。在含 tracks.jsonl 的工作目录运行 python vision/tools/lk_eval.py model --compare。原始视频提取是单独步骤，先前使用 MediaPipe 1.4.0、OpenCV 5.1.0 与 face_landmarker.task；缓存复跑不依赖这两项。未提供模型和特征时不能独立复现真人结果。

本次回放 120 段已缓存的 CREMA-D 特征，evidence/temporal_windows.json 每片生成 2、10、60 秒三个尾部窗口，只统计实际存在的帧，不代表视频达到 60 秒。窗口不参与投票。metrics.csv 与先前一致，SHA256 为 1dc31efd152a5aa9475786ef07d19ddb79284d3a51c956eaa45c293306f1daaa。未把派生特征或权重放入补丁。
