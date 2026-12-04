# 本机环境记录（王杰 · 实时 CV 接入）

对应 `docs/development-environment.md` 的基线，记录本机实测与偏离项。
换机器复现请直接看第 4 节命令；只在当前这台机器成立的妥协在第 3 节单独标出。

## 1. 机器

| 项 | 值 |
| --- | --- |
| 系统 | Windows 11（NT 10.0.26200），x64 |
| GPU | NVIDIA GeForce GTX 1650 Ti，4 GB，驱动 555.97 |
| Node | v24.18.0（跑 `vision/tests` 用，不需要装依赖） |
| 包管理 | conda 22.9.0（miniconda3 在 `C:\Users\ASUS\miniconda3`） |
| 已有 Python | 3.10.0（`C:\Program Files\Python310`）、conda 3.9.12 / 3.8.20 |

## 2. 为什么必须是 3.11，而不是拿现成的 3.9 跑

原本想复用本机已有的 conda 3.9 环境省事，压测后否掉了：

| 证据（`pip index versions` + 镜像 simple 索引） | 结论 |
| --- | --- |
| `torch 2.14.1` 只发布 `cp310` / `cp311` wheel | 3.9 装不上锁定的 PyTorch |
| `numpy 2.4.6` 的 wheel 从 `cp311` 起；3.10 下 `pip` 最高只能解析到 2.2.6 | 3.10 也过不了 `requirements-cv.txt` |
| `mediapipe 1.2.3` 是 `py3-none-win_amd64` | 与 Python 小版本无关，3.11 直接用 |

另外本机现有 conda 环境的版本过旧（`pytorch` 环境是 torch 1.7.1+cpu，`yolov5` 是 1.8.2+cu102），
没有 `ultralytics` / `mediapipe` / `flask`，做视觉联调等于从头装一遍，不如按基线新建。

所以按 `.python-version` 建了 **CPython 3.11.11 的项目内环境**：`Computer_Version/.venv`。

## 3. 本机三个偏离项（换机器时注意）

### 3.1 用 conda 建 3.11.11，而不是 uv

仓库 `docs/development-environment.md` 给的命令是：

```sh
uv python install 3.11.11
uv venv --managed-python --python 3.11.11 --seed .venv
```

本机 `uv` 未安装，且 GitHub Release 资产在这条网络上下载会反复 `IncompleteRead`，
于是改用清华 conda 镜像（HTTP，稳定）建同名同版本的解释器，路径仍是项目内 `.venv`：

```powershell
$env:CONDA_PKGS_DIRS = '<workspace>\.conda-pkgs'
conda create -y -p '<仓库>\.venv' --override-channels `
  -c http://mirrors.tuna.tsinghua.edu.cn/anaconda/pkgs/main python=3.11.11
```

结果：`python --version` → `3.11.11`；`import lzma, sqlite3, ssl` 通过（sqlite 3.54.1）。
**差异**：这是 conda 环境而不是 venv，`.venv` 下没有 `pyvenv.cfg`。日常使用、PyCharm 指向解释器都不受影响；
若要求与队友严格一致，装了 uv 之后按官方命令重建一次即可，本目录内容不用改。

### 3.2 pip 的临时目录补丁（`sitecustomize.py`）

现象：本机在 DSH 沙箱里，`tempfile.mkdtemp()` 创建的目录随后不可写，pip 解包直接报

```
PermissionError: [Errno 13] Permission denied: .../pip-unpack-xxxx/flask-3.1.2-py3-none-any.whl
```

对照实验：同一进程 `os.makedirs()` 建的目录可正常写入。于是放了
`.venv/Lib/site-packages/sitecustomize.py`，把 `mkdtemp` 换成语义等价、基于 `makedirs` 的实现。
**这不是项目代码**，只影响这一个环境；正常机器上删掉无副作用。

### 3.3 走 HTTP 镜像装依赖

这台机器的 Windows schannel 出问题：`curl.exe`、`git`、`Invoke-WebRequest` 都完不成 TLS 握手
（`git clone` 报 `schannel: AcquireCredentialsHandle failed ... SEC_E_NO_CREDENTIALS`），
但 **Node 与 Python 自带的 TLS 栈正常**（本次仓库就是这样取下来的）。

因此依赖统一从阿里云 HTTP 镜像装，并加 `--no-cache-dir`（pip 缓存目录在沙箱外会被拒）：

```powershell
.\.venv\python.exe -m pip install --no-cache-dir `
  --index-url http://mirrors.aliyun.com/pypi/simple/ `
  --trusted-host mirrors.aliyun.com -r requirements.txt
```

## 4. 从零复现（另一台 Windows 机器）

```powershell
git clone https://github.com/XiaoBaner/Computer_Version.git
cd Computer_Version

# 1) Python 3.11.11（有 uv 就按 docs 的 uv 命令；否则用 conda，见 3.1）
# 2) 基础依赖
.\.venv\python.exe -m pip install -r requirements.txt
.\.venv\python.exe -m pip check
.\.venv\python.exe -c "import lzma, sqlite3, ssl"

