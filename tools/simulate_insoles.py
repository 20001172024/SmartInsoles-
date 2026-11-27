"""
Insole + IMU simulator - drives the dashboard without any hardware.

Connects to the relay server as a left insole, a right insole and an IMU,
and streams a synthetic walking pattern (heel strike -> mid-stance -> toe-off,
alternating feet). Useful for demos and for testing the server/dashboard.

Run (with the server already running):
    python tools/simulate_insoles.py
    python tools/simulate_insoles.py --rate 20 --cadence 100 --duration 30
"""

import argparse
import math
import time

import socketio


def bump(phase: float, centre: float, width: float) -> float:
    """Smooth bump in [0, 1] centred on `centre` (phase in [0, 1))."""
    d = min(abs(phase - centre), 1 - abs(phase - centre))
    return math.exp(-(d / width) ** 2)


def foot_forces(phase: float, peak_n: float = 60.0) -> list[float]:
    """Forces (N) for toe, mid-inner, mid-outer, heel over one gait cycle.
    Stance is phase 0.0-0.6; swing (foot in the air) is 0.6-1.0."""
    if phase > 0.6:
        return [0.0, 0.0, 0.0, 0.0]
    heel = bump(phase, 0.08, 0.08)
    mid  = bump(phase, 0.28, 0.10)
    toe  = bump(phase, 0.50, 0.07)
    return [round(peak_n * v, 3) for v in (toe, 0.8 * mid, 0.6 * mid, heel)]


def make_client(server: str, register: dict | None) -> socketio.Client:
    c = socketio.Client()
    c.connect(server, wait_timeout=10)
    if register:
        c.emit("register", register)
    return c


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    p.add_argument("--server", default="http://localhost:5000")
    p.add_argument("--rate", type=float, default=40, help="samples per second")
    p.add_argument("--cadence", type=float, default=110, help="steps per minute")
    p.add_argument("--duration", type=float, default=0, help="seconds (0 = forever)")
    args = p.parse_args()

    left  = make_client(args.server, {"type": "esp32", "id": "left"})
    right = make_client(args.server, {"type": "esp32", "id": "right"})
    imu   = make_client(args.server, None)
    print(f"[SIM] Streaming to {args.server} at {args.rate:g} Hz. Ctrl+C to stop.")

    cycle_s = 120.0 / args.cadence          # one stride = two steps
    start = time.time()
    try:
        while args.duration == 0 or time.time() - start < args.duration:
            t = time.time() - start
            phase_l = (t / cycle_s) % 1.0
            phase_r = (phase_l + 0.5) % 1.0
            stamp = time.strftime("%H:%M:%S:") + f"{int(t * 1000) % 1000:03d}"

            for client, foot, phase in ((left, "left", phase_l), (right, "right", phase_r)):
                f = foot_forces(phase)
                client.emit("sensor_data", {
                    "id": foot, "timestamp": stamp,
                    "force1_N": f[0], "force2_N": f[1],
                    "force3_N": f[2], "force4_N": f[3],
                    "totalForce_N": round(sum(f), 3),
                })

            w = 2 * math.pi * t / cycle_s
            imu.emit("imu_data", {
                "acc":   {"x": 2.0 * math.sin(w), "y": 0.5 * math.sin(2 * w),
                          "z": 9.81 + 1.5 * math.cos(2 * w)},
                "gyro":  {"x": 40 * math.sin(w), "y": 120 * math.cos(w),
                          "z": 15 * math.sin(2 * w)},
                "angle": {"roll": 3 * math.sin(w), "pitch": 15 * math.sin(w),
                          "yaw": 2 * math.sin(w / 4)},
            })
            time.sleep(1.0 / args.rate)
    except KeyboardInterrupt:
        pass
    finally:
        for c in (left, right, imu):
            c.disconnect()


if __name__ == "__main__":
    main()
