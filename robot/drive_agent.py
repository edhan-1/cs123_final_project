"""Drive one Pupper from lines on stdin. drive_both.py starts one of these on each robot.

drive_both.py runs this here and, over ssh, on the other robot, and sends both
the same lines:

    stand            stand up in locomotion mode (about 4 s)
    speed VX VY WZ   walk: forward m/s, left m/s, counter-clockwise deg/s
    jump             jump in place (the gamepad's jump), only while standing still
    jump_turn DEG    jump and turn DEG degrees (positive: left, at most 90), only while standing
                     still: the same jump with a turn held, then steps round the rest (jump_turn.py)
    handstand        the handstand kick (gemini_pupper/tricks/handstand), only while standing
                     still: hind legs up for a moment, back on its feet, ready to walk
    finale           the jump-turn to the right, then a bow (gemini_pupper/tricks/stand_downward_dog),
                     only while standing still
    stop             stand still now
    lie              relax the motors: Pupper lies down
    hop_on           hop mode: the hop trick (gemini_pupper/tricks/hop) takes the legs and
                     waits in its bent-knee ready stance (only from standing still)
    hop              one small, fast hop, back to the ready stance (one more may wait in line)
    hop_off          stand back up from hop mode (s does too), ready to walk

It answers with lines of its own:  "state <words>" when its state changes,
"battery <percent> <volts>" every BATTERY_EVERY_S ("battery wall <volts>" on a
power supply), and "ok <what happened>" or "no <why not>" after a command.

What keeps it safe:
- The robot API (gemini_pupper/robot/robot_api.py) does the work, so the gamepad
  e-stop and fall detection work exactly as in the game.
- A speed is forgotten after HOLD_S. drive_both.py sends 20 a second; if it
  stops (it quit, the network dropped, ssh died), Pupper stands still.
- When stdin closes, Pupper stands still and this program ends.
- Speeds are clamped to MAX_* below, well inside the robot API's MoveLimits.
- Below LOW_BATTERY_PCT it won't stand up or jump (walking still works, to bring
  Pupper back). The robot's own battery monitor shuts the Pi down at 3.1 V a cell.
- A stop during the handstand or the bow relaxes the motors, because a trick policy plays
  on otherwise.
- The IMU can freeze and still send messages (see IMU_OLD_S). Then standing up, the
  jump-turn, the handstand and the finale are refused; a handstand or bow under way relaxes the motors.
- It refuses to start while the game server (port 8000) runs, or while another
  drive_agent runs: two programs giving the legs orders would fight.

Logs go to /tmp/gemini-pupper/drive.log.

    python3 robot/drive_agent.py --relax   relax the motors once and exit (robot/stop.sh
                                           uses it when no game server is there to do it)
"""

from __future__ import annotations

import asyncio
import fcntl
import logging
import math
import os
import re
import signal
import socket
import sys
import threading

import bootstrap
import rclpy
from rclpy.signals import SignalHandlerOptions
from sensor_msgs.msg import Imu
from std_msgs.msg import Float32, Float32MultiArray

bootstrap.add_paths()  # makes gemini_pupper/robot importable
from robot_api import (  # noqa: E402  (needs the path above)
    FELL_MESSAGE, LIMITS, LLM_CMD_RATE, LOCOMOTION, LOCOMOTION_CONTROLLER, MOTORS_IDLE, SAFE_GYRO_RAD_S, SAFE_TILT_DEG,
    WALK_READY_S, Result, Robot, state_name,
)
from tricks import REFERENCE_SETTLE_S, reference_message_data  # noqa: E402

from jump_turn import IMU_STALE_S, MAX_DEG, MAX_S, JumpTurn, heading_deg, turned_deg  # noqa: E402

