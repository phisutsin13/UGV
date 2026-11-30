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
  t.classList.add("show");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => t.classList.remove("show"), 2500);
}

// ---------- WebSocket (ต่อใหม่เองทุก 1 วินาที) ----------
function connectWs() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/ws`);
  ws.onopen = () => setDot("l-server", true);
  ws.onmessage = (ev) => {
    state = JSON.parse(ev.data);
    setLink("ok");
    render(state);
  };
  ws.onclose = async () => {
    setDot("l-server", false);
    if (state) setLink("down"); // เคยต่อได้แล้วหลุด (ครั้งแรกยังเป็น "กำลังเชื่อมต่อ")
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

const LINK_TEXT = {
  wait: ["กำลังเชื่อมต่อ…", "รอการตอบกลับจากเซิร์ฟเวอร์ของรถ"],
  down: ["ขาดการเชื่อมต่อกับเซิร์ฟเวอร์", "รถหยุดเองแล้ว กำลังเชื่อมต่อใหม่…"],
};
function setLink(st) {
  if (document.body.dataset.link === st) return;
  document.body.dataset.link = st;
  if (LINK_TEXT[st]) {
    document.querySelector(".link-title").textContent = LINK_TEXT[st][0];
    document.querySelector(".link-sub").textContent = LINK_TEXT[st][1];
  }
}

// เปลี่ยนข้อความเฉพาะเมื่อค่าเปลี่ยน; animate=true ให้กระพริบเบาๆ บอกว่าค่าเปลี่ยน
function setText(el, text, animate = false) {
  if (el.textContent === text) return;
  el.textContent = text;
  if (animate) {
    el.classList.remove("tick");
    void el.offsetWidth;
    el.classList.add("tick");
  }
}

const RANGE_MAX_CM = 200; // สเกลแถบระยะ (ขีด 25 / 60 cm ตรงกับ distClass)

function distClass(d) {
  if (d === null || d === undefined) return "gray";
  if (d >= 60) return "green";
  if (d >= 25) return "yellow";
  return "red";
}

const PHASES = {
  IDLE: "พัก", CRUISE: "เดินหน้า", SLOW: "ชะลอ", BACKUP: "ถอยหลบ", TURN: "หมุนหาทาง", HALT: "หยุดรอ",
};

function render(s) {
  const body = document.body;
  body.dataset.mode = s.mode;
  body.toggleAttribute("data-estop", !!s.estop);
  $("sim-badge").hidden = !s.simulation;
  $("ugv-off").hidden = s.ugv.connected;
  setDot("l-ugv", s.ugv.connected);
  setDot("l-sensor", s.sensor.connected);
  setDot("l-camera", s.camera.connected);
  $("no-cam").hidden = s.camera.connected;
  $("pir-alert").hidden = !s.sensor.pir;

  const d = s.sensor.distance_cm;
  const known = d !== null && d !== undefined;
  setText($("dist"), known ? d.toFixed(0) : "ไม่ทราบ");
  $("dist-unit").hidden = !known;
  document.querySelector(".range").dataset.level = distClass(d);
  $("dist-bar").style.transform = `scaleX(${known ? Math.min(d, RANGE_MAX_CM) / RANGE_MAX_CM : 0})`;

  setText($("mode"), s.estop ? "หยุดฉุกเฉิน" : s.mode === "auto" ? "ออโต้" : "ขับเอง", true);
  setText($("auto-phase"), PHASES[s.auto.phase] || s.auto.phase, true);
  setText($("auto-reason"), s.auto.reason);

  const v = s.vehicle || {};
  const deg = (x) => (x != null ? `${x.toFixed(1).replace("-", "\u2212")}°` : "-");
  setText($("battery"), v.battery_v != null ? `${v.battery_v.toFixed(2)} V` : "ไม่มีข้อมูล");
  setText($("tilt"), v.roll != null || v.pitch != null ? `${deg(v.roll)} / ${deg(v.pitch)}` : "ไม่มีข้อมูล");
  $("battery").classList.toggle("empty", v.battery_v == null);
  $("tilt").classList.toggle("empty", v.roll == null && v.pitch == null);

  const manual = s.mode === "manual" && !s.estop;
  document.querySelectorAll(".dir").forEach((b) => (b.disabled = !manual));
  $("btn-manual").classList.toggle("active", s.mode === "manual");
  $("btn-auto").classList.toggle("active", s.mode === "auto");
  $("btn-auto").disabled = s.estop;
  $("reset").hidden = !s.estop;
  if (!manual) stopHold();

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
