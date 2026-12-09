"""普绪喀 · 实验室 TTS 服务（IndexTTS-2.5）。

单进程常驻 IndexTTS2 实例（基础模型 + 小卡 LoRA 合并模型），HTTP 流式返回裸
PCM（s16le / 22050 Hz 单声道），接口按项目现有的 provider 约定设计：
一句话进，音频块陆续出。

2026-12-02 用户定稿（试听后）：
  * 红红 B、小U 13 → 零样本（基础模型）；
  * 小卡 01 → LoRA 微调版（``lora/serve2/01_lr5e6_e1``），并固定
    ``duration_factor`` ×1.2 补回 LoRA  rollout 偏短的时长；
  * 三音色都带感情向量（客户端保证每个语调都有 emo/alpha）。

    POST /tts  {"text": "...", "voice": "B", "emo": "calm", "alpha": 0.4,
                "duration_factor": 1.0, "max_tokens": 120}
      → 200 application/octet-stream，响应头 X-Sample-Rate / X-Codec
    POST /tts 里的 emo 也可直接给 vector：[happy, angry, sad, afraid,
                disgusted, melancholic, surprised, calm]
    GET  /health → {"ok": true, "loaded": true, "voices": {...}}

鉴权：设置了环境变量 PSYCHE_TTS_TOKEN 时，要求请求头
``Authorization: Bearer <token>``；没设置则不鉴权（内网联调用）。

启动（在 index-tts 仓库目录下）::

    PSYCHE_TTS_TOKEN=... .venv/bin/python lab_tts_server.py --port 8430

``--warmup`` 会先合成一句话，把 35 s 的加载与 70 s 的 torch.compile 预热做完再开端口。
"""

from __future__ import annotations

import argparse
import os
import re
import threading
import time

import torch
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

BASE = "/mnt/data1/home/wh/psyche"
CKPT = os.path.join(BASE, "index-tts/checkpoints")
REFS = os.path.join(BASE, "refs/refix")
# 真人/成品情绪参考音放这里；请求只传文件名，服务端只认这个目录下的 wav。
EMO_REFS = os.path.join(BASE, "refs/emo")

SAMPLE_RATE = 22050
EMO_NAMES = ["happy", "angry", "sad", "afraid", "disgusted", "melancholic", "surprised", "calm"]

# 三个音色都以用户提供的音色包为蓝本。红红原先用 3 秒的 B_kit03，长句会
# 吞字/语调不像人；2026-12-02 试听后改用同音色包约 16 秒的 B_cat4，长句
# 的“慢慢来”和整体语调都稳定下来。backend 指向 MODEL_DIRS；duration_factor
# 是该音色的固定时长补偿。
VOICES = {
    "B": {"name": "红红", "ref": os.path.join(REFS, "B_cat4.wav"),
          "backend": "base", "duration_factor": 1.0},
    "01": {"name": "小卡", "ref": os.path.join(REFS, "01_cat2.wav"),
           "backend": "lora01", "duration_factor": 1.2},
    "13": {"name": "小U", "ref": os.path.join(REFS, "13_cat2.wav"),
           "backend": "base", "duration_factor": 1.0},
}

MODEL_DIRS = {
    "base": CKPT,
    # 小卡 LoRA e1（r16）合并后的完整模型；零适配器对照已验证与基础模型一致。
    "lora01": os.path.join(BASE, "lora/serve2/01_lr5e6_e1"),
}

TOKEN = os.environ.get("PSYCHE_TTS_TOKEN", "").strip()

app = FastAPI(title="psyche-lab-tts")
models: dict[str, object] = {}   # backend → IndexTTS2
lock = threading.Lock()          # 两块 5090 上仍逐句串行，避免显存抖动


class Req(BaseModel):
    text: str = Field(min_length=1, max_length=600)
    voice: str = "B"
    emo: str | None = None
    vector: list[float] | None = None
    alpha: float = 1.0
    # 情绪参考音（EMO_REFS 下的文件名）。给了它就走 emo_audio_prompt，
    # 忽略 emo/vector——IndexTTS 内部也规定两者不能同时用。
    emo_audio: str | None = None
    duration_factor: float = 1.0
    # 是否再乘音色自己的固定时长补偿（小卡 ×1.2）。试听候选是在不乘补偿的
    # 条件下选出来的，客户端对那一条显式关掉，保证成品和试听一致。
    compensate: bool = True
    max_tokens: int = 120
    # 叠字（慢慢/好好/看看）在采样解码下偶尔会被合成成一个字；stable=True
    # 改用确定性 beam search。不传时按文本里是否有中文叠字自动判断。
    stable: bool | None = None
    do_sample: bool | None = None
    num_beams: int | None = None
    repetition_penalty: float | None = None


def _check_auth(authorization: str | None) -> None:
    if not TOKEN:
        return
    if authorization != f"Bearer {TOKEN}":
        raise HTTPException(status_code=401, detail="bad token")


def _vector(req: Req) -> list[float] | None:
    if req.vector is not None:
        if len(req.vector) != 8:
            raise HTTPException(status_code=400, detail="vector 必须是 8 个数")
        return [float(x) for x in req.vector]
    if req.emo in (None, "", "none"):
        return None
    if req.emo not in EMO_NAMES:
        raise HTTPException(status_code=400, detail=f"未知情绪 {req.emo}")
    v = [0.0] * 8
    # 命名情绪统一按 0.6 权重缩放：试听选中的 calm 0.24 就是 0.6 × alpha 0.4。
    # 直接把一维写成 1.0 会让同样的 alpha 明显更重。
    v[EMO_NAMES.index(req.emo)] = 0.6
    return v


