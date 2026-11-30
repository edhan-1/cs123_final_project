"""The page's E-STOP: every line on stdin makes Pupper limp, at once (drive_both.py starts this).

It sends what the gamepad's right stick sends (/emergency_stop: the walking policy and the tricks go
limp, even in a jump), and takes the stiffness from Move Pupper's position controllers itself. It says
"listeners N" when that changes. Stdin closing just ends it: drive_both.py quitting is not an emergency.
It is as fast as the Wi-Fi between the page and Pupper: keep a hand near the gamepad when you have one.
"""

from __future__ import annotations

import signal
import sys
import threading
import time

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.signals import SignalHandlerOptions
from std_msgs.msg import Empty, Float64MultiArray

REPEATS, GAP_S = 5, 0.02  # a few times, in case one message is lost


def main() -> int:
    for s in (signal.SIGINT, signal.SIGHUP):  # the terminal's Ctrl-C: drive_both.py ends this, last
        signal.signal(s, signal.SIG_IGN)
    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
    node = rclpy.create_node("estop_agent")
    stop = node.create_publisher(Empty, "/emergency_stop", 10)
    soft = [(node.create_publisher(Float64MultiArray, f"/forward_{k}_controller/commands", 10), [v] * 12) for k, v in (("kp", 0.0), ("kd", 0.1))]

    def count() -> None:
        said = None
        while rclpy.ok():
            n = stop.get_subscription_count()
            if n != said:
                said = n
                print(f"listeners {n}", flush=True)
            time.sleep(0.5)

    def spin() -> None:
        try:
            rclpy.spin(node)
        except ExternalShutdownException:
            pass
    threads = [threading.Thread(target=f, daemon=True) for f in (count, spin)]
    for t in threads:
        t.start()
    for _line in sys.stdin:
        for _ in range(REPEATS):
            stop.publish(Empty())
            for p, values in soft:
                p.publish(Float64MultiArray(data=values))
            time.sleep(GAP_S)
        print(f"sent {stop.get_subscription_count()}", flush=True)
    rclpy.try_shutdown()
    for t in threads:
        t.join(1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
