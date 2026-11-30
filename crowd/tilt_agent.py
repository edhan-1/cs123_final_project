"""Crowd tilt on the robot: crowd/server.py --robot starts this, and sends it lines on stdin.

    tilt ROLL PITCH   degrees, 20 a second: where the crowd wants the body (level if they stop)
    start             take the legs from the walking policy, rise to level, and follow
    stop              go level and give the legs back to the walking policy
    relax             go limp now: Pupper sinks to the floor

PUPPER'S BODY MOVES: a clear floor, nobody's hands under it, and a hand near an e-stop (the
gamepad's right stick, or robot/keyboard_estop.py). Stand Pupper up first (robot/drive_both.py,
S), then quit drive_both.py: one program drives the legs at a time, and both take the same lock.

It sends joint angles (tilter.py) to three plain position controllers, which it loads: the
walking policies can't tilt (their /cmd_pose input was never trained; don't use it). There is
no balance: four feet on the floor, at most 8 degrees. If this program dies, the legs hold
their last pose; "python3 crowd/tilt_agent.py --release" makes them limp.
"""

from __future__ import annotations

import fcntl
import math
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import rclpy
from controller_manager_msgs.srv import ListControllers, SwitchController
from rclpy.executors import ExternalShutdownException
from rclpy.signals import SignalHandlerOptions
from sensor_msgs.msg import Imu, JointState
from std_msgs.msg import Empty, Float64MultiArray

from body_tilt import JOINTS, STAND
from tilter import KD, KP, LIMP_KD, Tilter

WALK = "gemini_walk"
FORWARD = {"forward_position_controller": "position", "forward_kp_controller": "kp", "forward_kd_controller": "kd"}
LOG_DIR = Path(os.environ.get("PUPPER_LOG_DIR", "/tmp/gemini-pupper"))  # (the tests use another)
PARAM_FILE = LOG_DIR / "tilt_controllers.yaml"
HZ = 100
START_TILT_DEG, START_OFF_RAD = 10.0, 0.45  # only start this level, and this close to the standing pose


def say(line: str) -> None:
    try:
        print(line, flush=True)
    except OSError:  # the server is gone
        pass


