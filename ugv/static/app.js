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
async function api(path, body, opts = {}) {
  try {
    const r = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body ?? {}),
      keepalive: opts.keepalive || false,
    });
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
const LOG_MINI = 6;
const logs = [];
function hhmmss(d = new Date()) {
  return d.toLocaleTimeString("en-GB", { hour12: false });
}
function log(msg, level = "ok") {
  logs.unshift({ t: hhmmss(), msg, level });
  if (logs.length > LOG_MAX) logs.length = LOG_MAX;
  renderLogs();
}
function logItems(list) {
  if (!list.length) return '<li><span class="empty">ยังไม่มีเหตุการณ์</span></li>';
  return list
    .map((e) => `<li><i class="${e.level}"></i><time>${e.t}</time><span></span></li>`)
    .join("");
}
function fillLog(el, list) {
  el.innerHTML = logItems(list);
  // ใส่ข้อความด้วย textContent กัน HTML แปลกปลอม
  el.querySelectorAll("li > span:not(.empty)").forEach((s, i) => (s.textContent = list[i].msg));
}
function renderLogs() {
  fillLog($("log-mini"), logs.slice(0, LOG_MINI));
  if (!$("view-logs").hidden) fillLog($("log-full"), logs);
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
    if (!wsWasOpen) log("Connection established");
    wsWasOpen = true;
  };
  ws.onmessage = (ev) => {
    state = JSON.parse(ev.data);
    diffLog(prev, state);
    render(state);
    prev = state;
  };
  ws.onclose = async () => {
    if (wsWasOpen) log("Connection lost — retrying", "bad");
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
  $(id).classList.toggle("on", !!on);
}
function setServer(on) {
  setDot("l-server", on);
  $("online-text").textContent = on ? "Online" : "Offline";
  $("wifi-ico").classList.toggle("off", !on);
}

function distClass(d) {
  if (d === null || d === undefined) return "gray";
  if (d >= 60) return "green";
  if (d >= 25) return "yellow";
  return "red";
}

const PHASES = {
  IDLE: "-", CRUISE: "เดินหน้า", SLOW: "ชะลอ", BACKUP: "ถอยหลบ", TURN: "หมุนหาทาง", HALT: "หยุดรอ",
};

function fmtDeg(v) {
  return v != null ? `${v.toFixed(1)}°` : "--";
}

function setPill(cls, text) {
  const p = $("sensor-pill");
  p.className = "status-pill " + cls;
  p.lastElementChild.textContent = text;
}

function setMotor(id, v) {
  const el = $(id);
  const pct = Math.min(Math.abs(v || 0), 1) * 50;
  el.style.width = pct + "%";
  el.style.left = v < 0 ? 50 - pct + "%" : "50%";
  el.classList.toggle("neg", v < 0);
}

function render(s) {
  $("sim-badge").hidden = !s.simulation;
  setDot("l-ugv", s.ugv.connected);
  setDot("l-ugv2", s.ugv.connected);
  setDot("l-sensor", s.sensor.connected);
  setDot("l-camera", s.camera.connected);
  setDot("l-pir", s.sensor.pir);
  $("ugv-conn-text").textContent = s.ugv.connected ? "Connected" : "Disconnected";
  $("ugv-name").textContent = s.simulation ? "UGV-SIM" : s.ugv.ip || "UGV-01";

  $("no-cam").hidden = s.camera.connected;
  $("pir-alert").hidden = !s.sensor.pir;
  $("rec-time").parentElement.classList.toggle("off", !s.camera.connected);
  if (!s.camera.connected) streamStart = null;
  else if (streamStart === null) streamStart = Date.now();

  // ระยะ
  const d = s.sensor.distance_cm;
  const dc = distClass(d);
  const dist = $("dist");
  if (d === null) dist.textContent = "ไม่ทราบ";
  else dist.innerHTML = `${d.toFixed(0)}<small>cm</small>`;
  dist.className = "val " + dc;
  const bar = $("dist-bar");
  bar.style.width = d === null ? "0%" : Math.min(d / 200, 1) * 100 + "%";
  bar.style.background = { green: "var(--ok)", yellow: "var(--warn)", red: "var(--bad)", gray: "var(--gray)" }[dc];

  // ค่ารถ
  const v = s.vehicle || {};
  const bv = v.battery_v;
  const batt = $("batt-ico");
  if (bv != null) {
    $("battery").innerHTML = `${bv.toFixed(2)}<small>V</small>`;
    const pct = Math.max(0, Math.min(1, (bv - BATT_MIN_V) / (BATT_MAX_V - BATT_MIN_V)));
    $("batt-fill").style.height = Math.max(pct * 100, 6) + "%";
    batt.className = "batt" + (pct < 0.15 ? " bad" : pct < 0.35 ? " warn" : "");
  } else {
    $("battery").textContent = "ไม่มีข้อมูล";
    $("battery").className = "val gray";
    $("batt-fill").style.height = "0";
    batt.className = "batt gray";
  }
  if (bv != null) $("battery").className = "val";
  $("roll").textContent = fmtDeg(v.roll);
  $("pitch").textContent = fmtDeg(v.pitch);
  $("roll").className = "val" + (v.roll == null ? " gray" : "");
  $("pitch").className = "val" + (v.pitch == null ? " gray" : "");

  // สถานะรวม
  if (s.estop) setPill("bad", "E-Stop");
  else if (!s.sensor.connected) setPill("gray", "No Sensor");
  else if (s.sensor.pir || dc === "red") setPill("bad", "Alert");
  else if (dc === "yellow" || dc === "gray") setPill("warn", "Caution");
  else setPill("", "Normal");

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
  $("estop").lastElementChild.textContent = s.estop ? "E-Stop Active" : "Emergency Stop";
  if (!manual) stopHold();

  if (typeof renderDevices === "function") renderDevices(s);
}

