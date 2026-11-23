#!/bin/bash
# Stop red light, green light: stop the eye, relax the motors, stop the app, the
# game server and the robot stack. gemini_pupper's stop.sh does all of it (it relaxes the motors
# through the server on port 8000, then stops whatever serves that port, which is
# the game server), so this only finds it and makes sure the game server is gone.
HERE=$(cd "$(dirname "$0")" && pwd); REPO=$(dirname "$HERE")
GP=${GEMINI_PUPPER_DIR:-$(dirname "$REPO")/gemini_pupper}
[ -x "$GP/robot/stop.sh" ] || { echo "Can't find $GP/robot/stop.sh: set GEMINI_PUPPER_DIR"; exit 1; }
pkill -f "[r]obot/eye.py" 2>/dev/null   # first: with no eye, a game by camera stands still
# drive_both.py and its drive_agent.py (robot/start.sh --stack-only): stand still and end.
pkill -f "[d]rive_both.py" 2>/dev/null; pkill -f "[d]rive_agent.py" 2>/dev/null
for i in $(seq 1 6); do pgrep -f "[d]rive_agent.py" >/dev/null || break; sleep 0.5; done
pkill -9 -f "[d]rive_agent.py" 2>/dev/null
# gemini_pupper's stop.sh relaxes the motors through the server on port 8000. With the stack
# alone (--stack-only) there is none, and the motors would go on holding their last pose after
# the stack is gone. So relax them here first, through the robot API: Pupper lies down.
if pgrep -f "[r]os2_control_node" >/dev/null && ! ss -ltnH "sport = :8000" | grep -q .; then
  echo "no game server: relaxing the motors through the robot API (Pupper lies down)"
  bash -c "source /opt/ros/jazzy/setup.bash; source $HOME/pupperv3-monorepo/ros2_ws/install/local_setup.bash
    export ROS_LOCALHOST_ONLY=1; timeout 20 python3 -u $HERE/drive_agent.py --relax 2>>/tmp/gemini-pupper/drive.log"
  sleep 1
fi
"$GP/robot/stop.sh"
pkill -f "[r]obot/game_server.py" 2>/dev/null
exit 0
