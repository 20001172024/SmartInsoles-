# SmartInsole: Real-Time Plantar Pressure & Gait Dashboard

A wearable gait-monitoring system built from a pair of **ESP32 smart insoles**, each with
4 force-sensitive resistors (FSRs), plus a **9-axis IMU**. Sensor data is streamed wirelessly
over WebSockets to a **Flask-SocketIO** server and shown live in a browser dashboard with
per-sensor forces, a two-foot pressure heatmap, left/right load balance and IMU motion data.
Trials can be recorded and exported to CSV for offline analysis and ML.

![Dashboard](docs/dashboard.png)
<sub>Dashboard during a walking trial (screenshot produced with the included simulator).</sub>

## Features

- **Live plantar pressure** at 4 points per foot (toe, mid-foot inner/outer, heel), shown in newtons
- **Pressure heatmap** of both feet drawn over a sole outline
- **Left/right weight distribution** bar for balance and asymmetry
- **IMU fusion**: acceleration, angular velocity and roll/pitch/yaw from a WitMotion WT901 IMU
- **Sampling rate (1–40 Hz) set from the dashboard**, pushed to both insoles at runtime
- **Recording**: manual or timed (10 s – 5 min) trials exported as merged FSR + IMU CSV,
  plus optional server-side CSV logging
- **Robust firmware**: Wi-Fi auto-reconnect with WebSocket re-init, heartbeats, brownout detection
- **Hardware-free simulator** that produces a realistic walking pattern for demos and testing

## Architecture

```mermaid
flowchart LR
    L["Left insole<br/>ESP32 + 4×FSR"] -- "Socket.IO<br/>sensor_data" --> S
    R["Right insole<br/>ESP32 + 4×FSR"] -- "Socket.IO<br/>sensor_data" --> S
    I["IMU (WT901)"] -- serial --> C["imu_client.py"] -- "imu_data" --> S
    S["Flask-SocketIO<br/>relay server"] -- "sensor_update / imu_update" --> D["Browser dashboard<br/>Chart.js + heatmap.js"]
    D -- "change_sampling_rate" --> S -- "update_rate" --> L & R
    S -. "--log" .-> CSV[("data/trial_*.csv")]
```

Clients register into Socket.IO **rooms** (`esp32_devices`, `browsers`), so the server sends
sensor data only to dashboards and control commands only to the insoles. The ESP32 speaks the
Socket.IO v4 protocol directly over a raw WebSocket (`EIO=4`) without needing a Socket.IO client library.

### Force estimation

Each FSR sits in a voltage divider with a 10 kΩ resistor read by the ESP32's 12-bit ADC:

```
V   = ADC / 4095 × 3.3
R   = (3.3 − V) × 10 kΩ / V            # FSR resistance
kg  = 3454.26 × R^−1.01                # power-law calibration fit
F   = kg × 9.81  [N]
```

## Hardware

| Component | Qty | Notes |
|---|---|---|
| ESP32 dev board | 2 | one per insole |
| Force-sensitive resistor (FSR) | 8 | 4 per insole |
| 10 kΩ resistor | 8 | voltage divider, one per FSR |
| WitMotion WT901 IMU | 1 | USB/serial to the PC |
| LiPo battery + 100 µF capacitor | 2 | capacitor across 3.3 V/GND prevents brownout resets |

| FSR | Position | ESP32 pin |
|---|---|---|
| 1 | Toe | GPIO 34 |
| 2 | Mid-foot inner | GPIO 35 |
| 3 | Mid-foot outer | GPIO 32 |
| 4 | Heel | GPIO 33 |

Only ADC1 pins are used because ADC2 is unavailable while Wi-Fi is active.

## Repository layout

```
firmware/insole/       ESP32 sketch (same code on both insoles)
  insole.ino
  config.example.h     → copy to config.h (Wi-Fi, server IP, left/right)
server/
  app.py               Flask-SocketIO relay server + CSV logger
  imu_client.py        serial IMU reader → server
  templates/index.html live dashboard
  static/outline.png   sole outline for the heatmap
tools/
  simulate_insoles.py  simulated insoles + IMU (no hardware needed)
data/                  server-side trial logs (git-ignored)
```

## Getting started

### 1. Server

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt

python server/app.py --log       # open http://localhost:5000
```

### 2. Try it without hardware

```bash
python tools/simulate_insoles.py --cadence 110
```

### 3. Insoles

1. In the Arduino IDE, install the **ESP32** board package and the libraries
   **ArduinoJson (v6)** and **WebSockets** (Markus Sattler).
2. Copy `firmware/insole/config.example.h` to `config.h` and set your Wi-Fi details, the PC's
   IP address and `DEVICE_ID` (`"left"` or `"right"`).
3. Flash one board as `left` and the other as `right`. The PC and both ESP32s must be on the same network.

### 4. IMU

```bash
python server/imu_client.py --port COM3          # or /dev/ttyUSB0
```

## Data format

Insole → server (`sensor_data`):

```json
{"id": "left", "timestamp": "00:01:12:345",
 "force1_N": 12.4, "force2_N": 3.1, "force3_N": 2.7, "force4_N": 30.2, "totalForce_N": 48.4}
```

The dashboard's **Record** button exports one CSV per trial with these columns:
`timestamp, left_fsr1..4_N, right_fsr1..4_N, acc_x/y/z, gyro_x/y/z, roll, pitch, yaw`.

## Tech stack

ESP32 (Arduino C++) · Python · Flask · Flask-SocketIO · WebSockets · Chart.js · heatmap.js · pySerial

## Author

**Swarnima Arora**, B.Tech CSE (AI & DS), IGDTUW

## License

[MIT](LICENSE)
