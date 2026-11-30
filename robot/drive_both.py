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
    K               handstand kick (standing still; not in hop mode; needs the handstand trick)
    F               finale: the jump-turn right, then a bow (standing still; not in hop mode)
    H               hop mode on / off (the hop trick: a ready stance, small fast hops)
    J / B           jump rope mode on / off (needs hop mode) / the rope is at the bottom now
                    (rope_cam.js, rope.js: the webcam follows the turning wrist and times the hops)
    x or Esc        stop        l   lie down
It shows each robot's state, its battery, and the last thing it said.
Its "Hand control" panel steers both with gestures in front of the laptop's webcam
(hands.js, gestures.js): hands together, both walk forward (towards each other,
when they start facing each other); apart, both back away; hands turned like a
steering wheel, both circle that way, face to face; a fist stops both.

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
import json
import math
import socket
import time
from pathlib import Path

from aiohttp import WSMsgType, web

PORT = 8020  # localhost only: nobody else on the Wi-Fi can drive the robots
HERE = Path(__file__).resolve().parent
PAGE = HERE / "drive_both.html"
SCRIPTS = ("hands.js", "gestures.js", "rope.js", "rope_cam.js")  # the page's hand control and jump rope mode
WALK = 0.3  # m/s, forward and back
TURN = 45.0  # deg/s
SEND_HZ = 20  # speed lines a second to each agent (an agent forgets a speed after 0.3 s)
DEADMAN_S = 0.25  # the page sends 20 a second; quiet this long and both stand still
JUMP_GAP_S = 2.0  # at most one jump this often, however the button is pressed
HOP_GAP_S = 0.35  # at most one hop this often (keys or jump rope mode); a hop takes about 0.6 s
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
COMMANDS = {"stand", "jump", "handstand", "finale", "stop", "lie", "hop_on", "hop", "hop_off"}  # passed to both agents as they are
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
        self.send("stop")
        try:
            self.proc.stdin.close()
            await asyncio.wait_for(self.proc.wait(), 3)
        except (OSError, asyncio.TimeoutError):
            self.proc.terminate()

    def as_dict(self) -> dict:
        return {"name": self.name, "state": self.state, "last": self.last, "battery": self.battery}


class Controller:
    """What the page asks for, turned into the same lines for every agent."""

    def __init__(self, agents: list[Agent]) -> None:
        self.agents = agents
        self.held, self.held_at = "none", -1.0  # the key the page holds, and when it last said so
        self.walk_since = None  # when the walking now began (for HANDS_WALK_MAX_S)
        self.hands_spent = False  # hands walked HANDS_WALK_MAX_S: no more until they send "none"
        self.jumped_at = -JUMP_GAP_S
        self.hopped_at = -HOP_GAP_S
        self.pages: set[web.WebSocketResponse] = set()

    def send_all(self, line: str) -> None:
        for a in self.agents:
            a.send(line)

    def on_message(self, msg: dict) -> None:
        now = time.monotonic()
        if "hold" in msg:  # 20 a second: "up", "down", "left", "right" or "none"
            self.held = self.limit(msg["hold"] if msg["hold"] in MOVES else "none", msg.get("source"), now)
            self.held_at = now
        cmd = msg.get("cmd")
        if cmd in COMMANDS or cmd in JUMP_TURNS:
            if cmd in ("jump", "handstand", "finale") or cmd in JUMP_TURNS:
                if now - self.jumped_at < JUMP_GAP_S:
                    return
                self.jumped_at = now
            if cmd == "hop":
                if now - self.hopped_at < HOP_GAP_S:
                    return
                self.hopped_at = now
            if cmd != "stand":
                self.held = "none"  # stop, lie and jump all start from standing still
            self.send_all(JUMP_TURNS.get(cmd, cmd))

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

    def doing(self) -> tuple[float, float, float, str]:
        if self.held in MOVES and time.monotonic() - self.held_at < DEADMAN_S:
            return MOVES[self.held]
        if self.hands_spent:
            return 0.0, 0.0, 0.0, f"standing still: hands walked {HANDS_WALK_MAX_S:.0f} s, bring them back to the start"
        return 0.0, 0.0, 0.0, "standing still"

    async def send_speeds(self) -> None:
        """Every turn, still or not: the agents forget a quiet sender."""
        while True:
            vx, vy, wz, _ = self.doing()
            self.send_all(f"speed {vx} {vy} {wz:.1f}")
            await asyncio.sleep(1 / SEND_HZ)

    async def show_status(self) -> None:
        """Five times a second: every robot's state and battery to every open page."""
        while True:
            status = json.dumps({"doing": self.doing()[3], "robots": [a.as_dict() for a in self.agents]})
            for ws in list(self.pages):
                try:
                    await ws.send_str(status)
                except (ConnectionError, RuntimeError):
                    self.pages.discard(ws)
            await asyncio.sleep(0.2)


async def page(_request: web.Request) -> web.FileResponse:
    return web.FileResponse(PAGE, headers={"Cache-Control": "no-store"})


async def script(request: web.Request) -> web.FileResponse:
    return web.FileResponse(HERE / request.match_info["name"], headers={
        "Cache-Control": "no-store", "Content-Type": "text/javascript"})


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
            ctl.send_all("stop")
    return ws


async def main(args: argparse.Namespace) -> None:
    agents = [Agent(socket.gethostname(), ["bash", "-c", AGENT_CMD])]
    if not args.solo:
        agents.append(Agent(args.other, SSH + [args.other, AGENT_CMD]))
    for a in agents:
        await a.start()
    ctl = Controller(agents)
    app = web.Application()
    app["controller"] = ctl
    app.router.add_get("/", page)
    app.router.add_get("/ws", socket_handler)
    for name in SCRIPTS:
        app.router.add_get(f"/{{name:{name.replace('.', '[.]')}}}", script)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", args.port).start()
    print(f"Driving {', '.join(a.name for a in agents)}. Open http://localhost:{args.port} in a browser"
          f" (VS Code: Ports tab; ssh: -L {args.port}:localhost:{args.port}). Ctrl-C to quit.", flush=True)
    tasks = [asyncio.create_task(ctl.send_speeds()), asyncio.create_task(ctl.show_status())]
    try:
        await asyncio.Event().wait()  # until Ctrl-C
    finally:  # both stand still, then the agents end
        for t in tasks:
            t.cancel()
        await asyncio.gather(*(a.close() for a in agents))
        await runner.cleanup()
        for a in agents:
            print(f"{a.name}: {a.last}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Drive this Pupper and another one at once from a browser.")
    parser.add_argument("--other", default="pupper1", help="the other robot's ssh name (default: pupper1)")
    parser.add_argument("--solo", action="store_true", help="drive only this robot")
    parser.add_argument("--port", type=int, default=PORT, help=f"the page's port (default {PORT})")
    try:
        asyncio.run(main(parser.parse_args()))
    except KeyboardInterrupt:
        pass
