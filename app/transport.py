"""文字联调的会话状态和 WebSocket 收发。"""

from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
import json
from threading import BoundedSemaphore, Event, Lock
from time import monotonic
from uuid import uuid4

from simple_websocket import ConnectionClosed

from conversation import service
from tools.replay_contract import validate_message


@dataclass
class Turn:
    id: str = field(default_factory=lambda: uuid4().hex)
    cancelled: Event = field(default_factory=Event)
    pending: dict[str, str] = field(default_factory=dict)
    future: Future | None = None


class LogicalSession:
    def __init__(self, user_id):
        self.id = uuid4().hex
        self.user_id = user_id
        self.lock = Lock()
        self.owner = None
        self.last_seen = monotonic()
        self.opened = False
        self.last_turn_id = None
        self.active = None
        self.inputs = {}
        self.history = deque(maxlen=24)

    def stop_turn(self):
        if self.active is not None:
            self.active.cancelled.set()
            if self.active.future is not None:
                self.active.future.cancel()
            self.active = None

    def context(self, turn_id, input_id=None):
        return {
            "user_id": self.user_id, "session_id": self.id, "turn_id": turn_id,
            "input_id": input_id, "background": {}, "history": list(self.history),
        }


class SessionRegistry:
    def __init__(self):
        self.lock = Lock()
        self.pages = {}
        self.sessions = {}
        self.executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="psyche")
        self.slots = BoundedSemaphore(8)

    def bootstrap(self, user_id, page_id):
        with self.lock:
            cutoff = monotonic() - 1800
            for key, session in list(self.pages.items()):
                with session.lock:
                    if session.owner is None and session.last_seen < cutoff:
                        del self.pages[key]
                        del self.sessions[session.id]
            key = (user_id, page_id)
            if key not in self.pages:
                session = LogicalSession(user_id)
                self.pages[key] = session
                self.sessions[session.id] = session
            session = self.pages[key]
            with session.lock:
                session.last_seen = monotonic()
            return session

    def claim(self, user_id, session_id, owner):
        with self.lock:
            session = self.sessions.get(session_id)
            if session is None or session.user_id != user_id:
                return None
            with session.lock:
                if session.owner is None and monotonic() - session.last_seen >= 1800:
                    return None
                session.stop_turn()
                session.owner = owner
            return session

    def submit(self, fn, *args):
        if not self.slots.acquire(blocking=False):
            return None
        try:
            future = self.executor.submit(fn, *args)
        except RuntimeError:
            self.slots.release()
            raise
        future.add_done_callback(lambda _: self.slots.release())
        return future


def parse_frame(raw, catalog):
    if not isinstance(raw, str):
        raise ValueError("请发送 JSON 文本帧。")
    frame = json.loads(raw)
    if not isinstance(frame, dict):
        raise ValueError("事件必须是 JSON 对象。")
    if type(frame.get("v")) is int and frame["v"] != catalog["version"]:
        return frame, "UNSUPPORTED_VERSION"
    validate_message("client", frame, catalog)
    return frame, None


