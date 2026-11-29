"""Go or no-go before testing on the robot. It only reads logs and files: nothing moves, no ROS.

    python3 robot/preflight.py

It looks at the I2C bus the IMU is on (the kernel's log), whether the stack and other
programs are running, the temperature, and whether the jump and handstand tricks are
installed. It can't see whether the balance will be good: be ready with the e-stop.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

LAST_S = 120  # I2C errors this recent are a no-go
MAX_TEMP_C = 75.0
GEMINI_PUPPER = Path(os.environ.get("GEMINI_PUPPER_DIR", Path(__file__).resolve().parents[2] / "gemini_pupper"))
STUCK = "stuck at low"
I2C_ERROR = re.compile(r"i2c_designware.*(timed out|lost arbitration|stuck at low)")


def run(*cmd: str) -> str | None:
    """A command's output, or None if it could not run (so "no errors" is never just a failed look)."""
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout if done.returncode == 0 else None


def i2c(recent: str | None, boot: str | None) -> tuple[bool, str]:
    """Go?, and why, from the kernel's log of the last LAST_S and of this whole boot."""
    if recent is None or boot is None:
        return False, "could not read the kernel's log (journalctl -k)"
    now = sum(bool(I2C_ERROR.search(line)) for line in recent.splitlines())
    ever = sum(bool(I2C_ERROR.search(line)) for line in boot.splitlines())
    if now:
        why = "a device is holding the data line down (SDA stuck at low)" if STUCK in boot else "errors"
        return False, f"{now} errors in the last {LAST_S} s, {ever} this boot: {why}. Power Pupper fully off, not just a reboot"
    if ever:
        return False, f"quiet for {LAST_S} s, but {ever} errors this boot: power Pupper fully off and check again"
    return True, "no errors this boot"


def main() -> int:
    recent = run("journalctl", "-k", "-b", "0", "--no-pager", "-q", "--since", f"-{LAST_S}s")
    boot = run("journalctl", "-k", "-b", "0", "--no-pager", "-q")
    ok, why = i2c(recent, boot)
    rows = [("I2C (the IMU's bus)", ok, why)]

    temp = re.search(r"([\d.]+)", run("vcgencmd", "measure_temp") or "")
    rows.append(("Pi temperature", bool(temp) and float(temp[1]) < MAX_TEMP_C, f"{temp[1]} C" if temp else "could not read it"))
    throttled = re.search(r"0x([0-9a-f]+)", run("vcgencmd", "get_throttled") or "")
    rows.append(("power", bool(throttled) and int(throttled[1], 16) == 0, "no undervoltage" if throttled and int(throttled[1], 16) == 0 else f"throttled={throttled[0] if throttled else '?'}"))
    tricks = GEMINI_PUPPER / "tricks"
    rows.append(("jump-turn", (tricks / "jump" / "trick.yaml").exists(), "the jump trick is installed" if (tricks / "jump" / "trick.yaml").exists() else f"no jump in {tricks}"))
    have = (tricks / "handstand" / "trick.yaml").exists() and (tricks / "handstand" / "policy.json").exists()
    rows.append(("handstand", have, "installed (a TA's OK before its first run!)" if have else "not trained or not installed: K will be refused"))

    for name, ok, why in rows:
        print(f"{'GO   ' if ok else 'NO-GO'}  {name:20} {why}")
    for name in ("ros2_control_node", "drive_agent.py", "game_server.py"):
        up = run("pgrep", "-f", f"[{name[0]}]{name[1:]}") is not None
        print(f"info   {name:20} {'running' if up else 'not running'}")
    return 0 if all(ok for name, ok, _ in rows if name != "handstand") else 1


if __name__ == "__main__":
    sys.exit(main())
