"""The crowd's tilt: the average of everybody's phone, made safe for Pupper (no web, no ROS).

Roll and pitch are in degrees, as the phone's owner sees it: roll + is right side down,
pitch + is top edge down (away from them). Pupper's are the same: right side down, nose down.
"""

from __future__ import annotations

import math

PHONE_MAX_DEG = 40.0  # one phone counts for at most this much, each way (so nobody can shout)
PUPPER_ROLL_DEG, PUPPER_PITCH_DEG, ROUND = 24.0, 31.0, 1.4  # Pupper tilts as much as the average does, degree for degree, up to this (body_tilt.py's most)
LEANS = {"small": 0.26, "big": 0.65, "wild": 1.0}  # how much of that (--lean): 8, 20 or 31 degrees forward and back
FORGET_S = 1.5  # a phone not heard for this long is gone (locked, left, lost Wi-Fi)
MAX_PHONES = 150  # more than this can't join
MIN_GAP_S = 0.04  # one phone can't speak more often than this
SMOOTH_S = 0.35  # how slowly Pupper follows the average (the time constant)
SLEW_DEG_S = 25.0  # and never faster than this


BREEDS = ("Corgi", "Beagle", "Husky", "Poodle", "Pug", "Boxer", "Collie", "Dachshund", "Akita", "Whippet", "Dalmatian", "Shiba",
          "Bulldog", "Samoyed", "Terrier", "Retriever", "Greyhound", "Mastiff", "Papillon", "Spaniel", "Chihuahua", "Labrador")
MAX_NAMES = 600


def clamp(value: float, limit: float) -> float:
    return max(-limit, min(limit, value))


class Crowd:
    """Who is tilting, and the average of it."""

    def __init__(self) -> None:
        self.phones: dict[str, tuple[float, float, float]] = {}  # id -> (when, roll, pitch)
        self.names: dict[str, str] = {}  # id -> its dog breed, kept when it leaves and comes back

    def heard(self, now: float, phone: str, roll: float, pitch: float) -> bool:
        """One phone's tilt. False if it doesn't count (not a number, too many phones, too often)."""
        if not (math.isfinite(roll) and math.isfinite(pitch)):
            return False
        before = self.phones.get(phone)
        if before is None and len(self.phones) >= MAX_PHONES:
            self.forget(now)
            if len(self.phones) >= MAX_PHONES:
                return False
        if before is not None and now - before[0] < MIN_GAP_S:
            return False
        if phone not in self.names:
            if len(self.names) >= MAX_NAMES:  # forget names of phones that are gone
                self.names = {p: n for p, n in self.names.items() if p in self.phones}
            i, taken = 0, set(self.names.values())
            while (name := BREEDS[i % len(BREEDS)] + (f" {i // len(BREEDS) + 1}" if i >= len(BREEDS) else "")) in taken:
                i += 1
            self.names[phone] = name
        self.phones[phone] = (now, clamp(roll, PHONE_MAX_DEG), clamp(pitch, PHONE_MAX_DEG))
        return True

    def forget(self, now: float) -> None:
        self.phones = {p: t for p, t in self.phones.items() if now - t[0] < FORGET_S}

    def tilts(self, now: float) -> dict[str, tuple[float, float]]:
        self.forget(now)
        return {p: (t[1], t[2]) for p, t in self.phones.items()}

    def average(self, now: float) -> tuple[int, float, float]:
        """How many phones, and their average roll and pitch (0, 0 when there are none)."""
        self.forget(now)
        n = len(self.phones)
        if n == 0:
            return 0, 0.0, 0.0
        return n, sum(t[1] for t in self.phones.values()) / n, sum(t[2] for t in self.phones.values()) / n


class Follower:
    """Turns the average into what Pupper should do: smaller, smooth, and never sudden."""

    def __init__(self, share: float = 1.0) -> None:
        self.share = share  # of the biggest lean
        self.roll = self.pitch = 0.0
        self.at: float | None = None

    def step(self, now: float, roll: float, pitch: float) -> tuple[float, float]:
        dt = 0.0 if self.at is None else min(0.2, max(0.0, now - self.at))
        self.at = now
        follow, most = 1 - math.exp(-dt / SMOOTH_S), SLEW_DEG_S * dt
        size = (abs(roll / PUPPER_ROLL_DEG) ** ROUND + abs(pitch / PUPPER_PITCH_DEG) ** ROUND) ** (1 / ROUND)  # of the biggest lean; both at once count
        k = min(1.0, self.share / size) if size else 1.0  # past the limit: the same way, but no further
        goal = (roll * k, pitch * k)
        self.roll += clamp((goal[0] - self.roll) * follow, most)
        self.pitch += clamp((goal[1] - self.pitch) * follow, most)
        return self.roll, self.pitch
