# 郭子毅 · 周六训练模块交付

日期：2026-11-28（北京时间）。对应小组 `docs/weekend-modules.md` 第 6 节。

**当前状态：代码与接口已验证；真实八类基线和扩类训练尚未完成。** 用户确认没有数据。已盘点微软 FER+ 官方标注，但没有原始人脸图片、可靠人物编号或小组原八类映射。不能将本包的合成图片测试当成真实识别成绩或周六全部验收通过。

## 本包包含什么

| 文件 | 用途 |
| --- | --- |
| `data-audit.json` | 35,887 行官方标注的真实统计、来源提交、SHA-256 和许可限制 |
| `labels.json` | FER+ 八类建议映射；尚未确认等同于小组原八类 |
| `data.py` | 按人物划分、跨集合泄漏检查、文件与解码像素去重检查 |
| `ferplus.py` | 官方投票标签盘点及 FER2013 原始 CSV 导入 |
| `train.py` | ImageNet ResNet-18 冻结骨干、线性头训练、验证集选模和模型打包 |
| `predict.py` | 约定的单行 JSON 推理入口，错误输出到 stderr 并非零退出 |
| `evaluate.py` | 宏 F1、逐类精确率/召回率/支持量、混淆矩阵、错误样本和新旧版本对比 |
| `manifest.json`、`demo.png`、`expected.json` | 明确标记的接口替身及固定输入输出；不含真人图片 |
| `test_training.py`、`smoke.py` | 单元测试与完整合成图片训练流程检查 |
| `SATURDAY_REPORT.md` | 已完成事项、真实缺口、给王杰的交接说明 |

## 环境与立即可跑的接口

本次实测：Windows x64、CPython 3.12.10、PyTorch 2.14.1+cpu、Torchvision 0.29.1+cpu、Pillow 12.3.0、NumPy 2.5.4，无可用 CUDA。该独立训练环境不同于团队 Web 的 Python 3.11.11；没有修改全组依赖。`requirements.txt` 是训练模块的直接依赖锁，非完整传递依赖锁。

在仓库根目录安装本模块依赖，或使用已具备上述依赖的独立环境：

```sh
python -m pip install -r vision/training/requirements.txt
python -m unittest vision.training.test_training -v
python -m vision.training.predict --manifest vision/training/manifest.json --input vision/training/demo.png
```

预期标准输出仅一行 JSON，数值空格不影响含义：

```json
{"schema_version":1,"model_version":"fixture-only","label_version":"fixture-v1","status":"unknown","labels":[]}
```

`demo.png` 是程序生成的渐变色块，只用来检查文件读取和接口。`fixture-only` 通过 Pillow 校验图片后返回 `unknown`，只需要基础依赖。

真实模型按清单的 `threshold` 确认分类（默认 `0.5`）。若最高分唯一、达到 `0.4` 但低于清单阈值，预测保留 `status="unknown"` 和 `labels=[]`，另给出可选的 `candidate={"label_id":"…","score":原始分数}`。分数不足或并列最高时没有候选。该阈值尚未校准为分布外检测器。

适配器将每次弃权也发为 `model_result`。其 `classification_status="unknown"`，有候选时在 `labels` 中发送弱候选及原始分数，无候选、画面质量差或仅有占位模型时发送 `[{"label_id":"unknown","score":0.0}]` 以撤销旧提示。正式分类标为 `classification_status="ok"`。显示分类与生成对话提示时应分别读取状态和分数。

## 有人物编号的数据：正式推荐路径

图像应事先裁剪为单张人脸；本模块不含人脸检测器。每行标注为一个 JSON 对象，`path` 相对于数据根目录。以下为格式说明，所有示例 ID 均为虚构：

```json
{"annotation_version":"team-v1","sample_id":"example-image-01","subject_id":"example-person-01","unit":"image","path":"example-face.png","label_id":"neutral"}
```

同一人物的所有图像、片段衍生帧和增强样本必须使用同一个经过核实的匿名主体 ID。不能用图片文件名冒充人物 ID。先核对真实八类 ID，再替换/确认 `labels.json`。记录来源、许可、标注者和采集条件。

```sh
python -m vision.training.data --annotations datasets/team/annotations.jsonl --data-root datasets/team --labels vision/training/labels.json --output datasets/team/split.jsonl
python -m vision.training.train --split datasets/team/split.jsonl --data-root datasets/team --labels vision/training/labels.json --output models/guo-baseline-v1 --model-version guo-baseline-v1 --data-license "填写实际数据许可或授权记录"
python -m vision.training.evaluate --manifest models/guo-baseline-v1/manifest.json --split datasets/team/split.jsonl --data-root datasets/team --output models/guo-baseline-v1/evaluation.json
python -m vision.training.predict --manifest models/guo-baseline-v1/manifest.json --input datasets/team/保留人样本.png
```

固定随机种子为 20261128。人物列表先排序再打乱，约 70%/15%/15% 分到训练/验证/测试，至少需要三个主体。每一类在三个集合都必须有样本；缺类会报错，应补采数据或登记预先约定的划分，不能反复根据测试表现选种子。原始文件哈希和解码像素检查能发现完全重复，不能证明不同图片中的人一定不同。