# 3) 契约回放（只要标准库）
.\.venv\python.exe tools/replay_contract.py

# 4) 视觉依赖（YOLO/ByteTrack/训练联调用）
.\.venv\python.exe -m pip install -r requirements-cv.txt
.\.venv\python.exe -c "import torch, torchvision, cv2, ultralytics; print('cv ok')"

# 5) 视觉模块自查
cd vision
node tests/signals.test.mjs
node tests/emit.test.mjs
node tests/make_fixture.mjs
cd ..
.\.venv\python.exe tools/replay_contract.py --file vision/tests/fixtures/vision-events.json
```

## 5. 本机验收快照

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| 解释器 | `.\.venv\python.exe --version` | `Python 3.11.11` |
| 标准库 | `-c "import lzma, sqlite3, ssl"` | 通过，sqlite 3.54.1 |
| 依赖一致性 | `-m pip check` | `No broken requirements found.` |
| Web/测试栈 | `import flask, PIL, pytest` | 3.1.2 / 11.3.0 / 8.4.2 |
| 契约回放 | `tools/replay_contract.py` | 4/4 场景 OK |
| 视觉依赖锁 | `-r requirements-cv.txt` | 全部按锁装上：torch 2.14.1、torchvision 0.29.1、opencv 5.0.0.93、numpy 2.4.6、ultralytics 8.4.175、lap 0.5.13、setuptools 80.9.0 |
| 视觉导入 | `import torch, torchvision, cv2, ultralytics` | 通过；`torch.cuda.is_available()` 为 `False`（装的是 CPU 轮子） |
| 视觉纯逻辑 | `node tests/signals.test.mjs` | 9 passed |
| 事件构造 | `node tests/emit.test.mjs` | 6 passed |
| 产帧过契约 | `make_fixture.mjs` + `replay_contract.py --file` | 4 帧全部 OK |
| 评测脚本 | `vision/evaluation/metrics.py` | 输出抢话率/该接未接率/等待时长 |

⚠️ 当前装的是 **CPU 版 PyTorch**（`2.14.1+cpu`，`torch.cuda.is_available() == False`）。
这与基线“NVIDIA 环境按驱动和操作系统选择官方 PyTorch wheel”的要求有差距：

- 只做推理验证/离线对照，CPU 够用；
- 要跑 GPU（1650 Ti，驱动 555.97 支持 cu121/cu124），按下面换装同版本的 CUDA 轮子，并记录设备轮子与耗时：

```powershell
.\.venv\python.exe -m pip install --index-url https://download.pytorch.org/whl/cu124 `
  torch==2.14.1 torchvision==0.29.1
