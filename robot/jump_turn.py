"""The jump-turn: the course jump, with a turn command held during it (no ROS in here).

Nothing new is trained. The walking policy that plays the jump still reads the turn
command while it jumps, so holding a turn makes Pupper leave the ground turning. That
alone does not reach 90 degrees (README, "The jump-turn", has the numbers), so the
command is held after the landing too: Pupper steps round the rest. The IMU's heading
says when to stop.

drive_agent.py runs this on the robot; test_jump_turn.py checks it without one.
"""

from __future__ import annotations

import math

MAX_DEG = 90.0  # the most one jump-turn may ask for, left (+) or right (-)
STOP_EARLY_DEG = 12.0  # stop commanding this far before the target: the body keeps turning a little
MIN_S = 0.8  # the jump itself: no success is reported before this (the jump reference's active_s)
MAX_S = 3.0  # never command a turn longer than this, whatever the IMU says
IMU_STALE_S = 0.2  # no heading for this long: stop turning


def heading_deg(w: float, x: float, y: float, z: float) -> float:
    """The body's heading from the IMU's orientation, in degrees, positive to the left
    (the same formula as the controller's yaw_from_quaternion)."""
    return math.degrees(math.atan2(2.0 * (w * z + x * y), 1.0 - 2.0 * (y * y + z * z)))


def turned_deg(now: float, before: float) -> float:
    """How far the heading went from before to now, across the +-180 seam."""
    return (now - before + 180.0) % 360.0 - 180.0


class JumpTurn:
    """One jump-turn: what to command at each moment of it."""

    def __init__(self, target: float, speed: float) -> None:
        self.target = max(-MAX_DEG, min(MAX_DEG, target))  # degrees, positive to the left
        self.speed = abs(speed)  # deg/s
        self.reached = False  # got there: never turns again, not even back
        self.why_stopped = ""

    def command(self, t: float, turned: float | None) -> float:
        """The turn command (deg/s) t seconds after the jump began. turned: the degrees
        turned since then, or None if the IMU has gone quiet."""
        if self.why_stopped or self.reached:
            return 0.0
        if turned is None:
            self.why_stopped = "the IMU stopped reporting the heading"
            return 0.0
        if t > MAX_S:
            self.why_stopped = f"it was still turning after {MAX_S:g} s"
            return 0.0
        progress = math.copysign(1.0, self.target) * turned  # how far it got in the direction asked for
        if progress >= abs(self.target) - STOP_EARLY_DEG:
            self.reached = True
            return 0.0
        return math.copysign(self.speed, self.target)

    def done(self, t: float) -> bool:
        """Nothing more to command (the jump itself is over, too)."""
        return t >= MIN_S and (self.reached or bool(self.why_stopped))
