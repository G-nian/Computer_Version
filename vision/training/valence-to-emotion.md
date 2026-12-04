# 效价 → 情绪：实现与可识别性边界

本文件说明新增的 `vision/training/v2/va_map.py`、`vision/training/va-prior.v1.json` 与其测试。它回答一个问题：**只知道效价（和唤醒度）时，能还原到哪一档离散情绪？**

结论先写：**能给出排序和概率分布，但六类里有若干对在 VA 上根本不可分，所以不能当作"效价分类器"报准确率。** 下面的数字全部来自先验自身的模拟，不是识别成绩。

## 1. 两种模式，不许混为一谈

| 模式 | 数据来源 | 输出状态 | 可以主张 | 不可以主张 |
| --- | --- | --- | --- | --- |
| `prior` | `va-prior.v1.json` 手设原型 | `prior_untrained` | 候选排序、歧义标记、可识别性分析 | 准确率、F1、校准、跨人泛化 |
| `fit` | 真实（效价, 唤醒, 单标签）标注 | `trained_on_real_va_annotations` | 在该划分上的 accuracy / macro-F1 / ECE | 跨域、跨数据集、人群估计 |

`fit` 在拿到真实 VA 标注前不会产出任何数字：样本少于 60 段或演员少于 3 人会直接报错，不给"凑合"的结果。

## 2. 先验是什么，不是什么

`va-prior.v1.json` 给十二类各写了一个 (valence, arousal) 原型和 `sigma_scale`，环绕模型（Russell 1980）的方位 + AffectNet/CAGE 论文里公开的分布方向。**这些坐标是工程默认值，由人选定，没有在本项目数据上拟合过**，文件里 `status` 固定为 `uncalibrated_design_prior`，每个输出都带 `note`。

因此先验能做的只有三件事：给候选排序、标出"这一档说不清"、把 VA 的信息损失算成数字。它不能替换在线规则分类器，也不能输出"情绪置信度"。

## 3. 可识别性：VA 到底能分开几类

`identifiability` 用高斯原型的 Bhattacharyya 重叠衡量两两可分性（阈值 0.8，即重叠 ≥ 0.8 视为不可分）。在十二类上跑出：

- 直接重叠对 **13 对**，例如 `fear–anger`、`fear–frustration`、`anger–frustration`、`happiness–amusement`、`disgust–contempt`。
- 单链接闭包后，十二类塌成很少的几块：阈值 0.9 时 7 块，0.8 时 2 块，0.5 时 1 块。这与环绕模型的经典结论一致——负性高唤醒那一角本来就挤在一起。
- 只有 `neutral`、`sadness`、`surprise` 在 0.8 阈值下与大部分类别保持距离。

也就是说：**VA 只能给出"正/负 × 高/低"的大区域，真正的类间区分要靠面部动作、语境和时长**。这与 `docs/expression-valence-design.md` 的"动作定类、效价排序"是同一条结论，本模块补的是反方向（效价→候选）与可量化证据。

## 4. 噪声下的恢复率（先验内部模拟）

对每个原型加高斯 VA 噪声后重新映射回先验，4000 次抽样：

| VA 噪声 σ | 六类平均 top-1 恢复率 | 最好 | 最差 |
| --- | --- | --- | --- |
| 0.1 | 79.0% | neutral 99.6% | happiness 51.8% |
| 0.2 | 60.5% | neutral 79.5% | anger 31.0% |
| 0.3 | 46.6% | sadness 67.5% | anger 20.4% |

σ=0.2 时 `happiness` 有 40% 被判成 `amusement`，`anger` 有 31% 被判成 `fear`、21% 被判成 `frustration`。这些数字的含义是：**如果只喂 VA，六类里最坏的一档只有三成机会被还原**。

注意这是先验自洽性 + 假设噪声，不是人脸数据的结果；σ 取多少也没有实测依据。它只能用来判断"值不值得为 VA 单独建一条链路"，不能写进验收成绩。

## 5. 真实数据怎么接

标注格式沿用 v2 契约（`unit=clip`），三个必填：

```json
{"clip_id":"c1","subject_id":"S01","label_state":"labeled","labels":["anger"],
 "valence":-0.55,"arousal":0.7,"va_source":"observer"}
```

约束（`schema.annotation` 已强制）：

- `valence` 与 `arousal` 必须同时给出或同时为 null，范围 [-1,1]；
- 有 VA 就必须写 `va_source ∈ {observer, self_report}`；
- **不允许由表情标签推算 VA**，采集工具页面也写了这句话。

训练与评估：

```bash
python -m vision.training.v2.va_map fit --annotations annotations.v2.jsonl --output va-fit.json
```

- 主体隔离划分：按 `subject_id` 打乱后 60/20/20，测试主体不参与建模；
- 未观测类别保留为"未观测"，不填 0、不当负样本；输出里单列 `unobserved_labels`；
- 模型是 2 维输入的对角高斯判别（10 个参数级别），适合几十到几百段的小样本，不比 MLP 更差但更不容易过拟合；
- 报告 `accuracy`、只对有支持类的 `macro_f1_supported`、`ece_top_label` 与混淆矩阵，并附 `claim` 说明适用范围。

CREMA-D 这一批 120 段**没有** VA 真值（FaceVote 只有六类众包票），所以 `fit` 目前只能在合成夹具上验证流程；任何真实数据结果都要等标注完成。样本量建议不小于 90 段、3 人以上，且每类至少 5 段。

## 6. 命令

```bash
# 单点查询：给效价/唤醒，拿候选与歧义标记
python -m vision.training.v2.va_map posterior --valence -0.5 --arousal 0.7

# 十二类的两两可分性与区域数（含阈值扫描）
python -m vision.training.v2.va_map identifiability

# 六类原型的回环自洽性
python -m vision.training.v2.va_map roundtrip --labels neutral,happiness,sadness,anger,disgust,fear

# 噪声下的恢复率模拟
python -m vision.training.v2.va_map recovery --noise 0.2 --draws 4000

# 真实 VA 标注上的判别式拟合（当前无真实数据，会按规则拒绝）
python -m vision.training.v2.va_map fit --annotations annotations.v2.jsonl --output va-fit.json
```

`--valence -0.5 --arousal 0.7` 的输出示例（节选）：`top=anger`，`margin=0.0097`，`ambiguous=true`，`entropy_normalized=0.73`——这正是"说不清"应该长成的样子，而不是硬给一个标签。

## 7. 验收与红线

已自动覆盖（`vision/training/v2/test_va.py`，11 项）：概率归一、明显区域、歧义标记、非法输入拒绝、可识别性结构、回环自洽、恢复率确定性、拟合可用性、未观测类不充负样本、样本不足拒绝。

接入运行时之前必须先满足：

1. 有真实 VA 标注，且 `fit` 在该数据集上按人划分给出 ECE 与 macro-F1；
2. 面板显示"候选 + 来源 + 未校准"，不能显示单标签；
3. 与 `docs/expression-valence-design.md` 的动作规则联合评估，确认效价只做排序、不改定类。

不得声称：把先验排序当成分类准确率、把合成噪声模拟当实测、用十二类先验去"证明"新增四类可用，或拿本模块的输出替代 `docs/expression-valence-design.md` 中的动作判据。