真实训练默认下载 Torchvision 官方 `ResNet18_Weights.IMAGENET1K_V1`；首次运行需要网络和足够的本地缓存空间。骨干保持 eval，训练多类线性分类头，默认 20 轮、AdamW、学习率 0.001、batch size 32。用验证集宏 F1 选最优头，不用测试集选模型。训练预处理与推理一致：按 EXIF 旋转，RGB，双线性缩放到 224×224，除以 255，ImageNet mean/std 归一化。未加入数据增强。

输出目录必须为空，以免覆盖旧版本。生成 `model.pt`、`manifest.json`、`labels.json`、`split.jsonl` 和 `training.json`；推理前核对权重 SHA-256，使用 `weights_only=True` 加载。数据图片及模型权重依照仓库忽略规则留在本地，之后按实际许可通过稳定地址交付，不能只提交一个不存在的链接。

## FER+ 候选数据路径与限制

官方来源：[Microsoft FERPlus](https://github.com/microsoft/FERPlus)，盘点固定在提交 `ae2128abf776409c93e50cf7c9d87180673314e6`。官方代码/标注仓库是 MIT；这不能自动证明 FER2013 原始人脸图片可以重新分发。原始图片应从官方 README 指向的 [Kaggle 数据入口](https://www.kaggle.com/c/challenges-in-representation-learning-facial-expression-recognition-challenge/data) 按其条件取得。本包未包含这些图片。

```sh
git clone https://github.com/microsoft/FERPlus.git work/FERPlus
git -C work/FERPlus checkout ae2128abf776409c93e50cf7c9d87180673314e6
python -m vision.training.ferplus --annotations work/FERPlus/fer2013new.csv --audit-output work/ferplus-audit.json
```

取得未打乱行序的原始 `fer2013.csv` 后可以导入：

```sh
python -m vision.training.ferplus --annotations work/FERPlus/fer2013new.csv --audit-output work/ferplus-import-audit.json --fer2013 datasets/fer2013.csv --output datasets/ferplus
```

导入保留原始 train/val/test 划分，`subject_id=null`，明确不声称按人隔离。训练和评估必须显式增加 `--allow-missing-subjects`，报告也保留该限制；它不满足严格的按人验收。导入后若检出重复图片，应先保留去重记录并处理冲突；不要关闭校验来强行运行。

本包采用自定义“唯一最高票且超过全部票数一半”的单标签规则，`unknown`/`NF` 获胜及无严格多数的样本排除；不是声称复现原论文的完整训练策略。

| 类别 ID | 中文 | train | val | test |
| --- | --- | ---: | ---: | ---: |
| neutral | 中性 | 7495 | 1063 | 936 |
| happiness | 高兴 | 7083 | 847 | 872 |
| surprise | 惊讶 | 2742 | 378 | 341 |
| sadness | 悲伤 | 2384 | 279 | 295 |
| anger | 愤怒 | 1643 | 234 | 219 |
| disgust | 厌恶 | 46 | 13 | 7 |
| fear | 恐惧 | 340 | 40 | 50 |
| contempt | 轻蔑 | 78 | 8 | 9 |

表格是已取得标注的统计，**不是本地已取得的图片数量**。少数类样本严重不足，尤其测试中的厌恶与轻蔑，后续报告必须同时显示支持量，不能只报准确率。图片为 48×48 单图；无帧率、说话状态和可核实主体编号，不做时序定位或人物独立泛化结论。

## 扩类与新旧对比

只有取得明确的新类别定义和真实标注后才扩类。新标签表使用新 `label_version`，保留原八类 ID 与顺序为前缀，将新增类追加到末尾。记录新增类的可见证据、正例、易混淆负例、标注单位和各集合支持量。

训练时加 `--base-labels vision/training/labels.json`，使用包含原始记录及新类记录的固定划分。两版原八类的 `sample_id`、人物、图片路径、标签、划分和哈希必须一致；对比程序发现变化会拒绝输出结论。

```sh
python -m vision.training.evaluate --manifest models/guo-expanded-v1/manifest.json --baseline-manifest models/guo-baseline-v1/manifest.json --split datasets/team/expanded-split.jsonl --data-root datasets/team --output models/comparison.json
```

原八类宏 F1 只平均原八类，预测成新增类仍记为原类别的漏检。全类别结果另报。指标使用阈值拒绝之前的 argmax，拒绝率单列。错误记录自动列样本 ID、真值、预测和分数；至少两例还需查看真实图片并人工分析，不会自动编造原因。延迟报告为 CPU 模型调用耗时，不含图片预处理及摄像头链路。

当前实现只支持单图、互斥的单标签分类。可共存动作需要独立多标签头和逐类阈值；视频需要采帧/时序实现与相应数据，均未实现，不能将它们当成已有扩类成果。

## 验证记录

14 项 unittest 通过；仓库现有 4 组 `tools/replay_contract.py` 回放通过。完整冒烟使用 24 张程序生成噪声图片、随机初始化 ResNet-18、1 轮头训练，验证了保存/加载、推理、评估和篡改哈希拒绝。仅验证软件流程，不提供表情准确率证据。

```sh
python -m vision.training.smoke --output work/training-smoke
```

指定新的空目录运行。`--smoke-test` 会将模型清单标记 `evaluation_only=true`，其权重不能用于真实演示。由于没有原始人脸数据，本次未验证预训练权重下载后的真实数据收敛、泛化、真实错误案例或浏览器部署。王杰可先用 `fixture-only` 联调未知类分支。
