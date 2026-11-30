"""A keyboard e-stop, for when there is no gamepad: ANY key stops the robot. It can't start anything.

    source /opt/ros/jazzy/setup.bash; export ROS_LOCALHOST_ONLY=1
    python3 robot/keyboard_estop.py      in a terminal on this robot; keep the cursor in it

It publishes /emergency_stop, what the gamepad's right stick publishes: the walking
controller goes limp at once, even in the middle of a jump, and the robot API relaxes the
rest. When crowd/tilt_agent.py's position controllers hold the legs, it takes their stiffness
away itself, even if that program has died. Pupper DROPS. It is weaker than the gamepad: a key
typed over Wi-Fi arrives late, or not at all if the network is gone, so keep the gamepad e-stop
when you have one.

Trigger-happy on purpose: closing the terminal, Ctrl-C or an error stops the robot, too.
It says NOT READY until something on the robot is listening.
"""

from __future__ import annotations

import os
import select
import signal
import sys
import termios
import time
import tty

import rclpy
from rclpy.signals import SignalHandlerOptions
from std_msgs.msg import Empty, Float64MultiArray

TOPIC = "/emergency_stop"
REPEATS, GAP_S = 5, 0.02  # send it a few times, in case one message is lost


def main() -> int:
    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)  # Ctrl-C must stop the robot before ROS ends
    node = rclpy.create_node("keyboard_estop")
    pub = node.create_publisher(Empty, TOPIC, 10)
    soft = [(node.create_publisher(Float64MultiArray, f"/forward_{k}_controller/commands", 10), [v] * 12) for k, v in (("kp", 0.0), ("kd", 0.1))]

    def stop(why: str) -> None:
        for _ in range(REPEATS):
            pub.publish(Empty())
            for p, values in soft:  # heard only by crowd tilt's controllers, when they are active
                p.publish(Float64MultiArray(data=values))
            time.sleep(GAP_S)
        try:
            print(f"\r\n*** E-STOP ({why}): sent to {pub.get_subscription_count()} listeners. Pupper drops. ***\r", flush=True)
        except OSError:  # the terminal is gone; the stop was sent
            pass

    def closing(_signal, _frame) -> None:
        raise SystemExit("the terminal closed")

    signal.signal(signal.SIGHUP, closing)
    signal.signal(signal.SIGTERM, closing)
    fd = sys.stdin.fileno()
    before = termios.tcgetattr(fd)
    said = None
    try:
        tty.setraw(fd)  # each key arrives at once, Ctrl-C too (as a key)
        while True:
            ready = pub.get_subscription_count() > 0
            if ready != said:
                said = ready
                print(f"\r\n{'READY: any key is the e-stop (q quits, and stops the robot)' if ready else 'NOT READY: nothing on this robot is listening. Is the stack running?'}\r", flush=True)
            if select.select([fd], [], [], 0.1)[0]:
                key = os.read(fd, 32)
                stop("a key" if key else "the terminal closed")
                if not key or key in (b"q", b"\x03"):
                    return 0
    except BaseException as e:  # an error, or the terminal closing: stop first
        stop(type(e).__name__ if not isinstance(e, SystemExit) else str(e))
        raise
    finally:
        try:
            termios.tcsetattr(fd, termios.TCSADRAIN, before)
        except (OSError, termios.error):
            pass
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    sys.exit(main())
