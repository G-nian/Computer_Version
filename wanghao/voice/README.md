# voice · 服务端的"听"和"说"

实时对话拆开是四段：**采集/打断/播放**在浏览器（`web/audio`），**流式识别**和
**流式合成**在服务端（这里），**WebSocket 传输**归陈尧武，**页面**归陈跃权。

```
wanghao/voice/asr/            识别（PR #2，FunASR 本地流式 Paraformer）
  __init__.py                 open_stream / warmup / 错误类型
  stream.py                   分段、input_id、临时/最终转写、积压与 seq 缺口
  backends.py                 funasr / fixture 两个后端
  README.md                   参数、实测表、风险
wanghao/voice/tts.py          合成：synthesize(text, voice_style, cancelled) -> Iterator[(pcm, sr)]
wanghao/voice/live_server.py  联调台：把三段串起来，浏览器点一下就能对话
wanghao/tools/asr/feed_wav.py 把一段 wav 当麦克风喂进去，逐行打印 Flask 该发的帧
wanghao/tools/voice/live.html 联调台的页面
wanghao/tools/voice/stream_probe.py  量首包延迟
```

识别不在这里重新实现——`wanghao/voice/asr/` 是「ASR 任务处理」那个会话的产物，
按 `docs/weekend-modules.md` 第 3 节交付，本目录只负责把它和合成、页面接起来。

## 联调台怎么跑

```bash
# 真识别（FunASR 本地，不联网）+ 本地成品配音
/Users/haowang/Desktop/Computer_Version/.claude/worktrees/blue-saber-console-ui-3042d9/.venv-asr/bin/python \
    -m wanghao.voice.live_server

# 真识别 + 云端复刻音色
…/.venv-asr/bin/python -m wanghao.voice.live_server --creds ~/Desktop/xxx-apiKey-xxx.csv

# 没装 FunASR：固定脚本识别，只验时序
python3 -m wanghao.voice.live_server --asr fixture
```

浏览器打开 `http://127.0.0.1:8420/wanghao/tools/voice/live.html`，点「开始对话」。
安静时不出字；说完停顿 900 ms 才出最终转写并触发回复；她说话时你开口会停声。

页面右上角会写明当前是哪个识别模型、配音走云端还是本地成品。

## 视觉为主，语音佐证

本项目的决策权在视觉（这是计算机视觉课程，贡献点也在可见面部动作上），语音模块
不抢主位，只提供三样东西：

1. **内容**：流式转写，给视觉判定补上"他在说什么"，也决定回复文字；
2. **佐证**：每段一条 `speech_features` 事件——`speech_ms`、`chars`、
   `chars_per_sec`、`level_peak`、`input_id`。唇动与语音是否一致、语气是否支持
   视觉给出的判断，由融合层决定怎么加权；
3. **兜底**：摄像头拒绝、低光、遮挡时，`on_speech` 的能量 VAD 和转写仍能维持
   话轮，页面按第 8 节降级路径走。

优先级按 `docs/demo-development-baseline.md` 第 6 节：视觉线索先出判断，语音
不覆盖视觉已确认的话轮，只在视觉缺证据时补齐。语气真正听得见的地方是语调与语速
（`voice_style` + `speech_rate`），由融合层的情绪判断驱动。

## 音色和语速

会话里可调，发 `POST /config?sid=…`，字段 `voice`（`B` 红红 / `01` 小卡 / `13` 小U）、
`rate`（0.85–1.10，默认 0.90）、`auto`（是否跟随用户语速）。

- **用户调速**：云端走 `SpeechSynthesizer(speech_rate=…)`，服务端变速，音高不变；
  本地成品只能整体重采样，音高会跟着降（没有凭据时的临时办法）。
- **自适应**：从 ASR 的 `on_speech` 起止时刻和最终转写字数算出用户语速
  （字/秒，指数滑动平均），慢于 3 字/秒转 −0.04，快于 5.8 字/秒转 +0.03，
  夹在 0.80–1.15；用户明确说「慢一点 / 快一点」直接改设定值，优先级高于自适应。
  只做小步偏移，避免她忽快忽慢。
- 每回合先发一条 `rate` 事件（`value` 实际语速、`user` 用户设定、`reason` 依据），
  页面据此显示"实际 0.94 · 你刚才说得慢（2.8 字/秒），我跟着慢一点"。

## 实验室 IndexTTS-2.5 后端（2026-12-03 定稿）

线上音色不再走云端，改为实验室 2×5090 上的 IndexTTS-2.5。服务端在 8430，
只对 SSH 开放；本机用 `tools/lab_tts_tunnel.py` 把 `127.0.0.1:8430` 转过去，
`app/media.py` 按 `PSYCHE_TTS_BACKEND=lab` 选择 `wanghao/voice/lab.py`。

| 人设 | id | 后端 | 参考音 | 说明 |
| --- | --- | --- | --- | --- |
| 红红 | `B` | 零样本（基础模型） | `refs/refix/B_cat4.wav` | 试听后定稿；约 16 秒长参考音，长句更稳 |
| 小卡 | `01` | LoRA 合并模型 `lora/serve2/01_lr5e6_e1` | `refs/refix/01_cat2.wav` | 服务端固定 `duration_factor` ×1.2 |
| 小U | `13` | 零样本（基础模型） | `refs/refix/13_cat2.wav` | 试听后定稿 |