MAX_VX = 0.4  # m/s forward or back
MAX_VY = 0.3  # m/s sideways
MAX_WZ = 60.0  # deg/s turning
JUMP_TURN_WZ = LIMITS.wz_max  # deg/s during a jump-turn only (114, what the policy was trained to); driving keeps MAX_WZ
JUMP_TURN_SETTLE_S = 1.0  # standing still after a jump-turn before the next command
HOLD_S = 0.3  # a speed not heard again within this is forgotten (drive_both sends one every 0.05 s)
LOG_DIR = "/tmp/gemini-pupper"
# The robot's battery script: prints "Battery:<tab>86%<tab>19.37V". 0% is 3.3 V a cell (16.5 V).
BATTERY_SCRIPT = os.path.expanduser("~/pupperv3-monorepo/robot/utils/check_batt_voltage.py")
BATTERY_EVERY_S = 10.0
LOW_BATTERY_PCT = 15  # below this: no standing up, no jumping, no hopping
HOP_TRICK = "hop"  # the clip trick hop mode plays: ready (loops), hop, stand_up (its exit clip)
HANDSTAND_TRICK = "handstand"  # the playback trick (training/handstand_trick.ipynb)
HANDSTANDING = "doing a handstand"  # the job's name, in words
BOW_TRICK = "stand_downward_dog"  # the finale's bow: the course's own trick
FINALE, FINALE_DEG = "jump-turning into a bow", 90.0  # the job's name, and how far it turns right
HANDSTAND_MAX_TILT_DEG = 60.0  # refuse a handstand whose tilt e-stop was raised past the standard one
# A frozen IMU: when its reads fail, the robot's driver goes on publishing the last sample, so
# messages keep coming. The same sample twice is no proof: standing still, a healthy IMU repeated
# itself for 1.15 s (29 Nov, the gyro read exactly 0 in 69% of its messages). But the driver
# stamps a reading only when one really arrives, and the leg controller that is running publishes
# how old its reading is: 7 ms as a rule, 12 ms at most (29 Nov). One I2C timeout makes it about 1 s.
IMU_AGE_TOPICS = [f"/{c}/imu_latency_seconds" for c in (LOCOMOTION_CONTROLLER, f"trick_{HANDSTAND_TRICK}")]
IMU_OLD_S = 0.2  # a reading older than this: frozen
IMU_AGE_HEARD_S = 0.3  # no word of the age for this long: no leg controller is running, or one is just starting
IMU_STILL_S = 2.0  # ... then the same sample for this long is all there is to go by
IMU_CLEAR_S = 10.0  # no handstand or jump-turn until this long after the last freeze
# Lying still with the motors off, a healthy IMU repeated itself for up to 2.7 s (same recording).
STAND_FROZEN_S = 5.0  # the same sample for this long: no standing up, the balance would be blind
# The course jump lands turned: pupper2 turned left 13-23 degrees in every jump (17 on
# average, 8 jumps, 2026-11-29). So after each jump, turn in place back to the heading
# from before it (the IMU's yaw), until within FACE_TOLERANCE_DEG or for FACE_MAX_S at most.
FACE_TOLERANCE_DEG = 3.0
FACE_MAX_S = 2.0
FACE_WZ = 45.0  # deg/s at most while turning back (the arrow keys' turn; under MAX_WZ)
FACE_MIN_WZ = 15.0  # deg/s at least, so the last few degrees still happen
FACE_SETTLE_S = 0.3  # the policy coasts on a little after the last turn command: wait, then look again
# The quick jump: the robot API's play_reference_trick, without its fixed waits. It
# checks the controllers (~0.2 s), stands still 0.5 s, and waits 1.2 s after the jump
# whether Pupper has landed or not. The agent already knows Pupper is standing in the
# walking controller (can_walk), so it only makes sure Pupper has been still for
# STILL_BEFORE_S, and after the jump waits until the IMU says it has landed and is still.
STILL_BEFORE_S = 0.5  # no speed for this long before a jump (the robot API's settle)
LANDED_STILL_S = 0.15  # landed: level (SAFE_TILT_DEG) and not turning (SAFE_GYRO_RAD_S) for this long


def wrap_deg(a: float) -> float:
    """An angle in degrees, between -180 and 180."""
    return (a + 180.0) % 360.0 - 180.0


def say(line: str) -> None:
    """One line to drive_both.py."""
    print(line, flush=True)


def clamp(value: float, limit: float) -> float:
    return max(-limit, min(limit, value))


