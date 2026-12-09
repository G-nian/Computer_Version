#!/usr/bin/env python3
"""T1 长文本韵律稳定性测试：合成、客观测量、报告。

对应 docs/voice-training-rationale-2026-12-09.md 第 6 节 T1。长文本按段落
切块（服务端单请求上限 600 字），逐段合成后再拼接；指标按段计算，避免把
拼接静音算成模型的长停顿。

用法：
  python3 wanghao/tools/voice/long_text_eval.py --limit 1          # 冒烟
  python3 wanghao/tools/voice/long_text_eval.py --resume           # 全量
  python3 wanghao/tools/voice/long_text_eval.py --analyse-only     # 只重算指标

输出（默认 reports/voice-longtext-2026-12-09/）：
  audio/<text>/<voice>_<condition>_p<N>.wav   逐段
  audio/<text>/<voice>_<condition>.wav        拼接（段间 250 ms）
  metrics.json                                逐段 + 汇总
  report.md                                   人读报告

没有安装 ASR 时，CER 明确记为 not_run，不伪造数值。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import subprocess
import sys
import time
import wave
from datetime import datetime
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from voice import lab  # noqa: E402

CJK = re.compile(r"[一-鿿]")
DEFAULT_CASES = Path(__file__).with_name("long_text_cases.json")
DEFAULT_OUT = ROOT / "reports" / "voice-longtext-2026-12-09"

# 指标口径（与文档 T1 的建议线一致；阈值是待验证的工程线，不是临床线）
F0_DRIFT_LIMIT_HZ = 15.0
LONGEST_PAUSE_LIMIT_S = 2.5
FINAL_LEVEL_MIN_DB = -12.0  # 句末 250 ms 中位电平不得低于段内有声帧中位数 12 dB
MIN_PAUSE_MS = 120.0
MERGE_PAUSE_MS = 80.0
SILENCE_ABS_DB = -45.0
SILENCE_REL_DB = 40.0


# ---------------------------------------------------------------- 读写与分帧

def load_wav(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as wav:
        if wav.getsampwidth() != 2:
            raise ValueError(f"{path}: 只支持 16-bit PCM")
        sr = wav.getframerate()
        channels = wav.getnchannels()
        raw = wav.readframes(wav.getnframes())
    y = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        y = y.reshape(-1, channels).mean(axis=1)
    return y, sr


def save_wav(path: Path, y: np.ndarray, sr: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = np.clip(y * 32768.0, -32768, 32767).astype("<i2").tobytes()
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sr)
        wav.writeframes(pcm)


def frame_db(y: np.ndarray, sr: int, frame_ms: float = 20.0,
             hop_ms: float = 10.0) -> tuple[np.ndarray, np.ndarray, float]:
    frame = max(1, int(sr * frame_ms / 1000))
    hop = max(1, int(sr * hop_ms / 1000))
    if len(y) < frame:
        y = np.pad(y, (0, frame - len(y)))
    n = 1 + (len(y) - frame) // hop
    idx = np.arange(frame, dtype=np.int64)[None, :] + hop * np.arange(n, dtype=np.int64)[:, None]
    frames = y[idx]
    rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)
    db = 20.0 * np.log10(np.maximum(rms, 1e-8))
    return db, (np.arange(n) * hop + frame / 2) / sr, hop / sr


def speech_bounds(db: np.ndarray) -> tuple[int, int, float]:
    """返回 [start, end) 帧下标和判静音阈值；首尾静音不算停顿。"""
    if not len(db):
        return 0, 0, SILENCE_ABS_DB
    p95 = float(np.percentile(db, 95))
    threshold = max(SILENCE_ABS_DB, p95 - SILENCE_REL_DB)
    active = db > threshold
    if not active.any():
        return 0, 0, threshold
    start = int(np.argmax(active))
    end = int(len(active) - np.argmax(active[::-1]))
    return start, end, threshold


def detect_pauses(db: np.ndarray, start: int, end: int, hop_s: float,
                  min_ms: float = MIN_PAUSE_MS,
                  merge_ms: float = MERGE_PAUSE_MS,
                  threshold: float | None = None) -> list[tuple[float, float]]:
    """段内静音段；短于 min_ms 的换气不算，间隔小于 merge_ms 的合并。"""
    if threshold is None:
        _, _, threshold = speech_bounds(db)
    active = db > threshold
    runs: list[list[int]] = []
    i = start
    while i < end:
        if active[i]:
            i += 1
            continue
        j = i
        while j < end and not active[j]:
            j += 1
        runs.append([i, j])
        i = j
    if not runs:
        return []
    merged = [runs[0]]
    for a, b in runs[1:]:
        if (a - merged[-1][1]) * hop_s * 1000.0 < merge_ms:
            merged[-1][1] = b
        else:
            merged.append([a, b])
    out = []
    for a, b in merged:
        dur = (b - a) * hop_s
        if dur * 1000.0 >= min_ms:
            out.append((a * hop_s, b * hop_s))
    return out


def estimate_f0(y: np.ndarray, sr: int, frame_ms: float = 40.0,
                hop_ms: float = 10.0, fmin: float = 60.0,
                fmax: float = 500.0) -> tuple[np.ndarray, np.ndarray]:
    """简化 YIN（CMNDF）F0；未通过清晰度或能量过低的帧记 NaN。

    朴素自相关在真实语音上容易把 220 Hz 判成 110 Hz，P10 会被拉低，
    进而把“音高漂移”算大。这里用累积均值归一化的差值函数，取第一个
    低于 0.20 的局部极小，再做抛物线插值。
    """
    frame = max(1, int(sr * frame_ms / 1000))
    hop = max(1, int(sr * hop_ms / 1000))
    min_lag = max(2, int(sr / fmax))
    max_lag = min(frame - 2, int(sr / fmin))
    if max_lag <= min_lag or len(y) < frame:
        return np.array([]), np.array([])
    nfft = 1 << int(math.ceil(math.log2(2 * frame)))
    n = 1 + (len(y) - frame) // hop
    times = (np.arange(n) * hop + frame / 2) / sr
    f0 = np.full(n, np.nan, dtype=np.float32)
    taus = np.arange(1, max_lag + 1, dtype=np.int64)
    for i in range(n):
        x = y[i * hop:i * hop + frame].astype(np.float64)
        if float(np.sqrt(np.mean(x * x))) < 1e-4:
            continue
        x = x - x.mean()
        spec = np.fft.rfft(x, nfft)
        ac = np.fft.irfft(spec * np.conj(spec), nfft)[:frame]
        cs = np.concatenate(([0.0], np.cumsum(x * x)))
        # YIN 差值函数：d(tau)=E(0,tau)+E(tau,W)-2*ac(tau)
        e0 = cs[frame - taus]
        et = cs[frame] - cs[taus]
        d = np.maximum(e0 + et - 2.0 * ac[1:max_lag + 1], 0.0)
        cum = np.cumsum(d)
        cmnd = d * taus / np.maximum(cum, 1e-12)
        seg = cmnd[min_lag - 1:max_lag]
        if not len(seg):
            continue
        below = np.flatnonzero(seg < 0.20)
        if len(below):
            k = int(below[0])
        else:
            k = int(np.argmin(seg))
        if float(seg[k]) > 0.35:
            continue
        lag = float(min_lag + k)
        if 0 < k < len(seg) - 1:
            a, b, c = float(seg[k - 1]), float(seg[k]), float(seg[k + 1])
            den = a - 2.0 * b + c
            if abs(den) > 1e-9:
                lag += 0.5 * (a - c) / den
        if lag > 0:
            f0[i] = sr / lag
    return times, f0


def _median_filter_nan(x: np.ndarray, k: int = 5) -> np.ndarray:
    if not len(x):
        return x
    half = k // 2
    out = x.copy()
    for i in range(len(x)):
        seg = x[max(0, i - half):i + half + 1]
        seg = seg[~np.isnan(seg)]
        if len(seg):
            out[i] = np.median(seg)
    return out


def _f0_drift(f0: np.ndarray) -> tuple[float, float]:
    """段内前半/后半的 F0 中位数差（Hz 与半音）；用来发现段落内部漂移。"""
    voiced = f0[~np.isnan(f0)]
    if len(voiced) < 20:
        return float("nan"), float("nan")
    half = len(voiced) // 2
    a = float(np.median(voiced[:half]))
    b = float(np.median(voiced[half:]))
    if a <= 0 or b <= 0:
        return abs(a - b), float("nan")
    return abs(a - b), abs(12.0 * math.log2(b / a))


def _phrase_final_metrics(db: np.ndarray, start: int, end: int, hop_s: float,
                          threshold: float) -> tuple[list[float], list[float], list[float]]:
    """按能量段（近似句/短语）算句末电平、相对峰值下落和最后 300 ms 斜率。

    判定用的是「句末 250 ms 中位电平 − 段内有声帧中位电平」：正常收尾会接近 0，
    吞字/截断才会掉到 -12 dB 以下。峰值到句末的落差只作诊断，不用于判定。
    """
    active = db > threshold
    body = db[start:end][active[start:end]]
    median_db = float(np.median(body)) if len(body) else float("nan")
    runs = []
    i = start
    while i < end:
        if not active[i]:
            i += 1
            continue
        j = i
        while j < end and active[j]:
            j += 1
        if (j - i) * hop_s >= 0.5:
            runs.append((i, j))
        i = j
    drops, slopes, rel = [], [], []
    for a, b in runs:
        seg = db[a:b]
        p90 = float(np.percentile(seg, 90))
        # 250 ms 窗取中位数：避开最后一个辅音/声码器淡出把均值拉低，
        # 同时仍能发现“整句提前截断”这种真正的末尾能量缺失。
        last_n = max(1, int(0.25 / hop_s))
        last = float(np.median(seg[-last_n:]))
        rel.append(last - median_db)
        drops.append(p90 - last)
        m = min(len(seg), max(3, int(0.30 / hop_s)))
        if m >= 3:
            x = np.arange(m, dtype=np.float64) * hop_s
            slope = float(np.polyfit(x, seg[-m:], 1)[0])
            slopes.append(slope)
    return rel, drops, slopes


def analyse_paragraph(path: Path, text: str) -> dict:
    y, sr = load_wav(path)
    db, _, hop_s = frame_db(y, sr)
    start, end, threshold = speech_bounds(db)
    if end <= start:
        raise ValueError(f"{path}: 没有检测到语音")
    trimmed = y[int(start * hop_s * sr):int(end * hop_s * sr)]
    duration = len(trimmed) / sr
    pauses = detect_pauses(db, start, end, hop_s, threshold=threshold)
    pause_total = sum(b - a for a, b in pauses)
    speech_s = max(duration - pause_total, 1e-6)
    chars = len(CJK.findall(text))
    _, f0 = estimate_f0(trimmed, sr)
    f0 = _median_filter_nan(f0)
    voiced = f0[~np.isnan(f0)]
    f0_drift_hz, f0_drift_st = _f0_drift(f0)
    rel, drops, slopes = _phrase_final_metrics(db, start, end, hop_s, threshold)
    peak = float(np.max(np.abs(trimmed))) if len(trimmed) else 0.0
    rms = float(np.sqrt(np.mean(trimmed * trimmed))) if len(trimmed) else 0.0
    p5, p95 = (float(np.percentile(db, 5)), float(np.percentile(db, 95))) if len(db) else (-140.0, -140.0)
    snr_db = p95 - p5
    return {
        "file": path.name,
        "duration_s": duration,
        "chars": chars,
        "cps": chars / duration if duration else None,
        "articulation_cps": chars / speech_s,
        "pause_count": len(pauses),
        "pause_total_s": pause_total,
        "pause_ratio": pause_total / duration if duration else None,
        "longest_pause_s": max((b - a for a, b in pauses), default=0.0),
        "f0_median_hz": float(np.median(voiced)) if len(voiced) else None,
        "f0_p10_hz": float(np.percentile(voiced, 10)) if len(voiced) else None,
        "f0_p90_hz": float(np.percentile(voiced, 90)) if len(voiced) else None,
        "f0_drift_hz": f0_drift_hz,
        "f0_drift_st": f0_drift_st,
        "f0_voiced_ratio": float(len(voiced) / max(len(f0), 1)),
        "snr_db": snr_db,
        "pause_reliable": snr_db >= 20.0,
        "final_level_rel_db": float(np.median(rel)) if rel else None,
        "final_drop_db": float(np.median(drops)) if drops else None,
        "final_slope_db_s": float(np.median(slopes)) if slopes else None,
        "peak_dbfs": 20.0 * math.log10(peak) if peak > 0 else None,
        "rms_dbfs": 20.0 * math.log10(rms) if rms > 0 else None,
    }


# ---------------------------------------------------------------- 合成与拼接

def _condition_kwargs(condition: str) -> dict:
    if condition == "neutral":
        return {"voice_style": "neutral"}
    if condition == "calm":
        # 显式 calm 比 neutral 的基线 0.30 更重（0.6 × 0.6 = 0.36）
        return {"voice_style": "neutral", "emotion": "calm", "alpha": 0.6}
    raise ValueError(f"未知条件 {condition}")


def synthesize_paragraph(text: str, voice: str, condition: str, dst: Path,
                         retries: int = 3) -> float:
    kw = _condition_kwargs(condition)
    last: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            t0 = time.time()
            pcm = lab.synthesize_text(
                text, voice=voice,
                timeout_s=300.0, first_packet_timeout_s=120.0, **kw)
            wall = time.time() - t0
            if not pcm:
                raise RuntimeError("空音频")
            dst.parent.mkdir(parents=True, exist_ok=True)
            with wave.open(str(dst), "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(lab.SAMPLE_RATE)
                wav.writeframes(pcm)
            audio_s = len(pcm) / 2 / lab.SAMPLE_RATE
            print(f"    ✓ {dst.name}: {audio_s:.1f}s 音频 / {wall:.1f}s 墙钟 "
                  f"(RTF {wall / max(audio_s, 1e-6):.2f})", flush=True)
            return wall
        except Exception as exc:  # 连接、超时、5xx 都重试
            last = exc
            print(f"    ! {dst.name} 第 {attempt}/{retries} 次失败: {exc}", flush=True)
            if attempt < retries:
                time.sleep(3.0 * attempt)
    raise RuntimeError(f"{dst.name}: {last}")


def build_combined(paragraph_paths: list[Path], dst: Path, gap_ms: float) -> None:
    parts = []
    sr = None
    gap = None
    for path in paragraph_paths:
        y, sr = load_wav(path)
        if gap is None:
            gap = np.zeros(int(sr * gap_ms / 1000), dtype=np.float32)
        parts.append(y)
        parts.append(gap)
    if parts:
        parts.pop()  # 最后一段后不加静音
    save_wav(dst, np.concatenate(parts), sr or lab.SAMPLE_RATE)


# ---------------------------------------------------------------- 汇总与报告

def aggregate(paragraphs: list[dict], gap_ms: float) -> dict:
    n = len(paragraphs)
    duration = sum(p["duration_s"] for p in paragraphs) + gap_ms / 1000.0 * (n - 1)
    chars = sum(p["chars"] for p in paragraphs)
    pauses = sum(p["pause_count"] for p in paragraphs)
    pause_total = sum(p["pause_total_s"] for p in paragraphs)
    speech_s = max(duration - pause_total, 1e-6)
    med = lambda key: _median([p[key] for p in paragraphs if p.get(key) is not None])
    drift = [p["f0_drift_hz"] for p in paragraphs if p.get("f0_drift_hz") is not None
             and not math.isnan(p["f0_drift_hz"])]
    drift_st = [p["f0_drift_st"] for p in paragraphs if p.get("f0_drift_st") is not None
                and not math.isnan(p["f0_drift_st"])]
    levels = [p["final_level_rel_db"] for p in paragraphs
              if p.get("final_level_rel_db") is not None]
    return {
        "duration_s": duration,
        "chars": chars,
        "cps": chars / duration if duration else None,
        "articulation_cps": chars / speech_s,
        "pause_count": pauses,
        "pause_total_s": pause_total,
        "pause_ratio": pause_total / duration if duration else None,
        "longest_pause_s": max((p["longest_pause_s"] for p in paragraphs), default=0.0),
        "f0_median_hz": med("f0_median_hz"),
        "f0_drift_max_hz": max(drift) if drift else None,
        "f0_drift_mean_hz": sum(drift) / len(drift) if drift else None,
        "f0_drift_max_st": max(drift_st) if drift_st else None,
        "f0_voiced_ratio": _median([p["f0_voiced_ratio"] for p in paragraphs]),
        "final_level_rel_db_median": _median(levels),
        "paragraphs": paragraphs,
    }


def _median(values: list[float]) -> float | None:
    return float(np.median(values)) if values else None


def evaluate(row: dict) -> dict:
    checks = {
        "f0_drift": (row.get("f0_drift_max_hz") is not None
                     and row["f0_drift_max_hz"] <= F0_DRIFT_LIMIT_HZ),
        "longest_pause": row.get("longest_pause_s", 0.0) <= LONGEST_PAUSE_LIMIT_S,
        "final_level": (row.get("final_level_rel_db_median") is not None
                        and row["final_level_rel_db_median"] >= FINAL_LEVEL_MIN_DB),
        "cer": None,  # 本机没有 ASR，明确留空
    }
    ok = all(v for v in checks.values() if v is not None)
    return {"checks": checks, "status": "pass_without_asr" if ok else "check"}


def _fmt(value, digits: int = 2) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def write_report(path: Path, payload: dict) -> None:
    rows = payload["rows"]
    lines = [
        "# T1 长文本韵律稳定性报告",
        "",
        f"- 生成时间：{payload['generated_at']}",
        f"- 引擎：{payload['engine']}",
        f"- 材料：{', '.join(p['id'] + ' ' + p['title'] for p in payload['texts'])}",
        f"- 条件：{', '.join(payload['conditions'])}；段间拼接 {payload['gap_ms']:.0f} ms",
        f"- 渲染数：{len(rows)}；错误：{len(payload['errors'])}",
        "",
        "> 这是工程稳定性测试，不是心理适当性测试。CER 未运行（本机没有 ASR），"
        "所以报告只覆盖时长、停顿、F0 和句末能量。",
        "",
        "## 逐条结果",
        "",
        "| 文本 | 音色 | 条件 | 字数 | 总长 s | 字/秒 | 停顿数 | 停顿 s | 最长 s | F0 中位 Hz | F0 漂移 Hz | F0 漂移 st | 句末 250ms/段中位 dB | 判定 |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for row in rows:
        lines.append(
            f"| {row['text']} | {row['voice']} | {row['condition']} | {row['chars']} "
            f"| {_fmt(row['duration_s'], 1)} | {_fmt(row['cps'])} | {row['pause_count']} "
            f"| {_fmt(row['pause_total_s'], 1)} | {_fmt(row['longest_pause_s'], 2)} "
            f"| {_fmt(row['f0_median_hz'], 0)} | {_fmt(row['f0_drift_max_hz'], 1)} "
            f"| {_fmt(row['f0_drift_max_st'], 2)} "
            f"| {_fmt(row['final_level_rel_db_median'], 1)} | {row['evaluation']['status']} |")
    lines += [
        "",
        "## 按音色/条件汇总",
        "",
        "| 音色 | 条件 | 条数 | 字/秒 | 停顿/条 | 最长停顿 s | F0 中位 Hz | F0 漂移 Hz | 句末/段中位 dB |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for s in payload["summary"]:
        lines.append(
            f"| {s['voice']} | {s['condition']} | {s['n']} | {_fmt(s['cps'])} "
            f"| {_fmt(s['pause_count'])} | {_fmt(s['longest_pause_s'], 2)} "
            f"| {_fmt(s['f0_median_hz'], 0)} | {_fmt(s['f0_drift_max_hz'], 1)} "
            f"| {_fmt(s['final_level_rel_db_median'], 1)} |")
    lines += [
        "",
        "## 判定线（建议值，尚未用真人数据校准）",
        "",
        f"- 段内 F0 中位漂移 ≤ {F0_DRIFT_LIMIT_HZ:.0f} Hz（同时报半音，避免高低音色不公平）",
        f"- 无 > {LONGEST_PAUSE_LIMIT_S:.1f} s 的异常停顿",
        f"- 句末 250 ms 中位电平不低于段内有声帧中位 {FINAL_LEVEL_MIN_DB:.0f} dB",
        "- CER ≤ 5%：本机未运行（无 ASR），见 metrics.json 的 `status.asr`",
        "",
        "## 已知局限",
        "",
        "- 长文本是受控朗读/独白，不等于真实对话；不能据此判断共情或支持感。",
        "- 段落之间是客户端拼接，段间静音不计入停顿指标；跨段 F0 只作参考。",
        "- 句末指标按能量段近似，遇到段内长停顿会把一句切成两段。",
        "- 判定为 `pass_without_asr` 只表示几何指标过线；缺少 CER 时不等于整项通过。",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _git_head() -> str | None:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT,
                             capture_output=True, text=True, timeout=3)
        return out.stdout.strip() or None
    except Exception:
        return None


def _clean(value):
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_clean(v) for v in value]
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    return value


# ---------------------------------------------------------------- 主流程

def main() -> int:
    ap = argparse.ArgumentParser(description="T1 长文本韵律稳定性测试")
    ap.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--voices", default="B,01,13")
    ap.add_argument("--texts", default="A,B,C")
    ap.add_argument("--conditions", default="neutral,calm")
    ap.add_argument("--gap-ms", type=float, default=250.0)
    ap.add_argument("--limit", type=int, default=0, help="只跑前 N 个 文本×音色×条件")
    ap.add_argument("--resume", action="store_true", help="已有 wav 就跳过合成")
    ap.add_argument("--analyse-only", action="store_true", help="不合成，只重算指标")
    args = ap.parse_args()

    data = json.loads(args.cases.read_text(encoding="utf-8"))
    wanted_texts = {x.strip() for x in args.texts.split(",") if x.strip()}
    texts = [t for t in data["texts"] if t["id"] in wanted_texts]
    voices = [x.strip() for x in args.voices.split(",") if x.strip()]
    conditions = [x.strip() for x in args.conditions.split(",") if x.strip()]
    combos = [(t, v, c) for t in texts for v in voices for c in conditions]
    if args.limit:
        combos = combos[:args.limit]
    if not combos:
        print("没有匹配的测试组合", file=sys.stderr)
        return 2

    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    rows, errors = [], []
    index = 0
    for text, voice, condition in combos:
        index += 1
        key = f"{voice}_{condition}_{text['id']}"
        print(f"[{index}/{len(combos)}] {key}  "
              f"({len(text['paragraphs'])} 段, {sum(len(CJK.findall(p)) for p in text['paragraphs'])} 字)",
              flush=True)
        paragraphs, paragraph_paths = [], []
        try:
            for pi, paragraph in enumerate(text["paragraphs"], start=1):
                dst = out / "audio" / text["id"] / f"{key}_p{pi}.wav"
                if args.analyse_only or (args.resume and dst.exists() and dst.stat().st_size > 44):
                    if not dst.exists():
                        raise FileNotFoundError(f"缺少 {dst}，不能 --analyse-only/--resume")
                    print(f"    = 复用 {dst.name}", flush=True)
                else:
                    synthesize_paragraph(paragraph, voice, condition, dst)
                paragraph_paths.append(dst)
                paragraphs.append(analyse_paragraph(dst, paragraph))
            combined = out / "audio" / text["id"] / f"{key}.wav"
            if not combined.exists() or not args.resume:
                build_combined(paragraph_paths, combined, args.gap_ms)
            row = aggregate(paragraphs, args.gap_ms)
            row.update({"text": text["id"], "title": text["title"],
                        "style": text["style"], "voice": voice,
                        "condition": condition, "file": str(combined.relative_to(out))})
            row["evaluation"] = evaluate(row)
            rows.append(row)
            print(f"    → {row['duration_s']:.1f}s, {row['cps']:.2f} 字/秒, "
                  f"停顿 {row['pause_count']} 次, F0 漂移 {_fmt(row['f0_drift_max_hz'], 1)} Hz, "
                  f"{row['evaluation']['status']}", flush=True)
        except Exception as exc:
            print(f"    × {key} 失败: {exc}", flush=True)
            errors.append({"key": key, "error": str(exc)})

    summary = []
    for voice in voices:
        for condition in conditions:
            group = [r for r in rows if r["voice"] == voice and r["condition"] == condition]
            if not group:
                continue
            summary.append({
                "voice": voice, "condition": condition, "n": len(group),
                "cps": float(np.mean([r["cps"] for r in group if r["cps"]])),
                "pause_count": float(np.mean([r["pause_count"] for r in group])),
                "longest_pause_s": max(r["longest_pause_s"] for r in group),
                "f0_median_hz": _median([r["f0_median_hz"] for r in group if r["f0_median_hz"]]),
                "f0_drift_max_hz": max((r["f0_drift_max_hz"] for r in group
                                        if r["f0_drift_max_hz"] is not None), default=None),
                "final_level_rel_db_median": _median([r["final_level_rel_db_median"] for r in group
                                                      if r["final_level_rel_db_median"] is not None]),
            })

    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "engine": "IndexTTS-2.5 lab; B/13 base, 01 LoRA 01_lr5e6_e1; speech_rate=1.0",
        "git_head": _git_head(),
        "gap_ms": args.gap_ms,
        "thresholds": {
            "f0_drift_max_hz": F0_DRIFT_LIMIT_HZ,
            "longest_pause_max_s": LONGEST_PAUSE_LIMIT_S,
            "final_level_min_db": FINAL_LEVEL_MIN_DB,
            "pause_min_ms": MIN_PAUSE_MS,
            "pause_merge_ms": MERGE_PAUSE_MS,
        },
        "texts": [{"id": t["id"], "title": t["title"], "style": t["style"],
                   "sha256": hashlib.sha256(
                       json.dumps(t, ensure_ascii=False, sort_keys=True).encode("utf-8")
                   ).hexdigest()[:16]} for t in texts],
        "conditions": conditions,
        "status": {"asr": "not_run", "reason": "本机未安装 faster-whisper / whisper",
                   "overall": "incomplete_without_asr"},
        "rows": rows,
        "summary": summary,
        "errors": errors,
    }
    payload = _clean(payload)
    (out / "metrics.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    write_report(out / "report.md", payload)
    print(f"\n写了 {out / 'metrics.json'}")
    print(f"写了 {out / 'report.md'}")
    print(f"完成 {len(rows)}/{len(combos)}，失败 {len(errors)}")
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
