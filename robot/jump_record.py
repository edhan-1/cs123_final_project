"""Measure Pupper's jumps: a recorder that only listens. It moves nothing.

Run it on a robot whose stack is up, then make Pupper jump the usual way (space on
the drive page, or the jump tool). For every jump it prints:

    delay      from the jump command to takeoff (s)
    air        time with all feet off the ground (s), and the hop that implies (cm)
    tilt       the most the body tipped, compared with just before (deg)
    wobble     the fastest the body turned (deg/s)
    settle     from landing until the body is still again (s)

    python3 robot/jump_record.py                 until Ctrl-C
    python3 robot/jump_record.py --seconds 120   for two minutes
    python3 robot/jump_record.py --analyze ~/jump_tests/<folder>    again, from a recording
    python3 robot/jump_record.py --hop           the hop trick's hops instead (hop mode, space)
    both 'python3 robot/jump_record.py --seconds 120'               on both robots at once

How "in the air" is found: this IMU sends no accelerometer readings, so we use the
legs instead. Standing, the 12 motors hold the body up; in the air they only move
the legs. So when the total motor torque falls below FLIGHT_FRAC of what it was
just before the jump, the feet are off the ground, and when it comes back above
LAND_FRAC they are down again. That is an estimate: check it once against a slow
motion video. Recordings are saved to ~/jump_tests/<robot>-<time>/.
"""

from __future__ import annotations

import argparse
import csv
import math
import socket
import statistics
import time
from datetime import datetime
from pathlib import Path

FLIGHT_FRAC = 0.30  # in the air: total torque under this share of the standing torque ...
FLIGHT_MIN_S = 0.012  # ... for at least this long (3 samples at 240 Hz)
LAND_FRAC = 0.60  # landed: back above this share
SEARCH_S = 2.0  # look for the takeoff this long after the command
AFTER_S = 3.0  # analyse a jump this long after its command (time to land and settle)
STILL_GYRO = 0.5  # rad/s: still again below this ...
STILL_TILT = 3.0  # deg: ... within this of the tilt before the jump ...
STILL_FOR_S = 0.3  # ... for this long
G = 9.81
REFERENCE_TOPIC = "/gemini_walk/reference_trick"  # the robot API sends the jump here
HOP_CLIP_TOPIC = "/trick_hop/clip"  # ... and a hop here: the clip name "hop" (--hop)
OUT_DIR = Path.home() / "jump_tests"


# ------------------------------------------------------------ the numbers for one jump
def tilt_deg(qx: float, qy: float) -> float:
    """The angle between the body's up axis and the world's (the robot API's tilt)."""
    return math.degrees(math.acos(max(-1.0, min(1.0, 1.0 - 2.0 * (qx * qx + qy * qy)))))


def analyse_jump(t_cmd: float, load: list[tuple[float, float]], imu: list[tuple[float, float, float]]) -> dict:
    """load: (t, total |torque|); imu: (t, tilt deg, gyro rad/s). Times in seconds."""
    before = [v for t, v in load if t_cmd - 1.0 <= t < t_cmd - 0.05]
    out = {"t": t_cmd}
    if len(before) < 10:
        return out | {"note": "not enough data before the command"}
    base = statistics.median(before)
    out["standing_torque"] = base
    after = [(t, v) for t, v in load if t_cmd <= t <= t_cmd + SEARCH_S]
    out["lowest_torque_share"] = min(v for _, v in after) / base if after and base > 0 else None
    takeoff = landing = None
    for i, (t, v) in enumerate(after):
        if v < FLIGHT_FRAC * base:
            low = [u for tt, u in after[i:] if tt <= t + FLIGHT_MIN_S]
            if all(u < FLIGHT_FRAC * base for u in low):
                takeoff = t
                break
    if takeoff is not None:
        landing = next((t for t, v in after if t > takeoff and v > LAND_FRAC * base), None)
    if takeoff is not None and landing is not None:
        air = landing - takeoff
        out |= {"delay": takeoff - t_cmd, "air": air, "hop_cm": 100 * G * air * air / 8}
    else:
        out["note"] = "no time in the air found (see lowest_torque_share)"
    tilt_before = [a for t, a, _ in imu if t_cmd - 1.0 <= t < t_cmd]
    window = [(t, a, g) for t, a, g in imu if t_cmd <= t <= t_cmd + AFTER_S]
    if tilt_before and window:
        t0 = statistics.median(tilt_before)
        out["tilt"] = max(abs(a - t0) for _, a, _ in window)
        out["wobble"] = math.degrees(max(g for _, _, g in window))
        start = landing or takeoff
        if start is not None:
            still_since = None
            for t, a, g in window:
                if t < start:
                    continue
                if g < STILL_GYRO and abs(a - t0) < STILL_TILT:
                    still_since = still_since if still_since is not None else t
                    if t - still_since >= STILL_FOR_S:
                        out["settle"] = still_since - start
                        break
                else:
                    still_since = None
    return out


