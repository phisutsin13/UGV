// ESP32 ตัวที่สอง (แยกจากรถ) อ่าน HC-SR04 + PIR แล้วเปิด HTTP ให้โปรแกรมบนคอมดึงค่า
//   GET http://<IP>/sensors  ->  {"distance_cm": 42.5, "pir": 1}   (ระยะวัดไม่ได้ = null)
// ใช้ไลบรารีมาตรฐานของ ESP32 core เท่านั้น ไม่ต้องติดตั้งเพิ่ม
//
// สายต่อ:  HC-SR04 TRIG -> GPIO5 | ECHO -> ตัวแบ่งแรงดัน 1k/2k -> GPIO18 (ECHO เป็น 5V ห้ามต่อตรง!)
//          PIR OUT -> GPIO19 | VCC ของ HC-SR04/PIR -> 5V | GND ร่วมกันทั้งหมด
#include <WiFi.h>
#include <WebServer.h>
#include <ESPmDNS.h>

// ====== แก้ 2 บรรทัดนี้ให้ตรงกับฮอตสปอต/WiFi ของคุณ (ห้ามอัปโหลดขึ้น GitHub พร้อมรหัสจริง) ======
const char* WIFI_SSID = "YOUR_HOTSPOT_NAME";
const char* WIFI_PASS = "YOUR_HOTSPOT_PASSWORD";
// ===============================================================================================

const int PIN_TRIG = 5;
const int PIN_ECHO = 18;
const int PIN_PIR  = 19;
const char* MDNS_NAME = "ugv-sensor";          // โปรแกรมค้นหาเจอที่ http://ugv-sensor.local

const unsigned long MEASURE_PERIOD_MS = 60;
const unsigned long ECHO_TIMEOUT_US   = 25000; // ~4.3 เมตร
const float MIN_CM = 2.0, MAX_CM = 400.0;
const int N = 3;

WebServer server(80);
float samples[N];              // NAN = วัดไม่ได้
int sampleIdx = 0;
float distanceCm = NAN;        // ค่ากลาง (median) ของ 3 ค่าล่าสุด
unsigned long lastMeasure = 0, lastWifiTry = 0;

float measureOnce() {
  digitalWrite(PIN_TRIG, LOW);  delayMicroseconds(2);
  digitalWrite(PIN_TRIG, HIGH); delayMicroseconds(10);
  digitalWrite(PIN_TRIG, LOW);
  unsigned long us = pulseIn(PIN_ECHO, HIGH, ECHO_TIMEOUT_US);
  if (us == 0) return NAN;
  float cm = us * 0.0343f / 2.0f;
  if (cm < MIN_CM || cm > MAX_CM) return NAN;
  return cm;
}

float medianOfValid() {
  float v[N]; int n = 0;
  for (int i = 0; i < N; i++) if (!isnan(samples[i])) v[n++] = samples[i];
  if (n < 2) return NAN;                         // ค่าเชื่อถือได้ไม่พอ -> "ไม่ทราบ"
  for (int i = 0; i < n - 1; i++)                // เรียงน้อยไปมาก
    for (int j = i + 1; j < n; j++) if (v[j] < v[i]) { float t = v[i]; v[i] = v[j]; v[j] = t; }
  return (n == 2) ? (v[0] + v[1]) / 2.0f : v[1];
}

void handleSensors() {
  String body = "{\"distance_cm\":";
  body += isnan(distanceCm) ? String("null") : String(distanceCm, 1);
  body += ",\"pir\":";
  body += digitalRead(PIN_PIR) ? "1" : "0";
  body += "}";
  server.sendHeader("Access-Control-Allow-Origin", "*");
  server.send(200, "application/json", body);
}

void connectWifi() {
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  Serial.print("กำลังเชื่อมต่อ WiFi");
  unsigned long t0 = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t0 < 20000) { delay(300); Serial.print("."); }
  if (WiFi.status() == WL_CONNECTED) {
    Serial.print("\nIP: "); Serial.println(WiFi.localIP());
    if (MDNS.begin(MDNS_NAME)) MDNS.addService("http", "tcp", 80);
  } else {
    Serial.println("\nเชื่อมต่อไม่ได้ จะลองใหม่เรื่อยๆ");
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_TRIG, OUTPUT);
  pinMode(PIN_ECHO, INPUT);
  pinMode(PIN_PIR, INPUT);
  for (int i = 0; i < N; i++) samples[i] = NAN;
  connectWifi();
  server.on("/sensors", HTTP_GET, handleSensors);
  server.begin();
}

void loop() {
  server.handleClient();
  unsigned long now = millis();
  if (now - lastMeasure >= MEASURE_PERIOD_MS) {
    lastMeasure = now;
    samples[sampleIdx] = measureOnce();
    sampleIdx = (sampleIdx + 1) % N;
    distanceCm = medianOfValid();
  }
  if (WiFi.status() != WL_CONNECTED && now - lastWifiTry > 5000) {  // WiFi หลุด -> ต่อใหม่
    lastWifiTry = now;
    WiFi.disconnect();
    WiFi.begin(WIFI_SSID, WIFI_PASS);
  }
}
