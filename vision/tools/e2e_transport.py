# -*- coding: utf-8 -*-
"""端到端验证：视觉事件 → Flask 的 app/transport.py。

做四件事：
  1. 用 cookie 会话打开页面并拿 bootstrap（真实用户身份）
  2. 连 /ws/session，发 session.ready
  3. 按时间轴发 vision.event（含一次低置信、一次重复 seq）
  4. 检查服务端没有回 session.error，并打印它回给我们的消息类型

跑法（先启动 Flask）：
    .venv\\python.exe -m app            # 另开一个终端，监听 127.0.0.1:8421
    .venv\\python.exe vision/tools/e2e_transport.py
"""

from __future__ import annotations

import http.cookiejar
import json
import sys
import time
import urllib.request

BASE = "http://127.0.0.1:8421"
WS = "ws://127.0.0.1:8421/ws/session"


def bootstrap():
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    # 先访问首页：服务端会给这个浏览器会话分配 user_id
    opener.open(BASE + "/", timeout=10).read()
    request = urllib.request.Request(BASE + "/api/session/bootstrap", headers={"X-Page-ID": "e2e-vision"})
    data = json.loads(opener.open(request, timeout=10).read())
    cookie = "; ".join(f"{item.name}={item.value}" for item in jar)
    return data, cookie


def drain(ws, seconds, sink):
    deadline = time.time() + seconds
    while time.time() < deadline:
        ws.settimeout(max(0.1, deadline - time.time()))
        try:
            raw = ws.recv()
        except Exception:  # 超时即结束这一轮
            break
        if not raw:
            break
        try:
            message = json.loads(raw)
        except json.JSONDecodeError:
            continue
        sink.append(message)
        if message.get("type") == "session.error":
            print("  ✗ session.error:", message.get("code"), message.get("message"))
        else:
            print("  ←", message.get("type"), {k: v for k, v in message.items() if k in ("state", "reason", "expression", "code")})


def main() -> int:
    try:
        info, cookie = bootstrap()
    except Exception as error:  # noqa: BLE001
        print("bootstrap 失败（Flask 起了吗？）:", error)
        return 1
    session_id = info["session_id"]
    print("bootstrap:", {k: info[k] for k in ("session_id", "ws_path", "features")})

    try:
        import websocket
    except ImportError:
        print("缺 websocket-client：.venv\\python.exe -m pip install websocket-client")
        return 1

    ws = websocket.create_connection(WS, timeout=10, origin=BASE, cookie=cookie)
    print("WS 已连接")

    ws.send(json.dumps({"v": 1, "type": "session.ready", "session_id": session_id, "audio_output": False}))
    messages = []
    print("等开场（1.5s）…")
    drain(ws, 1.5, messages)

    t0 = int(time.time() * 1000)
    frames = [
        # 有效画面 + 高置信：transport 会据此把表情置为 attentive
        {"t_ms": t0, "event": "mouth_motion", "quality": "good", "confidence": 0.72, "seq": 0},
        # 低置信（<0.5）：能收但不该被当成"可用"
        {"t_ms": t0 + 150, "event": "mouth_motion", "quality": "good", "confidence": 0.31, "seq": 1},
        # 重复 seq：服务端应按 seq 严格递增丢掉，不应报错
        {"t_ms": t0 + 300, "event": "head_turn", "quality": "good", "confidence": 0.55, "seq": 1},
        # 不可用：quality/confidence 必须配套
        {"t_ms": t0 + 450, "event": "unavailable", "quality": "unavailable", "confidence": 0, "seq": 2},
    ]
    print("发视觉事件：")
    for frame in frames:
        message = {"v": 1, "type": "vision.event", "session_id": session_id, **frame}
        ws.send(json.dumps(message))
        print("  →", frame["event"], "seq", frame["seq"], "conf", frame["confidence"])
        time.sleep(0.05)

    print("等回应（1.0s）…")
    drain(ws, 1.0, messages)

    # --- 关键验证：视觉是否真的改变了角色表情 ---
    # transport 规则：vision_at 在 1.5 s 内 → turn.state 带 expression="attentive"
    def say(text):
        ws.send(json.dumps({
            "v": 1, "type": "input.text", "session_id": session_id,
            "input_id": f"e2e-{time.time_ns()}", "text": text,
        }))

    def has_attentive(batch):
        return any(m.get("type") == "turn.state" and m.get("expression") == "attentive" for m in batch)

    # 对照组：只有低置信（<0.5）→ 不该被判为可用
    control = []
    ws.send(json.dumps({"v": 1, "type": "vision.event", "session_id": session_id,
                        "t_ms": int(time.time() * 1000), "event": "mouth_motion",
                        "quality": "good", "confidence": 0.31, "seq": 3}))
    time.sleep(0.05)
    say("你好")
    print("对照组（低置信 0.31）等回应…")
    drain(ws, 1.2, control)

    # 实验组：高置信（≥0.5）→ 1.5 s 内提交文字，应出现 expression=attentive
    experimental = []
    ws.send(json.dumps({"v": 1, "type": "vision.event", "session_id": session_id,
                        "t_ms": int(time.time() * 1000), "event": "mouth_motion",
                        "quality": "good", "confidence": 0.85, "seq": 4}))
    time.sleep(0.05)
    say("那我先说第一句")
    print("实验组（高置信 0.85）等回应…")
    drain(ws, 1.2, experimental)
    ws.close()

    errors = [m for m in messages + control + experimental if m.get("type") == "session.error"]
    types = sorted({m.get("type") for m in messages + control + experimental})
    print()
    print("收到类型:", types or "（无）")
    print("错误数:", len(errors))

    control_ok = not has_attentive(control)
    experiment_ok = has_attentive(experimental)
    print("对照组未出现 attentive:", "✓" if control_ok else "✗")
    print("实验组出现 attentive:", "✓" if experiment_ok else "✗")

    if errors:
        print("✗ 端到端未通过：服务端报了错")
        return 1
    if not (control_ok and experiment_ok):
        print("✗ 视觉未按预期影响表情（检查 confidence 门槛或 vision_at 窗口）")
        return 1
    print("✓ 端到端通过：视觉事件被接受，且高置信视觉确实把表情置为 attentive")
    return 0


if __name__ == "__main__":
    sys.exit(main())