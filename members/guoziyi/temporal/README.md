# 郭子毅 · 时序表情分类实验

基于 Computer_Version e3084fe。使用 Node 26，运行 node --test --test-isolation=none members/guoziyi/temporal/classifier.test.mjs。依赖原仓库 vision/runtime/signals.js。

```js
import {createTemporalClassifier, aggregate} from "./members/guoziyi/temporal/classifier.mjs";
const classifier = createTemporalClassifier();
const results = frames.map(frame => classifier.analyze(frame));
const windows = aggregate(results);
```

每帧含 t_ms（毫秒）、blendshapes（MediaPipe faceBlendshapes 数组）、quality（good/low/unavailable），可传 speaking 布尔值。每人新建实例，校准后调用 setBaseline({values})，values 是每个动作的个人静息中位数。没有校准时按前 20 秒历史低分位估计，冷启动参考 0.08，估计上限 0.10。校准不准确可能影响识别。

对高兴、悲伤、愤怒、惊讶、恐惧、厌恶六类计算成对动作变化。轻蔑保留原始规则。候选主动作相对基线达到 0.08 开始，低于 0.04 结束。2 秒内至少三帧、双动作共同活跃累计至少 120 ms、主动作积分达到 0.025 且当前双动作达标才增强。用约 500 ms 速度辅助区分起始与峰值，低于历史峰值 75% 标记消退。这些都是待校验的启发式参数。lag_ms 是主动作启动后首次观察到辅助动作的延迟，已存在则记 0。时序增强不依赖未来帧。events 仅在完整候选结束时报告，视频突然中断时不补造结束事件。

labels 按得分降序，status 为 unknown 时不向外断言类别。aggregate 使用最近 2/10/60 秒，persistence 为某类第一且得分至少 0.4 的有效帧比例，confidence 为平均最高分，未做概率校准。affect 仅汇总输入已有的效价与唤醒度，无数据返回 null。不能由动作直接断言心理状态。本实验未接入在线入口。
