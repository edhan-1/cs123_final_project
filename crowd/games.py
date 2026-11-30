"""The crowd's games: what Pupper leans to, what each phone says, and when to woof (no web, no ROS).

Tilts are in phone degrees (crowd.py's Follower makes them Pupper's, smaller and smooth).
A game is stepped 20 times a second with everybody's tilt, and answers:
  goal            (roll, pitch) for Pupper
  text, progress  for the big screen (progress 0 to 1)
  phone(id)       for one phone: its words, "win" (green), and its woof count (it woofs when that goes up)
  woofs           for the screen and Pupper's speaker: they woof when it goes up
"""

from __future__ import annotations

import math
import random

Phones = dict[str, tuple[float, float]]  # id -> (roll, pitch)
WORDS = {"right": (1, 0), "left": (-1, 0), "forward": (0, 1), "back": (0, -1), "forward and right": (0.7, 0.7),
         "forward and left": (-0.7, 0.7), "back and right": (0.7, -0.7), "back and left": (-0.7, -0.7)}


class Game:
    def __init__(self) -> None:
        self.goal = (0.0, 0.0)
        self.text, self.progress, self.woofs = "", 0.0, 0
        self.winner: str | None = None
        self.phase, self.since = "", None
        self.phone_woofs: dict[str, int] = {}

    def enter(self, now: float, phase: str) -> None:
        self.phase, self.since = phase, now

    def woof(self, *phones: str) -> None:
        self.woofs += 1
        for p in phones:
            self.phone_woofs[p] = self.phone_woofs.get(p, 0) + 1

    def phone(self, who: str) -> dict:
        return {"text": self.text, "win": self.winner == who, "woofs": self.phone_woofs.get(who, 0), "hide": False}

    def step(self, now: float, phones: Phones, names: dict[str, str]) -> None:
        raise NotImplementedError


class Average(Game):
    """Pupper leans to everybody's average."""

    def step(self, now: float, phones: Phones, names: dict[str, str]) -> None:
        n = len(phones)
        self.goal = (sum(t[0] for t in phones.values()) / n, sum(t[1] for t in phones.values()) / n) if n else (0.0, 0.0)
        self.text = "Scan the code to join." if n == 0 else "Pupper copies your phone." if n == 1 else f"Pupper leans to the average of {n} phones."


class Copycat(Game):
    """Pupper strikes a lean, everybody copies it with their phone, and the closest one wins the round."""

    ROUNDS, LEAN = 5, 25.0
    READY_S, STRIKE_S, MATCH_S, SCORE_S, RESULT_S = 2.5, 2.0, 5.0, 1.5, 4.0  # the last SCORE_S of MATCH_S count
    CLOSE = 12.0  # nobody wins the round if the closest is further off than this

    def __init__(self, rng: random.Random | None = None) -> None:
        super().__init__()
        self.rng, self.round, self.pose, self.word = rng or random.Random(), 0, (0.0, 0.0), ""
        self.errors: dict[str, list[float]] = {}
        self.scores: dict[str, int] = {}
        self.off: dict[str, float] = {}  # this round's result, per phone

    def step(self, now: float, phones: Phones, names: dict[str, str]) -> None:
        if self.phase == "":
            self.enter(now, "ready")
        t = now - self.since
        self.progress = 0.0
        if not phones and self.phase != "over":
            self.goal, self.winner, self.text = (0.0, 0.0), None, "Copycat: scan the code to join."
            self.enter(now, "ready")
        elif self.phase == "ready":
            self.goal, self.winner = (0.0, 0.0), None
            self.text = f"Round {self.round + 1} of {self.ROUNDS}. Hold your phones level and watch Pupper…"
            if t > self.READY_S:
                word = self.rng.choice([w for w in WORDS if w != self.word])
                self.word, self.pose = word, tuple(self.LEAN * x for x in WORDS[word])
                self.errors, self.off = {}, {}
                self.woof()
                self.enter(now, "strike")
        elif self.phase == "strike":
            self.goal, self.text = self.pose, "Watch Pupper!"
            if t > self.STRIKE_S:
                self.enter(now, "match")
        elif self.phase == "match":
            left = self.MATCH_S - t
            self.text, self.progress = f"Copy Pupper! {max(0, math.ceil(left))}", max(0.0, left / self.MATCH_S)
            if left <= self.SCORE_S:
                for who, (r, p) in phones.items():
                    self.errors.setdefault(who, []).append(math.hypot(r - self.pose[0], p - self.pose[1]))
            if left <= 0:
                self.finish_round(now, names)
        elif self.phase == "result":
            if t > self.RESULT_S:
                self.round += 1
                if self.round >= self.ROUNDS:
                    self.crown(now, names)
                else:
                    self.enter(now, "ready")
        elif self.phase == "over":
            self.goal = (0.0, 0.0)

    def finish_round(self, now: float, names: dict[str, str]) -> None:
        self.off = {who: sum(e) / len(e) for who, e in self.errors.items() if e}
        best = min(self.off, key=self.off.get, default=None)
        if best is not None and self.off[best] <= self.CLOSE:
            self.winner = best
            self.scores[best] = self.scores.get(best, 0) + 1
            self.text = f"It leaned {self.word}. {names.get(best, 'Somebody')} wins: {self.off[best]:.0f}° off!"
            self.woof(best)
        else:
            self.winner = None
            self.text = f"It leaned {self.word}. Nobody was close!"
        self.enter(now, "result")

    def crown(self, now: float, names: dict[str, str]) -> None:
        top = max(self.scores.values(), default=0)
        champions = [w for w, s in self.scores.items() if s == top and top]
        self.winner = champions[0] if len(champions) == 1 else None
        if not champions:
            self.text = "Nobody won a round. Pupper wins!"
        elif self.winner:
            self.text = f"{names.get(self.winner, 'Somebody')} is the top copycat, with {top}!"
        else:
            self.text = "A tie: " + " and ".join(names.get(w, "somebody") for w in champions) + f", {top} each!"
        self.woof(*champions)
        self.enter(now, "over")

    def phone(self, who: str) -> dict:
        out = super().phone(who)
        out["hide"] = self.phase in ("ready", "strike", "match")  # everybody's dot would give the answer away
        if self.phase == "result" and who in self.off:
            out["text"] = ("You win! " if self.winner == who else "") + f"You were {self.off[who]:.0f}° off."
        elif self.phase == "over":
            won = self.scores.get(who, 0)
            out["text"] = ("Top copycat! " if self.winner == who else "") + f"You won {won} round{'' if won == 1 else 's'}."
            out["win"] = bool(won) and won == max(self.scores.values())
        return out


