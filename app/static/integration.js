const chat = document.querySelector("#chat");
const text = document.querySelector("#text");
const status = document.querySelector("#status");
const messages = document.querySelector("#messages");
const submit = document.querySelector("#submit");
const cancel = document.querySelector("#cancel");
const reconnect = document.querySelector("#reconnect");

const started = performance.now();
let pageId = crypto.randomUUID();
let socket;
let sessionId;
let activeTurn;
let pending;

function addMessage(label, words) {
  const item = document.createElement("li");
  item.textContent = label + "：" + words;
  messages.append(item);
}

function send(type, fields) {
  socket.send(JSON.stringify({v: 1, type, session_id: sessionId, ...fields}));
}

function setTurn(turnId) {
  activeTurn = turnId;
  cancel.disabled = !turnId;
}

async function connect() {
  reconnect.hidden = true;
  status.textContent = "正在连接";
  try {
    const response = await fetch("/api/session/bootstrap", {headers: {"X-Page-ID": pageId}});
    if (!response.ok) throw new Error("bootstrap failed");
    const info = await response.json();
    sessionId = info.session_id;
    const url = new URL(info.ws_path, location.href);
    url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
    socket = new WebSocket(url);
    socket.addEventListener("open", () => send("session.ready", {audio_output: false}));
    socket.addEventListener("message", ({data}) => {
      const event = JSON.parse(data);
      if (event.session_id !== sessionId) return;
      if (event.type === "turn.state") {
        if (event.state === "preparing") setTurn(event.turn_id);
        if (event.state === "ready") {
          setTurn(null);
          if (pending && event.reason === "reconnected") send("input.text", pending);
        }
        submit.disabled = Boolean(pending);
        status.textContent = event.state === "preparing" ? "正在准备回复" : "已连接";
      } else if (event.type === "reply.text" && event.turn_id === activeTurn) {
        addMessage("普绪喀", event.text);
        send("reply.playback", {
          turn_id: activeTurn, sentence_id: event.sentence_id, state: "shown",
          t_ms: Math.floor(performance.now() - started),
        });
      } else if (event.type === "transcript" && pending?.input_id === event.input_id) {
        addMessage("你", event.text);
        pending = null;
        submit.disabled = false;
      } else if (event.type === "turn.cancel" && event.turn_id === activeTurn) {
        setTurn(null);
      } else if (event.type === "session.error") {
        status.textContent = event.message;
        if (event.code === "SESSION_EXPIRED") {
          pageId = crypto.randomUUID();
          if (pending && !text.value) text.value = pending.text;
          pending = null;
          socket.close();
        } else if (pending && !event.turn_id) {
          if (!text.value) text.value = pending.text;
          pending = null;
          submit.disabled = false;
        }
      }
    });
    socket.addEventListener("close", () => {
      setTurn(null);
      submit.disabled = true;
      reconnect.hidden = false;
      status.textContent = "连接已断开";
    });
  } catch {
    status.textContent = "连接失败，请重试";
    reconnect.hidden = false;
  }
}

chat.addEventListener("submit", (event) => {
  event.preventDefault();
  const words = text.value.trim();
  if (!words || pending || socket?.readyState !== WebSocket.OPEN) return;
  pending = {input_id: "text-" + crypto.randomUUID(), text: words};
  send("input.text", pending);
  text.value = "";
  submit.disabled = true;
});

cancel.addEventListener("click", () => {
  if (activeTurn && socket?.readyState === WebSocket.OPEN) {
    send("turn.cancel", {turn_id: activeTurn, reason: "barge_in"});
    setTurn(null);
  }
});

reconnect.addEventListener("click", connect);
connect();
