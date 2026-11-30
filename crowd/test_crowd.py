"""Checks of the crowd tilt, without a robot: nothing moves, no ROS.

    python3 crowd/test_crowd.py
"""

from __future__ import annotations

import asyncio
import math
import random
import sys
import wave
import xml.etree.ElementTree as ET
from pathlib import Path

import cv2
import numpy as np
from aiohttp.test_utils import TestClient, TestServer

sys.path.insert(0, str(Path(__file__).resolve().parent))
import body_tilt as bt  # noqa: E402
import crowd as cr  # noqa: E402
import games as gm  # noqa: E402
import server as sv  # noqa: E402
import tilter as tl  # noqa: E402

passed = 0


def check(what: str, ok, got="") -> None:
    global passed
    if not ok:
        print(f"FAIL  {what}  {got}")
        sys.exit(1)
    passed += 1
    print(f"ok    {what}")


# ------------------------------------------------------------ the average
c = cr.Crowd()
check("nobody: level", c.average(0.0) == (0, 0.0, 0.0))
c.heard(0.0, "a", 30, 0), c.heard(0.0, "b", -10, 20)
check("two phones: their average", c.average(0.1) == (2, 10.0, 10.0), c.average(0.1))
c.heard(0.2, "a", 5000, 0)
check("one phone counts for PHONE_MAX_DEG at most", c.average(0.2)[1] == 15.0, c.average(0.2))
check("not a number doesn't count", not c.heard(0.3, "c", math.nan, 0) and not c.heard(0.3, "c", math.inf, 0) and len(c.phones) == 2)
check("too often doesn't count", not c.heard(0.21, "a", 0, 0))
check("a phone gone quiet is forgotten", c.average(0.2 + cr.FORGET_S - 0.01)[0] == 1 and c.average(0.2 + cr.FORGET_S + 0.01)[0] == 0)
c = cr.Crowd()
for i in range(cr.MAX_PHONES + 20):
    c.heard(0.0, f"p{i}", 1, 1)
check("no more than MAX_PHONES", len(c.phones) == cr.MAX_PHONES)
check("and room again when they leave", c.heard(10.0, "new", 1, 1) and len(c.phones) == 1)

