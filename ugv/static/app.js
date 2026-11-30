"use strict";
const $ = (id) => document.getElementById(id);
const DRIVE_PERIOD_MS = 300;

let state = null;
let ws = null;
let holdTimer = null;
let heldBy = null; // ปุ่ม/คีย์ที่กำลังกดค้าง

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

// ---------- WebSocket (ต่อใหม่เองทุก 1 วินาที) ----------
function connectWs() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/ws`);
  ws.onopen = () => setDot("l-server", true);
  ws.onmessage = (ev) => {
    state = JSON.parse(ev.data);
    render(state);
  };
  ws.onclose = async () => {
    setDot("l-server", false);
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

function distClass(d) {
  if (d === null || d === undefined) return "gray";
  if (d >= 60) return "green";
  if (d >= 25) return "yellow";
  return "red";
}

const PHASES = {
  IDLE: "-", CRUISE: "เดินหน้า", SLOW: "ชะลอ", BACKUP: "ถอยหลบ", TURN: "หมุนหาทาง", HALT: "หยุดรอ",
};

function render(s) {
  $("sim-badge").hidden = !s.simulation;
  setDot("l-ugv", s.ugv.connected);
  setDot("l-sensor", s.sensor.connected);
  setDot("l-camera", s.camera.connected);
  $("no-cam").hidden = s.camera.connected;
  $("pir-alert").hidden = !s.sensor.pir;

  const d = s.sensor.distance_cm;
  const dist = $("dist");
  dist.textContent = d === null ? "ไม่ทราบ" : `${d.toFixed(0)} cm`;
  dist.className = "val " + distClass(d);
  $("dist-bar").style.width = d === null ? "0%" : Math.min(100, (d / 150) * 100) + "%";
  $("dist-bar").className = distClass(d);

  $("mode").textContent = s.estop ? "หยุดฉุกเฉิน" : s.mode === "auto" ? "ออโต้" : "มือ";
  $("mode").className = "val " + (s.estop ? "red" : s.mode === "auto" ? "accent" : "");
  $("auto-phase").textContent = s.auto.phase === "IDLE" ? "" : PHASES[s.auto.phase] || s.auto.phase;
  $("auto-reason").textContent = s.auto.reason;

  const v = s.vehicle || {};
  $("battery").textContent = v.battery_v != null ? `${v.battery_v.toFixed(2)} V` : "ไม่มีข้อมูล";
  $("rp").textContent =
    v.roll != null || v.pitch != null
      ? `${v.roll != null ? v.roll.toFixed(1) : "-"}° / ${v.pitch != null ? v.pitch.toFixed(1) : "-"}°`
      : "ไม่มีข้อมูล";

  const manual = s.mode === "manual" && !s.estop;
  document.querySelectorAll(".dir").forEach((b) => (b.disabled = !manual));
  $("btn-manual").classList.toggle("active", s.mode === "manual");
  $("btn-auto").classList.toggle("active", s.mode === "auto");
  $("btn-auto").disabled = s.estop;
  $("reset").hidden = !s.estop;
  if (!manual) stopHold();

  renderControls(s);
  if (typeof renderDevices === "function") renderDevices(s);
}

// ---------- ขับแบบกดค้าง ----------
function sendDrive(l, r, keepalive = false) {
  return api("/api/drive", { left: l, right: r }, { keepalive });
}

function startHold(source, l, r) {
  if (heldBy === source) return;
  stopHold();
  heldBy = source;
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
    if (isStop) return stopHold(), sendDrive(0, 0);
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
  await api("/api/estop");
});
$("reset").addEventListener("click", () => api("/api/estop/reset"));

// ---------- ความเร็ว / ไฟ / กล้อง / คำสั่ง JSON ----------
function renderControls(s) {
  document.querySelectorAll("#speed button").forEach((b) => b.classList.toggle("active", b.dataset.v === s.speed));
  $("io4").classList.toggle("active", s.lights.io4);
  $("io5").classList.toggle("active", s.lights.io5);
  $("steady").classList.toggle("active", s.gimbal.steady);
  if (document.activeElement !== $("pan")) { $("pan").value = s.gimbal.pan; $("pan-v").textContent = s.gimbal.pan; }
  if (document.activeElement !== $("tilt")) { $("tilt").value = s.gimbal.tilt; $("tilt-v").textContent = s.gimbal.tilt; }
  if (s.last_reply && document.activeElement !== $("raw"))
    $("raw-out").textContent = JSON.stringify(s.last_reply.reply ?? "ไม่มีคำตอบ");
}
async function ctl(path, body, okMsg) {
  const r = await api(path, body);
  if (r && r.ok) { if (okMsg) toast(okMsg); return true; }
  toast(!r ? "ติดต่อเซิร์ฟเวอร์ไม่ได้" : r.status === 409 ? "หยุดฉุกเฉินอยู่ ต้องรีเซ็ตก่อน" : "รถไม่ตอบสนอง");
  return false;
}
document.querySelectorAll("#speed button").forEach((b) => b.addEventListener("click", () => ctl("/api/speed", { level: b.dataset.v })));
$("io4").addEventListener("click", () => ctl("/api/lights", { io4: !state.lights.io4 }));
$("io5").addEventListener("click", () => ctl("/api/lights", { io5: !state.lights.io5 }));
$("lights-off").addEventListener("click", () => ctl("/api/lights", { io4: false, io5: false }));
$("steady").addEventListener("click", () => ctl("/api/steady", { on: !state.gimbal.steady }));
let gimbalTimer = null;
function sendGimbal() {
  clearTimeout(gimbalTimer);
  gimbalTimer = setTimeout(() => ctl("/api/gimbal", { pan: +$("pan").value, tilt: +$("tilt").value }), 150);
}
["pan", "tilt"].forEach((id) => $(id).addEventListener("input", () => { $(id + "-v").textContent = $(id).value; sendGimbal(); }));
$("cam-center").addEventListener("click", async () => {
  $("pan").value = 0; $("tilt").value = 0; $("pan-v").textContent = $("tilt-v").textContent = "0";
  ctl("/api/gimbal", { pan: 0, tilt: 0 });
});
async function sendRaw() {
  let cmd;
  try { cmd = JSON.parse($("raw").value); } catch (e) { return toast("JSON ไม่ถูกต้อง"); }
  if (typeof cmd !== "object" || cmd === null || Array.isArray(cmd)) return toast("ต้องเป็น {...}");
  const r = await api("/api/raw", { cmd });
  if (!r) return toast("ติดต่อเซิร์ฟเวอร์ไม่ได้");
  const j = await r.json().catch(() => ({}));
  $("raw-out").textContent = r.ok ? JSON.stringify(j.reply) : `ผิดพลาด ${r.status}: ${j.detail || ""}`;
}
$("raw-send").addEventListener("click", sendRaw);
$("raw").addEventListener("keydown", (e) => e.key === "Enter" && sendRaw());

// ---------- อุปกรณ์ (กรอก IP เอง / ค้นหา) ----------
let devFilled = false;
function renderDevices(s) {
  const box = $("devices");
  box.hidden = s.simulation;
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
});
$("dev-scan").addEventListener("click", async () => {
  const r = await api("/api/devices/scan");
  devFilled = false;
  toast(r && r.ok ? "เริ่มค้นหา..." : "ค้นหาไม่ได้");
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
function startVideo() {
  $("video").src = "/video.mjpg?t=" + Date.now();
}
(async () => {
  if (await needsLogin()) showLogin();
  else start();
})();
