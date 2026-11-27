"""
IMU client - reads a WitMotion-style IMU over serial and forwards
acceleration, angular velocity and Euler angles to the relay server.

Packet format (30 bytes): 0x55 0x61 followed by 13 little-endian int16
values: acc xyz, gyro xyz, angle roll/pitch/yaw, ... (checksum ignored).

Run:
    python imu_client.py --port COM3                 # Windows
    python imu_client.py --port /dev/ttyUSB0         # Linux / macOS
"""

import argparse
import struct
import time

import serial
import socketio

PACKET_LEN = 30
HEADER, FLAG = 0x55, 0x61
G = 9.81  # m/s^2 per g

sio = socketio.Client(reconnection=True)


@sio.event
def connect():
    print("[IMU] Connected to server")


@sio.event
def disconnect():
    print("[IMU] Disconnected from server")


def parse_packet(raw: bytes) -> dict | None:
    """Decode one 0x55 0x61 packet into physical units, or None if invalid."""
    if len(raw) != PACKET_LEN or raw[0] != HEADER or raw[1] != FLAG:
        return None
    v = struct.unpack("<13h", raw[2:28])
    return {
        # sensor full-scale: +/-16 g, +/-2000 deg/s, +/-180 deg
        "acc":   {"x": v[0] / 32768 * 16 * G,
                  "y": v[1] / 32768 * 16 * G,
                  "z": v[2] / 32768 * 16 * G},
        "gyro":  {"x": v[3] / 32768 * 2000,
                  "y": v[4] / 32768 * 2000,
                  "z": v[5] / 32768 * 2000},
        "angle": {"roll":  v[6] / 32768 * 180,
                  "pitch": v[7] / 32768 * 180,
                  "yaw":   v[8] / 32768 * 180},
    }


def stream(port: str, baud: int) -> None:
    """Read packets forever, reopening the serial port if it drops."""
    while True:
        ser = None
        try:
            ser = serial.Serial(port, baud, timeout=1)
            ser.reset_input_buffer()
            print(f"[IMU] Reading from {port} @ {baud} baud")
            while True:
                first = ser.read(1)
                if not first or first[0] != HEADER:
                    continue  # resync on packet header
                reading = parse_packet(first + ser.read(PACKET_LEN - 1))
                if reading and sio.connected:
                    sio.emit("imu_data", reading)
        except serial.SerialException as e:
            print(f"[IMU] Serial error: {e}. Retrying in 5 s...")
        finally:
            if ser is not None and ser.is_open:
                ser.close()
        time.sleep(5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Forward IMU data to the dashboard")
    parser.add_argument("--port", default="COM3", help="serial port of the IMU")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--server", default="http://localhost:5000")
    args = parser.parse_args()

    sio.connect(args.server, wait_timeout=10)
    try:
        stream(args.port, args.baud)
    except KeyboardInterrupt:
        pass
    finally:
        sio.disconnect()