- **感情向量**：三个音色、所有 `voice_style` 都带 emo/alpha，不再有无向量的请求；
  `neutral/steady/soft` 用轻 calm（alpha 0.30），`gentle` 0.35、`check_in` 0.40。
  服务端把命名情绪按 0.6 权重展开成 8 维向量，再乘 alpha。
- **逐句情绪**：`lab.line_emotion(text, voice_style)` 按这一句在说什么覆盖整轮基线：
  安慰/道歉用 calm，鼓励/玩笑用轻 happy，只有真正意外才 surprised，其余退回
  整轮语调。自动档只用 calm/happy/surprised；sad/angry/afraid 等重情绪只通过
  `emotion=` 显式调用。这样“别急，慢慢来”不会被说成难过，玩笑也不会用平稳腔；
  陪伴系统的主色仍是安慰贴心。
- **8 维情感**：基座本身支持 `happy / angry / sad / afraid / disgusted /
  melancholic / surprised / calm`，来自预训练的 `feat2.pt`（73 条情感原型），
  **不是 LoRA 训练出来的**；LoRA 只学音色和自然韵律，语料没有逐条情感标签。
  对白合同层仍只用 calm/happy；其余情感通过 `lab.synthesize(..., emotion=...,
  alpha=...)` 显式调用，不会自动塞进对白。
- **叠字稳定解码**：中文叠字（“慢慢来”“好好休息”）在采样解码下偶发只剩一个字。
  服务端检测到 `([一-鿿])\1` 时自动改用确定性解码：红红 B、小卡 01 用
  `do_sample=False, num_beams=2`，小U 13 用 `num_beams=3`。
  红红用 beam=3 仍会丢一个“慢”，beam=2 才稳定；小卡用 beam=3 会保住“慢慢来”
  但把“刚才”读成“当餐/汤菜”，beam=2 两句都正确。普通句子仍用采样；请求可用
  `stable=true/false` 强制，响应头 `X-Decode` 标明实际模式。
- **语速**：`lab.py` 把 `speech_rate` 换成 `duration_factor = 1/(rate × 1.05)`，
  服务端再乘该音色自己的固定补偿（只有小卡 ×1.2）。1.05 是与云端后端
  `tts.BASE_SPEECH_RATE` 对齐的基线，用户偏好 0.85/1.0/1.15 的语义不变；
  试听页按 1.0 生成时，实际已经是 1.05 倍。因此小卡在 1.0 倍语速下也接近自然时长。
- **字面笑声（2026-12-03 定稿）**：IndexTTS 会把“哈哈”念成两个字，三个音色
  都不自然。试听 30 条候选后，王皓只认可 `refs/emo/happy_s11.wav`（快乐参考音）；
  CC0 真人笑声参考（`laugh_ref_4s.wav`）和字面 happy 向量都被否决，不再用于
  定稿。现在含“哈哈/嘿嘿/呵呵”的句子自动改走 `emo_audio_prompt`（采样解码、
  α1.0）；小卡同时关掉 LoRA 的 ×1.2 时长补偿，保证和试听候选一致。服务端
  `EMO_REFS` 只接受该目录下的 wav 文件名，`/tts` 新增 `emo_audio` 与
  `compensate` 两个字段；其他句子仍按原情绪向量合成。定稿试听包在
  `assets/voice/demos/psyche-final-2026-12-03.zip`。
- **服务端源码**：`wanghao/tools/voice/lab_tts_server.py`（与服务器
  `/mnt/data1/home/wh/psyche/index-tts/lab_tts_server.py` 保持同一份）。启动：

  ```sh
  cd /mnt/data1/home/wh/psyche/index-tts
  setsid nohup .venv/bin/python lab_tts_server.py --port 8430 --warmup \
      > ../lab_tts_server.log 2>&1 < /dev/null &
  ```

  `/health` 会返回每个音色的 backend 与固定时长因子；服务同时常驻基础模型和
  小卡 LoRA 两个实例，逐句串行推理。

## 已验证（2026-11-27，M4）

| 项 | 结果 |
| --- | --- |
| 真识别整条链（麦克风帧 → FunASR → 回复 → 成品音频 → 播放回执） | 通过 |
| 用 `wanghao/assets/voice/final/B/01.wav` 当输入 | 「你好今天想从哪里聊起」，首个转写 910 ms |
| 分句 | `end_silence_ms=700` 会切成「你好」+「今天想从哪里聊起」两句，联调台改 900 合成一句 |
| 上行 20 ms 分帧、末块 `is_last`、取消打断 | 通过 |
| 云端合成首包延迟 | **未测**，等凭据（`wanghao/tools/voice/stream_probe.py` 已备好） |

## 凭据

一律运行期从百炼控制台导出的 CSV 读（`--creds`），不写进仓库、不打印、不复制。
也可以走环境变量 `DASHSCOPE_API_KEY` / `DASHSCOPE_API_HOST`。