class Agent:
    def __init__(self) -> None:
        self.node = rclpy.create_node("tilt_agent")
        self.tilter = Tilter()
        self.q, self.q_at = STAND.copy(), -math.inf
        self.tilted, self.up, self.imu_at = math.nan, np.full(3, math.nan), -math.inf  # up: in the body's frame
        self.switching: threading.Thread | None = None
        self.quit = False
        self.pub = {c: self.node.create_publisher(Float64MultiArray, f"/{c}/commands", 10) for c in FORWARD}
        self.node.create_subscription(JointState, "/joint_states", self.on_joints, 10)
        self.node.create_subscription(Imu, "/imu_sensor_broadcaster/imu", self.on_imu, 10)
        self.node.create_subscription(Empty, "/emergency_stop", lambda _m: self.tilter.limp(time.monotonic(), "the e-stop"), 10)
        self.lister = self.node.create_client(ListControllers, "/controller_manager/list_controllers")
        self.switcher = self.node.create_client(SwitchController, "/controller_manager/switch_controller")

    def on_joints(self, msg: JointState) -> None:
        where = dict(zip(msg.name, msg.position))
        if all(j in where for j in JOINTS):
            self.q, self.q_at = np.array([where[j] for j in JOINTS]), time.monotonic()

    def on_imu(self, msg: Imu) -> None:
        o = msg.orientation
        self.up = np.array([2 * (o.x * o.z - o.w * o.y), 2 * (o.y * o.z + o.w * o.x), 1 - 2 * (o.x * o.x + o.y * o.y)])
        self.tilted = math.degrees(math.acos(max(-1.0, min(1.0, self.up[2]))))
        self.imu_at = time.monotonic()

    def call(self, client, request, seconds: float = 5.0):
        if not client.wait_for_service(timeout_sec=seconds):
            return None
        done, future = threading.Event(), client.call_async(request)
        future.add_done_callback(lambda _f: done.set())
        return future.result() if done.wait(seconds) else None

    def controllers(self) -> dict[str, str]:
        res = self.call(self.lister, ListControllers.Request())
        return {c.name: c.state for c in res.controller} if res else {}

    def switch(self, on: list[str], off: list[str], strict: bool) -> bool:
        req = SwitchController.Request(activate_controllers=on, deactivate_controllers=off)
        req.strictness = SwitchController.Request.STRICT if strict else SwitchController.Request.BEST_EFFORT
        res = self.call(self.switcher, req)
        return bool(res and res.ok)

    def send(self, positions, kp: float, kd: float) -> None:
        for (name, _), values in zip(FORWARD.items(), (positions, [kp] * 12, [kd] * 12)):
            self.pub[name].publish(Float64MultiArray(data=[float(v) for v in values]))

    # ------------------------------------------------------------ taking and giving back the legs
    def why_not(self, states: dict[str, str]) -> str:
        now = time.monotonic()
        if not states:
            return "the robot stack is not running"
        if any(states.get(c) not in ("inactive", "active") for c in FORWARD):
            return "the position controllers are not loaded (see /tmp/gemini-pupper/robot.log)"
        if states.get(WALK) != "active":
            return "Pupper is not standing in the walking mode (stand it up with drive_both.py, S; then quit it)"
        if now - self.q_at > 0.2 or now - self.imu_at > 0.2:
            return "no word from the joints or the IMU"
        if not self.tilted <= START_TILT_DEG:
            return f"the body is tilted {self.tilted:.0f} degrees"
        if np.abs(self.q - STAND).max() > START_OFF_RAD:
            return "the legs are not in the standing pose"
        return ""

    def take(self) -> None:
        """In a thread: the walking policy lets go and the position controllers take over, in one switch."""
        if why := self.why_not(self.controllers()):
            say(f"no start: {why}")
            return
        stop, hold = threading.Event(), self.q.copy()

        def hold_still() -> None:
            """Commands sent before the switch don't count, so they keep coming. Positions far more often
            than stiffness: the walking policy leaves the position at 0, and stiffness must not meet that."""
            n = 0
            while not stop.is_set():
                self.pub["forward_position_controller"].publish(Float64MultiArray(data=[float(v) for v in hold]))
                n += 1
                if n % 10 == 0:
                    self.send(hold, KP, KD)
                time.sleep(0.001)
        t = threading.Thread(target=hold_still, daemon=True)
        t.start()
        time.sleep(0.1)
        ok = self.switch(list(FORWARD), [WALK], strict=True)
        if ok and not self.quit:
            self.tilter.start(time.monotonic(), self.q.copy())
        stop.set()
        t.join()
        say("ok the crowd has it" if ok else "no start: the controllers did not switch")

    def give_back(self, how: str) -> None:
        """In a thread: level -> the walking policy stands again; limp -> nothing holds the legs."""
        why, self.tilter.phase = self.tilter.why, "off"
        if how == "level":
            ok = self.switch([WALK], list(FORWARD), strict=True)
            say("ok level, standing in the walking mode" if ok else "no the walking policy did not take over: limp it with relax")
            return
        self.switch([], list(FORWARD), strict=False)
        say(f"no it went limp: {why} (stand it up again with drive_both.py, S)")

    def release(self) -> None:
        """Limp, whatever came before."""
        for _ in range(20):
            self.send(STAND, 0.0, LIMP_KD)
            time.sleep(0.02)
        self.switch([], list(FORWARD), strict=False)

    def busy(self) -> bool:
        return self.switching is not None and self.switching.is_alive()

    def background(self, job, *args) -> None:
        self.switching = threading.Thread(target=job, args=args, daemon=True)
        self.switching.start()

    # ------------------------------------------------------------ lines, and the loop
    def handle(self, line: str) -> None:
        now, words = time.monotonic(), line.split()
        if not words:
            return
        if words[0] == "tilt" and len(words) == 3:
            try:
                self.tilter.aim(now, float(words[1]), float(words[2]))
            except ValueError:
                pass
        elif words[0] == "start":
            if self.tilter.phase == "off" and not self.busy():
                self.background(self.take)
        elif words[0] == "stop":
            self.tilter.level(now)
        elif words[0] == "relax":
            if self.tilter.phase == "off":
                say("no it is not holding the legs: lie down with drive_both.py")
            self.tilter.limp(now, "relax")

    def tick(self) -> None:
        now = time.monotonic()
        try:
            out = self.tilter.tick(now, self.q, self.q_at, self.up, self.imu_at)
        except Exception as e:  # whatever it was: limp
            self.tilter.limp(now, f"{type(e).__name__}: {e}")
            out = (self.tilter.told, 0.0, LIMP_KD)
        if out:
            self.send(*out)
        if (how := self.tilter.done(now)) and not self.busy():
            self.background(self.give_back, how)


