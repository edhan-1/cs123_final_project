"""Has this Pupper got everything the demo needs? It only looks (and links the pup command): nothing moves.

    python3 robot/setup_check.py      or   pup setup

What git doesn't carry: the trained tricks in gemini_pupper/tricks, cloudflared, and the pup command.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
GP = Path(os.environ.get("GEMINI_PUPPER_DIR", HERE.parent / "gemini_pupper"))
TEAM = "edhan1-stanford-university/mjlab"
BIN = Path.home() / ".local/bin"
CLOUDFLARED = ("mkdir -p ~/.local/bin && curl -L -o ~/.local/bin/cloudflared"
               " https://github.com/cloudflare/cloudflared/releases/download/2026.11.2/cloudflared-linux-arm64"
               " && echo \"04a7b7f08bce85d56b26ffe1fdbfbb21a074495a363d16f0783c40e25b5c5281  $HOME/.local/bin/cloudflared\" | sha256sum -c"
               " && chmod +x ~/.local/bin/cloudflared")


def ros_has(package: str) -> bool:
    return any((Path(p) / package).exists() for p in ("/opt/ros/jazzy/share", Path.home() / "pupperv3-monorepo/ros2_ws/install"))


def libraries() -> str:
    try:
        import aiohttp  # noqa: F401
        import cv2
        import numpy  # noqa: F401
    except ImportError as e:
        return f"missing {e.name}"
    return "" if hasattr(cv2, "QRCodeEncoder") else "OpenCV is too old to make QR codes"


def main() -> int:
    rows: list[tuple[bool, bool, str, str]] = []  # (there?, needed for the demo?, what, how to get it)

    def need(ok: bool, what: str, fix: str = "", must: bool = True) -> None:
        rows.append((bool(ok), must, what, fix))
    link = BIN / "pup"
    if not link.exists():
        BIN.mkdir(parents=True, exist_ok=True)
        link.symlink_to(HERE / "pup")
    need(link.resolve() == (HERE / "pup").resolve(), "the pup command", f"ln -sf {HERE / 'pup'} {link}   (it points somewhere else now)")
    head = subprocess.run(["git", "-C", str(HERE), "log", "-1", "--format=%h on %D"], capture_output=True, text=True).stdout.strip()
    need((HERE / "robot/move_pupper.py").exists(), f"the code ({head or 'not a git folder'})", "git pull")
    need(GP.exists() and (GP / "robot/robot_api.py").exists(), f"gemini_pupper ({GP})", "clone it next to this folder, or set GEMINI_PUPPER_DIR")
    need((GP / "web/dist/index.html").exists(), "gemini_pupper's web app", f"{GP}/robot/setup.sh")
    need(not libraries(), "Python libraries", libraries())
    need(ros_has("forward_command_controller"), "ROS position controllers (for the tilt)", "sudo apt install ros-jazzy-forward-command-controller")
    need(shutil.which("cloudflared") or (BIN / "cloudflared").exists(), "cloudflared (the phones' QR code)", CLOUDFLARED)
    get = f"cd {GP} && python3 robot/get_trick.py {TEAM}/"
    for name, what, how, must in (("jump", "jump, jump-turn", "git pull in gemini_pupper", True), ("stand_downward_dog", "the finale's bow", "git pull in gemini_pupper", False),
                                  ("handstand", "handstand", get + "yel2zvvl --name handstand   (needs the team's W&B login; or copy the folder from the other Pupper)", False),
                                  ("hop", "hop mode, jump rope", get + "79q1gkhk --name hop   (v7k), and its trick.yaml from the other Pupper", False),
                                  ("bamboo", "bamboo mode (hop forward, back)", "copy tricks/bamboo from the Pupper that has it", False)):
        have = all((GP / "tricks" / name / f).exists() for f in ("trick.yaml",)) and (name == "jump" or (GP / "tricks" / name / "policy.json").exists())
        need(have, f"trick: {what}", how, must)
    for ok, must, what, fix in rows:
        print(f"{'ok   ' if ok else 'NEED ' if must else 'no   '} {what}")
        if not ok and fix:
            print(f"        {fix}")
    missing = [r for r in rows if not r[0] and r[1]]
    print("\n" + ("Move Pupper's demo has what it needs here. ('no' rows: those moves are refused, nothing else.)" if not missing else f"{len(missing)} things to get first (NEED)."))
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
