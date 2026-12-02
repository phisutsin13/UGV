"use strict";
const $ = (id) => document.getElementById(id);
const DRIVE_PERIOD_MS = 300;
// แบต UGV09 = Li-ion 3S (ประมาณ 9.6 V หมด – 12.6 V เต็ม) ใช้แค่แสดงขีดแบต
const BATT_MIN_V = 9.6;
const BATT_MAX_V = 12.6;

let state = null;
let prev = null; // state ก่อนหน้า ใช้จับการเปลี่ยนแปลงเพื่อลง log
let ws = null;
let holdTimer = null;
let heldBy = null; // ปุ่ม/คีย์ที่กำลังกดค้าง
let streamStart = null;

// ---------- เครือข่าย ----------
function setLatency(t0) {
  $("latency").textContent = Math.round(performance.now() - t0);
}
async function api(path, body, opts = {}) {
  const t0 = performance.now();
  try {
    const r = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body ?? {}),
      keepalive: opts.keepalive || false,
    });
    setLatency(t0);
    if (r.status === 401 && typeof onUnauthorized === "function") onUnauthorized();
    return r;
  } catch (e) {
    return null;
  }
}

function toast(msg) {
  const t = $("toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (t.hidden = true), 2500);
}

// ---------- Log (เก็บในเบราว์เซอร์นี้) ----------
const LOG_MAX = 300;
const LOG_MINI = 30;
const LEVEL = { ok: "INFO", info: "INFO", warn: "WARN", bad: "ERROR", estop: "ESTOP" };
const logs = []; // ใหม่สุดอยู่หน้า
const p2 = (x) => String(x).padStart(2, "0");
function hhmmss(d = new Date()) {
  return `${p2(d.getHours())}:${p2(d.getMinutes())}:${p2(d.getSeconds())}`;
}
function ymd(d = new Date()) {
  return `${d.getFullYear()}-${p2(d.getMonth() + 1)}-${p2(d.getDate())}`;
}
function log(msg, level = "ok") {
  const d = new Date();
  logs.unshift({ t: `${ymd(d)} ${hhmmss(d)}`, msg, level });
  if (logs.length > LOG_MAX) logs.length = LOG_MAX;
  renderLogs();
}
function logItems(list) {
  if (!list.length) return '<li><span class="empty">-- ยังไม่มีเหตุการณ์ --</span></li>';
  return list
    .map((e) => `<li class="${e.level}"><time>${e.t}</time> <b class="lv">[${LEVEL[e.level] || "INFO"}]</b> <span></span></li>`)
    .join("");
}
function fillLog(el, list) {
  el.innerHTML = logItems(list);
  // ใส่ข้อความด้วย textContent กัน HTML แปลกปลอม
  el.querySelectorAll("li > span:not(.empty)").forEach((s, i) => (s.textContent = list[i].msg));
  el.scrollTop = el.scrollHeight; // แบบ terminal: บรรทัดล่าสุดอยู่ล่างสุด
}
function renderLogs() {
  fillLog($("log-mini"), logs.slice(0, LOG_MINI).reverse());
  if (!$("view-logs").hidden) fillLog($("log-full"), logs.slice().reverse());
}
$("log-clear").addEventListener("click", () => {
  logs.length = 0;
  renderLogs();
});

// ---------- WebSocket (ต่อใหม่เองทุก 1 วินาที) ----------
let wsWasOpen = false;
function connectWs() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/ws`);
  ws.onopen = () => {
    setServer(true);
    if (!wsWasOpen) log("connection established");
    wsWasOpen = true;
  };
  ws.onmessage = (ev) => {
    state = JSON.parse(ev.data);
    diffLog(prev, state);
    render(state);
    prev = state;
  };
  ws.onclose = async () => {
    if (wsWasOpen) log("connection lost — retrying", "bad");
    wsWasOpen = false;
    setServer(false);
    stopHold(); // หลุดระหว่างกดค้าง → หยุดทันที (ฝั่งรถหมดอายุเองใน ~1 วินาทีอยู่แล้ว)
    if (await needsLogin()) return showLogin();
    setTimeout(connectWs, 1000);
  };
  ws.onerror = () => ws.close();
}

// ---------- แสดงผล ----------
function setDot(id, on) {
  const el = $(id);
  el.classList.toggle("on", !!on);
  el.textContent = on ? el.dataset.on || "[ONLINE]" : el.dataset.off || "[OFFLINE]";
}
function setServer(on) {
  setDot("l-server", on);
  $("ws-text").textContent = on ? "ws ok" : "ws down";
  $("wifi-ico").classList.toggle("off", !on);
  if (!on) $("latency").textContent = "--";
}

const DIST_STOP = 25;
const DIST_SLOW = 60;
function distClass(d) {
  if (d === null || d === undefined) return "gray";
  if (d >= DIST_SLOW) return "green";
  if (d >= DIST_STOP) return "yellow";
  return "red";
}
function blocks(frac, n) {
  const k = Math.round(Math.max(0, Math.min(1, frac)) * n);
  return "■".repeat(k) + "□".repeat(n - k);
}

const PHASES = {
  IDLE: "-", CRUISE: "เดินหน้า", SLOW: "ชะลอ", BACKUP: "ถอยหลบ", TURN: "หมุนหาทาง", HALT: "หยุดรอ",
};

function fmtDeg(v) {
  return v != null ? `${v.toFixed(1)}°` : "--";
}

function setPill(cls, text) {
  const p = $("sensor-pill");
  p.className = "st " + (cls || "ok");
  p.textContent = `[${text}]`;
}

function setMotor(id, v) {
  v = Math.max(-1, Math.min(1, v || 0));
  const n = Math.round(Math.abs(v) * 5);
  const neg = "·".repeat(5 - (v < 0 ? n : 0)) + "■".repeat(v < 0 ? n : 0);
  const pos = "■".repeat(v > 0 ? n : 0) + "·".repeat(5 - (v > 0 ? n : 0));
  $(id).textContent = `[${neg}|${pos}] ${v >= 0 ? "+" : "-"}${Math.abs(v).toFixed(2)}`;
}

function render(s) {
  $("sim-badge").hidden = !s.simulation;
  setDot("l-ugv", s.ugv.connected);
  setDot("l-sensor", s.sensor.connected);
  setDot("l-camera", s.camera.connected);
  setDot("l-pir", s.sensor.pir);
  $("ugv-name").textContent = s.simulation ? "(sim)" : s.ugv.ip ? `(${s.ugv.ip})` : "";

  $("no-cam").hidden = s.camera.connected;
  $("pir-alert").hidden = !s.sensor.pir;
  $("rec-time").parentElement.classList.toggle("off", !s.camera.connected);
  if (!s.camera.connected) streamStart = null;
  else if (streamStart === null) streamStart = Date.now();

  // ระยะ
  const d = s.sensor.distance_cm;
  const dc = distClass(d);
  $("dist").textContent = d === null ? "n/a" : `${d.toFixed(0)} cm`;
  $("dist-box").className = "dist " + dc;
  $("dist-bar").textContent = blocks(d === null ? 0 : d / 200, 12);

  // ค่ารถ
  const v = s.vehicle || {};
  const bv = v.battery_v;
  const batt = $("batt-ico");
  if (bv != null) {
    const pct = Math.max(0, Math.min(1, (bv - BATT_MIN_V) / (BATT_MAX_V - BATT_MIN_V)));
    const lvl = pct < 0.15 ? "bad" : pct < 0.35 ? "warn" : "";
    $("battery").textContent = `${bv.toFixed(2)} V  ${blocks(pct, 8)} ${Math.round(pct * 100)}%`;
    $("battery").className = lvl;
    $("batt-fill").style.width = Math.max(pct * 100, 6) + "%";
    batt.className = "batt " + lvl;
  } else {
    $("battery").textContent = "n/a";
    $("battery").className = "gray";
    $("batt-fill").style.width = "0";
    batt.className = "batt gray";
  }
  $("roll").textContent = fmtDeg(v.roll);
  $("pitch").textContent = fmtDeg(v.pitch);
  $("mode-text").textContent = s.estop ? "E-STOP" : s.mode.toUpperCase();
  $("mode-text").className = s.estop ? "estop" : "";

  // สถานะรวม
  if (s.estop) setPill("bad", "E-STOP");
  else if (!s.sensor.connected) setPill("gray", "NO SENSOR");
  else if (s.sensor.pir || dc === "red") setPill("bad", "ALERT");
  else if (dc === "yellow" || dc === "gray") setPill("warn", "CAUTION");
  else setPill("ok", "NORMAL");

  // ออโต้
  const auto = s.mode === "auto" && !s.estop;
  $("auto-chip").hidden = !auto;
  $("auto-phase").textContent = PHASES[s.auto.phase] || s.auto.phase;
  $("auto-reason").textContent = s.auto.reason;

  setMotor("m-left", s.ugv.left);
  setMotor("m-right", s.ugv.right);

  const manual = s.mode === "manual" && !s.estop;
  document.querySelectorAll(".dir").forEach((b) => (b.disabled = !manual));
  $("btn-manual").classList.toggle("active", s.mode === "manual");
  $("btn-auto").classList.toggle("active", s.mode === "auto");
  $("btn-auto").disabled = s.estop;
  $("reset").disabled = !s.estop;
  $("estop").classList.toggle("latched", s.estop);
  $("estop").lastElementChild.textContent = s.estop ? "[ !! E-STOP ACTIVE — กด RESET !! ]" : "[ !! EMERGENCY STOP !! ]";
  if (!manual) stopHold();

  if (typeof renderDevices === "function") renderDevices(s);
}

function diffLog(a, b) {
  if (!a) {
    log(`mode=${b.mode}`);
    if (b.simulation) log("simulation mode", "warn");
    if (b.estop) log("emergency stop active", "estop");
    return;
  }
  if (a.mode !== b.mode) log(`mode=${b.mode}`);
  if (!a.estop && b.estop) log("emergency stop triggered", "estop");
  if (a.estop && !b.estop) log("emergency stop reset", "warn");
  if (a.ugv.connected !== b.ugv.connected) log(b.ugv.connected ? "ugv connected" : "ugv disconnected", b.ugv.connected ? "ok" : "bad");
  if (a.sensor.connected !== b.sensor.connected) log(b.sensor.connected ? "sensor connected" : "sensor disconnected", b.sensor.connected ? "ok" : "bad");
  if (a.camera.connected !== b.camera.connected) log(b.camera.connected ? "camera online" : "camera offline", b.camera.connected ? "info" : "bad");
  if (!a.sensor.pir && b.sensor.pir) log("motion detected (pir)", "bad");
  const d = b.sensor.distance_cm;
  if (distClass(a.sensor.distance_cm) !== "red" && distClass(d) === "red") log(`obstacle ${d.toFixed(0)} cm ahead`, "warn");
  if (b.mode === "auto" && a.auto.phase !== b.auto.phase && b.auto.phase !== "IDLE")
    log(`auto: ${PHASES[b.auto.phase] || b.auto.phase}${b.auto.reason ? " — " + b.auto.reason : ""}`, "info");
  if (a.devices.scanning && !b.devices.scanning) log("device scan finished", "info");
}

// ---------- นาฬิกา / REC / เต็มจอ ----------
function tick() {
  const n = new Date();
  $("clock-time").textContent = `${p2(n.getHours())}:${p2(n.getMinutes())}`;
  $("clock-date").textContent = ymd(n);
  const sec = streamStart ? Math.floor((Date.now() - streamStart) / 1000) : 0;
  $("rec-time").textContent = `${p2(Math.floor(sec / 3600))}:${p2(Math.floor(sec / 60) % 60)}:${p2(sec % 60)}`;
}
// วัด latency เป็นระยะ (GET เบาๆ)
setInterval(async () => {
  if (!ws || ws.readyState !== WebSocket.OPEN) return;
  const t0 = performance.now();
  try {
    await fetch("/api/auth", { cache: "no-store" });
    setLatency(t0);
  } catch (e) {}
}, 3000);
setInterval(tick, 1000);
tick();

function toggleFull(el) {
  if (document.fullscreenElement) return document.exitFullscreen();
  (el.requestFullscreen || el.webkitRequestFullscreen)?.call(el);
}
$("btn-fullscreen").addEventListener("click", () => toggleFull(document.documentElement));
$("btn-video-full").addEventListener("click", () => toggleFull($("video-card")));
document.addEventListener("fullscreenchange", () =>
  $("video-card").classList.toggle("contain", document.fullscreenElement === $("video-card"))
);

// ---------- เมนูด้านข้าง ----------
function showView() {
  const v = (location.hash || "#live").slice(1);
  const page = v === "logs" || v === "settings" ? v : "dash";
  $("view-dash").hidden = page !== "dash";
  $("view-logs").hidden = page !== "logs";
  $("view-settings").hidden = page !== "settings";
  $("btn-settings").classList.toggle("on", page === "settings");
  $("btn-logs").classList.toggle("on", page === "logs");
  if (page === "logs") renderLogs();
  window.scrollTo({ top: 0 });
}
window.addEventListener("hashchange", showView);
showView();

// ---------- ขับแบบกดค้าง ----------
function sendDrive(l, r, keepalive = false) {
  return api("/api/drive", { left: l, right: r }, { keepalive });
}

function startHold(source, l, r) {
  if (heldBy === source) return;
  stopHold();
  heldBy = source;
  log(`drive left=${l.toFixed(1)} right=${r.toFixed(1)}`);
  sendDrive(l, r);
  holdTimer = setInterval(() => sendDrive(l, r), DRIVE_PERIOD_MS);
}

function stopHold() {
  if (holdTimer === null && heldBy === null) return;
  clearInterval(holdTimer);
  holdTimer = null;
  heldBy = null;
  document.querySelectorAll(".dir.pressed").forEach((b) => b.classList.remove("pressed"));
  sendDrive(0, 0, true); // ปล่อย → หยุดทันที
}

document.querySelectorAll(".dir").forEach((btn) => {
  const l = parseFloat(btn.dataset.l);
  const r = parseFloat(btn.dataset.r);
  const isStop = l === 0 && r === 0;
  btn.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    if (btn.disabled) return;
    if (isStop) {
      stopHold();
      sendDrive(0, 0);
      log("drive stop");
      return;
    }
    btn.classList.add("pressed");
    startHold(btn, l, r);
  });
  ["pointerup", "pointercancel", "pointerleave"].forEach((ev) => btn.addEventListener(ev, () => heldBy === btn && stopHold()));
  btn.addEventListener("contextmenu", (e) => e.preventDefault());
});

window.addEventListener("blur", stopHold);
document.addEventListener("visibilitychange", () => document.hidden && stopHold());
window.addEventListener("pagehide", stopHold);

const KEYS = {
  w: [1, 1], arrowup: [1, 1], s: [-1, -1], arrowdown: [-1, -1],
  a: [-0.7, 0.7], arrowleft: [-0.7, 0.7], d: [0.7, -0.7], arrowright: [0.7, -0.7],
};
const KEY_BTN = { w: "up", arrowup: "up", s: "down", arrowdown: "down", a: "left", arrowleft: "left", d: "right", arrowright: "right" };
document.addEventListener("keydown", (e) => {
  const nav = { F2: "#logs", F3: "#settings", Escape: "#live" }[e.key];
  if (nav) {
    e.preventDefault();
    location.hash = nav;
    return;
  }
  if (e.target instanceof HTMLInputElement) return;
  const k = e.key.toLowerCase();
  if (k === " ") {
    e.preventDefault();
    stopHold();
    sendDrive(0, 0);
    return;
  }
  if (e.repeat || !KEYS[k] || !state || state.mode !== "manual" || state.estop) return;
  e.preventDefault();
  startHold("key:" + k, ...KEYS[k]);
  document.querySelector(".dpad .dir." + KEY_BTN[k])?.classList.add("pressed");
});
document.addEventListener("keyup", (e) => {
  const k = e.key.toLowerCase();
  if (heldBy === "key:" + k) stopHold();
});

// ---------- โหมด / หยุดฉุกเฉิน ----------
document.querySelectorAll(".mode").forEach((b) =>
  b.addEventListener("click", async () => {
    const r = await api("/api/mode", { mode: b.dataset.mode });
    if (r && r.status === 409) toast("หยุดฉุกเฉินอยู่ ต้องกดรีเซ็ตก่อน");
    else if (!r) toast("ติดต่อเซิร์ฟเวอร์ไม่ได้");
  })
);
$("estop").addEventListener("click", async () => {
  stopHold();
  const r = await api("/api/estop");
  if (!r) toast("ติดต่อเซิร์ฟเวอร์ไม่ได้!");
});
$("reset").addEventListener("click", () => api("/api/estop/reset"));

// ---------- อุปกรณ์ (กรอก IP เอง / ค้นหา) ----------
let devFilled = false;
function renderDevices(s) {
  $("dev-sim").hidden = !s.simulation;
  $("dev-form").hidden = s.simulation;
  $("dev-status").hidden = s.simulation;
  if (s.simulation) return;
  const d = s.devices;
  const mode = (on) => (on ? "ค้นหาเอง" : "ตั้งค่าไว้");
  $("dev-status").textContent = d.scanning
    ? "กำลังค้นหาอุปกรณ์..."
    : `รถ: ${d.ugv_ip || "ยังไม่พบ"} (${mode(d.auto.ugv)}) · เซ็นเซอร์: ${d.sensor_url || "ยังไม่พบ"} (${mode(d.auto.sensor)})`;
  $("dev-scan").disabled = d.scanning;
  if (!devFilled && document.activeElement !== $("dev-ugv") && document.activeElement !== $("dev-sensor")) {
    $("dev-ugv").value = d.ugv_ip || "";
    $("dev-sensor").value = d.sensor_url || "";
    devFilled = true;
  }
}
$("dev-save").addEventListener("click", async () => {
  const r = await api("/api/devices", { ugv_ip: $("dev-ugv").value, sensor_url: $("dev-sensor").value });
  toast(r && r.ok ? "บันทึกแล้ว" : r && r.status === 422 ? "รูปแบบ IP ไม่ถูกต้อง" : "บันทึกไม่สำเร็จ");
  if (r && r.ok) log("device ips saved", "info");
});
$("dev-scan").addEventListener("click", async () => {
  const r = await api("/api/devices/scan");
  devFilled = false;
  toast(r && r.ok ? "เริ่มค้นหา..." : "ค้นหาไม่ได้");
  if (r && r.ok) log("scanning for devices", "info");
});

// ---------- รหัสผ่าน ----------
async function needsLogin() {
  try {
    const a = await (await fetch("/api/auth")).json();
    return a.required && !a.authenticated;
  } catch (e) {
    return false; // เซิร์ฟเวอร์ไม่ตอบ ไม่ใช่ปัญหารหัสผ่าน ให้ลองต่อใหม่
  }
}
function showLogin() {
  stopHold();
  $("login").hidden = false;
  $("login-pw").focus();
}
function onUnauthorized() {
  showLogin();
}
$("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const r = await api("/api/login", { password: $("login-pw").value });
  const err = $("login-err");
  if (r && r.ok) {
    $("login").hidden = true;
    $("login-pw").value = "";
    err.hidden = true;
    start();
  } else {
    err.textContent = r && r.status === 429 ? "ลองผิดหลายครั้ง รอสักครู่แล้วลองใหม่" : "รหัสผ่านไม่ถูกต้อง";
    err.hidden = false;
  }
});

// ---------- เริ่มต้น ----------
function start() {
  startVideo();
  if (!ws || ws.readyState > WebSocket.OPEN) connectWs();
}
let videoLogged = false;
function startVideo() {
  const v = $("video");
  v.onload = () => {
    if (!videoLogged) log("video stream started", "info");
    videoLogged = true;
  };
  v.src = "/video.mjpg?t=" + Date.now();
}
renderLogs();
(async () => {
  if (await needsLogin()) showLogin();
  else start();
})();
