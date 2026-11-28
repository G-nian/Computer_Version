from contextlib import contextmanager
import json
from threading import Event, Thread

import pytest
from simple_websocket import Client
from werkzeug.serving import make_server
from werkzeug.test import EnvironBuilder

from app import create_app
from conversation import service
from tools.replay_contract import CONTRACTS, validate_message


CATALOG = json.loads((CONTRACTS / "events.v1.json").read_text(encoding="utf-8"))


class LocalWebSocket(Client):
    def handshake(self):
        # simple-websocket 1.1 omits the port from the Host header.
        self.host = f"{self.host}:{self.port}"
        super().handshake()


@pytest.fixture
def app(tmp_path):
    app = create_app({
        "TESTING": True,
        "SECRET_KEY": "integration-test",
        "MEMORY_DB": tmp_path / "memory.sqlite",
    })
    yield app
    app.extensions["psyche_memory"].close()
    service.configure()


@pytest.fixture
def origin(app):
    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def bootstrap(client, page="page-a"):
    response = client.get("/api/session/bootstrap", headers={"X-Page-ID": page})
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json["ws_path"] == "/ws/session"
    return response.json["session_id"]


@contextmanager
def connect(client, origin):
    cookie = client.get_cookie("session")
    ws = LocalWebSocket.connect(origin.replace("http:", "ws:") + "/ws/session",
                                headers={"Origin": origin, "Cookie": f"session={cookie.value}"})
    try:
        yield ws
    finally:
        if ws.connected:
            ws.close()


def send(ws, sid, kind, **fields):
    message = dict(v=1, type=kind, session_id=sid, **fields)
    validate_message("client", message, CATALOG)
    ws.send(json.dumps(message))


def receive(ws, sid, kind):
    raw = ws.receive(timeout=3)
    assert raw is not None, f"Timed out waiting for {kind}"
    message = json.loads(raw)
    validate_message("server", message, CATALOG)
    assert message["session_id"] == sid
    assert message["type"] == kind
    return message


def ready(ws, sid):
    send(ws, sid, "session.ready", audio_output=False)


def shown(ws, sid, reply):
    send(ws, sid, "reply.playback", turn_id=reply["turn_id"],
         sentence_id=reply["sentence_id"], state="shown", t_ms=50)


def test_bootstrap_identity_and_handshake_checks(app):
    a, b = app.test_client(), app.test_client()
    assert a.get("/health").json == {"status": "ok", "v": 1}
    assert a.get("/api/session/bootstrap").status_code == 401
    for browser in (a, b):
        assert browser.get("/").status_code == 200
    assert a.get("/api/session/bootstrap").status_code == 400
    sid = bootstrap(a)
    assert bootstrap(a) == sid
    assert bootstrap(a, "other-page") != sid
    assert bootstrap(b) != sid

    # Exercise the pre-upgrade HTTP guard without constructing a real connection.
    request = EnvironBuilder(path="/ws/session", base_url="ws://localhost").get_environ()
    assert a.open(request).status_code == 403
    request["HTTP_ORIGIN"] = "http://localhost"
    assert app.test_client().open(request).status_code == 401


def test_text_receipt_duplicate_and_reconnect(app, origin):
    client = app.test_client()
    client.get("/")
    sid = bootstrap(client)
    with connect(client, origin) as first:
        ready(first, sid)
        greeting = receive(first, sid, "turn.state")
        assert greeting["reason"] == "greeting"
        for _ in range(2):
            reply = receive(first, sid, "reply.text")
            assert reply["turn_id"] == greeting["turn_id"]
            shown(first, sid, reply)
        assert receive(first, sid, "turn.state")["state"] == "ready"

        ready(first, sid)
        assert first.receive(timeout=0.1) is None
        send(first, sid, "input.text", input_id="text-1", text="今天想练一下开场")
        assert receive(first, sid, "transcript")["is_final"]
        entered = receive(first, sid, "turn.state")
        assert entered["input_id"] == "text-1"
        reply = receive(first, sid, "reply.text")
        assert reply["turn_id"] == entered["turn_id"]

        with connect(client, origin) as second:
            ready(second, sid)
            assert receive(second, sid, "turn.state")["reason"] == "reconnected"
            send(second, sid, "input.text", input_id="text-1", text="今天想练一下开场")
            assert receive(second, sid, "transcript")["input_id"] == "text-1"
            send(second, sid, "input.text", input_id="text-1", text="一条不同的消息")
            assert receive(second, sid, "session.error")["code"] == "CONFLICT"

    outsider = app.test_client()
    outsider.get("/")
    with connect(outsider, origin) as ws:
        ready(ws, sid)
        assert receive(ws, sid, "session.error")["code"] == "SESSION_EXPIRED"