class Sync(Game):
    """Everybody tilts the same way, together, for HOLD_S: then Pupper bows, and woofs."""

    SHARE, NEAR_DEG, TILT = 0.8, 35.0, 10.0  # this share of the phones, within NEAR_DEG of the same way, tilted at least TILT
    HOLD_S, MIN_PHONES = 3.0, 2
    BOW_S, REST_S = 4.0, 3.0

    def __init__(self) -> None:
        super().__init__()
        self.held, self.at, self.matching = 0.0, None, set()

    def agreeing(self, phones: Phones) -> tuple[set[str], tuple[float, float]]:
        """Who tilts the crowd's way, and that way (a unit vector). Found by asking each phone's way in turn."""
        ways = {w: (r / m, p / m) for w, (r, p) in phones.items() if (m := math.hypot(r, p)) >= self.TILT}
        best: set[str] = set()
        for x, y in ways.values():
            near = {w for w, (a, b) in ways.items() if a * x + b * y >= math.cos(math.radians(self.NEAR_DEG))}
            if len(near) > len(best):
                best = near
        x, y = sum(ways[w][0] for w in best), sum(ways[w][1] for w in best)
        size = math.hypot(x, y) or 1.0
        return best, (x / size, y / size)

    def step(self, now: float, phones: Phones, names: dict[str, str]) -> None:
        dt = 0.0 if self.at is None else min(0.2, max(0.0, now - self.at))
        self.at = now
        if self.phase == "":
            self.enter(now, "play")
        n, t = len(phones), now - self.since
        if self.phase == "play":
            self.matching, (x, y) = self.agreeing(phones)
            need = max(self.MIN_PHONES, math.ceil(self.SHARE * n - 1e-9))
            together = len(self.matching) >= need
            share = min(1.0, len(self.matching) / need)  # the more agree, the further it leans
            lean = min(25.0, sum(math.hypot(*phones[w]) for w in self.matching) / (len(self.matching) or 1)) * share
            self.goal = (lean * x, lean * y)
            self.held = min(self.HOLD_S, self.held + dt) if together else max(0.0, self.held - 2 * dt)
            self.progress = self.held / self.HOLD_S
            if n < self.MIN_PHONES:
                self.text = f"Sync needs at least {self.MIN_PHONES} phones. Scan the code!"
            elif together:
                self.text = f"Hold it together… {self.HOLD_S - self.held:.0f}"
            else:
                self.text = f"All tilt the same way! {len(self.matching)} of {need} agree."
            if together and self.held >= self.HOLD_S:
                self.woof(*self.matching)
                self.text = "UNLOCKED! Pupper bows to you."
                self.enter(now, "bow")
        elif self.phase == "bow":
            self.progress = 1.0
            self.goal = (0.0, 30.0) if 0.3 < t < self.BOW_S - 1.0 else (0.0, 0.0)  # nose down, hold, back up
            if t > self.BOW_S:
                self.held = 0.0
                self.woof()
                self.enter(now, "rest")
        elif self.phase == "rest":
            self.goal, self.progress, self.matching = (0.0, 0.0), 0.0, set()
            self.text = "Nice! Phones level… and again in a moment."
            if t > self.REST_S:
                self.enter(now, "play")

    def phone(self, who: str) -> dict:
        out = super().phone(who)
        out["win"] = who in self.matching  # green: you are with the crowd
        return out


GAMES = {"average": Average}  # the modes on offer. For all three: {"average": Average, "copycat": Copycat, "sync": Sync}