f, t, last, fastest, biggest = cr.Follower(), 0.0, (0.0, 0.0), 0.0, 0.0
for i in range(400):  # everybody throws their phones from corner to corner
    t += 0.05
    now = f.step(t, 30 * (-1) ** (i // 25), 30 * (-1) ** (i // 40))
    if i:
        fastest = max(fastest, abs(now[0] - last[0]) / 0.05, abs(now[1] - last[1]) / 0.05)
    biggest, last = max(biggest, math.hypot(*now)), now
check("Pupper leans no more than its biggest lean, whatever they do", biggest <= cr.PUPPER_PITCH_DEG + 1e-9, biggest)
check("and never sudden", fastest <= cr.SLEW_DEG_S + 1e-6, fastest)
f = cr.Follower()
for i in range(100):
    now = f.step(i * 0.05, 9, 0)
check("it settles on the average, degree for degree", abs(now[0] - 9) < 0.01 and now[1] == 0, now)
f = cr.Follower(cr.LEANS["small"])
for i in range(200):
    now = f.step(i * 0.05, 30, 30)
check("a small lean is small, and both at once is no more than one", bt.size(*now) <= 0.26 + 1e-9 and 0.25 < bt.size(*now), now)

# ------------------------------------------------------------ the geometry
xml = Path.home() / "pupperv3-monorepo/ros2_ws/src/pupper_v3_description/description/mujoco_xml/pupper_v3_complete.mjx.position.xml"
if xml.exists():
    bodies = {b.get("name"): b for b in ET.parse(xml).getroot().iter("body")}
    nums = lambda s: np.array([float(x) for x in s.split()])  # noqa: E731
    same = True
    for leg in bt.LEGS:
        for i, turn in enumerate(bt.TURN_M[leg[-1]], 1):
            b = bodies[f"leg_{leg}_{i}"]
            same &= np.abs(bt.matrix(nums(b.get("quat"))) - turn).max() < 1e-4
            same &= np.abs(nums(b.get("pos")) - np.array([bt.HIP[leg], (0, 0, 0), bt.KNEE][i - 1])).max() < 1e-9
        same &= np.abs(nums(bodies[f"leg_{leg}_3"].find("site").get("pos")) - bt.FOOT[leg[-1]]).max() < 1e-9
    check("the leg geometry is the robot model's", same)
else:
    print("skip  the robot model is not on this computer")
check("level is the standing pose", np.abs(bt.joints(0, 0) - bt.STAND).max() < 1e-9)
worst = 0.0
for a in np.linspace(0, 2 * np.pi, 36, endpoint=False):
    for s in (0.3, 0.7, 1.0):
        r, p = bt.MAX_ROLL * math.sin(a), bt.MAX_PITCH * math.cos(a)
        r, p = (x * s / bt.size(r, p) for x in (r, p))
        q, turn = bt.joints(r, p), bt.body(r, p)
        for i, leg in enumerate(bt.LEGS):
            worst = max(worst, np.abs(turn @ bt.foot(leg, q[3 * i:3 * i + 3]) + bt.shift(r, p) - bt.STAND_FEET[leg]).max())
check("every foot stays where it is, at every lean (1 mm)", worst < 1e-3, worst)
q, worst = bt.STAND, 0.0
for k in range(0, 3601):  # round and round, 0.1 of a turn's degree at a time, as the robot will: no jumps
    a = math.radians(k / 10 * 3)
    r, p = bt.MAX_ROLL * math.sin(a), bt.MAX_PITCH * math.cos(a)
    new = bt.joints(*(x * min(1, k / 400) / bt.size(r, p) for x in (r, p)), start=q)
    worst, q = max(worst, np.abs(new - q).max()), new
check("no joint ever jumps", worst < 0.03, worst)
right = bt.body(8, 0) @ np.array([0, -0.1, 0])
nose = bt.body(0, 8) @ np.array([0.1, 0, 0])
check("roll + is right side down, pitch + is nose down", right[2] < 0 and nose[2] < 0, (right, nose))
for bad in ((25, 0), (0, -32), (20, 25), (math.nan, 0)):
    try:
        bt.joints(*bad)
        check(f"{bad} is refused", False)
    except ValueError:
        check(f"{bad} is refused", True)

# standing still at the tilts' edge: is the weight inside the feet, and are the torques small? (no dynamics)
MASS, COM = bt.MASS, bt.COM
margin, torque, sag = 9.0, 0.0, 0.0
for a in np.linspace(0, 2 * np.pi, 24, endpoint=False):
    r, p = bt.MAX_ROLL * math.cos(a), bt.MAX_PITCH * math.sin(a)
    r, p = (x / bt.size(r, p) for x in (r, p))
    q, turn = bt.joints(r, p), bt.body(r, p)
    feet = np.array([turn @ bt.foot(leg, q[3 * i:3 * i + 3]) + bt.shift(r, p) for i, leg in enumerate(bt.LEGS)])
    com = turn @ COM + bt.shift(r, p)
    hull = feet[[0, 1, 3, 2], :2]
    for k in range(4):  # distance from the weight to each edge of the feet's outline
        e = hull[(k + 1) % 4] - hull[k]
        margin = min(margin, (e[0] * (com[1] - hull[k][1]) - e[1] * (com[0] - hull[k][0])) / np.linalg.norm(e))
    A = np.vstack([np.ones(4), feet[:, 0], feet[:, 1]])
    load = np.linalg.lstsq(A, MASS * 9.81 * np.array([1, com[0], com[1]]), rcond=None)[0]
    for i, leg in enumerate(bt.LEGS):
        tau = bt.jacobian(leg, q[3 * i:3 * i + 3]).T @ (turn.T @ np.array([0, 0, -load[i]]))
        torque, sag = max(torque, np.abs(tau).max()), max(sag, np.abs(tau).max() / tl.KP)
check(f"the biggest lean, any way: the weight is {100 * margin:.1f} cm inside the feet", margin > 0.03, margin)
up = bt.holding(bt.STAND, 0, 0)
force = sum(np.linalg.solve(bt.jacobian(leg, bt.STAND[3 * i:3 * i + 3]).T, -up[3 * i:3 * i + 3]) for i, leg in enumerate(bt.LEGS))
check("the holding torques hold up exactly the weight", np.abs(force - np.array([0, 0, bt.MASS * 9.81])).max() < 1e-6, force)
check("crowd.py and body_tilt.py agree on the biggest lean", (cr.PUPPER_ROLL_DEG, cr.PUPPER_PITCH_DEG, cr.ROUND) == (bt.MAX_ROLL, bt.MAX_PITCH, bt.ROUND) and max(cr.LEANS.values()) == 1.0)
check(f"standing torques at most {torque:.2f} Nm (the motors: 3), so joints sag at most {math.degrees(sag):.0f} degrees", torque < 1.5, torque)


# ------------------------------------------------------------ the motors' commands, on make-believe legs
class Legs:
    """Joints that follow their command with a lag (no gravity, no floor)."""

    def __init__(self) -> None:
        self.t, self.q, self.tilter, self.stuck = 100.0, bt.STAND + 0.05, tl.Tilter(), None
        self.tilted, self.joints_ok, self.imu_ok, self.log = None, True, True, []
        self.joints_at = self.imu_at = self.t

    def run(self, seconds: float, goal=None) -> None:
        for _ in range(round(seconds * 100)):
            self.t += 0.01
            if self.joints_ok:
                self.joints_at = self.t
            if self.imu_ok:
                self.imu_at = self.t
            if goal:
                self.tilter.aim(self.t, *goal)
            lean = [x + 0.7 for x in self.tilter.tilt] if self.tilted is None else self.tilted  # the body follows, a degree off
            out = self.tilter.tick(self.t, self.q, self.joints_at, bt.body(*lean)[2], self.imu_at)
            if out:
                q, kp, kd = out
                self.log.append((self.t, q.copy(), kp, kd))
                if kp:
                    self.q = self.q + (q - self.q) * 0.2
            if self.stuck is not None:
                self.q[4] = self.stuck


legs = Legs()
legs.run(1.0, (8, 0))
check("off: it sends nothing", not legs.log)
legs.tilter.start(legs.t, legs.q.copy())
legs.run(2.0, (0, 0))
check("it rises to level and follows", legs.tilter.phase == "following" and np.abs(legs.log[-1][1] - tl.Tilter.told_for(bt.STAND, 0, 0)).max() < 1e-6, legs.tilter.phase)
legs.run(2.0, (6, -3))
check("it goes where the crowd says", np.abs(legs.log[-1][1] - tl.Tilter.told_for(bt.joints(6, -3), 6, -3)).max() < 1e-3)
legs.run(2.0, (300, 0))
check("never more than the biggest lean, whoever asks", abs(legs.tilter.tilt[0] - bt.MAX_ROLL) < 1e-6 and legs.tilter.phase == "following", legs.tilter.tilt)
legs.tilter.aim(legs.t, math.nan, 0)
check("nan is ignored", abs(legs.tilter.goal[0] - bt.MAX_ROLL) < 1e-9)
for k in range(12):
    legs.run(0.3, (8, 0) if k % 2 else (-8, 0))
speed = max(np.abs(b[1] - a[1]).max() / 0.01 for a, b in zip(legs.log, legs.log[1:]))
check("no joint is told to move faster than MAX_RAD_S", speed <= tl.MAX_RAD_S + 1e-6, speed)
legs.run(2.0)
check("no word from the server: level", max(map(abs, legs.tilter.tilt)) < 1e-9 and legs.tilter.phase == "following")
legs.run(1.0, (8, 0))
legs.tilter.level(legs.t)
legs.run(tl.LEVEL_S + 0.2, (8, 0))
check("level: smoothly back to the standing pose, then done", legs.tilter.done(legs.t) == "level" and np.abs(legs.log[-1][1] - tl.Tilter.told_for(bt.STAND, 0, 0)).max() < 1e-3)

legs = Legs()
legs.tilter.start(legs.t, legs.q.copy())
legs.run(2.0, (0, 0))
legs.tilted = (-6.5, 0.0)
legs.run(1.0, (6.5, 0))
check("leaning as much as told, but the WRONG way: limp", legs.tilter.phase == "limp" and "from what it was told" in legs.tilter.why, (legs.tilter.phase, legs.tilter.why))

legs, rng = Legs(), random.Random(9)
legs.tilter.start(legs.t, legs.q.copy())
legs.run(2.0, (0, 0))
for k in range(60):  # from edge to edge, as fast as it goes: it never leaves what the legs can do
    legs.run(rng.uniform(0.1, 1.4), (rng.uniform(-60, 60), rng.uniform(-60, 60)))
check("thrown from edge to edge, it never goes limp by itself", legs.tilter.phase == "following", legs.tilter.why)

for what, word, break_it in (
        ("no joints", "joints", lambda x: setattr(x, "joints_ok", False)), ("no IMU", "IMU", lambda x: setattr(x, "imu_ok", False)),
        ("fallen", "tilt", lambda x: setattr(x, "tilted", (40.0, 0.0))), ("leaning 13 degrees when told 0", "tilt", lambda x: setattr(x, "tilted", (0.0, 13.0))), ("a tilt that is not a number", "not a number", lambda x: setattr(x, "tilted", (math.nan, 0.0))),
        ("a blocked joint", "leg_front_l_2", lambda x: setattr(x, "stuck", 1.2))):
    legs = Legs()
    legs.tilter.start(legs.t, legs.q.copy())
    legs.run(2.0, (0, 0))
    break_it(legs)
    legs.run(0.5, (4, 0))
    check(f"{what}: limp (no stiffness), and it says why", legs.tilter.phase == "limp" and word in legs.tilter.why and legs.log[-1][2:] == (0.0, tl.LIMP_KD), legs.tilter.why)
    legs.run(2.0, (4, 0))
    check(f"{what}: it stays limp, and is done", legs.tilter.phase == "limp" and legs.tilter.done(legs.t) == "limp")


# ------------------------------------------------------------ the games, with two pretend phones
NAMES = {"a": "Corgi", "b": "Beagle", "c": "Husky"}


def play(game, seconds: float, phones, t: float = 0.0) -> float:
    """Step a game 20 times a second. phones: a dict, or a function of the game."""
    for _ in range(round(seconds * 20)):
        t += 0.05
        game.step(t, phones(game) if callable(phones) else phones, NAMES)
    return t


def copier(a, b=(0.0, 0.0)):
    """Phone a is `a` away from the pose while matching; phone b stays at b."""
    return lambda g: {"a": (g.pose[0] + a[0], g.pose[1] + a[1]) if g.phase == "match" else (0.0, 0.0), "b": b}


g = gm.Copycat(random.Random(3))
play(g, 1.0, {})
check("copycat waits for a phone", g.phase == "ready" and g.goal == (0.0, 0.0) and "scan" in g.text)
t = play(g, gm.Copycat.READY_S + 0.2, copier((3, 0)), 1.0)
check("then Pupper strikes a lean, and woofs", g.phase == "strike" and math.hypot(*g.goal) > 20 and g.woofs == 1, (g.phase, g.goal))
check("the phones don't show each other's dots then", g.phone("a")["hide"])
t = play(g, gm.Copycat.STRIKE_S + gm.Copycat.MATCH_S + 0.2, copier((3, 0)), t)
check("the closest phone wins the round", g.phase == "result" and g.winner == "a" and g.scores == {"a": 1} and "Corgi" in g.text, (g.phase, g.winner, g.text))
check("its phone woofs and turns green, the other's doesn't", g.phone("a")["win"] and g.phone("a")["woofs"] == 1 and not g.phone("b")["win"] and g.phone("b")["woofs"] == 0)
check("each phone hears how far off it was", "3° off" in g.phone("a")["text"] and "off" in g.phone("b")["text"], g.phone("b"))
pose = g.pose
t = play(g, gm.Copycat.RESULT_S + gm.Copycat.READY_S + 0.3, copier((3, 0)), t)
check("the next pose is another one", g.round == 1 and g.pose != pose, (g.round, g.pose))
t = play(g, 70.0, copier((3, 0)), t)
check("after ROUNDS rounds: a champion, and Pupper stands level", g.phase == "over" and g.scores == {"a": 5} and g.winner == "a" and g.goal == (0.0, 0.0) and "top copycat" in g.text, g.text)

g = gm.Copycat(random.Random(4))
play(g, 80.0, lambda g: {w: (-g.pose[0] * k, -g.pose[1] * k) for w, k in (("a", 1.0), ("b", 0.5))})
check("nobody close: nobody wins", g.phase == "over" and not g.scores and "Pupper wins" in g.text, (g.scores, g.text))
g = gm.Copycat(random.Random(5))
play(g, 80.0, lambda g: {"a": (g.pose if g.phase == "match" and g.round % 2 == 0 else (0.0, 0.0)), "b": (g.pose if g.phase == "match" and g.round % 2 == 1 else (0.0, 0.0))})
check("alternate rounds are won by alternate phones", g.scores == {"a": 3, "b": 2}, g.scores)
g = gm.Copycat(random.Random(6))
play(g, 80.0, lambda g: {"a": (g.pose if g.phase == "match" and g.round < 2 else (0.0, 0.0)), "b": (g.pose if g.phase == "match" and 2 <= g.round < 4 else (0.0, 0.0))})
check("a tie is called a tie", g.scores == {"a": 2, "b": 2} and "tie" in g.text.lower() and g.winner is None and g.phone("a")["win"], g.text)
g = gm.Copycat(random.Random(7))
t = play(g, 6.0, copier((0, 0)))
play(g, 1.0, {}, t)
check("everybody leaving stops the round, level", g.phase == "ready" and g.goal == (0.0, 0.0))

g = gm.Sync()
play(g, 2.0, {"a": (20.0, 0.0)})
check("sync: one phone is not a crowd", g.held == 0 and "at least 2" in g.text, g.text)
play(g, 5.0, {"a": (20.0, 0.0), "b": (-20.0, 0.0)}, 2.0)
check("opposite ways: nothing unlocks", g.held == 0 and g.phase == "play")
play(g, 5.0, {"a": (3.0, 0.0), "b": (3.0, 0.0)}, 7.0)
check("hardly tilting doesn't count", g.held == 0)
t = play(g, 1.5, {"a": (20.0, 0.0), "b": (18.0, 6.0)}, 12.0)
check("together: it counts, the phones go green, and Pupper leans their way", 1.3 < g.held < 1.6 and g.phone("a")["win"] and g.goal[0] > 15, (g.held, g.goal))
t = play(g, 0.5, {"a": (20.0, 0.0), "b": (-18.0, 6.0)}, t)
check("breaking it runs the count down, faster", g.held < 0.7, g.held)
woofs, t = g.woofs, play(g, 3.0, {"a": (20.0, 0.0), "b": (18.0, 6.0)}, t)
check("held for HOLD_S: unlocked, with a woof on their phones", g.phase == "bow" and g.woofs == woofs + 1 and g.phone("a")["woofs"] == 1 and "UNLOCKED" in g.text, (g.phase, g.text))
t = play(g, 1.0, {"a": (20.0, 0.0), "b": (18.0, 6.0)}, t)
check("Pupper bows: nose down, whatever the phones say", g.goal == (0.0, 30.0), g.goal)
t = play(g, gm.Sync.BOW_S, {"a": (0.0, 0.0), "b": (0.0, 0.0)}, t)
check("then it is level, and it can be played again", g.phase == "rest" and g.goal == (0.0, 0.0))
play(g, 4.0, {"a": (0.0, 0.0), "b": (0.0, 0.0)}, t)
check("from the start", g.phase == "play" and g.held == 0)
ten = {f"p{i}": (20.0, 0.0) for i in range(8)} | {"x": (0.0, -20.0), "y": (-20.0, 0.0)}
g = gm.Sync()
play(g, 1.0, ten)
check("8 of 10 together is enough", g.held > 0.8 and len(g.matching) == 8)
g = gm.Sync()
play(g, 1.0, {k: v for k, v in ten.items() if k != "p0"})
check("7 of 9 is not", g.held == 0, len(g.matching))

c = cr.Crowd()
for i in range(60):
    c.heard(0.0, f"phone-{i:04d}", 0, 0)
check("every phone has its own dog's name", len(set(c.names.values())) == 60 and c.names["phone-0000"] == "Corgi")
for i in range(3000):
    c.heard(10.0 + i, f"later-{i:05d}", 0, 0)
check("names don't pile up", len(c.names) <= cr.MAX_NAMES + 1, len(c.names))

woof = Path("/tmp/crowd-test-woof.wav")
sv.make_woof(woof)
with wave.open(str(woof)) as w:
    data = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(float) / 32767
    rate = w.getframerate()
woof.unlink()
loud = [np.abs(data[int(a * rate):int(b * rate)]).mean() for a, b in ((0, 0.12), (0.26, 0.29), (0.3, 0.42))]
check("the woof is two barks with a gap, and doesn't clip", loud[0] > 0.05 and loud[2] > 0.05 and loud[1] < 0.3 * loud[0] and np.abs(data).max() <= 0.86, loud)

# ------------------------------------------------------------ the web pages
async def web_checks() -> None:
    check("only Average is on offer now", list(sv.GAMES) == ["average"])
    sv.GAMES.update(copycat=gm.Copycat, sync=gm.Sync)  # the others still work: they come back with one line in games.py
    show = sv.Show("https://example.org/")
    async with TestClient(TestServer(sv.public_app(show))) as phone, TestClient(TestServer(sv.screen_app(show))) as screen:
        path = f"/j/{show.word}"
        check("the QR code's page opens", (await phone.get(path)).status == 200)
        for bad in ("/", "/j/", "/j/wrong", "/j/wrong/tilt", "/state", "/go"):
            check(f"the phones' side has no {bad}", (await phone.get(bad)).status in (404, 405))
        check("nor the operator's buttons", (await phone.post("/go", headers={"X-Crowd": "1"})).status in (404, 405) and not show.live)
        lost = await phone.get("/")
        check("a wrong address is told, kindly, to scan again", lost.status == 404 and "Scan the code" in await lost.text())
        for i, (r, p) in enumerate(((30, 0), (-10, 20))):
            res = await phone.post(path + "/tilt", json={"id": f"phone-{i:04d}", "roll": r, "pitch": p})
            check(f"phone {i} is heard", res.status == 200 and (await res.json())["ok"])
        for bad in ('{"id": "x", "roll": 1, "pitch": 1}', '{"id": "<script>alert", "roll": 1, "pitch": 1}', '{"id": 5, "roll": 1, "pitch": 1}',
                    '{"id": "phone-0009", "roll": "a", "pitch": 1}', "[]", "not json", "", '{"id": "phone-0009", "roll": 1}', "[" * 200):
            check(f"refused: {bad[:34]!r}", (await phone.post(path + "/tilt", data=bad)).status == 400)
        check("refused: a huge one", (await phone.post(path + "/tilt", data="x" * 5000)).status in (400, 413))
        check("wrong word: refused", (await phone.post("/j/wrong/tilt", json={"id": "phone-0001", "roll": 1, "pitch": 1})).status == 404)
        line = show.tick(0.0)
        check("before Go, Pupper is told to stay level", line == "tilt 0.00 0.00" and not show.live, line)
        st = await (await screen.get("/state")).json()
        check("the screen shows the crowd", st["n"] in (0, 2) and st["link"].endswith(path), st)
        check("a page elsewhere can't press Go", (await screen.post("/go")).status == 403 and not show.live)
        check("Go", (await screen.post("/go", headers={"X-Crowd": "1"})).status == 200 and show.live)
        check("Level", (await screen.post("/level", headers={"X-Crowd": "1"})).status == 200 and not show.live)
        page = await (await phone.get(path)).text()
        check("the phone's page finds its woof", f'src="{path}/woof.js"' in page and (await phone.get(path + "/woof.js")).status == 200)
        check("and so does the screen; nobody without the word does", (await screen.get("/woof.js")).status == 200 and (await phone.get("/j/wrong/woof.js")).status == 404)
        check("a page elsewhere can't change the game", (await screen.post("/mode/sync")).status == 403 and show.mode == "average")
        check("the screen can", (await screen.post("/mode/sync", headers={"X-Crowd": "1"})).status == 200 and show.mode == "sync")
        check("an unknown game: no", (await screen.post("/mode/chess", headers={"X-Crowd": "1"})).status in (404, 405))
        await screen.post("/go", headers={"X-Crowd": "1"})
        barks, show.bark, t0 = [], lambda: barks.append(1), sv.time.monotonic()
        for i in range(80):  # two phones, the same way, for 4 s (make-believe time)
            show.crowd.phones = {p: (t0 + i * 0.05, 20.0, 0.0) for p in ("phone-0000", "phone-0001")}
            show.tick(t0 + i * 0.05)
        show.crowd.phones = {}
        answer = await (await phone.post(path + "/tilt", json={"id": "phone-0000", "roll": 20, "pitch": 0})).json()
        check("two phones in sync unlock the bow, and everybody woofs", show.game.phase == "bow" and answer["woofs"] == 1 and "UNLOCKED" in answer["text"] and barks, (show.game.phase, answer))
        check("a phone is told its name", answer["name"] == "Corgi", answer["name"])
        st = await (await screen.get("/state")).json()
        check("the screen hears about it", st["woofs"] >= 1 and st["mode"] == "sync" and "UNLOCKED" in st["text"], st)
        await screen.post("/mode/copycat", headers={"X-Crowd": "1"})
        answer2 = await (await phone.post(path + "/tilt", json={"id": "phone-0001", "roll": 0, "pitch": 0})).json()
        check("a new game doesn't woof for the old one", answer2["woofs"] == 1 and show.game.phase == "")
        await screen.post("/level", headers={"X-Crowd": "1"})
        answer = await (await phone.post(path + "/tilt", json={"id": "phone-0000", "roll": 0, "pitch": 0})).json()
        check("Level: the phones are told, and nothing plays", "isn't moving" in answer["text"] and not answer["win"] and show.tick(t0 + 9).startswith("tilt"))
        png = await (await screen.get("/qr.png")).read()
        text = cv2.QRCodeDetector().detectAndDecode(cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_GRAYSCALE))[0]
        check("the QR code says the link", text == show.link, text)
    show.play("average")
    show.live, show.mirror = True, True
    now = sv.time.monotonic()
    show.crowd.phones = {"a": (now, 30.0, 0.0)}
    for i in range(80):
        show.crowd.phones["a"] = (now + i * 0.05, 30.0, 0.0)
        line = show.tick(now + i * 0.05)
    check("mirror: their right is Pupper's left", show.out[0] < -5, line)


async def tunnel_checks() -> None:
    fake = Path("/tmp/crowd-test-cloudflared")
    fake.write_text("#!/bin/bash\necho '2026 INF Requesting new quick Tunnel on trycloudflare.com...'\necho $$ > /tmp/crowd-test-tunnel.pid\n"
                    "echo '2026 INF |  https://calm-dog-park-42.trycloudflare.com  |' >&2\nsleep 60\n")
    fake.chmod(0o755)
    show = sv.Show("")
    check("no tunnel yet: no link, no QR code", show.link == "")
    async with TestClient(TestServer(sv.screen_app(show))) as screen:
        check("the screen says so", (await screen.get("/qr.png")).status == 404 and (await (await screen.get("/state")).json())["link"] == "")
        ready, asked = asyncio.Event(), []

        async def live(host: str) -> None:  # the stand-in for the world's DNS
            asked.append(host)
            await ready.wait()
        task = asyncio.create_task(sv.tunnel(show, str(fake), 1, live))
        await asyncio.sleep(0.6)
        check("no QR code until the address is live", asked == ["calm-dog-park-42.trycloudflare.com"] and show.link == "", (asked, show.link))
        ready.set()
        for _ in range(100):
            await asyncio.sleep(0.05)
            if show.link:
                break
        check("the tunnel's address goes into the link", show.link == f"https://calm-dog-park-42.trycloudflare.com/j/{show.word}", show.link)
        png = await (await screen.get("/qr.png")).read()
        text = cv2.QRCodeDetector().detectAndDecode(cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_GRAYSCALE))[0]
        check("and the QR code", text == show.link, text)
        pid = int(Path("/tmp/crowd-test-tunnel.pid").read_text())
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await asyncio.sleep(0.3)
        check("quitting closes the tunnel", not Path(f"/proc/{pid}").exists() or "Z" in Path(f"/proc/{pid}/stat").read_text().split(")")[1][:3], pid)
        check("and the link is gone", show.link == "")
    fake.unlink()
    Path("/tmp/crowd-test-tunnel.pid").unlink()


asyncio.run(web_checks())
asyncio.run(tunnel_checks())
print(f"\n{passed} checks passed")