def serve(ws, user_id, registry, catalog, logger):
    logical = None
    owner = object()
    session_id = None

    def send(kind, **fields):
        ws.send(json.dumps(dict(v=1, type=kind, session_id=session_id, **fields),
                           ensure_ascii=False))

    def error(code, message, *, retryable=False, **fields):
        send("session.error", code=code, message=message, retryable=retryable, **fields)

    def state(turn_id, name, reason, **fields):
        send("turn.state", turn_id=turn_id, state=name, reason=reason, **fields)

    def cancel(turn_id, reason):
        if logical.active is not None and logical.active.id == turn_id:
            logical.stop_turn()
            send("turn.cancel", turn_id=turn_id, reason=reason)
            state(turn_id, "interrupted", reason)

    def publish(turn, reply):
        for sentence in reply["sentences"]:
            sentence_id = uuid4().hex
            turn.pending[sentence_id] = sentence
            send("reply.text", turn_id=turn.id, sentence_id=sentence_id,
                 text=sentence, voice_style=reply["voice_style"])

    def begin():
        if logical.opened:
            state(logical.last_turn_id, "ready", "reconnected")
            return
        turn = Turn()
        logical.opened = True
        logical.last_turn_id = turn.id
        logical.active = turn
        state(turn.id, "preparing", "greeting")
        publish(turn, service.opening(logical.context(turn.id)))

    def accept_text(frame):
        input_id = frame["input_id"]
        text = frame["text"].strip()
        previous = logical.inputs.get(input_id)
        if previous is not None:
            if previous == text:
                send("transcript", input_id=input_id, text=text, is_final=True)
            else:
                error("CONFLICT", "同一个 input_id 已用于其他文字。")
            return
        turn = Turn()
        if logical.active is not None:
            cancel(logical.active.id, "new_input")
        context = logical.context(turn.id, input_id)
        turn.future = registry.submit(service.respond, context, text, turn.cancelled.is_set)
        if turn.future is None:
            error("MODEL_TIMEOUT", "服务繁忙，请重试。", retryable=True)
            return
        logical.active = turn
        logical.last_turn_id = turn.id
        logical.inputs[input_id] = text
        logical.history.append({"role": "user", "text": text})
        send("transcript", input_id=input_id, text=text, is_final=True)
        state(turn.id, "preparing", "input", input_id=input_id)

    def deliver_result():
        turn = logical.active
        if turn is None or turn.future is None or not turn.future.done():
            return
        try:
            reply = turn.future.result()
        except Exception:
            logger.exception("文字回复失败")
            logical.stop_turn()
            state(turn.id, "ready", "reply_failed")
            error("MODEL_TIMEOUT", "暂时无法回复，请重新提交。", retryable=True, turn_id=turn.id)
        else:
            turn.future = None
            publish(turn, reply)

    def handle(frame):
        if frame["session_id"] != logical.id:
            error("SESSION_EXPIRED", "请重新初始化当前页面。", retryable=True)
            return
        kind = frame["type"]
        if kind == "input.text":
            accept_text(frame)
        elif kind == "turn.cancel":
            cancel(frame["turn_id"], frame["reason"])
        elif kind == "reply.playback":
            turn = logical.active
            if turn is not None and turn.id == frame["turn_id"] and frame["state"] == "shown":
                shown = turn.pending.pop(frame["sentence_id"], None)
                if shown is not None:
                    logical.history.append({"role": "assistant", "text": shown})
                    if not turn.pending:
                        logical.active = None
                        state(turn.id, "ready", "shown")
        elif kind == "input.audio":
            error("ASR_UNAVAILABLE", "当前联调使用文字输入。")

    try:
        raw = ws.receive(timeout=5)
        try:
            frame, code = parse_frame(raw, catalog)
        except (ValueError, OverflowError, RecursionError):
            # Without a valid ready frame no session ID has been established.
            ws.close(reason=1008, message="session.ready required")
            return
        session_id = frame.get("session_id")
        if not isinstance(session_id, str) or not session_id:
            ws.close(reason=1008, message="session_id required")
            return
        if code:
            error(code, "仅支持 v1 事件。")
            return
        if frame["type"] != "session.ready":
            error("INVALID_EVENT", "请先发送 session.ready。")
            return
        logical = registry.claim(user_id, session_id, owner)
        if logical is None:
            error("SESSION_EXPIRED", "会话已失效，请重新初始化。", retryable=True)
            return
        with logical.lock:
            if logical.owner is owner:
                begin()
        while True:
            raw = ws.receive(timeout=0.05)
            with logical.lock:
                if logical.owner is not owner:
                    return
                if raw is not None:
                    try:
                        frame, code = parse_frame(raw, catalog)
                    except (ValueError, OverflowError, RecursionError):
                        error("INVALID_EVENT", "事件格式无效。")
                    else:
                        if code:
                            error(code, "仅支持 v1 事件。")
                        else:
                            handle(frame)
                deliver_result()
    except ConnectionClosed:
        pass
    finally:
        if logical is not None:
            with logical.lock:
                if logical.owner is owner:
                    logical.stop_turn()
                    logical.owner = None
                    logical.last_seen = monotonic()