def port_in_use(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


class Driver:
    """Turns drive_both.py's lines into robot API calls."""

    def __init__(self, robot: Robot) -> None:
        self.robot = robot
        self.speed = (0.0, 0.0, 0.0)
        self.speed_at = -1.0  # when the last speed line came
        self.moved_at = -1.0  # when the last speed that wasn't zero came
        self.doing = ""  # the job running now, in words ("standing up", "jumping", ...)
        self.battery = None  # (percent, volts) from the last reading; None until read, or on a power supply
        self.heading = None  # (when, degrees): the newest heading from the IMU, for the jump-turn
        self.imu_sample, self.imu_changed_at = None, None  # the newest sample, and when it last changed
        self.imu_age, self.imu_age_at = None, None  # how old the running controller's reading is (s), and when it said so
        self.imu_froze_at = None  # when the last freeze was seen
        self.yaw = None  # the body's heading from the IMU, degrees counter-clockwise; None until heard
        robot.node.create_subscription(Imu, "/imu_sensor_broadcaster/imu", self.on_imu, 10)
        for topic in IMU_AGE_TOPICS:
            robot.node.create_subscription(Float32, topic, self.on_imu_age, 10)

    def on_imu(self, msg: Imu) -> None:
        q = msg.orientation
        now = self.robot.now()
        self.yaw = heading_deg(q.w, q.x, q.y, q.z)
        self.heading = (now, self.yaw)
        g = msg.angular_velocity
        sample = (q.w, q.x, q.y, q.z, g.x, g.y, g.z)
        if sample != self.imu_sample:
            self.imu_sample, self.imu_changed_at = sample, now

    def on_imu_age(self, msg: Float32) -> None:
        if msg.data <= 0.0:  # exactly 0 means the controller can't tell
            return
        self.imu_age, self.imu_age_at = msg.data, self.robot.now()
        if msg.data > IMU_OLD_S:
            self.imu_froze_at = self.imu_age_at

    def imu_age_heard(self) -> bool:
        return self.imu_age_at is not None and self.robot.now() - self.imu_age_at < IMU_AGE_HEARD_S

    def imu_frozen(self) -> str:
        """Why the IMU is frozen or silent right now, or ""."""
        now = self.robot.now()
        if self.imu_changed_at is None or now - self.heading[0] > IMU_STALE_S:
            return "the IMU is not reporting"
        if self.imu_age_heard():
            return f"the IMU is frozen (its last reading is {self.imu_age:.1f} s old)" if self.imu_age > IMU_OLD_S else ""
        still = now - self.imu_changed_at
        return f"the IMU is frozen (the same reading for {still:.1f} s)" if still > IMU_STILL_S else ""

    def imu_trouble(self) -> str:
        """Why the IMU can't be trusted to start a handstand or a jump-turn, or "" if it looks fine."""
        now = self.robot.now()
        if frozen := self.imu_frozen():
            return frozen
        if not self.imu_age_heard():
            return "can't tell whether the IMU is frozen (no word of how old its readings are)"
        if self.imu_froze_at is not None and now - self.imu_froze_at < IMU_CLEAR_S:
            return f"the IMU froze {now - self.imu_froze_at:.0f} s ago (wait {IMU_CLEAR_S:g} s, or check I2C)"
        return ""

    def heading_now(self) -> float | None:
        """The heading in degrees, or None if the IMU has gone quiet, or frozen (see IMU_OLD_S)."""
        return None if self.imu_frozen() else self.heading[1]

    def imu_blind(self) -> str:
        """Why it must not stand up: the IMU has said nothing new for STAND_FROZEN_S, or ""."""
        if self.imu_changed_at is None:
            return "the IMU is not reporting (it may be starting: try again in a few seconds)"
        still = self.robot.now() - self.imu_changed_at
        return f"the IMU is frozen (the same reading for {still:.0f} s): check I2C (robot/preflight.py)" if still > STAND_FROZEN_S else ""

    async def quick_jump(self, trick) -> Result:
        """The jump trick, as play_reference_trick plays it but without its fixed waits."""
        r = self.robot
        r.send_speed(0.0, 0.0, 0.0)
        still = r.now() - max(self.moved_at, self.speed_at if any(self.speed) else -1.0)
        if still < STILL_BEFORE_S:
            await asyncio.sleep(STILL_BEFORE_S - still)  # it was walking: settle first
        data = reference_message_data(trick)
        r.ref_pub.publish(Float32MultiArray(data=data))
        await asyncio.sleep(data[0])  # the reference's playback_s
        end = r.now() + REFERENCE_SETTLE_S
        while r.now() < end and not r.fallen:  # landed and still: then it's done
            recent = [s for s in r.imu if s[0] >= r.now() - LANDED_STILL_S]
            if len(recent) >= 3 and all(tilt < SAFE_TILT_DEG and gyro < SAFE_GYRO_RAD_S for _, tilt, gyro in recent):
                break
            await asyncio.sleep(0.02)
        if r.fallen:
            return Result(False, f"{trick.name} ended in a fall: {FELL_MESSAGE}")
        return Result(True, f"played {trick.name}")

    async def face(self, heading: float) -> float:
        """Turn in place back to heading (degrees, the IMU's yaw): faster the further off,
        until within FACE_TOLERANCE_DEG once it has stopped coasting (FACE_SETTLE_S), for
        FACE_MAX_S at most. Returns how far off it ended, settled."""
        r = self.robot
        end = r.now() + FACE_MAX_S
        while r.now() < end and not r.fallen:
            off = wrap_deg(heading - self.yaw)
            if abs(off) <= FACE_TOLERANCE_DEG:
                r.send_speed(0.0, 0.0, 0.0)
                await asyncio.sleep(FACE_SETTLE_S)
                off = wrap_deg(heading - self.yaw)
                if abs(off) <= FACE_TOLERANCE_DEG:
                    return off  # settled within it
                continue  # it coasted past: correct again, gently
            wz = max(FACE_MIN_WZ, min(FACE_WZ, 2.5 * abs(off)))
            r.send_speed(0.0, 0.0, math.copysign(wz, off))
            await asyncio.sleep(1 / LLM_CMD_RATE)
        r.send_speed(0.0, 0.0, 0.0)
        return wrap_deg(heading - self.yaw)

    # ------------------------------------------------------------ what Pupper can do now
    def busy(self) -> bool:
        return self.robot.current is not None or not self.robot.commands.empty()

    def can_walk(self) -> bool:
        """Standing in locomotion mode, nothing else running, and the policy has faded in."""
        r = self.robot
        ready = r.walk_since is not None and r.now() - r.walk_since >= WALK_READY_S
        return r.state_now == LOCOMOTION and not r.fallen and not self.busy() and ready

    def battery_too_low(self) -> str:
        """Why the battery is too low to stand up or jump, or "" if it is fine (or unknown)."""
        if self.battery and self.battery[0] < LOW_BATTERY_PCT:
            pct, volts = self.battery
            return f"battery {pct}% ({volts:.2f} V) is below {LOW_BATTERY_PCT}%: charge it first"
        return ""

    def describe(self) -> str:
        r = self.robot
        if r.fallen:
            return "FALLEN: set it upright, then press s"
        if self.busy():
            return self.doing or "busy"
        if self.can_walk():
            return "standing, ready to walk"
        if r.state_now == LOCOMOTION:
            return "standing (press s before walking)"
        if r.state_now == MOTORS_IDLE:
            return "lying down (press s to stand up)"
        if r.tricks.get("bamboo") is not None and r.state_now is r.tricks.get("bamboo"):
            return "bamboo mode: ready"
        if r.state_now is r.tricks.get(HOP_TRICK):
            return "hop mode: ready (space hops; H or S stands up)"
        return f"in {state_name(r.state_now)} (press s to stand up)"

    # ------------------------------------------------------------ the commands
    async def queue(self, doing: str, job, seconds: float, then=LOCOMOTION) -> None:
        """Run job through the robot's queue, and report how it went."""
        async def reported():
            res = await job()
            say(f"{'ok' if res.ok else 'no'} {doing}: {res.message}")
            return res

        self.doing = doing
        await self.robot.queue(doing, reported, seconds, then=then)

    async def handle(self, line: str) -> None:
        words = line.split()
        if not words:
            return
        cmd, args = words[0], words[1:]
        r = self.robot
        if cmd == "speed" and len(args) == 3:
            vx, vy, wz = (float(a) for a in args)
            self.speed = (clamp(vx, MAX_VX), clamp(vy, MAX_VY), clamp(wz, MAX_WZ))
            self.speed_at = r.now()
            if any(self.speed):
                self.moved_at = r.now()
        elif cmd == "stop":
            self.speed = (0.0, 0.0, 0.0)
            playing = self.busy() and self.doing in (HANDSTANDING, FINALE)
            finale = playing and self.doing == FINALE
            await r.immediate_stop(relax_playing_trick=playing)
            # the finale's jump just ends, standing (no trick is playing); its bow relaxes
            relaxed = playing and (not finale or r.state_now == MOTORS_IDLE)
            say("ok stopped: the motors relaxed" if relaxed else "ok stopped")
        elif cmd == "stand":  # after a fall, switch_to first checks that Pupper is upright and still
            if self.busy():
                say(f"no stand up: busy ({self.doing})")
                return
            if self.battery_too_low():
                say(f"no stand up: {self.battery_too_low()}")
                return
            if self.imu_blind():
                say(f"no stand up: {self.imu_blind()}")
                return
            await self.queue("standing up", lambda: r.switch_to(LOCOMOTION_CONTROLLER), WALK_READY_S)
        elif cmd == "jump":
            if r.fallen:
                say(f"no jump: {FELL_MESSAGE}")
            elif not self.can_walk():
                say(f"no jump: {self.describe()}")
            elif self.battery_too_low():
                say(f"no jump: {self.battery_too_low()}")
            else:
                trick = r.tricks.get("jump")
                if trick is None:
                    say(f"no jump: no jump trick in gemini_pupper/tricks (have {list(r.tricks)})")
                    return
                async def jump_and_face_back() -> Result:
                    before = self.yaw
                    res = await self.quick_jump(trick)
                    if not res.ok or r.fallen or before is None or self.yaw is None:
                        return res
                    turned = wrap_deg(self.yaw - before)
                    off = await self.face(before)
                    return Result(True, f"{res.message}; it landed turned {turned:+.0f} deg (+ left), "
                                        f"turned back to {off:+.0f} deg (settled)")
                await self.queue("jumping", jump_and_face_back, trick.total_time + FACE_MAX_S)
        elif cmd == "jump_turn" and len(args) == 1:
            await self.jump_turn(float(args[0]))
        elif cmd == "handstand":
            await self.handstand()
        elif cmd == "finale":
            await self.finale()
        elif cmd in ("bamboo_on", "bamboo_forward", "bamboo_backward", "bamboo_off"):
            await self.bamboo_mode(cmd)
        elif cmd in ("hop_on", "hop", "hop_off"):
            await self.hop_mode(cmd)
        elif cmd == "lie":
            self.speed = (0.0, 0.0, 0.0)
            await r.immediate_stop()
            self.doing = "lying down"
            await r.queue("lying down", lambda: r.switch_to(None), 1.0, then=MOTORS_IDLE)
        else:
            say(f"no unknown command: {line.strip()}")

    async def jump_turn(self, degrees: float) -> None:
        """The course jump with a turn held during it, then steps round to the target.
        Like the jump, it checks now, and the job checks again when it runs."""
        r = self.robot
        trick = r.tricks.get("jump")
        if not 1.0 <= abs(degrees) <= MAX_DEG:  # also refuses nan
            say(f"no jump-turn: {degrees:g} degrees (needs 1 to {MAX_DEG:g}, left or right)")
        elif r.fallen:
            say(f"no jump-turn: {FELL_MESSAGE}")
        elif not self.can_walk():
            say(f"no jump-turn: {self.describe()}")
        elif self.battery_too_low():
            say(f"no jump-turn: {self.battery_too_low()}")
        elif trick is None:
            say(f"no jump-turn: no jump trick in gemini_pupper/tricks (have {list(r.tricks)})")
        elif self.heading_now() is None:
            say("no jump-turn: the IMU is not reporting the heading (or is frozen), so it can't tell when to stop")
        elif self.imu_trouble():
            say(f"no jump-turn: {self.imu_trouble()}")
        else:
            self.speed = (0.0, 0.0, 0.0)
            await self.queue(f"jump-turning {'left' if degrees > 0 else 'right'}",
                             lambda: self.jump_turn_job(trick, degrees), 0.5 + MAX_S + JUMP_TURN_SETTLE_S)

    async def jump_turn_job(self, trick, degrees: float) -> Result:
        r = self.robot
        res = await r.switch_to(LOCOMOTION_CONTROLLER)  # from here to the publish: what play_reference_trick does
        if not res.ok:
            return res
        r.send_speed(0, 0, 0)
        await r.sleep(0.5)  # settle, standing still
        before = self.heading_now()
        if before is None:
            return Result(False, "no jump-turn: the IMU stopped reporting the heading")
        plan = JumpTurn(degrees, JUMP_TURN_WZ)
        turned, last = 0.0, before
        start = r.now()
        r.ref_pub.publish(Float32MultiArray(data=reference_message_data(trick)))
        while True:  # a stop, a fall or the e-stop cancels this job, and the queue then sends zero speed
            t = r.now() - start
            heading = self.heading_now()
            if heading is not None:  # add up the small steps, so it counts past the +-180 seam
                turned, last = turned + turned_deg(heading, last), heading
            r.send_speed(0, 0, plan.command(t, None if heading is None else turned))
            if plan.done(t):
                break
            await r.sleep(1 / LLM_CMD_RATE)
        r.send_speed(0, 0, 0)
        await r.sleep(max(JUMP_TURN_SETTLE_S, trick.total_time - t))  # never shorter than a plain jump
        if r.fallen:
            return Result(False, f"the jump-turn ended in a fall: {FELL_MESSAGE}")
        heading = self.heading_now()
        if heading is not None:
            turned += turned_deg(heading, last)
        did = f"turned {abs(turned):.0f} of {abs(degrees):.0f} degrees {'left' if turned > 0 else 'right'}"
        if plan.why_stopped:
            return Result(False, f"jump-turn stopped early ({did}): {plan.why_stopped}")
        return Result(True, f"jump-turn done: {did}")

    async def handstand(self) -> None:
        """The handstand kick: a playback trick, played once. Like the jump, it checks now,
        and the job checks the IMU again when it runs."""
        r = self.robot
        trick = r.tricks.get(HANDSTAND_TRICK)
        if trick is None:
            say(f"no handstand: no {HANDSTAND_TRICK} trick in gemini_pupper/tricks"
                " (train it with training/handstand_trick.ipynb, then robot/get_trick.py)")
        elif trick.kind != "policy" or trick.interactive or trick.end_pose != "standing":
            say("no handstand: the trick must be a playback policy that ends standing")
        elif math.degrees(trick.max_body_angle) > HANDSTAND_MAX_TILT_DEG + 0.01:
            say(f"no handstand: its tilt e-stop is {math.degrees(trick.max_body_angle):.0f} degrees"
                f" (at most {HANDSTAND_MAX_TILT_DEG:g})")
        elif why := self.cant_start():
            say(f"no handstand: {why}")
        else:
            self.speed = (0.0, 0.0, 0.0)
            await self.queue(HANDSTANDING, lambda: self.playback_job(trick, "handstand"), trick.play_time + 0.3 + WALK_READY_S)

    def cant_start(self) -> str:
        """Why a trick can't start now (fallen, not standing still, battery, IMU), or ""."""
        if self.robot.fallen:
            return FELL_MESSAGE
        if not self.can_walk():
            return self.describe()
        return self.battery_too_low() or self.imu_trouble()

    async def playback_job(self, trick, what: str) -> Result:
        """Play a playback trick once, then walk again. The IMU is checked again here, and all along."""
        r = self.robot
        if self.imu_trouble():
            return Result(False, f"no {what}: {self.imu_trouble()}")
        res = await r.switch_to(trick.controller)  # the trick takes the legs, and plays
        if not res.ok:
            return res
        start, end = r.now(), r.now() + trick.play_time + 0.3
        while r.now() < end:  # a fall or the e-stop cancels this job
            if r.fallen:
                return Result(False, f"the {what} ended in a fall: {FELL_MESSAGE}")
            froze = self.imu_froze_at is not None and self.imu_froze_at >= start  # even for a moment
            if trouble := self.imu_frozen() or (froze and "the IMU froze"):  # the policy can't balance on an old reading
                await r.switch_to(None)
                return Result(False, f"{trouble}, so the motors relaxed (press s to stand up)")
            await r.sleep(1 / LLM_CMD_RATE)
        if r.fallen:
            return Result(False, f"the {what} ended in a fall: {FELL_MESSAGE}")
        res = await r.switch_to(LOCOMOTION_CONTROLLER)
        if not res.ok:
            return Result(False, f"did a {what}, but could not go back to walking: {res.message}")
        return Result(True, f"did a {what}; standing")

    async def finale(self) -> None:
        """A jump-turn to the right, then the bow (the course's downward dog), as one job."""
        r = self.robot
        jump, bow = r.tricks.get("jump"), r.tricks.get(BOW_TRICK)
        if jump is None or bow is None:
            say(f"no finale: it needs the jump and {BOW_TRICK} tricks in gemini_pupper/tricks")
        elif bow.kind != "policy" or bow.interactive or bow.end_pose != "standing":
            say("no finale: the bow must be a playback policy that ends standing")
        elif why := self.cant_start():
            say(f"no finale: {why}")
        else:
            self.speed = (0.0, 0.0, 0.0)

            async def job() -> Result:
                turn = await self.jump_turn_job(jump, -FINALE_DEG)
                if not turn.ok:
                    return Result(False, f"no bow: {turn.message}")
                took = await self.playback_job(bow, "bow")
                return Result(took.ok, f"{turn.message}; {took.message}")
            await self.queue(FINALE, job, 0.5 + MAX_S + JUMP_TURN_SETTLE_S + bow.play_time + 0.3 + WALK_READY_S)

    async def bamboo_mode(self, cmd: str) -> None:
        r = self.robot
        trick = r.tricks.get("bamboo")
        if trick is None:
            say("no bamboo: trick not loaded")
            return
        if r.fallen or self.busy():
            say("no bamboo: " + self.describe())
            return
        if cmd == "bamboo_off":
            if r.state_now is not trick:
                say("no bamboo: not in bamboo mode")
                return
            self.speed = (0.0, 0.0, 0.0)
            await self.queue("standing up from bamboo", lambda: r.switch_to(LOCOMOTION_CONTROLLER),
                             trick.clip_length(trick.exit_clip) + WALK_READY_S)
            return
        if self.battery_too_low():
            say("no bamboo: " + self.battery_too_low())
            return
        # No movement queued while a clip plays. Never arm from moving locomotion.
        if cmd == "bamboo_on":
            if not self.can_walk() or any(self.speed) or r.now() - self.moved_at < STILL_BEFORE_S:
                say("no bamboo: stand still first")
                return
            self.speed = (0.0, 0.0, 0.0)
            async def enter() -> Result:
                res = await r.switch_to(trick.controller)
                if not res.ok:
                    return res
                await r.sleep(trick.play_time + 0.3)
                return Result(not r.fallen, FELL_MESSAGE if r.fallen else "bamboo ready")
            await self.queue("getting ready for bamboo", enter, trick.play_time + 0.3, then=trick)
            return
        if r.state_now is not trick or r.state_after_queue is not trick:
            say("no bamboo: enter bamboo mode first")
            return
        clip = {"bamboo_forward": "hop_forward", "bamboo_backward": "hop_backward"}[cmd]
        async def one() -> Result:
            if r.fallen or r.state_now is not trick or self.battery_too_low():
                return Result(False, "bamboo no longer ready")
            return await r.play_clip(trick, clip)
        await self.queue("bamboo " + clip, one, trick.clip_time_estimate(clip), then=trick)

    async def hop_mode(self, cmd: str) -> None:
        """hop_on, hop and hop_off: the hop trick, like the lab's play_trick and interactive_action.
        Each checks now (state_after_queue: where Pupper will be when its job runs), and the
        job checks again (state_now), because a stop or a fall can come in between."""
        r = self.robot
        trick = r.tricks.get(HOP_TRICK)
        if trick is None:
            say(f"no hop mode: no {HOP_TRICK} trick in gemini_pupper/tricks (fetch it with robot/get_trick.py)")
            return
        in_hop = r.state_after_queue is trick
        if cmd == "hop_on":
            if in_hop:
                say("ok already in hop mode")
            elif not self.can_walk():
                say(f"no hop mode: {self.describe()}")
            elif self.battery_too_low():
                say(f"no hop mode: {self.battery_too_low()}")
            else:
                async def enter() -> Result:
                    res = await r.switch_to(trick.controller)  # the trick takes the legs: get_ready, then ready
                    if not res.ok:
                        return res
                    await r.sleep(trick.play_time + 0.3)
                    if r.fallen:
                        return Result(False, FELL_MESSAGE)
                    return Result(True, "in hop mode, in the ready stance")
                await self.queue("getting ready to hop", enter, trick.play_time + 0.3, then=trick)
        elif cmd == "hop":
            if not in_hop:
                say("no hop: turn hop mode on first (H)")
            elif not r.commands.empty():
                say("no hop: one is already waiting")  # one playing and one waiting is enough
            elif self.battery_too_low():
                say(f"no hop: {self.battery_too_low()}")
            else:
                async def one_hop() -> Result:
                    if r.state_now is not trick:
                        return Result(False, "hop mode ended before the hop (a stop, a fall or the e-stop)")
                    return await r.play_clip(trick, "hop")
                await self.queue("hopping", one_hop, trick.clip_time_estimate("hop"), then=trick)
        elif in_hop:  # hop_off: switch_to plays the exit clip (stand_up) on the way out
            await self.queue("standing up from hop mode", lambda: r.switch_to(LOCOMOTION_CONTROLLER),
                             trick.clip_length(trick.exit_clip) + WALK_READY_S)
        else:
            say("ok not in hop mode")

    # ------------------------------------------------------------ running all the time
    async def send_speeds(self) -> None:
        """While Pupper can walk, send the speed 20 times a second (0 once it is stale)."""
        while True:
            if self.can_walk():
                fresh = self.robot.now() - self.speed_at < HOLD_S
                self.robot.send_speed(*(self.speed if fresh else (0.0, 0.0, 0.0)))
            await asyncio.sleep(1 / LLM_CMD_RATE)

    async def report_state(self) -> None:
        last = None
        while True:
            now = self.describe()
            if now != last:
                say(f"state {now}")
                last = now
            await asyncio.sleep(0.2)


    async def report_battery(self) -> None:
        """Every BATTERY_EVERY_S: read the battery, remember it, and report it."""
        while True:
            line, self.battery = await read_battery()
            say(line)
            await asyncio.sleep(BATTERY_EVERY_S)


async def read_battery() -> tuple[str, tuple[int, float] | None]:
    """Read the battery with the robot's own script. Returns the line for drive_both.py,
    and (percent, volts), or None on a power supply or when it can't be read."""
    try:
        proc = await asyncio.create_subprocess_exec(
            sys.executable, BATTERY_SCRIPT, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        out = (await asyncio.wait_for(proc.communicate(), 5))[0].decode().strip()
    except (OSError, asyncio.TimeoutError) as e:
        return f"battery unknown {e}", None
    found = re.search(r"(\d+)%\s+([\d.]+)V", out)
    if not found:
        return f"battery unknown {out.splitlines()[-1] if out else 'no reading'}", None
    pct, volts = int(found[1]), float(found[2])
    if volts < 5.0:  # under 5 V: the Pi runs on a power supply, not the battery
        return f"battery wall {volts}", None
    return f"battery {pct} {volts}", (pct, volts)


def read_stdin(loop: asyncio.AbstractEventLoop, lines: asyncio.Queue) -> None:
    """In a thread: every line from drive_both.py into the queue, then None when stdin closes."""
    for line in sys.stdin:
        loop.call_soon_threadsafe(lines.put_nowait, line)
    loop.call_soon_threadsafe(lines.put_nowait, None)


async def relax(robot: Robot) -> int:
    """--relax: no controller holds the legs, so Pupper lies down (what drive_both's l does)."""
    res = await robot.switch_to(None)
    say(f"{'ok relaxed the motors' if res.ok else 'no could not relax the motors'}: {res.message}")
    return 0 if res.ok else 1


async def main(relax_only: bool) -> int:
    if not relax_only and port_in_use(8000):
        say("no the game server is running here (port 8000). Stop it: robot/stop.sh, then robot/start.sh --stack-only")
        return 1
    if not relax_only:
        say((await read_battery())[0])  # once now, so the page shows it even if the stack is down
    # ROS would take SIGTERM and SIGINT for itself and then not exit; we handle them below.
    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
    robot = Robot()
    if not await robot.controller_states():
        if relax_only:
            say("ok the robot stack is not running here: nothing to relax")
            return 0
        say("no the robot stack is not running here. Start it: robot/start.sh --stack-only")
        return 1
    await asyncio.sleep(0.5)  # the robot API looks at which controller holds the legs
    if relax_only:
        return await relax(robot)
    driver = Driver(robot)
    say("ok connected")
    lines: asyncio.Queue = asyncio.Queue()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):  # killed (robot/stop.sh, pkill): stand still, exit
        loop.add_signal_handler(sig, lines.put_nowait, None)
    threading.Thread(target=read_stdin, args=(loop, lines), daemon=True).start()
    tasks = [asyncio.create_task(t) for t in (driver.send_speeds(), driver.report_state(), driver.report_battery())]
    try:
        while (line := await lines.get()) is not None:
            try:
                await driver.handle(line)
            except ValueError:
                say(f"no could not read: {line.strip()}")
    finally:  # drive_both.py quit, the connection dropped, or we were killed: stand still
        await robot.immediate_stop()
        robot.send_speed(0, 0, 0)
        for t in tasks:
            t.cancel()
    return 0


if __name__ == "__main__":
    import os

    os.makedirs(LOG_DIR, exist_ok=True)
    logging.basicConfig(filename=f"{LOG_DIR}/drive.log", level=logging.INFO,
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")
    lock = open(f"{LOG_DIR}/drive.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        say("no another drive_agent is already running on this robot")
        sys.exit(1)
    sys.exit(asyncio.run(main(relax_only="--relax" in sys.argv[1:])))
