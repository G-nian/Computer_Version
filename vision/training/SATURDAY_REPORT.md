# 郭子毅周六交付记录

日期：2026 年 11 月 28 日。负责人：郭子毅。接收模块：王杰的实时视觉模块。

**结论：已交付训练工程和接口联调材料；真实八类基线、按人数据划分与扩类训练仍因缺数据未完成。** 不能把本记录理解为全项验收通过。

## 已完成

1. 阅读仓库周末分工和训练交接合同，新增独立 `vision/training/` 模块，不修改其他组员实现和全局依赖。
2. 获取并盘点 Microsoft FERPlus 官方 35,887 行标注。记录来源提交、SHA-256、类别顺序、筛选规则和逐类支持量，详见 `data-audit.json`。
3. 提供按人划分、主体泄漏检查、图片哈希及解码重复检查，缺主体时默认拒绝。无主体的 FER+ 只能显式进入有局限的原始划分实验。
4. 实现预训练 ResNet-18 冻结骨干与线性头训练、验证选模、版本化模型包、推理与新旧类别评估代码。
5. 提供固定合成输入、`fixture-only` 清单和预期单行 JSON。输入不存在或无效时非零退出，stdout 不混日志。
6. 14 项测试通过；项目原有 4 组协议回放通过。24 张合成图片的完整训练—保存—推理—评估流程通过，权重哈希被篡改时正确拒绝。

## 真实缺口与验收状态

| 周六要求 | 状态 | 缺什么 |
| --- | --- | --- |
| 实际数据与许可盘点 | 部分完成 | 已核实官方标注；没有原始人脸图片和对应图片使用条件记录 |
| 原八类映射 | 待确认 | 目前为 FER+ 建议映射，小组原始表未提供 |
| 按人固定划分 | 工具完成，真实划分未完成 | 需要可靠匿名人物编号及每类足够人物；不能将一张图当成一个人 |
| 八类基线训练 | 未完成 | 无真实训练图片；未报告任何真实模型指标 |
| 扩类训练 | 未完成 | 缺新增类别定义、正负标注及数据；FER+ 原有八类不算新增实验 |
| 推理样例 | 接口替身已验证 | 正式样例须配真实权重和允许分发的保留输入 |
| 权重、逐类指标、两例错误分析 | 待真实训练 | 合成测试产物不充当正式成果 |

## 给王杰的交接

从仓库根目录运行：

```sh
python -m vision.training.predict --manifest vision/training/manifest.json --input vision/training/demo.png
```

当前必定返回 `model_version=fixture-only`、`status=unknown`、`labels=[]`。页面据此保持未知状态，不显示编造的表情分数。真实模型准备好后更换 `--manifest` 路径，接口不变。网页接入仍由王杰负责；本模块没有声称接通摄像头或网页。

取得数据后：先核对许可与八类映射，按人固定划分，训练基线，再在同一保留人和旧类样本上进行扩类对比。交付模型文件/稳定下载地址、SHA-256、标签表、预处理、划分、环境和复现命令；至少两例错误分析须人工看图补充。

## 资料来源

- [团队模块交接](../../docs/weekend-modules.md)
- [Microsoft FERPlus 官方仓库](https://github.com/microsoft/FERPlus)
- [固定版本官方标注](https://github.com/microsoft/FERPlus/blob/ae2128abf776409c93e50cf7c9d87180673314e6/fer2013new.csv)
- [FER2013 原始数据入口](https://www.kaggle.com/c/challenges-in-representation-learning-facial-expression-recognition-challenge/data)
- [Torchvision ResNet-18](https://docs.pytorch.org/vision/stable/models/generated/torchvision.models.resnet18.html)
