# cs123_final_project
Final Project for CS123 Fall 2026

**Two Puppers that move together.** One browser page steers both robots at
once, with the keyboard or with hand gestures in front of a webcam. They walk,
turn, circle each other face to face, jump, and do a small, fast hop we trained
for jump rope. Next, they will see each other through AprilTags.

**Both robots move.** Have a person at each one with a hand near its gamepad.
Pressing the right stick is the e-stop, and it works the whole time.

## What's where

```
robot/
  start.sh --stack-only      start the robot stack on a Pupper (about a minute)
  stop.sh                    relax the motors and stop everything
  drive_both.py              the controller, on pupper2: serves the page, drives both robots (port 8020)
  drive_both.html            the page: a card per robot, buttons, keys, the hand panel
  drive_agent.py             what drive_both.py runs on each robot: lines in, robot API calls out
  hands.js                   the webcam, the hand tracker and the start pose
  gestures.js                which gesture the hands make
  test_gestures.mjs          node robot/test_gestures.mjs   checks of the gestures; nothing moves
  test_drive_both.py         python3 robot/test_drive_both.py   checks of what each robot is told (keys, hands, one hand each); nothing moves
  rope_cam.js                jump rope mode: the webcam, the pose tracker and the turning wrist
  rope.js                    the rope's speed and timing from the wrist's height; when to hop
  rope_replay.mjs            node robot/rope_replay.mjs   replay a recording through rope.js, hop by hop
  test_rope.mjs              node robot/test_rope.mjs   checks of the rope timing; nothing moves
  test_beat.mjs              node robot/test_beat.mjs   checks of beat timing (count-in, hops on the beeps); nothing moves
  tape.js                    jump rope mode: find and follow the blue tape on the turning wrist
  test_tape.mjs              node robot/test_tape.mjs   checks of the tape finder, with made-up pictures
  rope_log.py                summarize a jump rope recording (the Record button): python3 robot/rope_log.py
  jump_record.py             measure jumps and hops by listening (moves nothing): delay, tilt, wobble
  jump_turn.py               the jump-turn: what to command at each moment of it
  test_jump_turn.py          python3 robot/test_jump_turn.py   checks of the jump-turn; nothing moves
  test_handstand.py          python3 robot/test_handstand.py   checks of the handstand command; no ROS, nothing moves
  preflight.py               python3 robot/preflight.py   go or no-go before testing (I2C, power, tricks); nothing moves
training/
  hop_trick.ipynb            Colab notebook: design and train the hop trick (pupper-mjlab, W&B)
  handstand_trick.ipynb      Colab notebook: design and train the handstand kick
```

`game/`, `web/` and the rest of `robot/` (`game_server.py`, `eye.py`, `pose.py`,
`bootstrap.py`) belong to our earlier red light, green light project. Driving
doesn't use them.

This repo needs **gemini_pupper next to it** (`~/labs/gemini_pupper`, set up
with its `robot/setup.sh`). We use its robot stack, its robot API
(`robot/robot_api.py`) and its tricks, including the hop, and change nothing in
it except `tricks/hop/`. If yours is somewhere else, set `GEMINI_PUPPER_DIR`.
`start.sh` also looks for our lab 5 follower in **follow_me_pupper next to it**
(`FOLLOW_ME_DIR`). Without the follower, the stack runs its own person detector
all the time, which keeps the Pi hotter.

## The two robots

| | pupper2 | pupper1 |
| --- | --- | --- |
| How to reach it | the one we SSH into | from pupper2: `ssh pupper1` (no password; `pi@pupper.local`) |
| This project | `~/labs/cs123_final_project` | `~/cs123_group2_final_project/cs123_final_project` |
| Next to it | `gemini_pupper`, `follow_me_pupper` | the same, in the group folder |

pupper1 is shared with other teams, so keep our files in the group folder. To
copy changes there from pupper2:

```bash
rsync -a --exclude __pycache__ ~/labs/cs123_final_project/ pupper1:cs123_group2_final_project/cs123_final_project/
```

**`both 'command'`** (on pupper2, `~/.local/bin/both`) runs a command on both
robots at once. It starts in this project's folder on each robot, with ROS set
up, and every output line starts with the robot's name. `both -l` runs it only
here, and `both -r` only on pupper1. For example:

```bash
both 'python3 ~/pupperv3-monorepo/robot/utils/check_batt_voltage.py | tail -1'   # both batteries
```

## Starting and stopping

Put both robots on the floor with clear space around each. For the hand
gestures and circling, face them towards each other about 1.5 m apart.

```bash
both 'robot/start.sh --stack-only'   # 1. the robot stack on both (about a minute)
python3 robot/drive_both.py          # 2. on pupper2: the controller (Ctrl-C to quit)
                                     # 3. on the laptop, in Chrome: http://localhost:8020
both 'robot/stop.sh'                 # 4. done: relaxes the motors and stops the stack on both
```

For step 3, VS Code forwards port 8020 by itself (see its Ports tab). With plain
ssh, run `ssh -N -L 8020:localhost:8020 pi@pupper2` on the laptop first.

