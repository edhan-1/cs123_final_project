"""Drive both Puppers at once from a browser window: arrow keys, jump, battery levels.

PUPPERS WALK AND JUMP: both on the floor, clear space around each, and a person
at each robot with a hand near its e-stop (the gamepad's right stick).

First start the robot stack on both robots, without the game server:
    both 'robot/start.sh --stack-only'      (both starts in the project's folder on each robot)
Then, on this robot:
    python3 ~/labs/cs123_final_project/robot/drive_both.py           this robot and pupper1
    python3 ~/labs/cs123_final_project/robot/drive_both.py --solo    this robot only
and open http://localhost:8020 in a browser on your laptop. VS Code forwards the
port by itself (its Ports tab); with plain ssh:  ssh -N -L 8020:localhost:8020 pi@<this pupper>

The page (drive_both.html):
    s               stand up (do this first)
    arrow keys      hold to walk forward/back or turn; let go and both stop
    Q / E           hold to circle counter-clockwise / clockwise, face to face
    space           jump (standing still); in hop mode, one small hop
    A / D           jump and turn a quarter turn left / right (standing still; not in hop mode)
    F               finale: the jump-turn right, then a bow (standing still; not in hop mode)
    H               hop mode on / off (the hop trick: a ready stance, small fast hops)
    O               loop jumps (in hop mode, hops): the next as soon as every robot is ready
    J               jump rope mode on / off (with hops it needs hop mode; with jumps, standing,
                    the "Jump with" button). Beat timing: a count-in, then a
                    hop for every beep, the webcam checking the rope turns with it; follow
                    timing: a 2 s countdown, then the webcam times the hops (rope_cam.js, rope.js)
                    Only one robot jumps rope: the "Jump rope with" button picks which
    T               what marks the wrist in jump rope mode: blue tape on it (tape.js) or the body
    B               jump rope timing: beat or follow
    (Move Pupper, with --solo: the crowd's phones tilt Pupper; its panel has the QR code, Go and Level)
    x or Esc        stop        l   lie down
It shows each robot's state, its battery, and the last thing it said.
Its "Hand control" panel steers both with gestures in front of the laptop's webcam
(hands.js, gestures.js): hands together, both walk forward (towards each other,
when they start facing each other); apart, both back away; hands turned like a
steering wheel, both circle that way, face to face; a fist, both jump. Its "One hand
each" button gives each hand its own robot instead: a hand moved up walks its robot
forward, down walks it back, sideways turns it, and its fist jumps only that robot.

How it works: this program starts robot/drive_agent.py on each robot (here
directly, on the other robot over ssh) and writes the same line to both at the
same moment. The page holds a WebSocket open and sends the key it holds 20 times
a second. If the page goes quiet for DEADMAN_S (tab closed, laptop asleep,
network gone), both robots are told to stand still; if this program ends, the
agents' stdin closes and they stand still by themselves.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import math
import re
import secrets
import signal
import socket
import time
from pathlib import Path

from aiohttp import WSMsgType, web

from move_pupper import MovePupper, crowd_server
from crowd import LEANS  # noqa: E402  (crowd/crowd.py: move_pupper.py put it on the path)

PORT = 8020  # localhost only: nobody else on the Wi-Fi can drive the robots
# The Apple Watch (jump rope mode, "Track: watch"): its iPhone app sends the wrist's
# motion here, over the Wi-Fi. This port takes only that motion, with the token, and
# passes it to the page; it can't drive anything. See watch/README.md.
WATCH_PORT = 8021
WATCH_TOKEN_FILE = Path.home() / ".config" / "cs123" / "watch_token"
WATCH_MAX_SAMPLES = 50  # in one message (the watch sends 4)
HERE = Path(__file__).resolve().parent
PAGE = HERE / "drive_both.html"
SCRIPTS = ("hands.js", "gestures.js", "rope.js", "rope_cam.js", "tape.js")  # the page's hand control and jump rope mode
WALK = 0.3  # m/s, forward and back
TURN = 45.0  # deg/s
SEND_HZ = 20  # speed lines a second to each agent (an agent forgets a speed after 0.3 s)
DEADMAN_S = 0.25  # the page sends 20 a second; quiet this long and both stand still
JUMP_GAP_S = 2.0  # at most one jump this often, however the button is pressed
HOP_GAP_S = 0.35  # at most one hop this often (keys or jump rope mode); a hop takes about 0.6 s
# Jump rope recordings from the page (its Record button): every frame's arm points and
# verdict, and two small pictures a second, to look for detection problems.
ROPE_LOGS = Path.home() / "rope_logs"
SESSION_NAME = re.compile(r"^\d{8}-\d{6}$")  # the page names a recording by its start time
# Gestures walk at most this long at a time; then the hands must go back to the start
# (send "none") before walking again. Nothing yet sees how close the robots are.
HANDS_WALK_MAX_S = 3.0

# Circling: the puppers face each other, and the pair turns about the point between them,
# staying face to face. Seen from above, clockwise: each slides to its own left and turns
# clockwise (right). Facing each other, both get the same command. To keep facing, each must
# turn by ORBIT_SIDE / (half the gap) radians a second; nothing measures the gap yet (the
# AprilTags will), so ORBIT_RADIUS assumes they start about 1.5 m apart.
ORBIT_SIDE = 0.2  # m/s sideways (the policy barely moves slower than this)
ORBIT_RADIUS = 0.75  # m: half the gap between the puppers
ORBIT_TURN = math.degrees(ORBIT_SIDE / ORBIT_RADIUS)  # deg/s: about 15

# the key the page holds -> (forward m/s, left m/s, turn deg/s counter-clockwise, words for the page)
MOVES = {
    "up": (WALK, 0.0, 0.0, f"forward {WALK} m/s"),
    "down": (-WALK, 0.0, 0.0, f"back {WALK} m/s"),
    "left": (0.0, 0.0, TURN, f"turn left {TURN:.0f} deg/s"),
    "right": (0.0, 0.0, -TURN, f"turn right {TURN:.0f} deg/s"),
    "cw": (0.0, ORBIT_SIDE, -ORBIT_TURN, "circling clockwise, face to face"),
    "ccw": (0.0, -ORBIT_SIDE, ORBIT_TURN, "circling counter-clockwise, face to face"),
}
EACH_MOVES = {"up", "down", "left", "right"}  # one hand each: a key per robot (no circling: that needs both)
COMMANDS = {"stand", "jump", "finale", "stop", "lie", "hop_on", "hop", "hop_off"}  # passed to both agents as they are (no handstand: left out of the demo)
ROPE_COMMANDS = {"hop_on", "hop", "hop_off", "jump"}  # from jump rope mode: only the robot chosen for it gets these
# the page's jump-turn commands -> the line for both agents (degrees, positive to the left)
JUMP_TURNS = {"jump_left": "jump_turn 90", "jump_right": "jump_turn -90"}

# Where the project is on each robot: ~/labs on pupper2, the group's folder on pupper1.
# Each robot runs the first drive_agent.py it finds (gemini_pupper must sit next to it).
PROJECT_DIRS = ("~/labs/cs123_final_project", "~/cs123_group2_final_project/cs123_final_project")
AGENT_CMD = (
    "mkdir -p /tmp/gemini-pupper; source /opt/ros/jazzy/setup.bash;"
    " source ~/pupperv3-monorepo/ros2_ws/install/local_setup.bash; export ROS_LOCALHOST_ONLY=1;"
    f" for d in {' '.join(PROJECT_DIRS)}; do [ -f $d/robot/drive_agent.py ] &&"
    " exec python3 -u $d/robot/drive_agent.py 2>>/tmp/gemini-pupper/drive.log; done;"
    f" echo 'no drive_agent.py on this robot (looked in {', '.join(PROJECT_DIRS)})'"
)
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "-o", "ServerAliveInterval=2", "-o", "ServerAliveCountMax=2"]


class Agent:
    """One robot: its drive_agent.py process, what it last said, and a way to send it a line."""

    def __init__(self, name: str, command: list[str]) -> None:
        self.name = name
        self.command = command
        self.state = "connecting..."
        self.last = ""
        self.battery = None  # {"pct": 86, "volts": 19.37}, {"wall": True, "volts": 4.9}, or None (not read yet)
        self.proc = None

    async def start(self) -> None:
        self.proc = await asyncio.create_subprocess_exec(
            *self.command, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT)
        asyncio.create_task(self.listen())

    async def listen(self) -> None:
        """Keep the newest state, battery and message from the agent (or ssh's errors)."""
        while raw := await self.proc.stdout.readline():  # b"" only when the agent has ended
            line = raw.decode(errors="replace").strip()
            if not line:
                continue
            kind, _, rest = line.partition(" ")
            if kind == "state":
                self.state = rest
            elif kind == "battery":
                words = rest.split()
                if words[0] == "wall":
                    self.battery = {"wall": True, "volts": float(words[1])}
                elif words[0] == "unknown":
                    self.battery = None
                else:
                    self.battery = {"pct": int(words[0]), "volts": float(words[1])}
            else:
                self.last = line
        self.state = "NOT CONNECTED (see the message below)"

    def send(self, line: str) -> None:
        if self.proc and self.proc.returncode is None:
            try:
                self.proc.stdin.write((line + "\n").encode())
            except (OSError, RuntimeError):  # the agent has exited; listen() says so
                pass

    async def close(self) -> None:
        """Stand still, then end the agent (closing its stdin also stands it still)."""
        if self.proc is None:  # it never started
            return
        self.send("stop")
        try:
            self.proc.stdin.close()
            await asyncio.wait_for(self.proc.wait(), 3)
        except (OSError, asyncio.TimeoutError):
            self.proc.terminate()

    def as_dict(self) -> dict:
        return {"name": self.name, "state": self.state, "last": self.last, "battery": self.battery}


class HandKey:
    """One robot's key from its hand (One hand each). Like the hands together, walking stops
    after HANDS_WALK_MAX_S; and after STOP, a jump or the E-STOP too. Either way, that hand
    must rest (send "none") before its robot walks again."""

    def __init__(self) -> None:
        self.held = "none"
        self.since = None   # when this walking began
        self.why = ""       # why the hand must rest first ("" if it needn't)

    def set(self, hold: str, now: float) -> None:
        if hold == "none":
            self.held, self.since, self.why = "none", None, ""
            return
        if self.since is None:
            self.since = now
        if not self.why and now - self.since > HANDS_WALK_MAX_S:
            self.why = f"hand walked {HANDS_WALK_MAX_S:.0f} s"
        self.held = "none" if self.why else hold

    def rest(self, why: str) -> None:
        """Stand still now, and stay still until the hand rests."""
        self.held = "none"
        self.why = self.why or why


class Controller:
    """What the page asks for, turned into the same lines for every agent."""

    def __init__(self, agents: list[Agent]) -> None:
        self.agents = agents
        self.held, self.held_at = "none", -1.0  # the key the page holds, and when it last said so
        self.walk_since = None  # when the walking now began (for HANDS_WALK_MAX_S)
        self.hands_spent = False  # hands walked HANDS_WALK_MAX_S: no more until they send "none"
        # One hand each: each robot's own key from its hand, and when the page last sent them
        self.each = [HandKey() for _ in agents]
        self.each_at = -1.0
        self.jumped_at = -JUMP_GAP_S  # the last jump of both robots ...
        self.jumped_one_at = [-JUMP_GAP_S for _ in agents]  # ... and of each robot on its own (a hand's fist)
        self.hopped_at = -HOP_GAP_S
        self.rope_robot = 0  # which robot jumps rope (the page's "Jump rope with"); the other stands still
        self.pages: set[web.WebSocketResponse] = set()
        self.move = None  # Move Pupper (move_pupper.py), with --solo
        self.estops: list = []  # the page's E-STOP: one estop_agent.py per robot
        self.estop_listeners = 0  # how many programs on this Pupper would hear it
        self.demo = False  # --demo: the page opens on Move Pupper
        self.bamboo_lock = False
        self.bamboo_armed = False
        self.bamboo_exit_at = None
        self.bamboo_sent = -1e9

    def send_all(self, line: str) -> None:
        for a in self.agents:
            a.send(line)

    def on_message(self, msg: dict) -> None:
        now = time.monotonic()
        if "rope_log" in msg:
            save_rope_log(msg["rope_log"])
            return
        if "hold" in msg:  # 20 a second: "up", "down", "left", "right" or "none"
            self.held = self.limit(msg["hold"] if msg["hold"] in MOVES else "none", msg.get("source"), now)
            self.held_at = now
            # One hand each: "holds" has a key per robot. Any message without it ends that mode.
            holds = msg.get("holds") if msg.get("source") == "hands" else None
            holds = holds if isinstance(holds, list) else []
            for k, key in enumerate(self.each):
                key.set(holds[k] if k < len(holds) and holds[k] in EACH_MOVES else "none", now)
            self.each_at = now
        cmd = msg.get("cmd")
        if cmd == "estop":  # before anything else, whatever is going on
            for p in self.estops:
                if p.returncode is None:
                    p.stdin.write(b"stop\n")
            self.held = "none"
            self.rest_hands("E-STOP")
            if self.move and self.move.phase == "walking":
                self.move.stop_walking("stop")
            if self.move and self.move.phase == "standing":
                self.move.cancel("lie")
            return
        if self.move and cmd == "move_style":
            self.move.set_style(str(msg.get("style")))
            return
        if self.move and self.move_pupper(cmd):
            return
        if cmd == "bamboo_on":
            if (len(self.agents) == 1 and not self.bamboo_lock
                    and self.agents[0].state.startswith("standing, ready to walk")
                    and self.held == "none"):
                self.bamboo_lock = True
                self.bamboo_armed = True
                self.bamboo_exit_at = None
                self.held = "none"
                self.send_all("bamboo_on")
            return
        if self.bamboo_lock:
            self.held = "none"
            ready = self.agents[0].state == "bamboo mode: ready"
            if cmd in ("bamboo_forward", "bamboo_backward"):
                if (ready and self.bamboo_armed and self.bamboo_exit_at is None and now - self.bamboo_sent >= 1.5
                        and now - self.held_at < DEADMAN_S):
                    self.bamboo_sent = now
                    self.send_all(cmd)
            elif cmd == "bamboo_off" and ready:
                self.bamboo_armed = False
                self.bamboo_exit_at = now
                self.send_all(cmd)
            elif cmd == "stand":
                self.bamboo_armed = False
                self.bamboo_exit_at = now
                self.send_all(cmd)
            elif cmd in ("stop", "lie"):
                self.bamboo_armed = False
                self.bamboo_exit_at = None
                self.send_all(cmd)
            return
        if cmd == "rope_robot":  # the page chose who jumps rope
            k = msg.get("robot")
            if type(k) is int and 0 <= k < len(self.agents):
                self.rope_robot = k
            return
        if cmd == "jump" and "robot" in msg:  # one hand each: that hand's fist jumps only its robot
            k = msg["robot"]
            if type(k) is not int or not 0 <= k < len(self.agents):
                return
            if now - max(self.jumped_at, self.jumped_one_at[k]) < JUMP_GAP_S:
                return
            self.jumped_one_at[k] = now
            self.each[k].rest("it jumped")  # the jump starts from standing still
            self.agents[k].send("jump")
            return
        if cmd in COMMANDS or cmd in JUMP_TURNS:
            if cmd in ("jump", "finale") or cmd in JUMP_TURNS:
                if now - max(self.jumped_at, *self.jumped_one_at) < JUMP_GAP_S:
                    return
                self.jumped_at = now
            if cmd == "hop":
                if now - self.hopped_at < HOP_GAP_S:
                    return
                self.hopped_at = now
            if cmd != "stand":
                self.held = "none"  # stop, lie and jump all start from standing still
                self.rest_hands()
            if msg.get("source") == "rope" and cmd in ROPE_COMMANDS:
                self.agents[self.rope_robot].send(cmd)  # jump rope: only the robot chosen for it
            else:
                self.send_all(JUMP_TURNS.get(cmd, cmd))

    def move_pupper(self, cmd: str | None) -> bool:
        """Move Pupper's commands. True: nothing else may happen (it was one, or the crowd has the legs)."""
        if cmd in ("move_open", "move_close"):
            asyncio.create_task(self.move.open() if cmd == "move_open" else self.move.close())
        elif cmd in ("move_go", "move_start"):
            if not self.bamboo_lock and self.held == "none":
                (self.move.go if cmd == "move_go" else self.move.start)()
        elif cmd in ("move_level", "stop") and (cmd == "move_level" or self.move.busy()):
            self.move.level()
        elif cmd == "lie" and self.move.busy():
            self.move.limp()
        elif not self.move.busy():
            return False
        self.held = "none"
        return True

    def limit(self, hold: str, source: str | None, now: float) -> str:
        """The key to obey: walking by hand stops after HANDS_WALK_MAX_S, until the hands rest."""
        if hold == "none":
            self.walk_since, self.hands_spent = None, False
            return hold
        if self.walk_since is None:
            self.walk_since = now
        if source == "hands" and (self.hands_spent or now - self.walk_since > HANDS_WALK_MAX_S):
            self.hands_spent = True
            return "none"
        return hold

    def rest_hands(self, why: str = "stopped") -> None:
        """One hand each: every robot stands still until its hand rests."""
        for key in self.each:
            key.rest(why)

    def each_on(self) -> bool:
        """One hand each is steering now: the page said so within DEADMAN_S, with a hand moving."""
        return time.monotonic() - self.each_at < DEADMAN_S and any(key.held != "none" for key in self.each)

    def doing(self, k: int = 0) -> tuple[float, float, float, str]:
        """What robot k is told: (forward m/s, left m/s, turn deg/s, words for the page)."""
        if self.move and self.move.busy():
            return 0.0, 0.0, 0.0, "Move Pupper: the crowd has it"
        if self.bamboo_lock:
            return 0.0, 0.0, 0.0, "bamboo mode: manual hops only"
        if self.held in MOVES and time.monotonic() - self.held_at < DEADMAN_S:
            return MOVES[self.held]  # keys, buttons, and both hands together: the same for every robot
        if k < len(self.each) and self.each[k].held in EACH_MOVES and time.monotonic() - self.each_at < DEADMAN_S:
            return MOVES[self.each[k].held]  # one hand each: this robot's hand
        if self.hands_spent:
            return 0.0, 0.0, 0.0, f"standing still: hands walked {HANDS_WALK_MAX_S:.0f} s, bring them back to the start"
        if k < len(self.each) and self.each[k].why and time.monotonic() - self.each_at < DEADMAN_S:
            return 0.0, 0.0, 0.0, f"standing still: {self.each[k].why}, bring that hand back to the start"
        return 0.0, 0.0, 0.0, "standing still"

    def doing_words(self) -> str:
        """The line under the cards: one for both, or one per robot while each hand steers its own."""
        if not self.each_on() or len(self.agents) < 2:
            return self.doing(0)[3]
        return " · ".join(f"{a.name}: {self.doing(k)[3]}" for k, a in enumerate(self.agents))

    async def send_speeds(self) -> None:
        """Every turn, still or not: the agents forget a quiet sender."""
        while True:
            crowd = self.move.walk_speed() if self.move else (0.0, 0.0, 0.0)  # it walks the first robot only
            for k, a in enumerate(self.agents):
                x, y, z = crowd if k == 0 and any(crowd) else self.doing(k)[:3]
                a.send(f"speed {x:.3f} {y:.3f} {z:.1f}")
            await asyncio.sleep(1 / SEND_HZ)

    async def listen_estop(self) -> None:
        async for raw in self.estops[0].stdout:
            kind, _, n = raw.decode(errors="replace").strip().partition(" ")
            if kind == "listeners" and n.isdigit():
                self.estop_listeners = int(n)

    async def show_status(self) -> None:
        """Five times a second: every robot's state and battery to every open page."""
        while True:
            if (self.bamboo_lock and self.bamboo_exit_at is not None
                    and time.monotonic() - self.bamboo_exit_at >= 1.0
                    and self.agents[0].state.startswith("standing, ready to walk")):
                self.bamboo_lock = False
                self.bamboo_armed = False
                self.bamboo_exit_at = None
                self.held = "none"
            status = json.dumps({"doing": self.doing_words(), "robots": [a.as_dict() for a in self.agents],
                                 "bamboo": self.bamboo_lock, "bamboo_armed": self.bamboo_armed, "bamboo_solo": len(self.agents) == 1,
                                 "move": self.move.as_dict() if self.move else None, "demo": self.demo, "rope_robot": self.rope_robot,
                                 "estop": self.estop_listeners if self.estops and self.estops[0].returncode is None else None})
            if self.move and self.pages:
                self.move.page_at = time.monotonic()
            for ws in list(self.pages):
                try:
                    await ws.send_str(status)
                except (ConnectionError, RuntimeError):
                    self.pages.discard(ws)
            await asyncio.sleep(0.2)


def save_rope_log(log: dict) -> None:
    """One batch of a jump rope recording: frames appended to frames.jsonl, pictures saved
    as snap-<seconds>.jpg, in ~/rope_logs/<session>/. Anything malformed is dropped."""
    session = str(log.get("session", ""))
    if not SESSION_NAME.match(session):  # only names the page makes: no other paths
        return
    folder = ROPE_LOGS / session
    new = not folder.exists()
    folder.mkdir(parents=True, exist_ok=True)
    if new:
        print(f"recording jump rope frames to {folder}", flush=True)
    frames = [f for f in log.get("frames", [])[:600] if isinstance(f, dict)]
    if frames:
        with open(folder / "frames.jsonl", "a") as out:
            out.writelines(json.dumps(f) + "\n" for f in frames)
    for snap in log.get("snapshots", [])[:10]:
        try:
            jpg = base64.b64decode(snap["jpg"], validate=True)
            if len(jpg) < 500_000:
                (folder / f"snap-{float(snap['t']):010.3f}.jpg").write_bytes(jpg)
        except (KeyError, TypeError, ValueError):
            continue


async def page(_request: web.Request) -> web.FileResponse:
    return web.FileResponse(PAGE, headers={"Cache-Control": "no-store"})


async def qr_code(request: web.Request) -> web.Response:
    move = request.app["controller"].move
    if not (move and move.show and move.show.link):
        raise web.HTTPNotFound()
    return web.Response(body=crowd_server.qr_png(move.show.link), content_type="image/png", headers={"Cache-Control": "no-store"})


async def script(request: web.Request) -> web.FileResponse:
    return web.FileResponse(HERE / request.match_info["name"], headers={
        "Cache-Control": "no-store", "Content-Type": "text/javascript"})


def wifi_address() -> str:
    """This Pi's address on the Wi-Fi (a UDP socket "connected" outwards; nothing is sent)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as u:
            u.connect(("10.255.255.255", 1))
            return u.getsockname()[0]
    except OSError:
        return "this Pi's address (hostname -I)"


def watch_token() -> str:
    """The token the iPhone app must send: made once, kept in WATCH_TOKEN_FILE."""
    if not WATCH_TOKEN_FILE.exists():
        WATCH_TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        WATCH_TOKEN_FILE.write_text(secrets.token_hex(3) + "\n")  # 6 characters: easy to type on the phone
        WATCH_TOKEN_FILE.chmod(0o600)
    return WATCH_TOKEN_FILE.read_text().strip()


def watch_batch(text: str) -> dict | None:
    """One message from the iPhone app: {"t": [unix s], "up": [g], "sent": unix s}, and from
    the phone also "tilt": [g] (gravity along its long side, the handle's tilt), or None."""
    try:
        m = json.loads(text)
        t, up, sent = m["t"], m["up"], float(m["sent"])
        if not (isinstance(t, list) and isinstance(up, list) and 0 < len(t) == len(up) <= WATCH_MAX_SAMPLES):
            return None
        t, up = [float(x) for x in t], [float(x) for x in up]
        tilt = m.get("tilt")
        tilt = [float(x) for x in tilt] if isinstance(tilt, list) and len(tilt) == len(t) else None
        if not all(math.isfinite(x) for x in t + up + (tilt or []) + [sent]):
            return None
        return {"t": t, "up": up, "sent": sent, **({"tilt": tilt} if tilt else {})}
    except (ValueError, KeyError, TypeError):
        return None


async def watch_handler(request: web.Request) -> web.WebSocketResponse:
    """The iPhone app: the watch's motion, passed on to every open page."""
    ctl: Controller = request.app["controller"]
    if not secrets.compare_digest(request.query.get("token", ""), request.app["watch_token"]):
        return web.Response(status=403, text="wrong token")
    ws = web.WebSocketResponse(heartbeat=2.0)
    await ws.prepare(request)
    print(f"the watch's iPhone connected from {request.remote}", flush=True)
    try:
        async for msg in ws:
            if msg.type == WSMsgType.TEXT and (batch := watch_batch(msg.data)):
                line = json.dumps({"watch": batch})
                for page_ws in list(ctl.pages):
                    try:
                        await page_ws.send_str(line)
                    except (ConnectionError, RuntimeError):
                        ctl.pages.discard(page_ws)
    finally:
        print("the watch's iPhone disconnected", flush=True)
    return ws


async def socket_handler(request: web.Request) -> web.WebSocketResponse:
    ctl: Controller = request.app["controller"]
    ws = web.WebSocketResponse(heartbeat=2.0)
    await ws.prepare(request)
    ctl.pages.add(ws)
    try:
        async for msg in ws:
            if msg.type == WSMsgType.TEXT:
                try:
                    ctl.on_message(json.loads(msg.data))
                except (ValueError, AttributeError):
                    pass
    finally:
        ctl.pages.discard(ws)
        if not ctl.pages:  # the last page closed: stand still now, not after the deadman
            ctl.held = "none"
            ctl.rest_hands()
            ctl.bamboo_armed = False
            ctl.bamboo_exit_at = None
            ctl.send_all("stop")
    return ws


ESTOP_CMD = ("source /opt/ros/jazzy/setup.bash; export ROS_LOCALHOST_ONLY=1;"
             f" for d in {' '.join(PROJECT_DIRS)}; do [ -f $d/robot/estop_agent.py ] && exec python3 -u $d/robot/estop_agent.py; done")
STACK_CMD = (f"for d in {' '.join(PROJECT_DIRS)}; do [ -f $d/robot/start.sh ] && exec $d/robot/start.sh --stack-only; done;"
             " echo 'no project on this robot'; exit 1")


async def boot(agent: Agent, where: list[str] | None) -> None:
    """Start one robot's stack if it isn't running (--demo: where is [] here, or ssh to the other one),
    then its agent. The page is up meanwhile, and says how long it has taken."""
    if where is not None:
        began = time.monotonic()
        proc = await asyncio.create_subprocess_exec(*(where + [STACK_CMD] if where else ["bash", "-c", STACK_CMD]),
                                                    stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        out = asyncio.create_task(proc.stdout.read())
        while not out.done():
            agent.state = f"connecting... starting the robot, {time.monotonic() - began:.0f} s (about 40 the first time)"
            await asyncio.wait([out], timeout=0.5)
        if await proc.wait() != 0:
            agent.state, agent.last = "NOT CONNECTED (the robot did not start)", out.result().decode(errors="replace").strip()[-200:]
            return
    agent.state = "connecting..."
    await agent.start()


async def main(args: argparse.Namespace) -> None:
    agents = [Agent(socket.gethostname(), ["bash", "-c", AGENT_CMD])]
    if not args.solo:
        agents.append(Agent(args.other, SSH + [args.other, AGENT_CMD]))
    ctl = Controller(agents)
    ctl.move = MovePupper(agents[0], args.lean, args.mirror)
    ctl.demo = args.demo or args.phones
    if not args.phones:
        for k in range(len(agents)):
            ctl.estops.append(await asyncio.create_subprocess_exec(
                *(["bash", "-c", ESTOP_CMD] if k == 0 else SSH + [args.other, ESTOP_CMD]),
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL))
    app = web.Application()
    app["controller"] = ctl
    app.router.add_get("/", page)
    app.router.add_get("/qr.png", qr_code)
    app.router.add_get("/ws", socket_handler)
    for name in SCRIPTS:
        app.router.add_get(f"/{{name:{name.replace('.', '[.]')}}}", script)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", args.port).start()
    watch_app = web.Application()  # on the Wi-Fi: only the watch's motion, with the token
    watch_app["controller"] = ctl
    watch_app["watch_token"] = watch_token()
    watch_app.router.add_get("/watch", watch_handler)
    watch_runner = web.AppRunner(watch_app)
    await watch_runner.setup()
    await web.TCPSite(watch_runner, "0.0.0.0", WATCH_PORT).start()
    ip = wifi_address()
    print(f"Apple Watch: in the iPhone app, Pi address {ip}, token {watch_app['watch_token']} (port {WATCH_PORT})", flush=True)
    print(f"Driving {', '.join(a.name for a in agents)}. Open http://localhost:{args.port} in a browser"
          f" (VS Code: Ports tab; ssh: -L {args.port}:localhost:{args.port}). Ctrl-C to quit.", flush=True)
    tasks = [asyncio.create_task(ctl.send_speeds()), asyncio.create_task(ctl.show_status())]
    if ctl.estops:
        tasks.append(asyncio.create_task(ctl.listen_estop()))
    if ctl.demo:
        await ctl.move.open()  # the QR code is up while the robot still starts
    for k, a in enumerate(agents):
        if args.phones:
            a.state = "no robot: phones only"
        else:
            tasks.append(asyncio.create_task(boot(a, ([] if k == 0 else SSH + [args.other]) if args.demo else None)))
    try:
        ended = asyncio.Event()  # Ctrl-C, robot/stop.sh, or the terminal closing: never leave Move Pupper's tunnel open
        for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            asyncio.get_running_loop().add_signal_handler(s, ended.set)
        await ended.wait()
    finally:  # both stand still, then the agents end
        if ctl.move:
            await ctl.move.close()
        for t in tasks:
            t.cancel()
        await asyncio.gather(*(a.close() for a in agents))
        for p in ctl.estops:
            if p.returncode is None:
                p.stdin.close()
                try:
                    await asyncio.wait_for(p.wait(), 3)
                except asyncio.TimeoutError:
                    p.terminate()
        await watch_runner.cleanup()
        await runner.cleanup()
        for a in agents:
            print(f"{a.name}: {a.last}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Drive this Pupper and another one at once from a browser.")
    parser.add_argument("--other", default="pupper1", help="the other robot's ssh name (default: pupper1)")
    parser.add_argument("--solo", action="store_true", help="drive only this robot")
    parser.add_argument("--demo", action="store_true", help="start the robots' stacks too, and open the page on Move Pupper, its QR code up")
    parser.add_argument("--phones", action="store_true", help="Move Pupper's phones and page only: no robot")
    parser.add_argument("--lean", choices=LEANS, default="wild", help="Move Pupper: how far it tilts")
    parser.add_argument("--mirror", action="store_true", help="Move Pupper: the audience faces Pupper's nose")
    parser.add_argument("--port", type=int, default=PORT, help=f"the page's port (default {PORT})")
    try:
        asyncio.run(main(parser.parse_args()))
    except KeyboardInterrupt:
        pass