def describe(n: int, j: dict) -> str:
    def f(key, fmt, unit=""):
        return f"{j[key]:{fmt}}{unit}" if j.get(key) is not None else "?"
    line = (f"jump {n}: delay {f('delay', '.2f', ' s')} · air {f('air', '.3f', ' s')} (hop {f('hop_cm', '.1f', ' cm')})"
            f" · tilt {f('tilt', '.0f', '°')} · wobble {f('wobble', '.0f', '°/s')} · settle {f('settle', '.2f', ' s')}")
    if j.get("note"):
        share = j.get("lowest_torque_share")
        line += f"  [{j['note']}" + (f": lowest {share:.0%} of standing" if share is not None else "") + "]"
    if j.get("fell"):
        line += "  [FELL: tilt e-stop]"
    return line


def summary(jumps: list[dict]) -> str:
    lines = [describe(i + 1, j) for i, j in enumerate(jumps)]
    flown = [j for j in jumps if j.get("air")]
    if flown:
        avg = {k: statistics.mean(j[k] for j in flown) for k in ("delay", "air", "hop_cm")}
        lines.append(f"average of {len(flown)}: delay {avg['delay']:.2f} s · air {avg['air']:.3f} s · hop {avg['hop_cm']:.1f} cm")
    gaps = [b["t"] - a["t"] for a, b in zip(jumps, jumps[1:])]
    if gaps:
        lines.append(f"time between commands: {', '.join(f'{g:.2f}' for g in gaps)} s")
    return "\n".join(lines) if lines else "no jumps recorded"


