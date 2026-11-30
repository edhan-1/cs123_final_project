"""Checks of the jump-turn, without a robot: nothing moves and no ROS node is made.

    python3 robot/test_jump_turn.py

The first half needs nothing. The second half runs drive_agent.py's own code on a
stand-in robot; it needs ROS to import (source /opt/ros/jazzy/setup.bash and the
monorepo's install/local_setup.bash), and is skipped, loudly, without it.
"""

from __future__ import annotations

import asyncio
import math
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jump_turn as jt  # noqa: E402

passed = 0


def check(what: str, ok: bool, got="") -> None:
    global passed
    if not ok:
        print(f"FAIL  {what}  {got}")
        sys.exit(1)
    passed += 1
    print(f"ok    {what}")


# ------------------------------------------------------------ jump_turn.py
def quat(deg: float) -> tuple[float, float, float, float]:
    return math.cos(math.radians(deg) / 2), 0.0, 0.0, math.sin(math.radians(deg) / 2)


check("the heading reads a turn to the left as positive", abs(jt.heading_deg(*quat(30)) - 30) < 1e-6)
check("a turn across the +-180 seam counts as a small turn",
      abs(jt.turned_deg(-175, 175) - 10) < 1e-9 and abs(jt.turned_deg(175, -175) + 10) < 1e-9)

p = jt.JumpTurn(90, 114)
check("left is a positive command", p.command(0.0, 0.0) == 114)
check("it keeps turning until STOP_EARLY_DEG before the target", p.command(0.9, 90 - jt.STOP_EARLY_DEG - 1) == 114)
check("then it stops", p.command(1.0, 90 - jt.STOP_EARLY_DEG) == 0 and p.reached)
check("and never starts again, not even if it slides back", p.command(1.1, 40.0) == 0)

p = jt.JumpTurn(-90, 114)
check("right is a negative command", p.command(0.0, 0.0) == -114)
check("drifting the wrong way first does not stop it", p.command(0.3, 10.0) == -114)
check("right stops too", p.command(1.0, -85.0) == 0 and p.reached)

p = jt.JumpTurn(90, 114)
check("no heading: it stops and says why", p.command(0.5, None) == 0 and "IMU" in p.why_stopped)
check("and the heading coming back does not restart it", p.command(0.6, 10.0) == 0)

p = jt.JumpTurn(90, 114)
check("it gives up after MAX_S", p.command(jt.MAX_S + 0.01, 20.0) == 0 and "still turning" in p.why_stopped)
check("more than a quarter turn is cut to a quarter turn", jt.JumpTurn(200, 114).target == 90)

p = jt.JumpTurn(20, 114)
p.command(0.2, 15.0)
check("a small turn is done only once the jump is over", not p.done(0.3) and p.done(jt.MIN_S))


# ------------------------------------------------------------ drive_agent.py on a stand-in robot
try:
    import drive_agent as da
except ImportError as e:
    print(f"\nSKIPPED the drive_agent checks: {e} (source ROS first)")
    print(f"{passed} checks passed")
    sys.exit(0)


class FakeRobot:
    """Time passes only in sleep(); the body turns as it is told, a bit slower."""

    def __init__(self, turn_share: float = 0.7) -> None:
        self.t, self.yaw, self.wz, self.turn_share = 100.0, 170.0, 0.0, turn_share  # 170: it crosses the seam
        self.fallen, self.current, self.walk_since = None, None, 0.0
        self.state_now = self.state_after_queue = da.LOCOMOTION
        self.commands = asyncio.Queue()
        self.sent, self.published, self.jobs, self.switched = [], [], [], []
        self.imu_on, self.imu_frozen, self.read_at, self.subs = True, False, self.t, {}
        self.node = SimpleNamespace(create_subscription=lambda _t, topic, cb, _q: self.subs.update({topic: cb}))
        self.ref_pub = SimpleNamespace(publish=self.published.append)
        self.tricks = {"jump": da_tricks["jump"], da.BOW_TRICK: da_tricks[da.BOW_TRICK]}

    def now(self) -> float:
        return self.t

    async def sleep(self, s: float) -> None:
        await asyncio.sleep(0)
        for _ in range(max(1, round(s / 0.01))):
            self.t += 0.01
            self.yaw += self.wz * self.turn_share * 0.01
            if not self.imu_frozen:
                self.read_at = self.t
            if self.imu_on:
                if not self.imu_frozen:  # frozen: messages keep coming, with the last heading
                    self.seen_yaw = self.yaw
                w, x, y, z = quat(self.seen_yaw)
                self.subs["/imu_sensor_broadcaster/imu"](
                    SimpleNamespace(orientation=SimpleNamespace(w=w, x=x, y=y, z=z),
                                    angular_velocity=SimpleNamespace(x=0.0 if self.imu_frozen else self.t, y=0.0, z=0.0)))
            self.subs["/gemini_walk/imu_latency_seconds"](SimpleNamespace(data=0.007 + self.t - self.read_at))

    def send_speed(self, vx, vy, wz) -> None:
        self.wz = wz
        self.sent.append((self.t, vx, vy, wz))

    async def switch_to(self, controller):
        self.switched.append(controller)
        return da.Result(True, "ok")

    async def queue(self, name, job, seconds, then=None):
        self.jobs.append((name, job))


