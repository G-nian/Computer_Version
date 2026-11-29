// 右侧「微表情识别」面板：本机摄像头画面 + 每帧 CV 判据快照。
//
// 数据来源：startVision 的 onDebug / onObservation / onCalibration / onStats。
// onDebug、onCalibration、onStats 只在本页展示，不进入 wire contract；
// onObservation 的正式字段（t_ms/event/quality/confidence，以及 model_result 的
// labels/model_version）按 contracts/events.v1.json 随 vision.event 上行。
// 面板不参与判定，只把依据摊开给人看。

const QUALITY_LABEL = { good: "好", low: "偏低", unavailable: "不可用" };
// vision/training/labels.json 的八类标签。runtime 目前还没有分类器入口，
// 因此 real 链路里收不到 model_result；接入后这里直接可用。
const LABEL_LABEL = {
  neutral: "中性", happiness: "高兴", surprise: "惊讶", sadness: "悲伤",
  anger: "愤怒", disgust: "厌恶", fear: "恐惧", contempt: "轻蔑",
};
const EVENT_LABEL = { mouth_motion: "嘴部动作", head_turn: "转头", unavailable: "不可用" };
const CAMERA_LABEL = {
  off: "摄像头未开启", starting: "正在打开摄像头…", on: "摄像头已开启",
};

const percent = (value) => `${Math.round(Math.max(0, Math.min(1, value)) * 100)}%`;
const fixed = (value, digits = 1) => (Number.isFinite(value) ? value.toFixed(digits) : "—");
const degrees = (yaw) => `${fixed((Math.abs(yaw) * 180) / Math.PI, 1)}°`;