def load_controllers() -> bool:
    """Load the three position controllers, inactive: nothing moves."""
    LOG_DIR.mkdir(exist_ok=True)
    joints = "".join(f"    - {j}\n" for j in JOINTS)
    PARAM_FILE.write_text("".join(f"{c}:\n  ros__parameters:\n    type: forward_command_controller/ForwardCommandController\n"
                                  f"    joints:\n{joints}    interface_name: {i}\n" for c, i in FORWARD.items()))
    return subprocess.run(["ros2", "run", "controller_manager", "spawner", *FORWARD, "--controller-manager", "/controller_manager",
                           "--controller-manager-timeout", "20", "--inactive", "--param-file", str(PARAM_FILE)],
                          stdout=sys.stderr, stderr=sys.stderr).returncode == 0


def main() -> int:
    LOG_DIR.mkdir(exist_ok=True)
    lock = open(LOG_DIR / "drive.lock", "w")  # drive_agent.py takes it too
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        say("no drive_both.py is running on this robot: quit it first (Ctrl-C there)")
        return 1
    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
    agent = Agent()

    def spin() -> None:
        try:
            rclpy.spin(agent.node)
        except ExternalShutdownException:
            pass
    spinner = threading.Thread(target=spin, daemon=True)
    spinner.start()
    try:
        return run(agent)
    finally:
        rclpy.try_shutdown()  # or the process aborts on its way out
        spinner.join(2)


def run(agent: Agent) -> int:
    if "--release" in sys.argv[1:]:
        agent.release()
        say("ok limp")
        return 0
    states = agent.controllers()
    if not states:
        say("no the robot stack is not running here. Start it: robot/start.sh --stack-only")
        return 1
    if any(states.get(c) not in ("inactive", "active") for c in FORWARD) and not load_controllers():
        say("no the position controllers did not load")
        return 1
    if any(agent.controllers().get(c) == "active" for c in FORWARD):
        say("no the position controllers already hold the legs: python3 crowd/tilt_agent.py --release")
        return 1
    end = time.monotonic() + 8.0
    while min(agent.q_at, agent.imu_at) < time.monotonic() - 0.1:  # just started: not listening to the robot yet
        if time.monotonic() > end:
            say("no word from the joints or the IMU: is the robot stack all right?")
            return 1
        time.sleep(0.05)
    say("ok ready: press Go")

    ended = threading.Event()

    def read() -> None:
        for line in sys.stdin:
            agent.handle(line)
        ended.set()
    threading.Thread(target=read, daemon=True).start()
    for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(s, lambda *_a: ended.set())
    give_up = None
    while True:
        began = time.monotonic()
        agent.tick()
        if ended.is_set():  # the server quit: level, hand back, then end
            agent.quit = True
            agent.tilter.level(began)
            give_up = give_up or began + 6.0
            if (agent.tilter.phase == "off" and not agent.busy()) or began > give_up:
                break
        time.sleep(max(0.0, 1 / HZ - (time.monotonic() - began)))
    if agent.tilter.phase != "off":
        agent.release()
    return 0


if __name__ == "__main__":
    sys.exit(main())
