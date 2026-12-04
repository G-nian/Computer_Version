# 已知问题：长会话静息基线漂移（归零指标未达标）

状态：**OPEN，已移交**　提出：王杰　日期：2026-12-04　优先级：中（影响一项验收指标）

- 负责人：**待指派**（建议：训练/基线负责人 郭子毅；或视觉基线负责人）
- 影响指标：`静息后强度归零 ≤1500 ms`（口径 A）
- 当前结果：真机 10 分钟 **10396 ms**（P95），未达标
- 其它三项：P95 延迟 264 ms ✅ / 翻转率 0.07 ✅ / stop 后 0 条 ✅

## 1. 现象

真实录制（4150 帧 / 614.9 s / quality 全 good）跑回放台，`静息后强度归零` 的 P95 为 **10.4 s**，
是目标值（1.5 s）的约 7 倍。

## 2. 复现

```powershell
# 数据只在本地（不随仓库分发）：vision/recordings/real-10min.jsonl
node vision/tools/replay_metrics.mjs --input vision/recordings/real-10min.jsonl `
  --md vision/recordings/metrics-real-10min.md
```

判据：报告里 `静息后强度归零（口径 A）` 一行。

## 3. 已做的分析与尝试

| 动作 | 结果 |
| --- | --- |
| 原始实现：一次性校准基线（1.5 s / 52 维中位数） | P95 **31.9 s** |
| 改为滚动静息参考（20 s 窗口 p20，`runtime/emotion/rest.js`） | P95 **10.4 s**（改善但仍未达标） |
| 检查状态机是否卡住 | 悬空 0 / 泄漏 0（事件侧是干净的，问题只在强度归一化） |

实测静息强度统计：中位数 **0.094**、p10 0.034、峰值 0.442。
也就是说"静息"本身在这套 52 维 blendshape 上就不是接近 0 的量，用"绝对值归零"作判据本身有偏。

## 4. 可能的解决方向（供接手人选择）

1. **把归零改成"相对静息"的判据**：例如 `intensity_after / intensity_before ≤ 0.2`，
   而不是"绝对值 ≤ 静息地板 + 2%"；
2. **基线随条件持续重采**：光照/坐姿变化时重新采 52 维中位数（现在只有主动漂移检测）；
3. **按区域分别判定**：口鼻/眉/眼各自归零，而不是四区域平均；
4. **确认判据是否应改为事件侧**：若产品意图是"状态别卡住"，则改用"状态复位"（悬空/泄漏 = 0），
   当前数据下该项是 **0/0 通过**。

> 注：第 4 项已在 `metrics.js` 里实现为**参考信息**（`reset.dangling/stale`），
> 但按负责人决定，验收仍以口径 A 为准，所以该项显示 ❌。

## 5. 接口：接手后怎么接

`createEmotionTracker` 已留注入点，**不需要改核心代码**：

```js
import { createEmotionTracker } from "./emotion.js";

const tracker = createEmotionTracker({
  // 你的实现：拿到最近窗口的区域峰值，返回"当前静息参考"
  restReferenceProvider: ({ history, regions, now }) => {
    // 例：用更长窗口 / 光照感知 / 分区域模型
    return { brow: { peak: 0.12 }, eye: { peak: 0.05 }, mouth: { peak: 0.1 }, jaw: { peak: 0.03 } };
  },
});
```

- 入参：`history`（{t, regions} 数组，20 s 窗口，可就地裁剪）、`regions`（当前帧区域统计）、`now`（毫秒）；
- 返回：`{ regionName: { peak } }`，或 `null`（表示本帧不给参考，回退到校准基线）；
- 现有默认实现见 `vision/runtime/emotion/rest.js:rollingRestReference`。

## 6. 验收标准（接手后用这条判定）

1. `node vision/tools/replay_metrics.mjs --input vision/recordings/real-10min.jsonl` 中
   `静息后强度归零（口径 A）` 的 P95 **≤1500 ms**；
2. 其它三项不得回退（P95 ≤300 ms、翻转 ≤1 次/2s、stop 后 0 条）；
3. 合成样例（`vision/tests/fixtures/replay-demo.jsonl`）四项仍全过；
4. 新增至少一条单测，覆盖"活动结束后强度回落到静息参考附近"。

## 7. 补充：录制数据本身的已知缺陷

这份真实录制有 15 次 >200 ms 的断帧，最大 **101.8 s**（疑似切后台/相机被占用），
有效数据仅约 373 s / 614.9 s。复测时请保持页面前台，否则延迟与翻转率都会被这些空洞影响。