#!/usr/bin/env python3
"""把同一段台词按「旧规则 / 新逐句 / 新情景」各渲染一遍，用来听。

为什么要有这个脚本：指令和停顿的改动无法靠单测验收。上一轮已经实测过，
指令里写「语速稍慢」会把 3.6 s 的句子拖到 5.7 s，而这是单测看不出来的。
所以每次改 `STYLE_PROMPT` / `SCENE_PROMPT` / `delivery_plan`，都用同一段话
渲染一组对照，先听时长有没有被拉长、句间停顿是不是自然。

用法：
  ~/.cache/cloud-venv/bin/python wanghao/tools/voice/audition_delivery.py \
      --creds "<控制台导出的 csv>" --out-dir /tmp/voice-audition

不打印凭据；凭据只在 load_creds 里读一次。产物：wavs/*.wav、
manifest.json、audition.html（音频已 base64 内嵌，单文件可播）。
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import math
import struct
import wave
from functools import partial
from pathlib import Path

from app import media
from voice import tts

# 三句话：开场应一声、中间给方法、最后把感受说出来。
# 用同一段话跑所有条件，时长差才有意义。
SENTENCES = [
    "我在。",
    "你不用急着说清楚，先慢慢呼吸一下。",
    "刚才那件事，一直悬着吧？",
]
TEXT = "".join(SENTENCES)

# 2026-11-29 之前的 gentle 原文，用来复现「改之前」的声音。
OLD_GENTLE = ("温和自然，像面对面轻声安慰，吐字清楚；"
              "语气有起伏，带一点心疼，不要气声、不要播报腔")


def _wav(pcm: bytes, rate: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(pcm)
    return buf.getvalue()


def _metrics(pcm: bytes, rate: int) -> dict:
    count = len(pcm) // 2
    samples = struct.unpack(f"<{count}h", pcm[:count * 2]) if count else ()
    peak = max((abs(s) for s in samples), default=0)
    rms = math.sqrt(sum(s * s for s in samples) / count) if count else 0
    return {
        "seconds": round(count / rate, 3),
        "peak_dbfs": round(20 * math.log10(peak / 32768), 1) if peak else None,
        "rms_dbfs": round(20 * math.log10(rms / 32768), 1) if rms else None,
        "clip_pct": round(100 * sum(1 for s in samples if abs(s) >= 32767) / count, 3) if count else 0,
    }


def _provider(creds: Path):
    return partial(tts.synthesize, creds=creds, timeout_s=20, first_packet_timeout_s=6)


def _render_media(provider, style: str, voice: str) -> tuple[bytes, list[dict], list[str]]:
    """走生产路径：media.synthesize_reply 负责逐句参数和句间静音。"""
    parts: list[bytes] = []
    errors: list[str] = []
    packets: list[dict] = []
    rate = 24000

    def emit(kind, **fields):
        nonlocal rate
        if kind == "reply.audio":
            rate = fields["sample_rate"]
            packets.append({"seq": fields["seq"], "bytes": len(base64.b64decode(fields["data"]))})
            parts.append(base64.b64decode(fields["data"]))
        elif kind == "session.error":
            errors.append(fields.get("code", "error"))

    media.synthesize_reply(
        provider, tuple((str(i), text) for i, text in enumerate(SENTENCES)),
        style, 1.0, lambda: False, emit, voice=voice,
    )
    return b"".join(parts), packets, errors


def _render_old(creds: Path, voice: str) -> bytes:
    """旧行为：整段一条指令、一次合成、没有逐句也没有停顿。"""
    return b"".join(chunk for chunk, _ in tts.synthesize(
        TEXT, "", None, voice=voice, creds=creds, extra=OLD_GENTLE, scene="",
        timeout_s=20, first_packet_timeout_s=6,
    ))


def _render_direct(provider, style: str, voice: str, scene: str,
                   use_delivery: bool) -> bytes:
    """逐句但可指定 scene（用于隔离「情景指令」这一项的影响）。"""
    plan = tts.delivery_plan(SENTENCES)
    parts: list[bytes] = []
    for (text, step) in zip(SENTENCES, plan):
        chunks = list(provider(text, style, None, speech_rate=1.0, voice=voice,
                               extra=step.extra if use_delivery else "", scene=scene))
        rate = chunks[0][1] if chunks else 24000
        pcm = b"".join(chunk for chunk, _ in chunks)
        if step.pause_ms and parts:
            pcm = b"\x00\x00" * int(rate * step.pause_ms / 1000) + pcm
        parts.append(pcm)
    return b"".join(parts)


def _html(clips: list[dict], voice_name: str) -> str:
    rows = []
    for clip in clips:
        rows.append(f"""
      <section class="clip">
        <h2>{clip['title']}</h2>
        <p class="desc">{clip['desc']}</p>
        <p class="meta">时长 {clip['metrics']['seconds']} s · 峰值 {clip['metrics']['peak_dbfs']} dBFS
           · RMS {clip['metrics']['rms_dbfs']} dBFS{clip['extra_meta']}</p>
        <audio controls preload="metadata" src="data:audio/wav;base64,{clip['b64']}"></audio>
        <details><summary>实际下发的指令</summary><pre>{clip['instruction']}</pre></details>
      </section>""")
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>语音交付试听</title>
<style>
  body {{ font: 15px/1.6 -apple-system, "PingFang SC", sans-serif; max-width: 820px;
         margin: 32px auto; padding: 0 20px; color: #1d1d1f; background: #faf9f7; }}
  h1 {{ font-size: 22px; margin-bottom: 4px; }}
  .hint {{ color: #6b6b70; margin-top: 0; }}
  .clip {{ background: #fff; border: 1px solid #e7e3dc; border-radius: 12px;
          padding: 16px 18px; margin: 18px 0; }}
  h2 {{ font-size: 16px; margin: 0 0 6px; }}
  .desc {{ margin: 0 0 6px; color: #3a3a3c; }}
  .meta {{ margin: 0 0 10px; color: #6b6b70; font-size: 13px; }}
  audio {{ width: 100%; }}
  details {{ margin-top: 10px; color: #6b6b70; }}
  pre {{ white-space: pre-wrap; font-size: 13px; background: #f4f2ee;
        padding: 10px; border-radius: 8px; color: #3a3a3c; }}
  .check {{ background: #eef4ec; border-radius: 12px; padding: 14px 18px; }}
  .check li {{ margin: 4px 0; }}
</style></head><body>
  <h1>语音交付试听 · {voice_name}</h1>
  <p class="hint">同一段三句话，跑不同规则。先听时长：同一段话如果新规则明显更长，
     说明指令在拖速度，这条指令就不能用。</p>
  <div class="check"><strong>听什么</strong>
    <ul>
      <li>1 和 2：同一段话，旧规则 vs 新逐句。新的是否更像"一句一句说"？有没有被拖长？</li>
      <li>2 和 3：只换情景（安抚 → 关心），差别是否听得出来？</li>
      <li>2 和 4：只去掉情景指令，保留逐句。情景那句到底加分还是减分？</li>
      <li>句间换气是否自然；句尾有没有被"收住""稳住"这类词憋住；有没有糊字。</li>
    </ul>
  </div>
  {''.join(rows)}
</body></html>"""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--creds", required=True, type=Path)
    ap.add_argument("--out-dir", type=Path, default=Path("/tmp/voice-audition"))
    ap.add_argument("--voice", default="B", choices=sorted(tts.VOICES))
    args = ap.parse_args()

    label, key = tts.VOICES[args.voice]
    voice = tts.voice_id(key)
    provider = _provider(args.creds)

    wav_dir = args.out_dir / "wavs"
    wav_dir.mkdir(parents=True, exist_ok=True)

    old_pcm = _render_old(args.creds, voice)

    new_pcm, packets, errors = _render_media(provider, "gentle", voice)
    if errors:
        raise SystemExit(f"合成失败：{errors}")
    care_pcm, _, care_errors = _render_media(provider, "check_in", voice)
    if care_errors:
        raise SystemExit(f"合成失败：{care_errors}")
    noscene_pcm = _render_direct(provider, "gentle", voice, scene="", use_delivery=True)

    takes = [
        ("A_old", "旧规则：整段一条指令",
         "改动前的 gentle，一次合成三句，没有逐句提示和句间停顿。",
         old_pcm, ""),
        ("B_new", "新规则：gentle + 安抚情景，逐句",
         "走生产路径 app/media.py：首句/末句提示，第二句前 120 ms 静音。",
         new_pcm, f" · {len(packets)} 个音频包"),
        ("C_care", "新规则：check_in + 关心情景",
         "只换语调与情景，其余逐句规则相同。",
         care_pcm, ""),
        ("D_noscene", "新规则：gentle，只逐句不加情景",
         "隔离变量：去掉 SCENE_PROMPT，看情景那句是加分还是减分。",
         noscene_pcm, ""),
    ]

    clips = []
    for name, title, desc, pcm, extra_meta in takes:
        wav = _wav(pcm, 24000)
        (wav_dir / f"{name}.wav").write_bytes(wav)
        clips.append({
            "name": name, "title": title, "desc": desc,
            "instruction": _instruction_preview(name),
            "metrics": _metrics(pcm, 24000),
            "extra_meta": extra_meta,
            "b64": base64.b64encode(wav).decode("ascii"),
        })
        if name == "B_new":
            (args.out_dir / "packets.json").write_text(
                json.dumps(packets, ensure_ascii=False, indent=2))

    manifest = {
        "voice": {"id": args.voice, "name": label},
        "sentences": SENTENCES,
        "clips": [{k: v for k, v in clip.items() if k != "b64"} for clip in clips],
        "duration_ratio_new_over_old": round(
            clips[1]["metrics"]["seconds"] / clips[0]["metrics"]["seconds"], 3),
    }
    (args.out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2))
    (args.out_dir / "audition.html").write_text(_html(clips, label), encoding="utf-8")

    for clip in clips:
        print(f"{clip['name']:<10}{clip['metrics']['seconds']:>6} s  "
              f"峰值 {clip['metrics']['peak_dbfs']} dBFS  "
              f"削波 {clip['metrics']['clip_pct']}%")
    print(f"ratio new/old = {manifest['duration_ratio_new_over_old']}")
    print(f"done -> {args.out_dir}")
    return 0


def _instruction_preview(name: str) -> str:
    plan = tts.delivery_plan(SENTENCES)
    if name == "A_old":
        return OLD_GENTLE
    if name == "B_new":
        return "\n".join(tts._instruction("gentle", step.extra, "soothe") for step in plan)
    if name == "C_care":
        return "\n".join(tts._instruction("check_in", step.extra, "care") for step in plan)
    return "\n".join(tts._instruction("gentle", step.extra, "") for step in plan)


if __name__ == "__main__":
    raise SystemExit(main())