function diffLog(a, b) {
  if (!a) {
    log(`Mode: ${b.mode === "auto" ? "Auto" : "Manual"}`);
    if (b.simulation) log("Simulation mode", "warn");
    if (b.estop) log("Emergency stop active", "bad");
    return;
  }
  if (a.mode !== b.mode) log(`Mode: ${b.mode === "auto" ? "Auto" : "Manual"}`);
  if (!a.estop && b.estop) log("EMERGENCY STOP", "bad");
  if (a.estop && !b.estop) log("Emergency stop reset", "warn");
  if (a.ugv.connected !== b.ugv.connected) log(b.ugv.connected ? "Vehicle connected" : "Vehicle disconnected", b.ugv.connected ? "ok" : "bad");
  if (a.sensor.connected !== b.sensor.connected) log(b.sensor.connected ? "Sensor connected" : "Sensor disconnected", b.sensor.connected ? "ok" : "bad");
  if (a.camera.connected !== b.camera.connected) log(b.camera.connected ? "Camera online" : "Camera offline", b.camera.connected ? "info" : "bad");
  if (!a.sensor.pir && b.sensor.pir) log("Motion detected (PIR)", "bad");
  if (b.mode === "auto" && a.auto.phase !== b.auto.phase && b.auto.phase !== "IDLE")
    log(`Auto: ${PHASES[b.auto.phase] || b.auto.phase}${b.auto.reason ? " — " + b.auto.reason : ""}`, "info");
  if (a.devices.scanning && !b.devices.scanning) log("Device scan finished", "info");
}

// ---------- นาฬิกา / REC / เต็มจอ ----------
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
function tick() {
  const n = new Date();
  $("clock-time").textContent = hhmmss(n);
  $("clock-date").textContent = `${n.getDate()} ${MONTHS[n.getMonth()]} ${n.getFullYear() + 543}`;
  const sec = streamStart ? Math.floor((Date.now() - streamStart) / 1000) : 0;
  const p = (x) => String(x).padStart(2, "0");
  $("rec-time").textContent = `${p(Math.floor(sec / 3600))}:${p(Math.floor(sec / 60) % 60)}:${p(sec % 60)}`;
}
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
  document.querySelectorAll(".nav a").forEach((a) => a.classList.toggle("active", a.dataset.view === (v || "live")));
  if (page === "logs") renderLogs();
  const target = { control: "card-control", status: "card-status", live: "video-card" }[v];
  if (target) {
    const el = $(target);
    if (v !== "live") el.scrollIntoView({ behavior: "smooth", block: "center" });
    else window.scrollTo({ top: 0, behavior: "smooth" });
    el.classList.remove("flash");
    void el.offsetWidth;
    el.classList.add("flash");
  }
}
window.addEventListener("hashchange", showView);
showView();

// ---------- ขับแบบกดค้าง ----------
function sendDrive(l, r, keepalive = false) {
  return api("/api/drive", { left: l, right: r }, { keepalive });
}

function cmdName(l, r) {
  if (l > 0 && r > 0) return "Forward";
  if (l < 0 && r < 0) return "Backward";
  if (l < r) return "Turn Left";
  return "Turn Right";
}

function startHold(source, l, r) {
  if (heldBy === source) return;
  stopHold();
  heldBy = source;
  log(`Command: ${cmdName(l, r)}`, "warn");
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
      log("Command: Stop", "warn");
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
  if (r && r.ok) log("Device IPs saved", "info");
});
$("dev-scan").addEventListener("click", async () => {
  const r = await api("/api/devices/scan");
  devFilled = false;
  toast(r && r.ok ? "เริ่มค้นหา..." : "ค้นหาไม่ได้");
  if (r && r.ok) log("Scanning for devices", "info");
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
    if (!videoLogged) log("Start streaming video", "info");
    videoLogged = true;
  };
  v.src = "/video.mjpg?t=" + Date.now();
}
renderLogs();
(async () => {
  if (await needsLogin()) showLogin();
  else start();
})();