# ------------------------------------------------------------ recordings on disk
def save(folder: Path, names: list[str], joints: list, imu: list, commands: list, falls: list) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / "joints.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["t"] + [f"pos_{n}" for n in names] + [f"vel_{n}" for n in names] + [f"effort_{n}" for n in names])
        w.writerows(joints)
    with open(folder / "imu.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["t", "qx", "qy", "qz", "qw", "gx", "gy", "gz"])
        w.writerows(imu)
    with open(folder / "events.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["t", "event"])
        w.writerows([(t, "jump_command") for t in commands] + [(t, "fell") for t in falls])


def load_folder(folder: Path):
    with open(folder / "joints.csv") as f:
        rows = list(csv.reader(f))
    n = (len(rows[0]) - 1) // 3
    load = [(float(r[0]), sum(abs(float(x)) for x in r[1 + 2 * n:])) for r in rows[1:]]
    with open(folder / "imu.csv") as f:
        imu = [(float(r[0]), tilt_deg(float(r[1]), float(r[2])), math.sqrt(sum(float(x) ** 2 for x in r[5:8])))
               for r in list(csv.reader(f))[1:]]
    with open(folder / "events.csv") as f:
        ev = list(csv.reader(f))[1:]
    return load, imu, [float(t) for t, e in ev if e == "jump_command"], [float(t) for t, e in ev if e == "fell"]


def analyse_folder(folder: Path) -> str:
    load, imu, commands, falls = load_folder(folder)
    jumps = []
    for t in commands:
        j = analyse_jump(t, load, imu)
        j["fell"] = any(t <= f <= t + AFTER_S for f in falls)
        jumps.append(j)
    return summary(jumps)


# ------------------------------------------------------------ listening to the robot
def record(seconds: float | None, hops: bool = False) -> None:
    import rclpy
    from rclpy.node import Node
    from rcl_interfaces.msg import Log
    from sensor_msgs.msg import Imu, JointState
    from std_msgs.msg import Float32MultiArray, String

    rclpy.init()
    node = Node("jump_record")
    names: list[str] = []
    joints, imu_rows, commands, falls = [], [], [], []
    load, imu = [], []  # what analyse_jump reads

    def on_joints(m: JointState) -> None:
        t = time.monotonic()
        if not names:
            names.extend(m.name)
        joints.append([t, *m.position, *m.velocity, *m.effort])
        load.append((t, sum(abs(e) for e in m.effort)))

    def on_imu(m: Imu) -> None:
        t, q, w = time.monotonic(), m.orientation, m.angular_velocity
        imu_rows.append([t, q.x, q.y, q.z, q.w, w.x, w.y, w.z])
        imu.append((t, tilt_deg(q.x, q.y), math.sqrt(w.x ** 2 + w.y ** 2 + w.z ** 2)))

    def on_command(m) -> None:
        if hops and getattr(m, "data", "") != "hop":
            return  # another clip of the hop trick (its ready loop, or stand_up)
        commands.append(time.monotonic())
        print(f"  {'hop' if hops else 'jump'} command at {datetime.now():%H:%M:%S}", flush=True)

    def on_log(m: Log) -> None:
        if "Emergency stop triggered" in m.msg:
            falls.append(time.monotonic())

    node.create_subscription(JointState, "/joint_states", on_joints, 500)
    node.create_subscription(Imu, "/imu_sensor_broadcaster/imu", on_imu, 500)
    if hops:
        node.create_subscription(String, HOP_CLIP_TOPIC, on_command, 10)
    else:
        node.create_subscription(Float32MultiArray, REFERENCE_TOPIC, on_command, 10)
    node.create_subscription(Log, "/rosout", on_log, 100)

    host = socket.gethostname()
    print(f"{host}: listening (moves nothing). Make Pupper jump: space on the drive page. Ctrl-C to finish.", flush=True)
    started, done, jumps, warned = time.monotonic(), 0, [], False
    try:
        while seconds is None or time.monotonic() - started < seconds:
            rclpy.spin_once(node, timeout_sec=0.05)
            while done < len(commands) and time.monotonic() > commands[done] + AFTER_S:
                j = analyse_jump(commands[done], load, imu)
                j["fell"] = any(commands[done] <= f <= commands[done] + AFTER_S for f in falls)
                jumps.append(j)
                done += 1
                print("  " + describe(done, j), flush=True)
            if not load and not warned and time.monotonic() - started > 5:
                print("  no joint states after 5 s: is the robot stack running?", flush=True)
                warned = True
    except KeyboardInterrupt:
        pass
    finally:
        folder = OUT_DIR / f"{host}-{datetime.now():%Y%m%d-%H%M%S}"
        save(folder, names, joints, imu_rows, commands, falls)
        node.destroy_node()
        rclpy.try_shutdown()
    print(f"\n{host}: {len(commands)} jump command(s), {len(joints)} joint samples, {len(imu_rows)} IMU samples")
    print(summary(jumps))
    print(f"saved {folder}")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Measure Pupper's jumps by listening; moves nothing.")
    p.add_argument("--seconds", type=float, help="stop after this long (default: until Ctrl-C)")
    p.add_argument("--analyze", type=Path, help="print the numbers for a saved recording instead")
    p.add_argument("--hop", action="store_true", help="time the hop trick's hops (hop mode) instead of the jump")
    a = p.parse_args()
    print(analyse_folder(a.analyze.expanduser())) if a.analyze else record(a.seconds, a.hop)
