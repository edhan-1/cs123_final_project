"""Checks of the handstand command, without a robot: nothing moves.

    python3 robot/test_handstand.py

ROS and the robot API are stand-ins here (nothing is imported from them, no ROS node is
made), so it is safe next to a live robot, and runs on a laptop too. What it can't check:
the trick policy itself (training/handstand_trick.ipynb does), and the real robot API.
"""

from __future__ import annotations

import asyncio
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent))


@dataclass
class Result:
    ok: bool
    message: str


api = ModuleType("robot_api")
api.Result, api.Robot = Result, object
api.FELL_MESSAGE, api.LLM_CMD_RATE, api.LIMITS = "it fell", 20.0, SimpleNamespace(wz_max=114.0)
api.LOCOMOTION, api.LOCOMOTION_CONTROLLER, api.MOTORS_IDLE, api.WALK_READY_S = "locomotion", "gemini_walk", "motors idle", 4.2
api.reference_message_data, api.state_name = lambda t: [], str
boot = ModuleType("bootstrap")
boot.add_paths = lambda: None
sys.modules.update({"robot_api": api, "bootstrap": boot})
for name in ("rclpy", "rclpy.signals", "sensor_msgs", "sensor_msgs.msg", "std_msgs", "std_msgs.msg"):
    sys.modules[name] = MagicMock()

import drive_agent as da  # noqa: E402

passed = 0


def check(what: str, ok: bool, got="") -> None:
    global passed
    if not ok:
        print(f"FAIL  {what}  {got}")
        sys.exit(1)
    passed += 1
    print(f"ok    {what}")


def trick(**kw):
    spec = dict(name="handstand", kind="policy", interactive=False, end_pose="standing",
                max_body_angle=math.radians(60), controller="trick_handstand", play_time=3.8)
    return SimpleNamespace(**{**spec, **kw})


class FakeRobot:
    """Time passes only in sleep(), where the IMU reports 100 times a second."""

    def __init__(self) -> None:
        self.t, self.fallen, self.current, self.walk_since = 100.0, None, None, 0.0
        self.state_now = self.state_after_queue = api.LOCOMOTION
        self.commands = asyncio.Queue()
        self.switched, self.jobs, self.stops = [], [], []
        self.imu_on, self.imu_frozen, self.on_imu, self.in_trick = True, False, None, lambda: None
        self.node = SimpleNamespace(create_subscription=lambda _t, _n, cb, _q: setattr(self, "on_imu", cb))
        self.tricks = {"handstand": trick()}

    def now(self) -> float:
        return self.t

    async def sleep(self, s: float) -> None:
        await asyncio.sleep(0)
        for _ in range(max(1, round(s / 0.01))):
            self.t += 0.01
            if self.imu_on:
                x = 0.0 if self.imu_frozen else self.t  # frozen: messages keep coming, all the same
                xyz = SimpleNamespace(x=x, y=0.0, z=0.0)
                self.on_imu(SimpleNamespace(orientation=SimpleNamespace(w=1.0, x=0.0, y=0.0, z=0.0), angular_velocity=xyz))
        self.in_trick()

    def send_speed(self, *_):
        pass

    async def switch_to(self, controller):
        self.switched.append(controller)
        return Result(True, "ok")

    async def immediate_stop(self, relax_playing_trick=False):
        self.stops.append(relax_playing_trick)

    async def queue(self, name, job, seconds, then=None):
        self.jobs.append((name, job, seconds))


said: list[str] = []
da.say = said.append


async def rig():
    r = FakeRobot()
    d = da.Driver(r)
    await r.sleep(1.0)
    said.clear()
    return r, d


async def refuses(what: str, words: str, change) -> None:
    r, d = await rig()
    res = change(r, d)
    if asyncio.iscoroutine(res):
        await res
    await d.handle("handstand")
    check(f"{what}: refused, and says why", not r.jobs and said and said[-1].startswith("no ") and words in said[-1], said)


