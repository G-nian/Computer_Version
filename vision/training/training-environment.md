# 训练环境与复现记录

本文件只覆盖 `vision/training/v2` 的训练与推理环境。Web 应用仍按 [开发环境基线](../../docs/development-environment.md) 使用仓库根目录的 `.venv`（CPython 3.11.11）；训练用独立解释器，两者不要混装。

## 1. 本机实测版本

| 项目 | 版本 | 说明 |
| --- | --- | --- |
| 操作系统 | Windows 11 x64 | CPU 训练，无 GPU 路径 |
| Python | CPython 3.12.10 | 与 `requirements.txt` 记录的 3.11.11 不同，训练环境单独维护 |
| PyTorch | 2.14.1+cpu | 与训练包记录一致 |
| NumPy | 2.5.4 | 训练包锁 2.5.5，本次只差补丁位；下方复现结果仍是逐字节一致 |
| ONNX | 1.23.2 | 与 `requirements.txt` 一致 |
| ONNX Runtime | 1.32.0 | 与记录一致，CPUExecutionProvider |
| seed | 20261204 | 超参见 `training.json` 的 `policy` |

## 2. 复现命令

从冻结 NPZ 训练模板开始，输出目录必须为空：

```bash
cd training/CREMA-D-trained-v1/source
python -m vision.training.v2.crema_baseline train --data ../data --output ../retrained-model
```

本机实测输出：

```
{"train": {"n": 72, "accuracy": 0.9166666666666666, "macro_f1": 0.9157411911759737},
 "val":   {"n": 24, "accuracy": 0.2916666666666667, "macro_f1": 0.2698412698412698},
 "test":  {"n": 24, "accuracy": 0.20833333333333334, "macro_f1": 0.12549019607843137}}
```

与原报告一致。更关键的是权重也一致：

| 文件 | 原包 SHA-256 | 本次重训 SHA-256 |
| --- | --- | --- |
| `model.pt` | `09d6f41d…7621fe` | `09d6f41d…7621fe` |
| `model.onnx` | `208d2e8d…c155b9e` | `208d2e8d…c155b9e` |

即：同版依赖下，从冻结特征重训可以逐字节还原交付模型，不需要重做视频解码或浏览器提取。

## 3. 复验命令

新增 `verify_package.py` 做一次不依赖绝对路径的完整复验：包内哈希、冻结划分与演员隔离、逐片段 top-1 与 `evaluation.json` 的一致性、全部 120 段上的 ONNX/PyTorch 数值一致性。

```bash
python -m vision.training.v2.verify_package --package ../CREMA-D-trained-v1
```

本机结果：`passed=true`，120 段 ONNX 与 PyTorch top-1 全同，最大绝对误差 `9.54e-07`，三集合指标与报告一致。原包与重训包都通过。

## 4. 环境相关注意事项

1. **pip 的临时目录必须可写**。受限环境下 pip 在 `%TEMP%` 解包会被拒绝，把 `TMP`/`TEMP` 指到工作目录即可；依赖安装不影响仓库内容。
2. **ONNX 导出会打印 TorchScript 弃用警告**，这是 PyTorch 2.9 起把 `torch.export` 设为默认导出器导致，`crema_baseline.export` 显式传了 `dynamo=False`，行为与交付版本一致，不是错误。
3. **不要重复标准化**。mean/scale 已固化在权重里，输入是 224 维原始统计量。
4. **测试基准（28 项）**：`python -m unittest vision.training.v2.test_v2 vision.training.v2.test_crema vision.training.v2.test_va vision.training.v2.test_verify_package`。本机另跑 `node vision/training/v2/inference.test.mjs` 与 `node vision/training/collector/core.test.mjs` 共 5 项。全部通过。`node --test` 在本机受进程沙箱限制（spawn EPERM），因此直接执行测试文件。
5. **根 CI 不装训练依赖**：根 `requirements.txt` 只有 Flask 一侧的依赖，没有 numpy/torch。四个 v2 测试模块在缺依赖时会整模块 skip（不是 error），`verify_package.py` 也把 numpy/torch 放在函数内导入，所以 `python -m pytest -q` 能正常收集。要跑 v2 实体测试，用 `vision/training/v2/requirements.txt` 单独建环境。
6. **数据集与权重不进仓库**（`.gitignore` 已排除 `data/`、`*.pt`、`*.onnx`），复现依赖训练包单独分发。

## 5. 旧机器绝对路径的处理

上一轮数据准备用的两个一次性脚本带有原电脑路径，且依赖 Playwright/Chrome 与媒体文件，未纳入仓库：

- `extract-crema.cjs`：硬编码 Playwright 模块目录、Python 解释器与 Chrome 路径；
- `verify-crema-model.py`：硬编码 `work/Computer_Version` 与 `outputs/` 布局。

仓库内的等价能力因此改为无路径依赖的实现：

- 特征提取在浏览器内完成，入口是 `vision/training/v2/extract-video.html`，不读本地路径；
- 模型复验用本文件第 3 节的 `verify_package.py`，只接受一个 `--package` 目录参数，内部全部相对解析。

需要重新下载 CREMA-D 片段时，仍可直接用官方仓库的 `VideoFlash/*.flv` URL，脚本不需要写死本机目录。