```

换装后回到本节表格再跑一遍 `pip check` 与 `import torch; torch.cuda.is_available()`。

## 6. 实机验证记录（W1 / W4）

测试时间 2026-11-28，本机 Edge，观察器页 `vision/runtime/demo.html`。

| 项目 | 结果 | 判定 |
| --- | --- | --- |
| 浏览器 | Microsoft Edge **158.0.4370.45**（Chromium 158；本机未装 Chrome） | 记录；与基线 Chrome 158 同一引擎 |
| 运行方式 | **Web Worker**（classic worker + importScripts，符合基线 §1.1） | ✅ |
| 冷启动（资产已缓存） | pipeline 0 ms → umd(importScripts) 12 ms → fileset 0 ms → createFromOptions(wasm+模型) 197 ms，合计 **209 ms** | ✅ 记录 |
| 帧率 · GPU delegate | **11 FPS**（Worker + GPU，实测首个统计窗口：11 帧/秒，错误 0） | ✅ 达标（目标 10–15） |
| 帧率 · CPU delegate | **11–21 FPS**（主线程那一轮的数据；21 是首个窗口不足 1 s 的偏高读数） | ✅ 稳态同为 ~12 |
| 摄像头 | `USB2.0 HD UVC WebCam (13d3:56a2)`，`640×480 @30fps`，`readyState=4` | ✅ |
| 采集画面亮度 | **145**（0–255；<10 才算没出画） | ✅ 摄像头出画正常 |
| `mouth_motion` / `good` | 出现 | ✅ |
| `head_turn` | 出现 | ✅ |
| `unavailable`（关摄像头） | **只出现 1 条** | ✅ 符合“关闭后只发一次不可用” |
| `quality=low` | 遮光时触发 | ✅ |
| `stop()` 后是否还有新帧 | 没有；摄像头指示灯灭 | ✅ W1 的清理语义通过 |
| 控制台报错 | 无 | ✅ |
| 冷启动 | 首次需编译 14 MB wasm + 加载 3.6 MB 模型，等待偏长；未逐阶段计时 | ⬜ 待补数字 |

**结论**：W1（`startVision` / `stop` 语义）与 W4（三类事件语义）实机通过。

### 6.1 资产与版本（便于复验）

| 资产 | 版本 / 校验 |
| --- | --- |
| `@mediapipe/tasks-vision` | 1.2.3（bundle 走 jsDelivr，wasm 与模型走本地） |
| `models/face_landmarker.task` | 3,758,596 B；SHA-256 `64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff` |
| `models/wasm/vision_wasm_internal.wasm` | 14.0 MB |
| 本地服务器 | `vision/tools/serve.py`（`application/wasm` + `no-store` + 多线程） |

### 6.2.1 画面显示（本机踩过的坑，队友大概率也会遇到）

`demo.html` 早期直接显示 `<video>`，在这台机器上**画面全黑**，但同一时刻
`drawImage(video)` 采样到的亮度是 145、事件 confidence 0.55–0.74——说明摄像头与解码都正常，
问题只在 `<video>` 的渲染。

因此页面改为：`<video>` 保持 `opacity:0` 只当帧源，画面统一由 `<canvas id="preview">`
每帧 `drawImage` 出来。**陈跃权做正式页面时建议同样处理**，否则演示机上可能又黑一次。

### 6.2 观察器参数（本次实测值，正式对照前需冻结）

| 参数 | 值 |
| --- | --- |
| 目标帧率 `fps` | 12 |
| `delegate` | GPU（默认） |
| `mouthOn / mouthOff` | 0.09 / 0.055 |
| `mouthFramesToArm` | 2（原始值连续两帧超阈才起判） |
| `yawOn / yawOff` | 0.42 / 0.28 |
| `faceGraceMs` | 1200 |
| `cooldownMs` | 320 |
| `minBrightness / minFaceRatio` | 38 / 0.02 |
| `windowMs`（M5 滑动窗口） | 600（落在基线 0.5–1 s 内） |
| `gazeCenter / gazeVertical`（M3 视线代理阈值） | 0.3 / 0.4 |
| `calibrateMs`（M2 加载期校准） | 1500 |
| `mouthRise / mouthHysteresis`（自适应静息基线） | 0.07 / 0.035 |
| `mouthFloorMax`（基线最多把起判点抬高多少） | 0.25 |
| `unavailableCooldownMs / faceStableMs`（防抖动） | 1500 / 600 |
| emotionIntervalMs / emotionStateIntervalMs（标签 / 过程量） | 250 / 83 |
| 基线窗口 / 漂移判定 | 1500 ms / 连续 5 帧（亮度变化 >35、偏航变化 >0.3、脸占比掉一半） |

**阈值为什么改成这样**：2026-11-28 首轮 Worker 实测里，人在静默状态仍持续产出
`mouth_motion`，confidence 只有 **0.02–0.13**——说明原来的 `mouthOn=0.045` / `mouthOff=0.02`
与静默残余（jawOpen ≈ 0.02–0.05）重叠，属于噪声误触发。
现在抬到 0.09 / 0.055，并要求原始值连续两帧超阈（单帧尖峰不触发，见
`tests/signals.test.mjs` 的三条消抖用例）。**正式对照前需按新阈值复测一次并冻结。**

### 6.3 Worker 路线（已改为 classic + importScripts 打包，待复测）

原来的两条路都不通，根因是 MediaPipe 的 wasm 加载方式：

- **module worker**：MediaPipe 内部用 `importScripts()` 载 wasm 胶水；module worker 没有 `importScripts`，退到 `document.createElement('script')` 分支，worker 里没有 `document` → 抛 `ModuleFactory not set.`
- **classic worker + 动态 import**：Chrome 不支持在 classic worker 里用动态 `import()`，我们的 ESM 模块载不进去。

现行方案（已实现）：

| 环节 | 做法 |
| --- | --- |
| 我们的纯逻辑 | `tools/build_worker.mjs` 把 `signals.js` + `pipeline.js` + `worker.classic.body.js` 拼成 `runtime/worker.classic.js`（无 import/export，530 行 / 15 KB） |
| tasks-vision | classic worker 里用 `importScripts()` 载 **UMD 版** `vision_bundle.js`（本地 `models/vendor/`，失败回退 CDN），全局 `Vision.FaceLandmarker` |
| 兜底 | Worker 初始化失败时 `index.js` 自动回退主线程，并在状态栏说明原因 |

改完后的 Worker 路径已在浏览器里跑通（2026-11-28 复测：`umd(importScripts) = 12 ms`、
`createFromOptions = 197 ms`，总 209 ms，事件正常产出）。6.1 里 Worker 的 FPS 待补一次读数。

### 6.4 仍需补的记录

- [ ] Chrome 158.0.8127.36 安装与版本记录（或团队确认改用 Edge 158 并写进验收记录）
- [ ] 冷启动逐阶段耗时（F12 里 `[vision stage] bundle / fileset / createFromOptions`）
- [ ] `quality` 分布统计（24 段采集时一并产出）
- [ ] 若要用 GPU 跑 YOLO：换 cu124 轮子并记录设备与推理耗时
- [ ] `models/yolo26n.pt` 的 SHA-256 复核（基线记的是 `9b09cc8b…ad4fef`）