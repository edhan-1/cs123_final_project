"""Where the 12 joints go so that Pupper's body tilts while its feet stay where they are (no ROS).

The leg geometry is the robot's own model (pupper_v3_complete.mjx.position.xml); test_crowd.py
compares the two. Body frame: x forward, y left, z up. Roll + is right side down, pitch + nose down.
"""

from __future__ import annotations

import numpy as np

MAX_ROLL, MAX_PITCH, ROUND = 24.0, 31.0, 1.4  # degrees; more than this (both at once count: size) is refused, whoever asks
LEGS = ("front_r", "front_l", "back_r", "back_l")
JOINTS = [f"leg_{leg}_{i}" for leg in LEGS for i in (1, 2, 3)]
# the walking policy's standing pose and the joints' limits (default_policy.json), radians
STAND = np.array([0.26, 0.0, -0.52, -0.26, 0.0, 0.52] * 2)
LOWER = np.array([-1.22, -0.42, -2.79, -2.51, -3.14, -0.71] * 2)
UPPER = np.array([2.51, 3.14, 0.71, 1.22, 0.42, 2.79] * 2)
HIP = {"front_r": (0.075, -0.0835, 0.0), "front_l": (0.075, 0.0835, 0.0),
       "back_r": (-0.075, -0.0725, 0.0), "back_l": (-0.075, 0.0725, 0.0)}
# each joint's own turn (w, x, y, z) before it moves, the knee's place, and the foot's, per side
TURNS = {"r": ((0.707105, 0.707108, 0, 0), (0.707107, 0, -0.707107, 0), (0.707105, 0, 0.707108, 0)),
         "l": ((0.707105, -0.707108, 0, 0), (0, 0.707107, 0, -0.707107), (0, -0.707108, 0, 0.707105))}
KNEE = (0.0, -0.0494, 0.0685)
FOOT = {"r": (0.06231, -0.06216, 0.018), "l": (0.06231, 0.06216, 0.018)}


def matrix(q) -> np.ndarray:
    w, x, y, z = np.array(q, float) / np.linalg.norm(q)
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def about_z(a: float) -> np.ndarray:
    return np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])


TURN_M = {s: [matrix(q) for q in qs] for s, qs in TURNS.items()}


def foot(leg: str, q) -> np.ndarray:
    """Where a leg's foot is, in the body's frame, with its three joints at q."""
    side = leg[-1]
    a, b, c = TURN_M[side]
    r = a @ about_z(q[0]) @ b @ about_z(q[1])
    return np.array(HIP[leg]) + r @ (np.array(KNEE) + c @ about_z(q[2]) @ np.array(FOOT[side]))


def body(roll_deg: float, pitch_deg: float) -> np.ndarray:
    """The body's orientation: pitch about y, then roll about x."""
    r, p = np.radians([roll_deg, pitch_deg])
    rx = np.array([[1, 0, 0], [0, np.cos(r), -np.sin(r)], [0, np.sin(r), np.cos(r)]])
    ry = np.array([[np.cos(p), 0, np.sin(p)], [0, 1, 0], [-np.sin(p), 0, np.cos(p)]])
    return ry @ rx


def jacobian(leg: str, q) -> np.ndarray:
    """How the foot moves as each joint turns: about its axis, at its place."""
    side = leg[-1]
    a, b, c = TURN_M[side]
    r1 = a @ about_z(q[0])
    r2 = r1 @ b @ about_z(q[1])
    hip = np.array(HIP[leg])
    knee = hip + r2 @ np.array(KNEE)
    end = knee + r2 @ c @ about_z(q[2]) @ np.array(FOOT[side])
    axes = (a[:, 2], (r1 @ b)[:, 2], (r2 @ c)[:, 2])
    return np.array([np.cross(x, end - at) for x, at in zip(axes, (hip, hip, knee))]).T


def size(roll_deg: float, pitch_deg: float) -> float:
    """How much of the biggest lean this is: 1 is all of it. (ROUND: diagonal leans reach a little less.)"""
    return float((abs(roll_deg / MAX_ROLL) ** ROUND + abs(pitch_deg / MAX_PITCH) ** ROUND) ** (1 / ROUND))


def shift(roll_deg: float, pitch_deg: float) -> np.ndarray:
    """Where the body goes as it leans (from the standing place, metres), so that the legs reach: back, down,
    and to the low side. Fitted by search to keep the joints, the knees, the body and the weight furthest
    from trouble at every lean; checked in MuJoCo."""
    s, r, p = size(roll_deg, pitch_deg), roll_deg / MAX_ROLL, pitch_deg / MAX_PITCH
    return np.array([-0.0143 * s - 0.0027 * p, r * (-0.0274 + 0.0147 * p * p), -0.0086 * s - 0.0140 * s * s])


# the weight the legs hold (the robot model's): the body's and the legs', and where it is in the body
MASS = 1.506 + 4 * 0.416
COM = np.array([0.025, 0.0, 0.015]) * 1.506 / MASS


def holding(q: np.ndarray, roll_deg: float, pitch_deg: float) -> np.ndarray:
    """The 12 torques (Nm) that hold the body up in this pose, four feet on a level floor. A motor with
    stiffness k sags by torque / k, so it must be told that much more."""
    turn, move = body(roll_deg, pitch_deg), shift(roll_deg, pitch_deg)
    com = turn @ COM + move
    feet = np.array([STAND_FEET[leg] for leg in LEGS])
    load = np.linalg.lstsq(np.vstack([np.ones(4), feet[:, 0], feet[:, 1]]), MASS * 9.81 * np.array([1.0, com[0], com[1]]), rcond=None)[0]
    up = turn.T @ np.array([0.0, 0.0, 1.0])
    return np.concatenate([-jacobian(leg, q[3 * i:3 * i + 3]).T @ (up * max(0.0, load[i])) for i, leg in enumerate(LEGS)])


STAND_FEET = {leg: foot(leg, STAND[3 * i:3 * i + 3]) for i, leg in enumerate(LEGS)}


def joints(roll_deg: float, pitch_deg: float, start: np.ndarray | None = None) -> np.ndarray:
    """The 12 joint angles for this tilt, feet planted where the standing pose has them. start: the
    joints to search from (the last answer makes it fast, and keeps it from jumping)."""
    if not size(roll_deg, pitch_deg) <= 1.001:  # also refuses nan
        raise ValueError(f"a tilt of {roll_deg}, {pitch_deg} degrees: at most {MAX_ROLL:g} sideways, {MAX_PITCH:g} forward or back")
    turn, move = body(roll_deg, pitch_deg), shift(roll_deg, pitch_deg)
    out = STAND.copy()
    for i, leg in enumerate(LEGS):
        q = (STAND if start is None else start)[3 * i:3 * i + 3].copy()
        goal = turn.T @ (STAND_FEET[leg] - move)  # the planted foot, seen from the tilted body
        for _ in range(40):
            miss = goal - foot(leg, q)
            if np.abs(miss).max() < 1e-5:
                break
            j = jacobian(leg, q)
            step = j.T @ np.linalg.solve(j @ j.T + 1e-6 * np.eye(3), miss)
            q = q + step * min(1.0, 0.3 / max(np.abs(step).max(), 1e-9))
        if np.abs(goal - foot(leg, q)).max() > 1e-3:
            raise ValueError(f"{leg} can't reach a tilt of {roll_deg:g}, {pitch_deg:g} degrees")
        out[3 * i:3 * i + 3] = q
    if (out < LOWER + 0.1).any() or (out > UPPER - 0.1).any():
        raise ValueError(f"a joint is at its limit at {roll_deg:g}, {pitch_deg:g} degrees")
    return out
