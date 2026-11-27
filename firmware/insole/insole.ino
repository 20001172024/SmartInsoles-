// ============================================================
// Smart Insole firmware (ESP32)
//
// Reads 4 FSR pressure sensors, converts each to force (N) and
// streams the readings to the relay server over Socket.IO
// (Engine.IO v4 over a raw WebSocket). The same sketch runs on
// both insoles; set DEVICE_ID in config.h to "left" or "right".
//
// The dashboard can change the sampling rate at runtime
// (1-40 Hz) via the "update_rate" event.
//
// Libraries: ArduinoJson (v6), WebSockets by Markus Sattler
// ============================================================
#include <WiFi.h>
#include <ArduinoJson.h>
#include <WebSocketsClient.h>
#include <esp_wifi.h>
#include <esp_system.h>

#include "config.h"   // copy config.example.h -> config.h

// --- FSR pins (ADC1 only - ADC2 is unavailable while Wi-Fi is on) ---
#define FSR1_PIN 34   // toe
#define FSR2_PIN 35   // mid-foot inner
#define FSR3_PIN 32   // mid-foot outer
#define FSR4_PIN 33   // heel

// --- Voltage divider + FSR calibration ---
const float VCC             = 3.3f;
const float R_FIXED_OHMS    = 10000.0f;   // fixed divider resistor
const float CAL_A           = 3454.26f;   // weight(kg) = A * R^B
const float CAL_B           = -1.01f;
const float GRAVITY         = 9.81f;

const int   MAX_RATE_HZ     = 40;
unsigned long samplingIntervalMs = 1000 / MAX_RATE_HZ;   // 40 Hz default

const unsigned long WIFI_CHECK_INTERVAL_MS = 5000;

WebSocketsClient webSocket;
unsigned long previousSampleMs = 0;
unsigned long lastWifiCheckMs  = 0;
bool socketIOConnected         = false;

void webSocketEvent(WStype_t type, uint8_t* payload, size_t length);

// ============================================================
// Sensor conversion
// ============================================================
float readResistance(int pin) {
  int adc = analogRead(pin);
  if (adc < 10) return 0;                       // no load / noise floor
  float voltage = (adc / 4095.0f) * VCC;
  if (voltage < 0.05f) return 0;
  return (VCC - voltage) * R_FIXED_OHMS / voltage;
}

float resistanceToKg(float r) {
  if (r <= 0) return 0;
  return CAL_A * powf(r, CAL_B);
}

float readForceN(int pin) {
  return resistanceToKg(readResistance(pin)) * GRAVITY;
}

// Board uptime as HH:MM:SS:mmm
String getTimestamp() {
  unsigned long ms = millis();
  unsigned long s  = ms / 1000;
  char buf[16];
  snprintf(buf, sizeof(buf), "%02lu:%02lu:%02lu:%03lu",
           (s / 3600) % 24, (s / 60) % 60, s % 60, ms % 1000);
  return String(buf);
}

// ============================================================
// Networking
// ============================================================
void initWebSocket() {
  webSocket.begin(SERVER_HOST, SERVER_PORT,
                  "/socket.io/?EIO=4&transport=websocket");
  webSocket.onEvent(webSocketEvent);
  webSocket.setReconnectInterval(5000);
  webSocket.enableHeartbeat(15000, 3000, 2);
  Serial.println("[WS] WebSocket initialised");
}

bool waitForWiFi(unsigned long timeoutMs) {
  unsigned long start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < timeoutMs) {
    delay(500);
    Serial.print(".");
  }
  Serial.println();
  return WiFi.status() == WL_CONNECTED;
}

void connectWiFi() {
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  esp_wifi_set_ps(WIFI_PS_MIN_MODEM);
  WiFi.setTxPower(WIFI_POWER_11dBm);   // lower TX power = more stable on battery

  Serial.print("[WiFi] Connecting");
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  if (waitForWiFi(20000)) {
    Serial.printf("[WiFi] Connected  IP=%s  RSSI=%d dBm\n",
                  WiFi.localIP().toString().c_str(), WiFi.RSSI());
  } else {
    Serial.println("[WiFi] Failed - will retry in loop");
  }
}