def test_cancel_drops_late_reply(app, origin, monkeypatch):
    started, release, returned = Event(), Event(), Event()
    respond = service.respond

    def slow_reply(ctx, text, cancelled):
        if text != "较慢的输入":
            return respond(ctx, text, cancelled)
        started.set()
        try:
            assert release.wait(3)
            assert cancelled()
            # Simulate a provider returning after being told to stop.
            return {"sentences": ["过期回复"], "voice_style": "neutral"}
        finally:
            returned.set()

    monkeypatch.setattr(service, "respond", slow_reply)
    client = app.test_client()
    client.get("/")
    sid = bootstrap(client)
    try:
        with connect(client, origin) as ws:
            ready(ws, sid)
            receive(ws, sid, "turn.state")
            receive(ws, sid, "reply.text")
            receive(ws, sid, "reply.text")
            send(ws, sid, "input.text", input_id="text-1", text="较慢的输入")
            receive(ws, sid, "turn.cancel")
            receive(ws, sid, "turn.state")
            receive(ws, sid, "transcript")
            turn = receive(ws, sid, "turn.state")
            assert started.wait(3)
            send(ws, sid, "turn.cancel", turn_id=turn["turn_id"], reason="barge_in")
            assert receive(ws, sid, "turn.cancel")["turn_id"] == turn["turn_id"]
            assert receive(ws, sid, "turn.state")["state"] == "interrupted"
            release.set()
            assert returned.wait(3)
            send(ws, sid, "input.text", input_id="text-2", text="你好")
            receive(ws, sid, "transcript")
            next_turn = receive(ws, sid, "turn.state")
            assert receive(ws, sid, "reply.text")["turn_id"] == next_turn["turn_id"]
    finally:
        release.set()


def test_memory_http_lifecycle_and_isolation(app):
    a, b = app.test_client(), app.test_client()
    assert a.get("/api/memories").status_code == 401
    a.get("/")
    b.get("/")
    with a.session_transaction() as cookie:
        user_id = cookie["user_id"]
    ctx = {"user_id": user_id, "session_id": "S1", "turn_id": "R1", "input_id": "I1"}
    service.record_source(ctx, "语速慢一点")
    draft = service.apply_memory(user_id, {
        "op": "propose", "request_id": "draft-1", "session_id": "S1", "source_turn_id": "R1",
        "kind": "preference", "text": "语速慢一点",
    })
    path = "/api/memory-drafts/" + draft["draft_id"] + "/confirm"
    origin = {"Origin": "http://localhost"}
    assert a.post(path, json={}).status_code == 403
    assert b.post(path, headers=origin, json={}).status_code == 404
    created = a.post(path, headers=origin, json={})
    assert created.status_code == 201
    assert a.post(path, headers=origin, json={}).status_code == 200
    assert a.get("/api/memories").json == {"items": [created.json]}
    assert b.get("/api/memories").json == {"items": []}

    item = "/api/memories/" + created.json["memory_id"]
    edit = {"text": "语速正常一点", "revision": 1}
    assert b.patch(item, headers=origin, json=edit).status_code == 404
    updated = a.patch(item, headers=origin, json=edit)
    assert updated.status_code == 200
    assert updated.json["revision"] == 2
    assert a.patch(item, headers=origin, json=edit).status_code == 409
    deleted = a.delete(item, headers=origin)
    assert deleted.status_code == 204 and not deleted.data
    assert a.get("/api/memories").json == {"items": []}
