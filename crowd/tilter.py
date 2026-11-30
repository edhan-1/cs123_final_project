"""What to tell the 12 motors at each moment of a crowd tilt (no ROS: test_crowd.py runs it).

off -> rising (from wherever the legs are, to level) -> following (the crowd) -> leveling -> off.
Anything wrong -> limp: no stiffness, a little damping, and Pupper sinks to the floor.
"""

from __future__ import annotations

import math

import numpy as np

import body_tilt

KP, KD = 5.5, 0.25  # the walking policy's own stiffness and damping
LIMP_KD = 0.1  # the controllers' e-stop damping
RISE_S, LEVEL_S, LIMP_S = 1.5, 1.6, 1.0
GOAL_HEARD_S = 0.5  # no word from the server for this long: level
OFF_TILT_DEG = 12.0  # the body's tilt is this far from what it was told: limp (lifted, fallen, slipped)
OLD_S = 0.2  # joints or IMU not heard for this long: limp
OFF_RAD = 0.6  # a joint this far from where it was told to be: limp (lifted, blocked, fallen)
MAX_RAD_S = 1.5  # no joint is told to move faster than this
TILT_DEG_S = 20.0  # and the body's tilt never faster than this


class Tilter:
    def __init__(self) -> None:
        self.phase, self.why, self.since = "off", "", 0.0
        self.goal, self.goal_at = (0.0, 0.0), -math.inf
        self.tilt = [0.0, 0.0]  # what the body is told now
        self.told: np.ndarray | None = None  # what the joints are told now
        self.at: float | None = None

    def aim(self, now: float, roll: float, pitch: float) -> None:
        if not (math.isfinite(roll) and math.isfinite(pitch)):
            return
        k = 1.0 / max(1.0, body_tilt.size(roll, pitch))  # crowd.py already keeps to this; checked again
        self.goal, self.goal_at = (roll * k, pitch * k), now

    def start(self, now: float, measured: np.ndarray) -> None:
        self.phase, self.why, self.since, self.at = "rising", "", now, now
        self.tilt, self.told, self.first = [0.0, 0.0], measured.copy(), measured.copy()
        self.last = body_tilt.STAND.copy()

    def level(self, now: float) -> None:
        if self.phase in ("rising", "following"):
            self.phase, self.since, self.first, self.from_tilt = "leveling", now, self.told.copy(), list(self.tilt)

    def limp(self, now: float, why: str) -> None:
        if self.phase not in ("off", "limp"):
            self.phase, self.why, self.since = "limp", why, now

    def leaning(self) -> float:
        """How far from upright the body was told to be (degrees)."""
        return math.degrees(math.acos(max(-1.0, min(1.0, float(body_tilt.body(*self.tilt)[2, 2])))))

    def done(self, now: float) -> str:
        """"level" once it stands level again, "limp" once it has been limp long enough, or ""."""
        if self.phase == "leveling" and now - self.since > LEVEL_S:
            return "level"
        return "limp" if self.phase == "limp" and now - self.since > LIMP_S else ""

    def tick(self, now: float, measured: np.ndarray, joints_at: float, tilted: float, imu_at: float):
        """(positions, kp, kd) to send now, or None when it isn't driving the legs."""
        if self.phase == "off":
            return None
        dt, self.at = min(0.05, max(0.0, now - self.at)), now
        if self.phase != "limp":
            if now - joints_at > OLD_S:
                self.limp(now, "no word from the joints")
            elif now - imu_at > OLD_S:
                self.limp(now, "no word from the IMU")
            elif not abs(tilted - self.leaning()) <= OFF_TILT_DEG:  # nan, too
                self.limp(now, f"the body is tilted {tilted:.0f} degrees, not {self.leaning():.0f}")
            elif np.abs(measured - self.told).max() > OFF_RAD:
                worst = int(np.abs(measured - self.told).argmax())
                self.limp(now, f"{body_tilt.JOINTS[worst]} is not where it should be")
        if self.phase == "limp":
            return self.told, 0.0, LIMP_KD
        if self.phase == "following":
            goal = self.goal if now - self.goal_at < GOAL_HEARD_S else (0.0, 0.0)
            for k in (0, 1):
                self.tilt[k] += max(-TILT_DEG_S * dt, min(TILT_DEG_S * dt, goal[k] - self.tilt[k]))
            self.last = want = body_tilt.joints(*self.tilt, start=self.last)
        else:  # to level, smoothly, from where it was
            share = min(1.0, (now - self.since) / (RISE_S if self.phase == "rising" else LEVEL_S))
            smooth = 0.5 - 0.5 * math.cos(math.pi * share)
            if self.phase == "leveling":
                self.tilt = [x * (1.0 - smooth) for x in self.from_tilt]  # what the body is told goes level, too
            want = self.first + (body_tilt.STAND - self.first) * smooth
            if self.phase == "rising" and share >= 1.0:
                self.phase = "following"
        step = MAX_RAD_S * dt
        self.told = self.told + np.clip(want - self.told, -step, step)
        return self.told, KP, KD
