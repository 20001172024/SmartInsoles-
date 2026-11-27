"""
Smart Insole - real-time relay server.

ESP32 insoles (left/right) and the IMU client push readings to this
Flask-SocketIO server, which forwards them to every connected browser
dashboard and (optionally) logs FSR readings to a CSV file per session.

Run:
    python app.py               # dashboard at http://<this-pc-ip>:5000/
    python app.py --log         # also write data/trial_<timestamp>.csv
"""

import argparse
import csv
import os
from datetime import datetime

from flask import Flask, redirect, render_template, request
from flask_socketio import SocketIO, join_room

MIN_RATE_HZ, MAX_RATE_HZ = 1, 40
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", os.urandom(24).hex())

socketio = SocketIO(app, cors_allowed_origins="*", async_mode="threading")

connected_browsers: set[str] = set()
connected_esp32s: set[str] = set()

csv_file = None
csv_writer = None


# --------------------------------------------------------------------------
# CSV logging
# --------------------------------------------------------------------------
def start_csv_log() -> str:
    """Open a new CSV file for this server session and write the header."""
    global csv_file, csv_writer
    os.makedirs(DATA_DIR, exist_ok=True)
    path = os.path.join(DATA_DIR, f"trial_{datetime.now():%Y%m%d_%H%M%S}.csv")
    csv_file = open(path, "w", newline="")
    csv_writer = csv.writer(csv_file)
    csv_writer.writerow([
        "server_time", "device_time", "device",
        "force1_N", "force2_N", "force3_N", "force4_N", "totalForce_N",
    ])
    return path


def log_sensor_row(data: dict) -> None:
    if csv_writer is None:
        return
    csv_writer.writerow([
        datetime.now().isoformat(timespec="milliseconds"),
        data.get("timestamp"),
        data.get("id"),
        data.get("force1_N"),
        data.get("force2_N"),
        data.get("force3_N"),
        data.get("force4_N"),
        data.get("totalForce_N"),
    ])
    csv_file.flush()


# --------------------------------------------------------------------------
# HTTP routes
# --------------------------------------------------------------------------
@app.route("/")
def index():
    return redirect("/dashboard")


@app.route("/dashboard")
def dashboard():
    return render_template("index.html")


# --------------------------------------------------------------------------
# Socket.IO events
# --------------------------------------------------------------------------
@socketio.on("connect")
def handle_connect():
    print(f"[CONNECT] {request.sid}")


@socketio.on("disconnect")
def handle_disconnect(*_):
    sid = request.sid
    connected_browsers.discard(sid)
    connected_esp32s.discard(sid)
    print(f"[DISCONNECT] {sid}  browsers={len(connected_browsers)} "
          f"esp32s={len(connected_esp32s)}")


@socketio.on("register")
def handle_register(data):
    """Clients identify themselves so messages can be routed by room."""
    sid = request.sid
    data = data or {}
    if data.get("type") == "esp32":
        join_room("esp32_devices")
        connected_esp32s.add(sid)
        print(f"[REGISTER] ESP32 '{data.get('id', 'unknown')}' ({sid})")
    else:
        join_room("browsers")
        connected_browsers.add(sid)
        print(f"[REGISTER] Browser ({sid})")


@socketio.on("sensor_data")
def handle_sensor_data(data):
    """FSR readings from an insole -> all dashboards (+ CSV)."""
    socketio.emit("sensor_update", data, to="browsers")
    log_sensor_row(data)


@socketio.on("imu_data")
def handle_imu_data(data):
    """IMU readings from imu_client.py -> all dashboards."""
    socketio.emit("imu_update", data, to="browsers")


@socketio.on("change_sampling_rate")
def handle_change_sampling_rate(data):
    """Dashboard asks the insoles to sample at a new rate."""
    try:
        rate = int(data["rate"])
    except (KeyError, TypeError, ValueError):
        print(f"[RATE] Bad request: {data}")
        return
    if not MIN_RATE_HZ <= rate <= MAX_RATE_HZ:
        print(f"[RATE] Rejected out-of-range rate: {rate}")
        return
    print(f"[RATE] Setting insole sampling rate to {rate} Hz")
    socketio.emit("update_rate", {"rate": rate}, to="esp32_devices")


# --------------------------------------------------------------------------
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Smart Insole relay server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--log", action="store_true",
                        help="log FSR readings to data/trial_<timestamp>.csv")
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args()

    if args.log:
        print(f"[LOG] Writing FSR data to {os.path.normpath(start_csv_log())}")

    print(f"[SERVER] Dashboard: http://localhost:{args.port}/dashboard")
    socketio.run(app, host=args.host, port=args.port, debug=args.debug,
                 allow_unsafe_werkzeug=True)