REPEAT_CHAR = re.compile(r"([一-鿿])\1")


def _generation(req: Req, voice: str, backend: str) -> dict:
    """叠字走确定性解码；普通句子保持原来的采样解码。

    实测（2026-12-02，用户听感 + Whisper large-v3 复核）：长句里的“慢慢来”
    在采样解码下偶发只剩一个“慢”。红红 B 用 beam=3 仍会丢，beam=2 才稳定
    保留两个“慢”；小卡 LoRA 用 beam=3 会把“刚才”读成“当餐/汤菜”，beam=2
    也正确；小U 13 用 beam=3 稳定。普通句子仍用采样，避免整体变平。
    """
    stable = req.stable if req.stable is not None else bool(REPEAT_CHAR.search(req.text))
    if req.num_beams is not None:
        beams = req.num_beams
    elif stable:
        beams = 2 if voice in ("B", "01") else 3
    else:
        beams = 3
    return {
        "do_sample": req.do_sample if req.do_sample is not None else not stable,
        "num_beams": beams,
        "repetition_penalty": (req.repetition_penalty
                               if req.repetition_penalty is not None else 10.0),
    }


def _pcm(tensor: torch.Tensor) -> bytes:
    return tensor.reshape(-1).clamp(-32767, 32767).to(torch.int16).numpy().tobytes()


@app.get("/health")
def health():
    return {"ok": True, "loaded": all(k in models for k in MODEL_DIRS),
            "sample_rate": SAMPLE_RATE,
            "voices": {k: {"name": v["name"], "backend": v["backend"],
                           "duration_factor": v["duration_factor"]}
                       for k, v in VOICES.items()},
            "models": sorted(models)}


@app.post("/tts")
def tts(req: Req, authorization: str | None = Header(default=None)):
    _check_auth(authorization)
    if req.voice not in VOICES:
        raise HTTPException(status_code=400, detail=f"未知音色 {req.voice}")
    profile = VOICES[req.voice]
    model = models.get(profile["backend"])
    if model is None:
        raise HTTPException(status_code=503, detail="模型未加载")
    emo_audio = None
    if req.emo_audio:
        name = req.emo_audio
        if name != os.path.basename(name) or not name.endswith(".wav"):
            raise HTTPException(status_code=400,
                                detail="emo_audio 只接受 EMO_REFS 下的 wav 文件名")
        path = os.path.join(EMO_REFS, name)
        if not os.path.isfile(path):
            raise HTTPException(status_code=400, detail=f"未知情绪参考 {name}")
        emo_audio = path
    # emo_audio_prompt 与 emo_vector 不能同时用；有参考音时以参考音为准。
    vec = None if emo_audio else _vector(req)
    alpha = 1.0 if emo_audio else (max(0.0, min(1.0, req.alpha)) if vec else 1.0)
    # 客户端按语速给 1/rate；再乘音色自己的固定补偿（小卡 1.2）。
    voice_comp = profile["duration_factor"] if req.compensate else 1.0
    factor = max(0.5, min(2.0, req.duration_factor * voice_comp))
    ref = profile["ref"]
    gen_kwargs = _generation(req, req.voice, profile["backend"])
    decode = "stable" if not gen_kwargs["do_sample"] else "sampling"

    def gen():
        with lock:
            it = model.infer(ref, req.text, None, "ZH",
                             emo_vector=vec, emo_alpha=alpha,
                             emo_audio_prompt=emo_audio,
                             duration_factor=factor,
                             max_text_tokens_per_segment=req.max_tokens,
                             stream_return=True, **gen_kwargs)
            try:
                for wav in it:
                    data = _pcm(wav.detach().cpu())
                    if data:
                        yield data
            finally:
                close = getattr(it, "close", None)
                if close:
                    try:
                        close()
                    except Exception:
                        pass

    return StreamingResponse(gen(), media_type="application/octet-stream",
                             headers={"X-Sample-Rate": str(SAMPLE_RATE),
                                      "X-Codec": "pcm_s16le",
                                      "X-Decode": decode,
                                      "X-Emotion-Ref": os.path.basename(emo_audio) if emo_audio else "",
                                      "Cache-Control": "no-store"})


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8430)
    ap.add_argument("--compile", action="store_true", help="s2mel torch.compile（首次多 70 s）")
    ap.add_argument("--warmup", action="store_true")
    args = ap.parse_args()

    from indextts.infer_v2_5 import IndexTTS2

    # 基础模型服务 B/13；小卡用 LoRA 合并模型。两个实例都常驻，避免每句切模型。
    for backend, model_dir in MODEL_DIRS.items():
        if not os.path.isdir(model_dir):
            print(f"[warn] 缺少模型目录 {backend}: {model_dir}", flush=True)
            continue
        t0 = time.perf_counter()
        models[backend] = IndexTTS2(cfg_path=os.path.join(CKPT, "config.yaml"),
                                    model_dir=model_dir, use_bf16=True,
                                    use_qwen_emo=False,
                                    use_torch_compile=args.compile)
        print(f"model {backend} loaded from {model_dir} in "
              f"{time.perf_counter() - t0:.1f}s", flush=True)

    if args.warmup:
        # 每个后端用自己的参考音各预热一句，顺带验证参考音路径可读。
        for backend, model in models.items():
            voice = next(v for v in VOICES.values() if v["backend"] == backend)
            t0 = time.perf_counter()
            with lock:
                for _ in model.infer(voice["ref"], "你好呀。", None, "ZH",
                                     stream_return=True):
                    pass
            print(f"warmup {backend} in {time.perf_counter() - t0:.1f}s", flush=True)

    import uvicorn
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