// Reconnect Wi-Fi if it dropped, then re-create the WebSocket
// (the old socket is dead after a Wi-Fi reconnect).
void ensureWiFiConnected() {
  if (WiFi.status() == WL_CONNECTED) return;

  Serial.print("[WiFi] Lost connection, reconnecting");
  socketIOConnected = false;
  WiFi.disconnect(true);
  delay(2000);                          // avoid hammering a phone hotspot
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

  if (waitForWiFi(15000)) {
    Serial.printf("[WiFi] Reconnected  IP=%s\n", WiFi.localIP().toString().c_str());
    initWebSocket();
  } else {
    Serial.println("[WiFi] Reconnect failed, retrying in 5 s");
  }
}

// ============================================================
// Data
// ============================================================
void readAndSendData() {
  if (!webSocket.isConnected() || !socketIOConnected) return;

  float f1 = readForceN(FSR1_PIN);
  float f2 = readForceN(FSR2_PIN);
  float f3 = readForceN(FSR3_PIN);
  float f4 = readForceN(FSR4_PIN);

  StaticJsonDocument<256> doc;
  doc["id"]           = DEVICE_ID;
  doc["timestamp"]    = getTimestamp();
  doc["force1_N"]     = f1;
  doc["force2_N"]     = f2;
  doc["force3_N"]     = f3;
  doc["force4_N"]     = f4;
  doc["totalForce_N"] = f1 + f2 + f3 + f4;

  String json;
  serializeJson(doc, json);
  // "42" = Engine.IO message + Socket.IO EVENT
  String packet = "42[\"sensor_data\"," + json + "]";
  webSocket.sendTXT(packet);
}

void sendRegister() {
  StaticJsonDocument<96> doc;
  doc["type"] = "esp32";
  doc["id"]   = DEVICE_ID;
  String json;
  serializeJson(doc, json);
  String packet = "42[\"register\"," + json + "]";
  webSocket.sendTXT(packet);
}

void handleEvent(const uint8_t* payload) {
  StaticJsonDocument<256> doc;
  if (deserializeJson(doc, (const char*)payload)) return;

  const char* eventName = doc[0];
  if (eventName && strcmp(eventName, "update_rate") == 0) {
    int rate = doc[1]["rate"] | 0;
    if (rate > 0 && rate <= MAX_RATE_HZ) {
      samplingIntervalMs = 1000 / rate;
      Serial.printf("[CMD] Sampling rate -> %d Hz\n", rate);
    }
  }
}

void webSocketEvent(WStype_t type, uint8_t* payload, size_t length) {
  switch (type) {
    case WStype_DISCONNECTED:
      Serial.println("[WS] Disconnected");
      socketIOConnected = false;
      break;

    case WStype_CONNECTED:
      Serial.println("[WS] Connected, joining namespace");
      webSocket.sendTXT("40");                       // Socket.IO CONNECT
      break;

    case WStype_TEXT:
      if (length == 1 && payload[0] == '2') {        // Engine.IO ping
        webSocket.sendTXT("3");                      // pong
      } else if (length >= 2 && payload[0] == '4' && payload[1] == '0') {
        Serial.println("[SIO] Namespace connected");
        socketIOConnected = true;
        sendRegister();
      } else if (length > 2 && payload[0] == '4' && payload[1] == '2') {
        handleEvent(payload + 2);                    // server -> device event
      }
      break;

    case WStype_ERROR:
      Serial.printf("[WS] Error: %.*s\n", (int)length, (const char*)payload);
      break;

    default:
      break;
  }
}

// ============================================================
void setup() {
  Serial.begin(115200);
  delay(500);

  if (esp_reset_reason() == ESP_RST_BROWNOUT) {
    Serial.println("WARNING: brownout reset - battery voltage too low "
                   "(a 100uF cap across 3.3V/GND helps)");
  }

  analogReadResolution(12);
  analogSetAttenuation(ADC_11db);   // full 0-3.3 V range

  connectWiFi();
  initWebSocket();
}

void loop() {
  unsigned long now = millis();

  if (now - lastWifiCheckMs >= WIFI_CHECK_INTERVAL_MS) {
    lastWifiCheckMs = now;
    ensureWiFiConnected();
  }

  webSocket.loop();

  if (now - previousSampleMs >= samplingIntervalMs) {
    previousSampleMs = now;
    readAndSendData();
  }
}