async def main() -> None:
    r, d = await rig()
    await d.handle("handstand")
    check("standing still: one job queued", len(r.jobs) == 1, said)
    res = await r.jobs[0][1]()
    check("it plays the trick, then goes back to walking", r.switched == ["trick_handstand", "gemini_walk"], r.switched)
    check("it waits for the whole trick", r.t >= 101 + 3.8 + 0.3, r.t)
    check("it says it is done", res.ok and "standing" in res.message, res)
    check("the queue knows about how long it takes", r.jobs[0][2] >= 3.8)

    await refuses("no trick installed", "no handstand trick", lambda r, d: r.tricks.clear())
    await refuses("a raised tilt e-stop", "tilt e-stop is 75", lambda r, d: r.tricks.update(handstand=trick(max_body_angle=math.radians(75))))
    await refuses("a clip trick", "playback policy", lambda r, d: r.tricks.update(handstand=trick(interactive=True)))
    await refuses("a trick that ends lying", "ends standing", lambda r, d: r.tricks.update(handstand=trick(end_pose="lying")))
    await refuses("a fallen robot", "it fell", lambda r, d: setattr(r, "fallen", "gemini_walk"))
    await refuses("lying down", "lying down", lambda r, d: setattr(r, "state_now", api.MOTORS_IDLE))
    await refuses("a low battery", "battery", lambda r, d: setattr(d, "battery", (da.LOW_BATTERY_PCT - 1, 17.0)))
    await refuses("just stood up", "press s", lambda r, d: setattr(r, "walk_since", r.t - 1))

    async def frozen(r, d):
        r.imu_frozen = True
        await r.sleep(1.0)  # about one I2C timeout

    async def thawed(r, d):
        await frozen(r, d)
        r.imu_frozen = False
        await r.sleep(2.0)

    async def silent(r, d):
        r.imu_on = False
        await r.sleep(1.0)

    await refuses("a frozen IMU whose messages keep coming", "frozen", frozen)
    await refuses("an IMU that froze 2 s ago", "froze", thawed)
    await refuses("a silent IMU", "frozen", silent)

    r, d = await rig()  # lying with the motors off: standing up
    r.state_now, r.walk_since, r.imu_frozen = api.MOTORS_IDLE, None, True
    await r.sleep(2.7)  # a healthy IMU did this, lying still
    await d.handle("stand")
    check("lying still, the same reading for 2.7 s: it may stand up", len(r.jobs) == 1, said)
    r.jobs.clear()
    await r.sleep(da.STAND_FROZEN_S)
    await d.handle("stand")
    check("the same reading for longer than STAND_FROZEN_S: it may not", not r.jobs and "frozen" in said[-1], said)
    r.imu_frozen = False
    await r.sleep(0.1)
    await d.handle("stand")
    check("thawed: it may stand up again", len(r.jobs) == 1, said)
    r.state_now, r.walk_since = api.LOCOMOTION, r.t
    await r.sleep(5.0)
    r.jobs.clear()
    await d.handle("handstand")
    check("having lain still before standing up does not count as a freeze", len(r.jobs) == 1, said)

    r, d = await rig()
    d.imu_changed_at = None
    await d.handle("handstand")
    check("an IMU that never reported: refused", not r.jobs and "not reporting" in said[-1], said)

    r, d = await rig()
    await thawed(r, d)
    await r.sleep(da.IMU_CLEAR_S + 0.5)
    await d.handle("handstand")
    check("healthy again for IMU_CLEAR_S: allowed", len(r.jobs) == 1, said)

    r, d = await rig()
    r.imu_frozen = True
    await r.sleep(0.4)  # longer than a healthy IMU repeated itself (0.33 s)
    r.imu_frozen = False
    await r.sleep(0.1)
    await d.handle("handstand")
    check("a healthy IMU repeating itself for 0.4 s: allowed", len(r.jobs) == 1, said)

    r, d = await rig()
    await d.handle("handstand")
    start = r.t
    r.in_trick = lambda: setattr(r, "imu_frozen", r.t > start + 1.5)
    res = await r.jobs[0][1]()
    check("the IMU freezing mid-handstand relaxes the motors", not res.ok and "frozen" in res.message and r.switched[-1] is None, (res, r.switched))
    check("within about IMU_FROZEN_S", r.t < start + 1.5 + da.IMU_FROZEN_S + 0.2, r.t - start)

    r, d = await rig()
    await d.handle("handstand")
    start = r.t
    r.in_trick = lambda: r.t > start + 1.5 and setattr(r, "fallen", "trick_handstand")
    res = await r.jobs[0][1]()
    check("a fall is reported, and walking is not started on top of it", not res.ok and "fall" in res.message and r.switched == ["trick_handstand"], (res, r.switched))

    r, d = await rig()
    await d.handle("handstand")
    r.imu_frozen = True
    await r.sleep(1.0)  # between the check and the job
    res = await r.jobs[0][1]()
    check("the job checks the IMU again before it moves", not res.ok and not r.switched, (res, r.switched))

    r, d = await rig()
    d.doing, r.current = da.HANDSTANDING, object()
    await d.handle("stop")
    check("stop during a handstand relaxes the motors", r.stops == [True], r.stops)
    d.doing = "jumping"
    await d.handle("stop")
    check("stop during anything else is as before", r.stops == [True, False], r.stops)
    d.doing, r.current = da.HANDSTANDING, None
    await d.handle("stop")
    check("stop after a handstand is as before", r.stops == [True, False, False], r.stops)

    r, d = await rig()
    r.current, d.doing = object(), da.HANDSTANDING
    await d.handle("handstand")
    check("a second one while it plays is refused", not r.jobs and said[-1].startswith("no "), said)


asyncio.run(main())

try:
    import drive_both as db
except ImportError as e:
    print(f"\nSKIPPED the drive_both checks: {e}")
else:
    lines: list[str] = []
    ctl = db.Controller([SimpleNamespace(send=lines.append)])
    ctl.on_message({"cmd": "handstand"})
    ctl.on_message({"cmd": "handstand"})
    check("K sends one handstand; a second within JUMP_GAP_S is dropped", lines == ["handstand"], lines)
    ctl.on_message({"cmd": "jump"})
    check("a jump right after it is dropped, too", lines == ["handstand"], lines)

print(f"\n{passed} checks passed")