**Always use `--stack-only`.** Plain `robot/start.sh` also starts the old game
server on port 8000. The drive agent refuses to start next to it, so that two
programs never give the legs orders at once. On a robot whose stack is already
running, `--stack-only` keeps the stack and stops only the game server.

`robot/stop.sh` relaxes the motors through the robot API before it stops the
stack, so a robot stopped in the middle of a drive doesn't stay standing on
stiff motors. Press **L** (lie down) on the page first anyway.

Start `drive_both.py` after both stacks are up. If a card on the page says
`NOT CONNECTED`, read the message under it, fix the problem, and restart
`drive_both.py`. It doesn't reconnect by itself.

## The page

Each robot has a card showing what it is doing ("lying down", "standing, ready
to walk", "FALLEN", ...), its battery (read every 10 s), and the last thing it
said. Below 15% battery a robot won't stand up or jump, but it can still walk
back to you. The line under the cards says what both robots are being told.

| Key | Button | Both puppers |
| --- | --- | --- |
| S | Stand up | stand up (about 4 s). Do this first. |
| hold ↑ / ↓ | ↑ ↓ | walk forward / back at 0.3 m/s |
| hold ← / → | ← → | turn left / right on the spot at 45°/s |
| hold Q / E | ↺ ↻ | circle counter-clockwise / clockwise around each other, face to face (see below) |
| Space | Jump | jump in place (only while standing still); in hop mode, one small hop |
| A / D | Jump-turn left / right | jump and turn a quarter turn (only while standing still; not in hop mode; see "The jump-turn") |
| K | Handstand | kick the hind legs up and land on them (only while standing still; not in hop mode; needs the handstand trick, see "The handstand") |
| F | Finale | the jump-turn right, then a bow: the course's `stand_downward_dog` (only while standing still; not in hop mode) |
| H | Hop mode | on: both get into the hop trick's ready stance (from standing still). Off (or S): both stand back up |
| O | Loop jumps | jump again (in hop mode: hop again) as soon as every robot is ready; any key, STOP, a fall or a refusal ends it |
| J | Jump rope | jump rope mode on / off (it turns hop mode on first): the webcam times the hops to your rope |
| T | Track | what marks the turning wrist in jump rope mode: blue tape on it (default) or the body |
| B | Timing | jump rope timing: beat (default: Pupper hops to the page's beeps) or follow (to the rope the camera sees) |
| L | Lie down | relax the motors: lie down |
| X or Esc | STOP | stop and stand still |

Let go of a key and both stop at once, because a browser knows when a key is
released.

**Hop mode** needs the hop trick on both robots (see "The hop trick" below). In
hop mode both robots wait in a bent-knee ready stance, and Space makes both do
one small, fast hop and land back in the stance. One hop may wait while another
plays, so hops can follow each other, but more presses are refused. Walking,
turning, the big jump and hand control are off in hop mode. L lies them down
from it, and the e-stop works as always.

**Circling** sends the same command to both robots. Facing each other, each
slides to its own left at 0.2 m/s and turns right, so the pair turns about the
point between them (clockwise, seen from above). The turn rate that keeps them
face to face depends on how far apart they are, which nothing measures yet.
`ORBIT_RADIUS` in `drive_both.py` assumes they are 1.5 m apart (15°/s). If they
are closer, they end up facing outwards; if further apart, inwards.

## Hand control

The panel at the bottom of the page. The laptop needs a webcam, and the
internet to load the hand tracker. The tracker is Google's MediaPipe, which runs
in the browser, so no video leaves the laptop.

1. Stand both puppers up (S), facing each other, about 1.5 m apart.
2. Press **Start camera** and allow the camera. Blue lines follow your hands.
3. Raise both hands, palms open, about shoulder width apart. When the page says
   so, press **Enter** (or **Confirm start**). That pose is the start, and every
   gesture is measured from it.
4. Steer. The label on the video says what the page sees:

| Your hands | Both puppers |
| --- | --- |
| closer together than at the start | walk forward: towards each other |
| further apart | walk back: away from each other |
| turned 20° like a steering wheel: right hand lower = clockwise, left hand lower = counter-clockwise | circle that way around each other, face to face |
| back at the start | stand still |
| dropped, or out of view | stand still |
| a fist (either hand), held 0.3 s | jump, once per fist: open your hand and make a fist again to jump again |

### One hand each

Press **G** (or **One hand each**) to give each hand its own pupper. Your **right hand** steers the
pupper on the **right** card, and your **left hand** the one on the left; **Swap hands** trades them.
Each hand is a joystick, measured from where it was in the start pose, in hand sizes:

| That hand | Its pupper |
| --- | --- |
| up, a hand size or more | walk forward |
| down a hand size (not dropped) | walk back |
| sideways, a hand size or more, to your left / right | turn left / right on the spot |
| near where it started | stand still |
| dropped (2.5 hand sizes down), or out of view | stand still |
| a fist, held 0.3 s | only that pupper jumps, once per fist |

If a hand moves both ways, the way it moved further wins. There is no circling with one hand: circling
only keeps them face to face when both get the same command. The hands are drawn in two colours (right
blue, left orange) so you can see which the page thinks is which, and the label says what each pupper is
told. The rules below hold for each hand on its own: 3 s of walking, then that hand must come back to its
start; one jump per robot every 2 s; keys win over both hands. After STOP, a jump or the E-STOP, a
hand must come back to its start before its pupper walks again. With one robot (`--solo`), only
the hand set to the first card steers it.

**R** sets a new start pose. The grey line under the video shows the numbers
behind each gesture: the turn, the spread, how many fingers look curled on each
hand, and how your hands were told apart. If a gesture isn't read the way you
mean it, that line says why.

**Which hand is which.** MediaPipe names each hand left or right. The names stay
correct when your hands are stacked or crossed, unlike going by where the hands
are in the picture, which reads a turn past vertical backwards. MediaPipe names
the hands as if the picture were mirrored, so on some cameras its "Left" is your
right hand. The start pose, with your hands side by side, learns which name your
left hand has. If MediaPipe gives both hands the same name, the page goes by
where they are.

These rules keep the hands from running away with the robots:

- A walking gesture or a fist counts once it has lasted 0.3 s; a stopping
  gesture counts at once. Going straight from one moving gesture to another
  stands still in between. Hands down wins over a fist (hands often close as
  they drop), so dropping your hands always stops the robots and never makes them
  jump. The Pi allows at most one jump every 2 s, and only while both robots are
  standing still.
- Walking by hand stops by itself after 3 s (`HANDS_WALK_MAX_S` in
  `drive_both.py`, checked on the Pi, not in the page). Bring your hands back to
  the start to go again. Nothing sees yet how close the robots are.
- The keys and STOP always win over the hands. If the camera freezes or the tab
  is hidden, the hands count as "stand still".
- The camera works only on `http://localhost:8020`. Browsers refuse a camera on
  a plain `http://` address such as the Pi's.

## Jump rope mode

**One Pupper jumps rope; the other stands still.** "Pupper:" in the panel picks which one
(the first by default). It jumps (not hops), 1.0 s early, by default. `drive_both.py` sends the rope's hops, jumps and hop mode only to it.

The jump rope panel at the bottom of the page. It has two timings (**B** switches):

- **beat** (the default): the page beeps the rhythm and Pupper hops to the beeps, from
  the first one. The camera is the safety.
- **follow**: no beeps; the camera learns the turner's rhythm, and Pupper joins in on
  about the third turn.

Follow timing has a problem once Pupper stands under the rope: the rope comes round
in less than one turn, before the camera has learnt anything. Beat timing gets round
that by giving the turner the rhythm instead of learning it.

**Jump with: hop or jump** (a button in the panel). The hop is the small hop trick
(below), in hop mode. The jump is the course jump, from standing: higher (7-8 cm),
but slow. The robot API's play_reference_trick checks the controllers (about 0.2 s),
stands still 0.5 s, plays the 0.94 s jump, then waits a fixed 1.2 s for it to land. The
agent plays it itself instead (`quick_jump` in `drive_agent.py`): no controller check
(it knows Pupper is standing in the walking controller), the 0.5 s only if Pupper was
just walking, the same jump reference, then only until the IMU says Pupper has landed
and is still (level within 20 degrees, turning slower than 0.5 rad/s, for 0.15 s; 1.2 s
at most). Then the agent turns Pupper back to
the heading it had before the jump (the jump lands turned left: 13-23 degrees, 17 on
average, in 8 jumps on pupper2), closed loop on the IMU, within 3 degrees once it has stopped coasting (it waits
0.3 s and looks again), for at most 2 s. So Pupper is busy about 2.2 s a jump and turns down any jump that comes sooner. The Pi also allows
one jump every 2 s anyway (`JUMP_GAP_S`). So the jump works with beat timing and
a slow beat: 0.38 a second (2.6 s a beat) to start with, and "Hop this early" 0.40 s
(the network, plus about 0.3 s into the jump's reference to the middle of its push and
tuck). That is too slow to turn a rope over the head (it only keeps its
arc at about 0.5 turns a second or faster), so swing the rope back and forth under
Pupper instead, lowest under its feet on every high beep: the wrist is lowest then
too, so the camera's checks work the same way. Each choice keeps its own "Beat"
and "Hop this early". The jump lands tilted and a little turned, so a run of jumps
will slowly turn Pupper.

### Beat timing

Press **J**. Three low beeps count in at the "Beat" speed (0.9 turns a second to start
with: our turner's speed), with big 3, 2, 1 on the video, then a high beep every turn.
The turner starts turning on the count-in and lands the rope on the high beeps, like
playing to a metronome. Pupper starts each hop "Hop this early" before a high beep,
beginning with the first, so it can stand under the rope from the start. The beeps
are scheduled on the browser's audio clock, so they are exactly on the beat (`Beat` in
`robot/rope.js`, `scheduleBeeps` in `robot/rope_cam.js`).

The camera still watches the wrist, and it can stop hops but never adds any:

- no hops while it can't see the turning wrist;
- on the first two beats, while the turner is getting going, the wrist only has to be
  moving;
- after that, only while the rope really turns (the follow timing's checks below)
  at about the beat's speed, within 25%, and lands within a quarter of a turn of the
  beeps.

If the turner is ahead of or behind the beeps, the hops move with them. People turn a
little ahead of a click (ours by 0.25-0.35 s at 0.9 turns a second), so each lowest
point moves the beat half way to it (0.8 of the way on the first ones), and "off the
beat" (more than a quarter of a turn, and at most 0.3 s) is measured from where the
turner has been, not from the beep. The followed beat stays within 0.45 of a turn of
the beeps. With the watch or phone, beat timing also keeps only the motion at the beat's
speed (two band-pass stages): a slow turn is pushed along twice a turn, harder than the
push at its bottom. The beat
speed is fixed when J is pressed; slide "Beat" and press J again to change it.

### Follow timing

The turner's wrist goes up and down
once per turn of the rope, and the rope is at the bottom when the wrist is at its
lowest. `robot/rope.js` uses only the wrist's **height**, so it works whether the camera
sees the wrist go round a circle or, edge-on, up and down along a line (as in our first
real recording):

- **the speed:** how long until the height's wave repeats (the best match of the last
  3 s with itself shifted by one turn);
- **when the wrist is next at its lowest:** from the freshest real turning point in the
  data. If the wrist has passed the top of a turn since its last bottom, the next
  bottom is that top plus the usual top-to-bottom time of the last turns; otherwise the
  last bottom plus a turn. That keeps the real shape of the motion: our turner lingered
  at the bottom and flicked over the top.

Each turn, when the wrist will be at its lowest in "Hop this early" seconds, the page
asks both robots for one hop, so they are in the air as the rope passes under their
feet. That lead covers the network, the hop trick's ready loop, its dip and push, and
half its time in the air: 0.55 s to start with, on a slider (0.45 was late on the robot). Set it once before a
demo: later if Pupper lands before the rope arrives, earlier if the rope catches its
feet.

**Checked against a real recording** (`node robot/rope_replay.mjs <recording>` replays
one through `rope.js` and compares every hop with the wrist's real lowest points):
on `20261129-212331` (blue tape, 0.9 turns a second) all 9 hops were within 0.04 s of
the real lowest point, averaging -0.004 s; Pupper's hop is in the air about +-0.08 s
around that. The first version of this timing (a circle around the wrist's path) made
no hops at all on it, because the wrist went up and down instead of round.

**Blue tape on the turning wrist (the default, "Track: blue tape").** Each frame, the
page shrinks the picture to 320 pixels wide and looks for a clear blue (hue 200-250°,
saturated, not too dark) in a patch the size of a strip of tape (`robot/tape.js`).
That follows the wrist without the pose tracker, so only the tape has to be in the
picture, and it runs faster. Colour alone isn't enough (the first room had a teal wall
stripe and small blue things), so it follows the tape over time: once it has it, it
keeps the patch nearest where the tape just was; finding it again, it skips patches
that have sat in the same place for 4 s, and it lets go of a followed patch that
never moves when a moving one appears. A ring marks the tape on the video; a red
frame means it can't see it. **T** switches to "Track: body", the pose tracker.

**Recording.** Record (in the jump rope panel) saves every frame's tape or arm
positions and verdict, and two small pictures a second, in `~/rope_logs/<time>/` on
pupper2; `python3 robot/rope_log.py --timeline` summarizes the newest one: the frame
rate, how often the tape or the wrists were found, sudden jumps, the circle and the
speed, why it waited, and the hops, with the pictures to look at. For a beat timing
recording it also says how far the turner was from the beeps.

**Apple Watch ("Track: watch").** The watch on the turning wrist sends its upward
acceleration (gravity taken out) through an iPhone app to `drive_both.py`, on port 8021
over the Wi-Fi. That port takes only this motion, and only with a token; it can't
drive anything. Going round a circle, the hand's acceleration points straight up at
the bottom of each turn, so its peaks are the bottoms of the turns: no camera, no
calibration. How to build and use the two small apps: [watch/README.md](watch/README.md).

**With "Track: body", set up the camera first.** The pose tracker finds the wrist by finding the person,
so the turner's whole upper body, head to hips, has to stay in the picture **while
turning**, not just while standing still. Put the laptop at about chest height, 2 to 3 m
away, with the light on the turner rather than behind them (a camera tilted up at
ceiling lights leaves them dark). A red frame round the video means it can't see a
person or their shoulders. In the first recording (`~/rope_logs/20261129-210852`) the
turner was tracked perfectly while standing in front of the camera, then drifted to
the edge once turning, until only an arm was in view, and no person was found at all.

**No calibration.** In beat timing the count-in is the time to get into position. In
follow timing, J starts a 2-second countdown on the video; at **Go** the page beeps and
starts watching (nothing seen before Go counts), and the turner starts turning.

1. Stand the puppers up (S) in the middle of the rope, and press **Start camera** in
   the jump rope panel. The turning arm is drawn in orange, with the wrist's path.
2. Press **J**: jump rope mode on (it turns hop mode on first). Beat timing: the
   count-in starts. Follow timing: the countdown starts.
3. Beat timing: start turning on the count-in and land the rope on the high beeps;
   Pupper hops for every high beep. Follow timing: start turning at the beep; Pupper
   joins in on about the third or fourth turn (about 1.8 s to measure the rhythm,
   then 0.5 s of steady turning before the first hop).

In follow timing it hops only while the rhythm is steady: the wrist in view, moving up and down by at
least 3% of the picture's height each way, 0.5 to 1.6 turns a second, a wave that
repeats well, and the last turns within 12% of each other in length and shape, all of
it for at least 0.5 s. (A turn that suddenly speeds up can't be foreseen from the
turns before it: that hop will be off.) Otherwise Pupper waits in its ready stance. The Pi allows one hop every
0.35 s (`HOP_GAP_S` in `drive_both.py`), the robots only hop in hop mode, and H, S,
L, STOP and the e-stop work as always. Turning hop mode off turns jump rope mode off.

## How it works

```
laptop: drive_both.html (keys, buttons, hands.js + gestures.js, rope_cam.js + rope.js)
   │  WebSocket: the key held, 20 times a second; stand / jump / hop / stop / lie
   ▼
pupper2: drive_both.py ── the same line to both, at the same moment ──┐
   │ stdin                                                    ssh, stdin
   ▼                                                                   ▼
pupper2: drive_agent.py                                pupper1: drive_agent.py
   │  the robot API (gemini_pupper/robot/robot_api.py)                 │
   ▼                                                                   ▼
the legs                                                            the legs
```

What makes the robots stop by themselves:

| If | Then |
| --- | --- |
| the page closes, or the laptop sleeps or loses the network | both stand still within 0.25 s |
| `drive_both.py` quits or crashes, or the ssh to pupper1 drops | that robot stands still within 0.3 s |
| `drive_agent.py` is stopped (`stop.sh`, Ctrl-C, `pkill`; not `kill -9`) | it stands the robot still, then ends |
| the gamepad e-stop, or a fall | the robot API relaxes it; stand up again with S |

The agent caps speeds at 0.4 m/s forward, 0.3 m/s sideways and 60°/s, well
inside the robot API's limits. It refuses to start next to the game server or
next to another agent. Logs are in `/tmp/gemini-pupper/drive.log` on each robot.

`drive_both.py` options: `--solo` drives only this robot, `--other HOST` drives
another robot instead of pupper1, and `--port` changes the page's port. The
speeds (`WALK`, `TURN`, `ORBIT_*`, `HANDS_WALK_MAX_S`, `HOP_GAP_S`) are at the top of
the file. `drive_agent.py --relax` relaxes the motors and exits (`stop.sh` uses it).

## The jump-turn

**A** and **D** make both robots jump and turn 90 degrees left or right. Nothing
new is trained. The walking policy that plays the course jump still reads the
turn command while it jumps, so the agent plays the jump with a turn of 114°/s
held (the robot API's limit, and the 2 rad/s the policy was trained to). The
IMU's heading says when to stop, and Pupper steps round whatever the jump did
not turn. Driving keeps its 60°/s cap.

In simulation (the robot's own policy in MuJoCo; motors of 3.0 and weaker, floor
friction 0.5 to 1.1, body up to 15% heavier, both directions, 10 runs) it ended
at 86-91 degrees after 1.0 to 1.3 s, with no falls and a tilt of at most 25
degrees. The jump itself (its first 0.8 s) gives 33-63 degrees. **Only part of
that is in the air**: 12-39 degrees. A full 90 degrees in the air would need about 360°/s at
takeoff, three times what the policy was trained to, so that needs a newly
trained policy (like the hop) and a TA's OK.

On the robot (29 Nov, pupper1, alone, no gamepad): 13 jump-turns, no falls, no IMU errors. Right, 8
of them: 90-99 degrees (mean 93). Left, 5: 86-96 (mean 90). To the right it turns as it jumps; to
the left it jumps, then steps round, most likely because the jump itself turns right (below), so a
left turn starts by undoing that.

On this robot the plain jump already turns by itself: 5 to 22 degrees to the right
in six recorded jumps (22 Nov, pupper1), tilting 15-21 degrees.

It stops turning by itself when the heading gets there, after 3 s, or when the IMU
goes quiet, or its last reading is more than 0.2 s old (frozen). STOP, a fall and the e-stop end the turn, but, like the
plain jump, a jump that has begun plays out. If the laptop sleeps during one, it
finishes (3 s at most); if the page closes or `drive_both.py` ends, it stops.
A refused jump-turn says why on the card.

## The handstand

**K** makes both robots do a handstand kick: lean onto the front feet, kick the hind
legs up, land back on them (about 3 s, and it ends standing). K is refused until
`gemini_pupper/tricks/handstand/` exists: fetch the trained policy (W&B run `yel2zvvl`, 1,500
iterations; in simulation it passed all six runs of the notebook's check, and `play_motion` says
HOLDS UP) with gemini_pupper's `robot/get_trick.py`. To train another, use
`training/handstand_trick.ipynb` (Colab, on a GPU: Run all; about 1 h 40 min on a T4 for 3,000
iterations). A new policy needs a TA's OK before its first run on a robot.

No course trick does this; `stand_downward_dog` (41 degrees, all four feet down) is the
closest. What we found in MuJoCo, with the course's robot model:

- The pose is no problem: balanced poses on the two front feet exist up to vertical, and
  take under 1 Nm. **Staying there is**: two ball feet are a line to balance on, and it
  topples in about 0.16 s. A simple balance controller held it 0.1-1.3 s with the motors'
  friction and the robot's delays.
- So it is a kick: the centre of mass is drawn 10 cm behind the front feet, and it falls back
  onto its hind feet. Replayed with no policy, it landed on its feet in 60 of 60 runs (motor
  gains x0.6-1.2, motors 2.0-3.0 Nm, body x0.85-1.2, friction 0.35-1.2), with the hind feet
  14-33 cm up for 0.30-0.54 s, a tilt of at most 51 degrees (e-stop: 60) and the nose never
  under 6.7 cm. Those runs had perfect sensors and an even start.
- The reference is what the simulated robot really did, not the joint angles as drawn: in the
  course's training setup, replayed with no policy (and no pushes), 0 of 48 randomized robots got
  through the drawn kick before the course's 8 cm cutoff ended the episode, and 21 of 48 through
  the recorded one (31 with the 12 cm cutoff the notebook trains with). Don't replay the untrained
  kick on a robot: use the policy.

What keeps it safe: it needs the same standing start as a jump, the tilt e-stop can't be
above 60 degrees, and **STOP relaxes the motors** (a trick policy plays on otherwise), so
Pupper drops. It is refused, or relaxed, when **the IMU is frozen**: when its reads fail,
the robot's driver goes on publishing the last reading, so messages keep coming. (The test is
how old the last real reading is, which the running leg controller publishes; repeating itself
is no proof, because a healthy IMU does that for over 1 s when Pupper stands still.) Standing
up and the jump-turn are refused then, too. The walking policy itself can't tell, and
**neither can its tilt e-stop**, so run `python3 robot/preflight.py` before testing: on
29 Nov the I2C bus hung twice (`SDA stuck at low`), once before the stack had even started.

## The hop trick (for jump rope)

The course jump is too big and slow for jump rope. We measured it on our robots
with `robot/jump_record.py` and a slow-motion video. It rises 7-8 cm and is in
the air for 0.25 s, but it takes about 0.75 s from crouch to still, and it lands
tilted 15-23 degrees and turned. So we trained a new clip trick, `hop`, in
[pupper-mjlab](https://github.com/cs123-stanford/pupper-mjlab) with
`training/hop_trick.ipynb` (open it in Colab with a G4 GPU). The trick has a
ready stance that loops every 0.1 s, a hop that rises about 3 cm (about 0.6 s
ready to ready), and `stand_up`.

Installed hops, newest first:

| Version | W&B run | Where |
| --- | --- | --- |
| v7k (`hop_v7k_stage1_s42`) | `79q1gkhk` | in `gemini_pupper/tricks/hop/` on pupper2 now, not committed there yet. Action rate about 0.76 a step, the highest of any version |
| v6i | `xi61rjlk` | installed before v7k, then replaced |
| v4e (variant E) | `7f93i1jf` | the hop committed in gemini_pupper (action rate about 0.52 a step) |

The notebook in this repo is still version 4. The training for v6i and v7k is
not in it yet.

What the earlier versions taught us:

- **Version 1** (`nj2g7mvn`) scored well in simulation, but on the robot the
  body went up, the feet stayed on the floor and the legs vibrated. There were
  two reasons. Its "feet" reward tracked the lower-leg links, whose origin is the
  knee, so the policy could straighten its legs instead of leaving the ground.
  And it chattered, with an action rate 3-6x that of the course tricks that work
  on the robot.
- **Version 2** (`jlg2mwy2`) tracks the foot balls themselves, asks for a gentler
  push and penalizes chatter more. It also adds a gate (section 8b): in
  simulation, all four feet must leave the ground in every hop. It passed the
  gate, but on the robot, on carpet and on a hard floor, it still kept its feet
  down. Its knee torque fades as the leg extends, so the push doesn't leave the
  floor.
- **Version 3** (variants A and B) tried a bigger hop and weaker simulated
  motors. It never left the ground even in simulation: tracking only pays for
  looking like the reference, so the policy faked the hop on straightened legs.
- **Version 4** pays for flight itself, the way the course jump's training does
  (pupper-mjlab's Mystery task). A foot contact sensor feeds two rewards:
  `hop_airborne`, paid while all four feet are off the ground during the
  reference's flight, and `hop_push_up`, paid for upward speed while the
  reference rises. It has four variants: E and F (3 and 4.5 cm hops), G (F with
  weaker motors) and H (E trained on a wider range of robots, like the walking
  policy that jumps on the real robot). On W&B, `Episode_Reward/hop_airborne`
  above 0 means it flies; variant E reaches 0.346 of a possible 0.351.

Fetch a new run into `gemini_pupper/tricks/hop/` only after it passes the
flight check:

```bash
python3 robot/get_trick.py edhan1-stanford-university/mjlab/<run-id> --name hop   # in gemini_pupper
```

The trick's `trick.yaml` names `hop` and `stand_up` as actions, `stand_up` as
the exit clip, and a 30 degree tilt e-stop. **A new trained policy needs a TA's
OK before its first run on a robot** (gemini_pupper's safety rules). Copy it to
pupper1 too, and restart `drive_both.py` after fetching a trick, because the
agents read the tricks when they start.

To measure jumps or hops, run `both 'python3 robot/jump_record.py --seconds 120'`,
then make the robots jump. It reports the tilt and wobble of each landing. Its
"in the air" estimate (from the leg torques) didn't work on the course jump, so
for now, time in the air comes from a slow-motion video.

## Crowd tilt

People scan a QR code and tilt their phones, and Pupper's body tilts to the average (`crowd/`).

```bash
python3 crowd/server.py --tunnel                    # for demos: a real https address, no warnings; nothing moves
python3 crowd/server.py --tunnel --robot --bark     # the same, and Pupper moves and woofs
python3 crowd/server.py --self-signed               # no internet: phones on the same Wi-Fi, after a warning
python3 crowd/test_crowd.py                         # 120 checks; no robot, no ROS
```

**For the demo, one command:** `pup demo`, then http://localhost:8020. It checks the robot
(`robot/preflight.py`) and opens one page, with the QR code up in about 10 s while the robot starts behind it
(about 40 s the first time: it loads one policy after another; the robot stays on afterwards, so the next
start takes a few seconds). Ctrl-C: Pupper levels and lies down. `pup stop` turns everything off. With two
Puppers, on pupper2: `pup demo two` (it reaches pupper1 by ssh). On a new Pupper, run `./pup setup` once: it says what
git doesn't carry (trained tricks, cloudflared). `pup phones` is the page without a robot.

The page has tabs in demo order: **Hands**, **Jump rope**, **Crowd control** (Move Pupper), and a small **More** (driving by keys, the
tricks, hop and bamboo mode: for testing). At the bottom, always: Stand up (S), Stop (X), Lie down (L) and **E-STOP**
(or Backspace; every robot on the page). Each tab has its own keys, and leaving a tab ends what it was doing: the
hands camera turns off, jump rope stops, a loop ends. So nothing on a tab you can't see drives a Pupper. Both cameras
also have a Stop camera button. Crowd control keeps its QR code up by itself (it needs cloudflared: `./pup setup` checks). **Start** stands Pupper up and hands it
over, **Stop** levels it. The crowd can:

- **tilt**: degree for degree, up to 31 degrees forward and back and 24 sideways (`--lean big`: 20 and 16).
- **walk**: the average steers it: forward 0.22 m/s, back 0.15, turning 40 degrees/s at most, for 4 s at a
  time, then the phones must come back to level. It can't see where it goes: clear the floor.
- **both** (left out of the demo for now: `STYLES` in `robot/move_pupper.py`): it tilts, and 80% of a full lean held for 2 s makes it walk that way for a moment, then tilt again. The
  change takes about 3 s each way (with a stand-in robot), because the walking policy can't tilt.

With two robots the crowd has the first one. The E-STOP (`robot/estop_agent.py`) sends what the gamepad's right
stick sends, and takes the stiffness from Move Pupper's controllers itself. It comes over the Wi-Fi, so keep a
working gamepad at hand when there is one.

How it works: Go and Level hand the legs between `drive_agent.py` and `tilt_agent.py`; only one program has them
at a time (`robot/move_pupper.py`). The rest of this section is about the page on its own (`crowd/server.py`):

Open http://localhost:8031 (VS Code's Ports tab) on the computer with the projector: it shows the
QR code, and **Go**, **Level** and **Relax**. Each phone gets a dog's name. For now only **Average** is
on offer (`GAMES` at the end of `crowd/games.py` brings the others back):

- **Average**: Pupper tilts to everybody's average, degree for degree, up to its limit. With one phone,
  that is that phone's tilt. However the phone is held at Start is level; **Recenter** sets it again.
- **Copycat**: Pupper strikes a lean (one of 8 ways) and woofs; everybody copies it with their phone
  for 5 s, and the closest one over the last 1.5 s wins the round: its phone turns green and woofs.
  5 rounds, then a champion. Nobody wins a round by being more than 12 degrees off.
- **Sync to unlock**: at least 2 phones, 80% of them tilted 10 degrees or more and within 35 degrees
  of the same way. Hold it for 3 s and Pupper bows and woofs. Breaking it runs the count down.

Phones and the screen woof by themselves (a tap or click first: browsers need one; an iPhone's
silent switch mutes it). `--bark` makes the Pi's own speaker woof, too. Phones give their tilt only to https
pages. `--tunnel` starts Cloudflare's free tunnel (no account): people scan, tap Start (iPhones ask
once about motion: Allow), and play, on any network. The address is new each run and the QR code
follows it; it puts the phones' page on the internet, with a random word in the address, and
nothing else answers. Free tunnels come with no promises, so have `--self-signed` on a phone's
hotspot as the backup, and for a printed QR code use a tunnel with an address of your own (`--url`).
Get the program once (check the number with Cloudflare's release page):

```bash
curl -L -o ~/.local/bin/cloudflared https://github.com/cloudflare/cloudflared/releases/download/2026.11.2/cloudflared-linux-arm64
echo "04a7b7f08bce85d56b26ffe1fdbfbb21a074495a363d16f0783c40e25b5c5281  $HOME/.local/bin/cloudflared" | sha256sum -c && chmod +x ~/.local/bin/cloudflared
```

What keeps it tame: a phone counts for 30 degrees at most, is forgotten after 1.5 s of silence,
and can only say two numbers; Pupper tilts at most 31 degrees forward or back and 24 sideways (`--lean wild`; `big`: 20 and 16), and never faster than 25 degrees a second; nothing moves before Go; no word from the server for 0.5 s means level.

**On the robot (`--robot`): never tried on a real one.** The walking policies can't tilt: their
`/cmd_pose` input was constant in training, and 10 degrees on it moves the original policy's joints
by about 1 radian. **Don't publish `/cmd_pose`.** So `tilt_agent.py` plants the feet and sends joint
angles to three plain position controllers it loads. There is no balance in it. As it leans the body
also moves back, down and to the low side, so that the legs reach.

A small lean (8 degrees) ran on the real Pupper (30 Nov: 73 s, then handed the legs back). **The big and
wild leans have only been simulated** (MuJoCo; the robot model, the real `tilter.py`, the walking policy's gains, told a
little further to make up for the motors' sag): they reach 31 and 24 degrees within 1-4 degrees, with no body
contact and under 1 Nm on a normal robot. Start with gentle tilts. Lifting a leg to lean further was tried
in simulation and left out: there is no balance here, and the foot came back down on most robots.

It goes limp on the e-stop, a body tilted more than 12 degrees from what it was told (whichever way), a blocked
joint, or no word from the joints or the IMU. If the program dies the legs hold their pose;
`robot/keyboard_estop.py` still takes their stiffness away, and `python3 crowd/tilt_agent.py
--release` cleans up. **The gamepad's
e-stop does not reach these controllers if `tilt_agent.py` has died.** Stand Pupper up with
`drive_both.py` (S) and quit it first.

## Next: AprilTags

The next step is to let the robots see each other. Then walking towards each
other can stop at a safe distance, and circling can keep them face to face
whatever the distance. Print four AprilTags of family 36h11, 6 to 8 cm across,
and stick them flat on the robots without covering the camera: pupper1 front 1,
back 2; pupper2 front 3, back 4. OpenCV on the Pi already detects them, and
gemini_pupper has the camera's calibration.

## Testing without the robots

```bash
python3 robot/test_handstand.py  # 39 checks of the handstand command and standing up (needs no ROS)
python3 robot/test_jump_turn.py  # 56 checks of the jump-turn and the finale, on a stand-in robot (source ROS first for all of them)
node robot/test_gestures.mjs     # 24 checks of the hand gestures, with made-up hands (node is in ~/.local/node/bin)
python3 robot/test_drive_both.py # 25 checks of what each robot is told: keys, both hands, one hand each (no ROS)
node robot/test_rope.mjs         # 15 checks of the jump rope timing, with made-up wrist motions
node robot/test_beat.mjs         # 13 checks of beat timing: count-in, a hop for every beat, its safety, the slow jump, the watch
node robot/rope_replay.mjs       # replay the newest jump rope recording through rope.js, against its real lowest points
node robot/test_tape.mjs         # 11 checks of the blue tape finder and tracker, with made-up pictures
python3 robot/drive_both.py --solo   # with no stack running: the page works, nothing moves
```

With no stack running, the card says the stack is not running, and the hand
panel still shows every gesture.

## Limits

- **Driving two Puppers has not been tried on the robots yet.** Walking,
  circling, the jump and the hand gestures have only run against stand-in robots
  at a desk. The agent did start on both robots and read their batteries, and the
  page and the gestures were tried in Chrome with a webcam. Start with short taps.
- **The jump-turn has only been tried on one robot**, not both together.
- **The handstand has run 3 times on one robot (29 Nov), all landing on its feet.** A failed one
  can pitch over the nose, where the camera and the screen are: use a mat and a spotter.
- **Jump rope mode has not been tried on the robots yet.** Follow timing was checked
  against a real webcam recording (above); beat timing only with made-up turners.
  The real "Hop this early" (the robots' delay from the command to mid-air) has to be
  found with the slider: try beat timing with no rope first, and film it in slow
  motion to see where in the hop each high beep falls.
- **Driving is open loop.** Nothing measures where the robots are, so they drift
  off each other's line, and circling assumes they are 1.5 m apart. The
  AprilTags will fix that.
- **The installed hop (v7k) has no recorded test on the robot.** In simulation
  all four feet leave the ground on every reference flight step. Its commands
  change faster than any earlier version's, so watch for vibrating legs in the
  first test. Versions 1 and 2 kept their feet on the floor on the robot, and
  version 3 never left the ground in simulation.