from tricks import load_tricks  # noqa: E402  (on the path once drive_agent is imported)

da_tricks = load_tricks()
said: list[str] = []
da.say = said.append


async def rig(**kw) -> tuple[FakeRobot, da.Driver]:
    r = FakeRobot(**kw)
    d = da.Driver(r)
    await r.sleep(0.1)  # the first headings
    said.clear()
    return r, d


async def agent_checks() -> None:
    for line, sign in (("jump_turn 90", 1), ("jump_turn -90", -1)):
        r, d = await rig()
        start = r.yaw
        await d.handle(line)
        check(f"{line}: one job queued", len(r.jobs) == 1 and not r.published, said)
        res = await r.jobs[0][1]()
        turned = r.yaw - start
        check(f"{line}: one jump is played", len(r.published) == 1)
        check(f"{line}: it turns the right way, about a quarter turn", 75 < sign * turned < 95, turned)
        check(f"{line}: never forward or sideways, never over the limit",
              all(vx == vy == 0 and abs(wz) <= da.LIMITS.wz_max for _, vx, vy, wz in r.sent))
        check(f"{line}: no turn before the jump is played", all(wz == 0 for t, _, _, wz in r.sent if t < 100.55))
        check(f"{line}: it ends standing still and says how far", r.wz == 0 and res.ok and "of 90 degrees" in res.message, res)

    r, d = await rig()
    for bad in ("jump_turn 0", "jump_turn 91", "jump_turn -200", "jump_turn nan"):
        await d.handle(bad)
    check("0, more than 90 and nan are refused", not r.jobs and len(said) == 4 and all(s.startswith("no ") for s in said), said)

    r, d = await rig()
    d.battery = (da.LOW_BATTERY_PCT - 1, 17.0)
    await d.handle("jump_turn 90")
    check("a low battery refuses it", not r.jobs and "battery" in said[-1], said)

    r, d = await rig()
    r.fallen = "gemini_walk"
    await d.handle("jump_turn 90")
    check("a fallen robot refuses it", not r.jobs and "fell" in said[-1], said)

    r, d = await rig()
    r.state_now = da.MOTORS_IDLE
    await d.handle("jump_turn 90")
    check("lying down refuses it", not r.jobs and "lying down" in said[-1], said)

    r, d = await rig()
    r.imu_on = False
    await r.sleep(0.5)
    await d.handle("jump_turn 90")
    check("no IMU refuses it", not r.jobs and "IMU" in said[-1], said)

    r, d = await rig()
    r.imu_frozen = True
    await r.sleep(1.0)
    await d.handle("jump_turn 90")
    check("a frozen IMU whose messages keep coming refuses it", not r.jobs and "frozen" in said[-1], said)
    r.imu_frozen = False
    await r.sleep(2.0)
    await d.handle("jump_turn 90")
    check("so does one that froze 2 s ago", not r.jobs and "froze" in said[-1], said)

    r, d = await rig()
    await d.handle("jump_turn 90")
    real = r.ref_pub.publish
    def publish_then_freeze(msg):  # the IMU freezes as the jump starts
        real(msg)
        r.imu_frozen = True
    r.ref_pub = SimpleNamespace(publish=publish_then_freeze)
    res = await r.jobs[0][1]()
    check("the IMU freezing mid-jump stops the turn", not res.ok and "IMU" in res.message and r.wz == 0, res)
    check("within about IMU_OLD_S", max(t for t, _, _, wz in r.sent if wz) < 100.6 + da.IMU_OLD_S + 0.2)

    r, d = await rig()
    await d.handle("jump_turn 90")
    real_publish = r.ref_pub.publish
    def publish_then_lose_imu(msg):  # the IMU goes quiet as the jump starts
        real_publish(msg)
        r.imu_on = False
    r.ref_pub = SimpleNamespace(publish=publish_then_lose_imu)
    res = await r.jobs[0][1]()
    check("the IMU going quiet mid-jump stops the turn", not res.ok and "IMU" in res.message and r.wz == 0, res)
    check("within about IMU_STALE_S", max(t for t, _, _, wz in r.sent if wz) < 100.6 + jt.IMU_STALE_S + 0.1)

    r, d = await rig(turn_share=0.0)  # held, or on a floor where it can't turn
    await d.handle("jump_turn 90")
    res = await r.jobs[0][1]()
    check("not turning at all: it gives up after MAX_S", not res.ok and r.wz == 0 and r.t < 100.6 + jt.MAX_S + 3, res)

    r, d = await rig()
    await d.handle("jump_turn 90")
    task = asyncio.create_task(r.jobs[0][1]())
    while not r.published:
        await asyncio.sleep(0)
    for _ in range(5):
        await asyncio.sleep(0)
    sent = len(r.sent)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    for _ in range(5):
        await asyncio.sleep(0)
    check("a stop cancels it mid-turn and it commands nothing more", task.cancelled() and len(r.sent) == sent)


