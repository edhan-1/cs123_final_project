"""Checks of drive_both.py's controller with stand-in robots and a fake clock: what each
robot is told when the page sends keys, both hands, or one hand each. No ROS, nothing moves.
    python3 robot/test_drive_both.py
"""

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import drive_both as db  # noqa: E402

clock = [100.0]
db.time = SimpleNamespace(monotonic=lambda: clock[0])  # drive_both's clock, and only its

passed = 0


def check(name: str, ok: bool, got=None) -> None:
    global passed
    if not ok:
        raise SystemExit(f"FAIL  {name}\n      got: {got}")
    passed += 1
    print(f"ok    {name}")


def rig():
    lines = ([], [])
    agents = [SimpleNamespace(name=n, send=out.append) for n, out in zip(("pupper2", "pupper1"), lines)]
    return db.Controller(agents), lines


def speeds(ctl):
    return [ctl.doing(k)[:3] for k in range(len(ctl.agents))]


STILL, FWD, BACK = (0.0, 0.0, 0.0), db.MOVES["up"][:3], db.MOVES["down"][:3]
LEFT, RIGHT = db.MOVES["left"][:3], db.MOVES["right"][:3]
each = lambda a, b: {"hold": "none", "holds": [a, b], "source": "hands"}  # noqa: E731

ctl, lines = rig()
ctl.on_message({"hold": "up", "source": "keys"})
check("a key: both robots get it", speeds(ctl) == [FWD, FWD], speeds(ctl))

ctl.on_message(each("up", "right"))
check("one hand each: each robot gets its own hand's key", speeds(ctl) == [FWD, RIGHT], speeds(ctl))
check("... and the page says what each is told", ctl.doing_words().startswith("pupper2: forward") and "pupper1: turn right" in ctl.doing_words(), ctl.doing_words())

ctl.on_message({"hold": "down", "source": "keys"})
check("a key wins over the hands, for both", speeds(ctl) == [BACK, BACK], speeds(ctl))
ctl.on_message({"hold": "none", "source": "keys"})
check("a message without holds ends one hand each", speeds(ctl) == [STILL, STILL], speeds(ctl))

ctl.on_message(each("cw", "jump"))
check("one hand can't circle, or send anything but a walking key", speeds(ctl) == [STILL, STILL], speeds(ctl))
ctl.on_message({"hold": "none", "holds": ["up", "up"], "source": "keys"})
check("holds count only from the hands", speeds(ctl) == [STILL, STILL], speeds(ctl))
ctl.on_message(each("left", None))
check("a missing or odd key is standing still", speeds(ctl) == [LEFT, STILL], speeds(ctl))

clock[0] += db.DEADMAN_S + 0.01
check("the page quiet for DEADMAN_S: both stand still", speeds(ctl) == [STILL, STILL], speeds(ctl))

# walking by hand stops after HANDS_WALK_MAX_S, for each robot on its own
ctl, lines = rig()
ctl.on_message(each("up", "none"))
clock[0] += 2.0
ctl.on_message(each("up", "up"))
clock[0] += 1.5
ctl.on_message(each("up", "up"))
check("one hand each: a hand that walked HANDS_WALK_MAX_S stops only its own robot", speeds(ctl) == [STILL, FWD], speeds(ctl))
check("... and the page says why", "bring that hand back" in ctl.doing(0)[3], ctl.doing(0)[3])
ctl.on_message(each("none", "up"))
ctl.on_message(each("up", "up"))
check("... until that hand rests", speeds(ctl) == [FWD, FWD], speeds(ctl))

# STOP: the hands must rest before walking again
ctl, lines = rig()
ctl.on_message(each("up", "left"))
ctl.on_message({"cmd": "stop"})
check("STOP: both robots told to stop", lines[0][-1] == "stop" and lines[1][-1] == "stop", lines)
ctl.on_message(each("up", "left"))
check("... and hands still up don't walk them again", speeds(ctl) == [STILL, STILL], speeds(ctl))
ctl.on_message(each("none", "none"))
ctl.on_message(each("up", "left"))
check("... until the hands have rested", speeds(ctl) == [FWD, LEFT], speeds(ctl))
ctl.on_message({"cmd": "estop"})
ctl.on_message(each("up", "left"))
check("the E-STOP: the same", speeds(ctl) == [STILL, STILL], speeds(ctl))

# a hand's fist jumps only its robot
ctl, lines = rig()
ctl.on_message({"cmd": "jump", "robot": 1})
check("one hand's fist: only its robot jumps", lines == ([], ["jump"]), lines)
ctl.on_message({"cmd": "jump", "robot": 0})
check("the other hand may jump its robot meanwhile", lines == (["jump"], ["jump"]), lines)
ctl.on_message({"cmd": "jump", "robot": 1})
check("but each robot jumps at most once every JUMP_GAP_S", lines == (["jump"], ["jump"]), lines)
ctl.on_message({"cmd": "jump"})
check("a jump of both waits for every robot's JUMP_GAP_S", lines == (["jump"], ["jump"]), lines)
clock[0] += db.JUMP_GAP_S
for bad in (2, -1, True, "1", None):
    ctl.on_message({"cmd": "jump", "robot": bad})
check("a robot that isn't there, or isn't a number, jumps nothing", lines == (["jump"], ["jump"]), lines)
ctl.on_message({"cmd": "jump"})
check("a jump of both then goes to both", lines == (["jump", "jump"], ["jump", "jump"]), lines)
ctl.on_message({"cmd": "stand", "robot": 0})
check("only the jump goes to one robot: stand still goes to both", lines[0][-1] == "stand" and lines[1][-1] == "stand", lines)

# jump rope: only the robot chosen for it hops, jumps or goes into hop mode
ctl, lines = rig()
ctl.on_message({"cmd": "hop_on", "source": "rope"})
ctl.on_message({"cmd": "hop", "source": "rope"})
check("jump rope: the first robot by default, the other stands still", lines == (["hop_on", "hop"], []), lines)
ctl.on_message({"cmd": "rope_robot", "robot": 1})
clock[0] += 5
ctl.on_message({"cmd": "jump", "source": "rope"})
check("jump rope with the other robot: only it jumps", lines == (["hop_on", "hop"], ["jump"]), lines)
for bad in (2, -1, "1", None):
    ctl.on_message({"cmd": "rope_robot", "robot": bad})
check("a robot that isn't there, or isn't a number, can't be chosen", ctl.rope_robot == 1, ctl.rope_robot)
ctl.on_message({"cmd": "hop_off"})
ctl.on_message({"cmd": "stop", "source": "rope"})
check("everything else still goes to both (hop mode off by H, stop)",
      lines[0][-2:] == ["hop_off", "stop"] and lines[1][-2:] == ["hop_off", "stop"], lines)

# with --solo there is one robot: the second hand steers nothing
ctl = db.Controller([SimpleNamespace(name="pupper2", send=lambda line: None)])
ctl.on_message(each("up", "left"))
check("--solo: the first hand steers the one robot, the other nothing", speeds(ctl) == [FWD], speeds(ctl))
check("--solo: one line for the page", ctl.doing_words() == db.MOVES["up"][3], ctl.doing_words())

print(f"\n{passed} checks passed")