export function createVisionPanel() {
  const panel = document.querySelector("#vision-panel");
  const summary = document.querySelector("#vision-summary");
  const frame = document.querySelector("#camera-frame");
  const placeholder = document.querySelector("#camera-placeholder");
  const metrics = document.querySelector("#vision-metrics");
  const cv = document.querySelector("#vision-cv");
  const eventList = document.querySelector("#vision-events");
  const video = document.querySelector("#observation-video");

  let camera = "off";
  let cameraMessage = "";
  let debug = null;
  let stats = null;
  let observation = null;
  let observationAt = 0;
  let calibration = null;
  let modelResult = null;
  let pending = false;

  const cells = new Map();
  const cvCells = new Map();

  function row(dl, label, key, { meter = false } = {}) {
    const dt = document.createElement("dt");
    const dd = document.createElement("dd");
    dt.textContent = label;
    dd.textContent = "—";
    let fill;
    let text;
    if (meter) {
      const bar = document.createElement("span");
      bar.className = "meter";
      fill = document.createElement("span");
      bar.append(fill);
      text = document.createElement("b");
      dd.replaceChildren(bar, text);
    }
    dl.append(dt, dd);
    cells.set(key, { dd, fill, text });
    return dd;
  }

  for (const [label, key] of [
    ["识别事件", "event"], ["质量", "quality"], ["置信度", "confidence"],
    ["人脸", "face"], ["画面占比", "ratio"], ["嘴部开合", "mouth"],
    ["头部偏转", "yaw"], ["视线", "gaze"], ["亮度", "brightness"],
    ["情绪识别", "emotion"], ["检测帧率", "fps"],
  ]) {
    row(metrics, label, key, { meter: ["confidence", "mouth", "ratio"].includes(key) });
  }
  for (const [label, key] of [
    ["原始嘴部值", "raw"], ["平滑嘴部值", "smoothed"], ["嘴上阈值", "above"],
    ["跟踪帧数", "frames"], ["窗口内活动占比", "active"], ["人脸中心 X", "center"],
    ["视线 Y", "gazeY"], ["判定原因", "reasons"], ["画面校准", "calibration"],
    ["情绪标签", "labels"], ["模型版本", "model"], ["最近帧时间", "time"],
  ]) {
    const dt = document.createElement("dt");
    const dd = document.createElement("dd");
    dt.textContent = label;
    dd.textContent = "—";
    cv.append(dt, dd);
    cvCells.set(key, { dd });
  }

  function set(key, value, ratio) {
    const cell = cells.get(key);
    if (!cell) return;
    if (cell.fill && ratio !== undefined) {
      cell.fill.style.width = percent(ratio);
      cell.text.textContent = value;
    } else {
      cell.dd.textContent = value;
    }
  }

  function setCv(key, value) {
    const cell = cvCells.get(key);
    if (cell) cell.dd.textContent = value;
  }

  // 没有新快照时把所有格子清回“—”，避免关掉摄像头后仍展示上一帧的判据。
  function resetRows() {
    for (const cell of cells.values()) {
      if (cell.fill) {
        cell.fill.style.width = "0%";
        cell.text.textContent = "—";
      } else {
        cell.dd.textContent = "—";
      }
    }
    for (const cell of cvCells.values()) cell.dd.textContent = "—";
  }

  function render() {
    pending = false;
    const snapshot = debug;
    frame.dataset.camera = camera;
    panel.dataset.camera = camera;
    placeholder.textContent = cameraMessage || CAMERA_LABEL[camera] || "摄像头未开启";

    // 1.5 秒内没有新观察就当作“跟踪中”，别把上一次事件一直当成当前事件。
    const fresh = Boolean(observation) && performance.now() - observationAt < 1500;
    if (camera === "on" && snapshot) {
      const event = fresh ? (EVENT_LABEL[observation.event] ?? observation.event) : "跟踪中";
      const quality = QUALITY_LABEL[snapshot.quality] ?? snapshot.quality;
      summary.textContent = snapshot.face
        ? `${event} · 质量${quality}` + (fresh ? ` · 置信度${percent(observation.confidence)}` : "")
        : "摄像头已开启，未检测到人脸";
    } else if (camera === "on") {
      summary.textContent = "摄像头已开启，正在启动人脸识别…";
    } else {
      summary.textContent = cameraMessage || CAMERA_LABEL[camera] || "摄像头未开启";
    }

    if (!snapshot) {
      resetRows();
      set("face", camera === "on" ? "识别中…" : "—");
      return;
    }
    set("event", fresh ? (EVENT_LABEL[observation.event] ?? observation.event)
      : camera === "on" ? "跟踪中" : "未触发");
    set("quality", QUALITY_LABEL[snapshot.quality] ?? snapshot.quality);
    set("confidence", fresh ? percent(observation.confidence) : "—",
      fresh ? observation.confidence : 0);
    set("face", snapshot.face ? "有" : "无");
    set("ratio", percent(snapshot.faceRatio), snapshot.faceRatio);
    set("mouth", fixed(snapshot.smoothed, 3), snapshot.smoothed);
    set("yaw", degrees(snapshot.yaw));
    set("gaze", snapshot.gazeX === null || snapshot.gazeX === undefined ? "—"
      : `${fixed(snapshot.gazeX, 2)}${snapshot.lookingAtCamera ? " · 看向镜头" : ""}`);
    set("brightness", snapshot.brightness === null || snapshot.brightness === undefined
      ? "—" : Math.round(snapshot.brightness));
    const labels = modelResult?.labels ?? [];
    const top = labels[0];
    set("emotion", top
      ? `${LABEL_LABEL[top.label_id] ?? top.label_id} · ${percent(top.score)}`
      : camera === "on" ? "未接入模型" : "—");
    set("fps", stats ? `${stats.fps} 帧/秒` : "—");

    setCv("raw", fixed(snapshot.raw, 3));
    setCv("smoothed", fixed(snapshot.smoothed, 3));
    setCv("above", fixed(snapshot.mouthAbove, 3));
    setCv("frames", snapshot.window?.frames ?? "—");
    setCv("active", snapshot.window?.activeRatio === undefined
      ? "—" : percent(snapshot.window.activeRatio));
    setCv("center", fixed(snapshot.centerX, 3));
    setCv("gazeY", snapshot.gazeY === null || snapshot.gazeY === undefined
      ? "—" : fixed(snapshot.gazeY, 2));
    setCv("reasons", snapshot.reasons?.length ? snapshot.reasons.join("、") : "无");
    setCv("labels", labels.length
      ? labels.map((item) => `${LABEL_LABEL[item.label_id] ?? item.label_id} ${percent(item.score)}`).join(" · ")
      : "—");
    setCv("model", modelResult?.model_version ?? "未接入（运行时未产出 model_result）");
    setCv("time", snapshot.t_ms === undefined ? "—" : `${Math.round(snapshot.t_ms)} ms`);
    if (calibration) {
      const parts = [calibration.verdict ?? (calibration.ok ? "good" : "unavailable")];
      if (calibration.visibility !== undefined) parts.push(`可见度${percent(calibration.visibility)}`);
      if (calibration.guidance?.lighting) parts.push({ ok: "光线正常", dark: "偏暗", bright: "偏亮", unknown: "光线未知" }[calibration.guidance.lighting] ?? calibration.guidance.lighting);
      if (calibration.guidance?.lookAt) parts.push({ center: "位于画面中央", left_of_frame: "偏左", right_of_frame: "偏右" }[calibration.guidance.lookAt] ?? calibration.guidance.lookAt);
      setCv("calibration", parts.join(" · "));
      summary.title = calibration.advice ?? "";
    }
  }

  function schedule() {
    if (pending) return;
    pending = true;
    requestAnimationFrame(render);
  }

  function appendEvent(entry) {
    const line = document.createElement("li");
    const quality = QUALITY_LABEL[entry.quality] ?? entry.quality;
    line.textContent = [EVENT_LABEL[entry.event] ?? entry.event, `质量${quality}`,
      `置信度${percent(entry.confidence)}`, `${Math.round(entry.t_ms)} ms`].join(" · ");
    eventList.append(line);
    while (eventList.children.length > 8) eventList.firstElementChild.remove();
  }

  video.addEventListener("camera-state", (event) => {
    const detail = event.detail ?? {};
    camera = detail.state ?? "off";
    cameraMessage = detail.message ?? "";
    if (camera !== "on") {
      // 关摄像头等于撤回同意：判据、标签、统计、校准和事件记录一起清空，
      // 重新打开时不能把上次的结果当成当前结果。
      debug = null;
      observation = null;
      modelResult = null;
      stats = null;
      calibration = null;
      eventList.replaceChildren();
      summary.title = "";
    }
    schedule();
  });

  return {
    show(visible = true) {
      panel.hidden = !visible;
    },
    setCamera(state, message = "") {
      camera = state;
      cameraMessage = message;
      schedule();
    },
    updateDebug(snapshot) {
      // 关掉摄像头后仍可能有一条排队中的回调到达：此时一律不接收，
      // 否则会绕过上面的清空逻辑把旧帧写回面板。
      if (!snapshot || camera !== "on") return;
      debug = snapshot;
      schedule();
    },
    updateObservation(entry) {
      if (camera !== "on") return;
      observation = entry;
      observationAt = performance.now();
      // 训练侧分类器的结果（若有）单独留着显示；没有权重时永远收不到。
      if (entry.event === "model_result") modelResult = entry;
      appendEvent(entry);
      schedule();
    },
    updateStats(next) {
      if (camera !== "on") return;
      stats = next;
      schedule();
    },
    updateCalibration(result) {
      if (camera !== "on") return;
      calibration = result;
      schedule();
    },
    setError(message) {
      cameraMessage = message;
      schedule();
    },
  };
}