async def finale_checks() -> None:
    walk, bow = da.LOCOMOTION_CONTROLLER, da_tricks[da.BOW_TRICK].controller
    r, d = await rig()
    start, t0 = r.yaw, r.t
    await d.handle("finale")
    check("finale: one job queued", len(r.jobs) == 1 and r.jobs[0][0] == da.FINALE, said)
    res = await r.jobs[0][1]()
    check("finale: one jump, a quarter turn to the right", len(r.published) == 1 and 75 < start - r.yaw < 95, start - r.yaw)
    check("finale: then the bow, then walking again", r.switched == [walk, bow, walk], r.switched)
    check("finale: it waits for the whole bow and says so", res.ok and "bow" in res.message and r.t - t0 > da_tricks[da.BOW_TRICK].play_time, res)

    r, d = await rig()
    await d.handle("finale")
    r.ref_pub = SimpleNamespace(publish=lambda _m: setattr(r, "imu_frozen", True))  # the IMU freezes in the jump
    res = await r.jobs[0][1]()
    check("finale: a jump-turn that went wrong means no bow", not res.ok and "no bow" in res.message and bow not in r.switched, (res, r.switched))

    for what, words, change in (
            ("no bow trick", "stand_downward_dog", lambda r, d: r.tricks.pop(da.BOW_TRICK)),
            ("a fallen robot", "no finale", lambda r, d: setattr(r, "fallen", "gemini_walk")),
            ("just stood up", "press s", lambda r, d: setattr(r, "walk_since", r.t - 1)),
            ("a low battery", "battery", lambda r, d: setattr(d, "battery", (da.LOW_BATTERY_PCT - 1, 17.0)))):
        r, d = await rig()
        change(r, d)
        await d.handle("finale")
        check(f"finale, {what}: refused, and says why", not r.jobs and said and said[-1].startswith("no ") and words in said[-1], said)

    r, d = await rig()
    stops = []

    async def stop(relax_playing_trick=False):
        stops.append(relax_playing_trick)
    r.immediate_stop = stop
    r.current, d.doing = object(), da.FINALE
    await d.handle("stop")
    check("finale: a stop in its jump asks for nothing to relax but a playing trick", stops == [True] and said[-1] == "ok stopped", (stops, said))
    r.state_now = da.MOTORS_IDLE
    await d.handle("stop")
    check("finale: a stop in its bow says the motors relaxed", said[-1] == "ok stopped: the motors relaxed", said)


asyncio.run(agent_checks())
asyncio.run(finale_checks())

# ------------------------------------------------------------ drive_both.py: the page's command -> the agents' line
import drive_both as db  # noqa: E402

lines: list[str] = []
ctl = db.Controller([SimpleNamespace(send=lines.append)])
ctl.on_message({"cmd": "jump_left"})
check("A sends jump_turn 90", lines == ["jump_turn 90"], lines)
ctl.on_message({"cmd": "jump_right"})
check("a second one within JUMP_GAP_S is dropped", lines == ["jump_turn 90"], lines)
ctl.jumped_at -= db.JUMP_GAP_S
ctl.on_message({"cmd": "jump_right"})
check("D sends jump_turn -90", lines == ["jump_turn 90", "jump_turn -90"], lines)
ctl.on_message({"cmd": "jump"})
check("a plain jump waits for JUMP_GAP_S after a jump-turn, too", len(lines) == 2, lines)
ctl.on_message({"cmd": "jump_turn 500"})
check("the page can't send its own angle", len(lines) == 2, lines)
ctl.jumped_at -= db.JUMP_GAP_S
ctl.on_message({"cmd": "finale"})
check("F sends finale", lines[2:] == ["finale"], lines)

print(f"\n{passed} checks passed")
