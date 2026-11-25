# cs123_final_project
Final Project for CS123 Fall 2026

Pupper plays **red light, green light**. Pupper is the runner and a person is
the caller. On a green light Pupper walks toward the finish line, on a red
light it freezes. It wins when it has walked the whole course.

A game is played in one of two ways, chosen when it starts:

- **By voice (step 1).** Say "green light" and "red light". Gemini Live is
  Pupper's voice, as in lab 6, and starts and ends the games. The lights
  themselves are heard by a fast ear in the browser page, because Gemini takes a
  second or two to act and that is too long for a red light.
- **By camera (step 2).** Turn your back to Pupper and it walks; turn around and
  face it and it freezes, as on the playground. Pupper watches with its own
  camera: an eye on the robot finds your nose, eyes and shoulders about ten
  times a second and tells the game which way you are turned.

- [How Pupper works, and how to build on it](docs/architecture.md): the layers
  of the robot, which lab taught which, who does what in the game, and how to
  use each part from our code.

## What's where

```
game/
  red_light_green_light.py   the game: its rules, the tools Gemini calls, what the ear may do
  prompt.md                  who Pupper is and how it plays (Gemini's system prompt)
  test.py                    python3 game/test.py   checks on a fake robot
  chat.py                    python3 game/chat.py   play in text with Gemini; nothing moves
web/
  play.html                  the page to play on: the web app in a frame, plus the fast ear
  test_play.js               node web/test_play.js   checks of the ear's logic
robot/
  start.sh, stop.sh          start and stop everything on the Pupper (--stack-only: the stack alone, for driving)
  game_server.py             Gemini Pupper's robot server, with the game added (--fake: a fake robot)
  eye.py                     the eye: is the caller's back turned? (--image: try it on a saved picture)
  pose.py                    the pose model on the Hailo that the eye looks through
  bootstrap.py               finds gemini_pupper and loads the game on top of it
  drive_both.py, .html       drive two Puppers at once from a browser: keys, hand gestures, batteries
  drive_agent.py             what drive_both.py runs on each robot
  hands.js, gestures.js      the page's hand control: webcam -> MediaPipe hand tracker -> gestures
  test_gestures.mjs          node robot/test_gestures.mjs   checks of the gestures; nothing moves
  jump_record.py             measure Pupper's jumps by listening (moves nothing): delay, tilt, wobble
training/
  hop_trick.ipynb            Colab notebook: design and train the hop trick (pupper-mjlab, W&B)
docs/architecture.md
```

This repo needs **gemini_pupper next to it** (`~/labs/gemini_pupper`, set up
with its `robot/setup.sh`). We borrow its robot server, web app, robot API and
our lab 6 tools, and change nothing in it. If yours is somewhere else, set
`GEMINI_PUPPER_DIR`. (On pupper1 all three sit in `~/cs123_group2_final_project`.) Games by camera also need **follow_me_pupper next to it**
(lab 5; see "The eye" below for why) and the pose model that comes with the
Pi's Hailo software (`/usr/share/hailo-models/yolov8s_pose_h8l_pi.hef`).

## Playing

Put Pupper on the ground at the start line, facing the finish line, with clear
floor ahead (the course is 3 m unless you say otherwise) and the gamepad in
reach: **pressing its right stick is the e-stop.**

On the Pupper:

```bash
robot/start.sh            # the robot stack and the game server (about a minute)
robot/stop.sh             # relax the motors and stop everything
robot/start.sh --stack-only   # instead: the stack alone, for driving (see "Driving two Puppers at once")
```

On a laptop, in **Google Chrome**:

1. `ssh -N -L 8000:localhost:8000 pi@<pupper>`
2. Open **http://localhost:8000/play** and allow the microphone.
3. Paste the Gemini key in **Settings** and press **WAKE PUPPER**.
4. Check the bar at the top: it should say `voice ear: on · word ear: on`.

The laptop is Pupper's ears and voice: our Pupper has a speaker but no
microphone, so `robot/start.sh --kiosk` (the app on Pupper's own screen) shows
the face but cannot hear you.

Then talk to it:

| You say | Pupper |
| --- | --- |
| "Let's play red light, green light. The finish line is two meters away." | stands up at the start line and waits on red |
| "Green light!" | walks straight ahead |
| "Red light!" | freezes at the first sound of your voice, then says about how far is left |
| "Did you make it?" / "How's the game going?" | checks the game and tells you |
| "Stop." | stops (in a game, that is a red light) |
| "We're done playing." | ends the game; it can move, turn and do tricks again |

You can also play with Gemini asleep: **New game** in the bar starts a game, and
the ear does the rest. Pupper just won't talk.

To play **by camera**, stand at the finish line, straight ahead of Pupper, and
say so, or set **Lights** in the bar to "by camera" and press **New game**:

| You | Pupper |
| --- | --- |
| "Let's play, but I'll turn my back instead of calling out." | stands up and waits on red |
| face Pupper, then turn your back | walks, about half a second after your back is turned |
| turn around and face it | freezes |
| step out of view, or stand side-on | holds still until it sees your back again |
| keep your back turned for 6 s | stops by itself; face it and turn away again |
| "Stop." / "Red light." | stops; face it and turn away again to go on |
| press the e-stop | relaxes; it stays down until somebody asks it to stand up |

The small picture in the bar is what the eye sees (point at it to enlarge it):
your box, the points it found, and its word, `facing`, `back` or `unsure`.

## The fast ear: who works the lights

Gemini needs a second or two to turn the words "green light" or "red light" into
a tool call: it waits for the end of the sentence, thinks, and the call crosses
the internet twice. On the real robot, the browser had recognised "red light"
1.0 to 1.7 s before Gemini's call arrived, every time. So **Gemini does not work
the lights.** The page at `/play` listens to the microphone itself, in the
browser, and tells the robot directly.

The ear has two parts:

- **The word ear** is the browser's own speech recognition (it needs Google
  Chrome). It listens for "green light" and "red light" and tells the robot at
  once. While it is listening, the green lights are its job: Gemini's own
  `green_light` call changes nothing, because it arrives so late that the light
  may have turned red again by then. Gemini's `red_light` still stops Pupper
  (stopping is always allowed).
- **The voice ear** freezes Pupper the moment somebody starts to speak during a
  green light, before "red light" is even finished. If "red light" doesn't
  follow (you said "green beans", or it was a noise), Pupper walks on after 3 s:
  it flinched.

**Freeze on**, in the bar, picks what stops Pupper:

| Freeze on | What happens | When to use it |
| --- | --- | --- |
| **any voice** (default) | Both ears. Pupper stops at the first sound; the words decide whether it stays stopped. | A quiet room. Tune it with the **Sensitivity** slider: the bar next to it shows how loud the microphone is, and the white line is the level that counts as a voice. |
| **the words "red light"** | The word ear only. Pupper stops when the words are recognised, a little later than a voice. | A loud room, where voices and noise would make it flinch all the time. |
| **nothing** | No ear. Gemini works both lights, as slowly as before. | To compare. |

"Green light" always comes from the words, never from a noise.

To try the page and tune the slider without Pupper moving, run a second server
on a fake robot (it can run next to the real one) and open it through its own
tunnel:

```bash
PORT=8001 python3 robot/game_server.py --fake      # on the Pupper
ssh -N -L 8001:localhost:8001 pi@<pupper>          # on the laptop, then http://localhost:8001/play
```

## The eye: who works the lights in a game by camera

`robot/eye.py` runs on the robot, next to the game server. About ten times a
second it takes the newest camera picture, cuts out the part straight ahead and
flattens it (the camera is a fisheye), and runs a pose model on the Hailo
(`robot/pose.py`). The model gives 17 points for every person, each with a
score for how sure it is that it can see that point. The eye picks the caller,
the tallest person in the middle of the picture, and says one word:

| The eye says | When |
| --- | --- |
| `facing` | it sees at least two of nose, left eye, right eye; or the shoulders are the front way round (your left shoulder on the right of the picture) |
| `back` | it sees none of the three, and the shoulders are the other way round and well apart |
| `unsure` | anything else: nobody in the middle, somebody side-on, a blurry picture |

`facing` needs one clue and `back` needs both, because a back is what makes
Pupper walk. The eye only reports (`POST /game/saw`). What the word does is
decided by `saw()` in `game/red_light_green_light.py`:

- **A green light is a turn.** The eye must see you facing Pupper, and within
  3 s of that your back, for half a second without a break. A coat on a chair
  that looks like a back cannot start Pupper, and neither can a face it saw a
  minute ago. Anything that stops Pupper also cancels the face the eye saw.
- **Pupper walks only while `back` keeps arriving.** `unsure`, or half a second
  without a report (the eye crashed, the camera froze), and it stands still. The
  light stays green: it walks on when the eye has seen your back for half a
  second again.
- **`facing` is a red light**, at once.
- **The eye never stands Pupper up.** After an e-stop or `lie_down`, a turn does
  nothing until somebody asks for `stand_up` (or starts a new game).

On the page, the word ear stays on in a game by camera, so a shouted "red
light" still stops Pupper at once.

The eye needs the Hailo, and only one program can hold it. The robot stack's
own person detector would hold it all day, so `robot/start.sh` starts the stack
with our lab 5 follower instead (`FOLLOW_ME_DIR`), which only takes the Hailo
while Pupper follows somebody. If the eye cannot start, games by camera are
refused and the reply says why; games by voice work as before.

To see what the eye makes of a picture, without the robot stack running:

```bash
python3 robot/eye.py --image some_camera_frame.jpg --out seen.jpg
```

And to try the page and the rules at a desk, be the eye yourself, on a fake
robot:

```bash
PORT=8001 python3 robot/game_server.py --fake                     # in one terminal
python3 robot/eye.py --pretend --server http://localhost:8001     # in another: type b, f or u
```

## Driving two Puppers at once

Not part of the game: two robots moving together, steered from one browser
page with the keyboard or with hand gestures in front of a webcam. **Both robots
move**: a person at each one, with a hand near its gamepad (pressing the right
stick is the e-stop, and it works the whole time).

### The two robots

| | pupper2 | pupper1 |
| --- | --- | --- |
| How to reach it | the one we SSH into | from pupper2: `ssh pupper1` (no password; `pi@pupper.local`) |
| This project | `~/labs/cs123_final_project` | `~/cs123_group2_final_project/cs123_final_project` |
| Next to it | `gemini_pupper`, `follow_me_pupper` | the same, in the group folder |

pupper1 is shared with other teams: keep our files in the group folder. To copy
changes there from pupper2:

```bash
rsync -a --exclude __pycache__ ~/labs/cs123_final_project/ pupper1:cs123_group2_final_project/cs123_final_project/
```

**`both 'command'`** (on pupper2, `~/.local/bin/both`) runs a command on both
robots at once, starting in this project's folder on each, with ROS set up.
Every output line starts with the robot's name. `both -l` runs it only here,
`both -r` only on pupper1. For example:

```bash
both 'python3 ~/pupperv3-monorepo/robot/utils/check_batt_voltage.py | tail -1'   # both batteries
```

### Starting and stopping

```bash
both 'robot/start.sh --stack-only'   # 1. the robot stack on both, without the game server (about a minute)
python3 robot/drive_both.py          # 2. on pupper2: the controller (Ctrl-C to quit)
                                     # 3. on the laptop, in Chrome: http://localhost:8020
both 'robot/stop.sh'                 # 4. done: relaxes the motors and stops the stack on both
```

For step 3, VS Code forwards port 8020 by itself (its Ports tab); with plain
ssh, run `ssh -N -L 8020:localhost:8020 pi@pupper2` on the laptop first.

**Port 8000 is the game, port 8020 is driving.** `robot/start.sh` without
`--stack-only` starts the game server, and `http://localhost:8000` is then the
red light, green light page. The driving page is only on 8020, and it refuses
to drive a robot whose game server is running, so that two programs never give
the legs orders at once. `--stack-only` on a robot that is already running
keeps the stack and only stops the game server and the eye.

`robot/stop.sh` relaxes the motors before it stops the stack, also without a
game server (it uses the robot API). Before that fix, a robot stopped in the
middle of a drive stayed standing on stiff motors. Press **L** (lie down) on the
page first anyway.

Start `drive_both.py` after the stacks are up in stack-only mode. If the page's
cards say `NOT CONNECTED`, read the message under it, fix that, and restart
`drive_both.py`: it does not reconnect by itself.

### The page

Each robot has a card: what it is doing ("lying down", "standing, ready to
walk", "FALLEN", ...), its battery (read every 10 s), and the last thing it
said. Below 15% battery a robot won't stand up or jump; it can still walk, to
come back. The line under the cards says what both are being told.

| Key | Button | Both puppers |
| --- | --- | --- |
| S | Stand up | stand up (about 4 s). Do this first. |
| hold ↑ / ↓ | ↑ ↓ | walk forward / back at 0.3 m/s |
| hold ← / → | ← → | turn left / right on the spot at 45°/s |
| hold Q / E | ↺ ↻ | circle counter-clockwise / clockwise around each other, face to face (see below) |
| Space | Jump | jump in place (only while standing still); in hop mode, one small hop |
| H | Hop mode | on: both get into the hop trick's ready stance (from standing still). Off (or S): both stand back up |
| L | Lie down | relax the motors: lie down |
| X or Esc | STOP | stop and stand still |

Let go of a key and both stop at once: a browser knows when a key is released.

**Hop mode** needs the hop trick on both robots (below). In hop mode both wait in
a bent-knee ready stance, and Space makes both do one small, fast hop, back to
the stance. One hop may wait while another plays, so hops can follow each other;
more presses are refused. Walking, turning, the big jump and hand control are
off in hop mode. L lies them down from it, and the e-stop works as always.

### Hand control

The panel at the bottom of the page. The laptop needs a webcam, and the
internet to load the hand tracker (Google's MediaPipe, which runs in the browser:
no video leaves the laptop).

1. Stand both puppers up (S), facing each other, about 1.5 m apart.
2. **Start camera**, and allow the camera. Blue lines follow your hands.
3. Raise both hands, palms open, about shoulder width apart. When the page says
   so, press **Enter** (or **Confirm start**): that pose is the start, and every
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

**R** sets a new start pose. The grey line under the video shows the numbers
behind each gesture: the turn, the spread, how many fingers look curled on each
hand, and how your hands were told apart. If a gesture isn't read the way you
mean it, that line says why.

**Which hand is which.** MediaPipe names each hand left or right, which stays
correct when your hands are stacked or crossed (going by where they are in the
picture reads a turn past vertical backwards). It names them as if the picture
were mirrored, so on some cameras its "Left" is your right hand: the start
pose, with your hands side by side, learns which name your left hand has. If it
gives both hands the same name, the page goes by where they are.

The rules, so that the hands can't run away with
the robots:

- A walking gesture or a fist counts after it has lasted 0.3 s; a stopping one
  at once. Going straight from one moving gesture to another stands still in
  between. Hands down wins over a fist (hands often close as they drop), so
  dropping your hands always stops them and never makes them jump. The Pi allows
  at most one jump every 2 s, and only while both are standing still.
- Walking by hand stops by itself after 3 s (`HANDS_WALK_MAX_S` in
  `drive_both.py`, checked on the Pi, not in the page). Bring your hands back to
  the start to go again. Nothing sees yet how close the robots are.
- The keys and STOP always win over the hands. If the camera freezes or the tab
  is hidden, the hands count as "stand still".
- The camera works only on `http://localhost:8020`: browsers refuse a camera on
  a plain `http://` address such as the Pi's.

**Circling** works with the same command for both: facing each other, each
slides to its own left at 0.2 m/s and turns right, so the pair turns about the
point between them (clockwise, seen from above). The turn that keeps them face
to face depends on how far apart they are, which nothing measures yet:
`ORBIT_RADIUS` in `drive_both.py` assumes 1.5 m (15°/s). Closer than that they
end up facing outwards, further apart inwards.

### How it works

```
laptop: drive_both.html (keys, buttons, hands.js + gestures.js)
   │  WebSocket: the key held, 20 times a second; stand / jump / stop / lie
   ▼
pupper2: drive_both.py ── the same line to both, at the same moment ──┐
   │ stdin                                                    ssh, stdin
   ▼                                                                   ▼
pupper2: drive_agent.py                                pupper1: drive_agent.py
   │  the robot API (gemini_pupper/robot/robot_api.py)                 │
   ▼                                                                   ▼
the legs                                                            the legs
```

What makes it stop by itself:

| If | Then |
| --- | --- |
| the page closes, or the laptop sleeps or loses the network | both stand still within 0.25 s |
| `drive_both.py` quits or crashes, or the ssh to pupper1 drops | that robot stands still within 0.3 s |
| `drive_agent.py` is stopped (`stop.sh`, Ctrl-C, `pkill`; not `kill -9`) | it stands the robot still, then ends |
| the gamepad e-stop, or a fall | as in the game: the robot API relaxes it; stand up again with S |

Speeds are capped in the agent (0.4 m/s, 0.3 m/s sideways, 60°/s), well inside
the robot API's limits. The agent refuses to start next to the game server or
next to another agent. Logs: `/tmp/gemini-pupper/drive.log` on each robot.

| File | What it is |
| --- | --- |
| `robot/drive_both.py` | the controller on pupper2: serves the page, starts the agents, turns keys into speeds (`WALK`, `TURN`, `ORBIT_*`, `HANDS_WALK_MAX_S` at the top). `--solo`: only this robot. `--other HOST`: another robot. |
| `robot/drive_both.html` | the page: cards, buttons, keys, the hand panel |
| `robot/hands.js` | the webcam and the hand tracker; the start pose |
| `robot/gestures.js` | which gesture the hands make (no camera: tested by `test_gestures.mjs`) |
| `robot/drive_agent.py` | runs on each robot: lines in, robot API calls out, battery and state back. `--relax`: relax the motors and exit (`stop.sh` uses it). |
| `robot/start.sh --stack-only`, `robot/stop.sh` | start the stack alone; stop and relax |

To try the page without moving anything, run `python3 robot/drive_both.py
--solo` with no stack running: the card says the stack is not running, and the
hand panel still shows every gesture.

### The hop trick (for jump rope)

The course jump is too big and slow for jump rope. We measured it on our robots
with `robot/jump_record.py` and a slow-motion video: it rises 7-8 cm and is in
the air 0.25 s, but takes about 0.75 s from crouch to still and lands tilted
15-23 degrees and turned. So we trained a new clip trick, `hop`, in
[pupper-mjlab](https://github.com/cs123-stanford/pupper-mjlab) with
`training/hop_trick.ipynb` (open it in Colab with a G4 GPU): a ready stance that
loops every 0.1 s, a hop that rises 3.5 cm (about 0.17 s in the air, 0.5 s ready
to ready), and `stand_up`. Two extra rewards track the body's and feet's height
above the floor, so the policy can't skip the hop.

**Version 1 did not hop on the robot.** Its first training run (W&B
`edhan1-stanford-university/mjlab/nj2g7mvn`) scored well in simulation (heights
within about 5 mm, never fell, WOBBLES but stays up), but on the robot the body
went up, the feet stayed on the floor and the legs vibrated. Two reasons: its
"feet" reward tracked the lower-leg links, whose origin is the knee, so the policy
could straighten its legs instead of leaving the ground; and it chattered (an
action rate 3-6x that of the course tricks that work on the robot). Version 2 of
the notebook tracks the foot balls themselves, asks for a gentler push (3 cm dip,
0.14 s push, 3 cm rise), raises the action-rate penalty from -0.1 to -0.3, and
adds a gate (section 8b): in simulation, all four feet must leave the ground in
every hop. Version 2 (run `jlg2mwy2`) passed that check but still kept its feet down on
the robot, on carpet and on a hard floor: its knee torque fades as the leg extends, so the
push doesn't leave the floor. Version 3 trains four variants side by side (two people,
two Colab GPUs): a bigger hop (4.5 cm dip and rise) and/or weaker simulated motors
(2.2 Nm instead of 3), so the policy learns a harder push than the robot needs; the
flight check then runs with both motor limits. Version 3 failed in simulation too
(no time in the air in any hop; the viewer showed it rising on straightened legs,
feet down): tracking only pays for looking like the reference, so the policy fakes the
hop. Version 4 pays for flight itself, the way the course jump's training does (the
walking policy's jump slot, pupper-mjlab's Mystery task): a foot contact sensor, a
reward only while all four feet are off the ground during the reference's flight
(`hop_airborne`), and one for upward speed while the reference rises (`hop_push_up`).
Variants E (3 cm hop) and F (4.5 cm) train side by side; on W&B,
`Episode_Reward/hop_airborne` above 0 means it flies. Fetch a
new run into `gemini_pupper/tricks/hop/` only after it passes:

```bash
python3 robot/get_trick.py edhan1-stanford-university/mjlab/<run-id> --name hop   # in gemini_pupper
```

Its `trick.yaml` names `hop` and `stand_up` as actions, `stand_up` as the exit
clip, and a 30 degree tilt e-stop. **A new trained policy needs a TA's OK before
its first run on a robot** (gemini_pupper's safety rules). Restart
`drive_both.py` after fetching a trick: the agents read the tricks when they start.

To measure jumps or hops: `both 'python3 robot/jump_record.py --seconds 120'`,
then make them jump. It reports the tilt and wobble of each landing. Its
"in the air" estimate (from the leg torques) did not work on the course jump,
so time spent in the air comes from a slow-motion video for now.

### Next: AprilTags

Step 2 is to let the robots see each other, so that walking towards each other
stops at a safe distance and circling keeps them face to face whatever the
distance. Print four AprilTags of family 36h11, 6 to 8 cm, and stick them flat
on the robots, without covering the camera: pupper1 front 1, back 2; pupper2
front 3, back 4. OpenCV on the Pi already detects them, and gemini_pupper has
the camera's calibration.

## The rules, as the robot enforces them

They are in `game/red_light_green_light.py`, not in the prompt or the page, so
they hold whatever Gemini calls and whatever the ear hears.

- Only a green light moves Pupper during a game. `move`, `turn` and
  `play_trick` are refused until the game ends.
- A green light walks at 0.4 m/s (0.2 to 0.5 allowed: walking only) until a red
  light, the finish line, or 6 seconds, whichever comes first. The 6 seconds are
  there so that Pupper stops by itself if it stops hearing us.
- Anything that stops Pupper turns the light red: a red light from the ear or
  from Gemini, the `stop` tool, the gamepad e-stop, a fall.
- The ear can only change a light the right way round: a green light on red, a
  red light or a voice on green. With no game on, it does nothing.
- A voice holds Pupper still for 3 s; without a red light it then walks on. A
  voice in the first half second of a green light is ignored (it is the end of
  "green light!").
- While the word ear is listening, only the ear gives green lights. If the page
  is closed, the robot notices within 5 s and Gemini's `green_light` works again.
- "Green light" in Pupper's own voice does not count: the page ignores it while
  Pupper is talking and for a second after.
- The course is 1 to 7 m.

In a game by camera, the first three rules hold as they are, and:

- Only the eye gives green lights. Gemini's `green_light` and the ear's "green
  light" are refused, and a voice does not freeze Pupper.
- A green light needs a turn: the eye sees you facing Pupper, then within 3 s
  your back, for 0.5 s. After any stop, you have to face it and turn away again.
- Pupper walks only while the eye sees your back. If the eye is unsure, or
  quiet for 0.5 s, Pupper holds still until it has seen your back for 0.5 s.
- The eye never stands Pupper up: only `stand_up` and `start_game` do.
- A game by camera cannot start unless the eye is running.

## Testing without the robot

```bash
python3 game/test.py     # 124 checks of the rules and of the eye's judgement, on a fake robot with fake time
node web/test_play.js    # 25 checks of the page's logic in web/play.html (node is in ~/.local/node/bin)
node robot/test_gestures.mjs   # 18 checks of the hand gestures for the driving page, with made-up hands
python3 game/chat.py     # play against Gemini in text, on a fake robot in real time
```

In the chat, type `green light`, wait two seconds, type `red light`: the reply
shows how far the fake Pupper got. It prints every tool call and what Gemini
hears back. There is no ear in the chat, so there Gemini works the lights. There
is no eye either, so a game by camera is refused. It needs the Gemini key
(`~/.config/gemini-pupper/api_key`).

## Limits

- **Pupper does not know where it is.** "Distance walked" is the commanded
  speed times the time walked. The real robot slips and takes a moment to get
  going, so the finish line is only about where Pupper thinks it is.
- **The ear lives in the browser, because the microphone does.** It only works
  on the `/play` page, and the word ear only in Chrome. On plain `/`, the lights
  are as slow as Gemini.
- **A stale red light can interrupt a quick green.** Say "red light" and then
  "green light" within about two seconds, and Gemini's late `red_light` for the
  first one may stop Pupper again. Say "green light" once more.
- **The voice ear cannot tell words apart.** In a loud room, switch to the words.
- **Pupper only speaks when spoken to.** The robot cannot tell Gemini that it
  crossed the finish line; Gemini finds out at its next tool call.
- **Not tried on the robot yet:** green lights from the ear, and the page
  ignoring Pupper's own voice. Both pass their checks at a desk.
- **Not tried on the robot yet: the whole game by camera.** At a desk the eye
  was right on five saved pictures from a Pupper camera (three facing, one
  back, one too close to tell), and ran against a fake robot. It has not seen a
  live camera, a walking Pupper's shaking picture, or a person turning. Expect
  to tune the numbers at the top of `robot/eye.py` with the picture in the bar.
- **The eye needs to see your head and shoulders.** Closer than about 1 m your
  head is above its view and it says `unsure`, so stand a step behind the
  finish line. Far away (5 m and more) a face is only a few pixels and the
  shoulders are the main clue.
- **Anyone in the middle of the picture can be the caller.** The eye takes the
  tallest person there. Bystanders should stand to the side.
- **Driving two Puppers: not tried on the robots yet.** Walking, circling, the
  jump and the hand gestures have only run against stand-in robots at a desk
  (the agent did start on both robots and read their batteries). The page and
  the gestures were tried in Chrome with a webcam. Start with short taps.
- **Hop version 2: not tried on the robot yet.** Run `jlg2mwy2` (hop_v2) passed the
  flight check in simulation (all four feet leave the ground in every hop; feet
  heights within about 4 mm) and is installed on pupper2. It is smoother than
  version 1 but still adds about 3x the extra command jitter of sit_stay_shake, so
  watch for vibrating legs in the first test. Version 1 kept its feet on the floor
  and vibrated.
- **Driving is open loop.** Nothing measures where the robots are, so they drift
  apart from each other's line, and circling assumes they are 1.5 m apart. The
  AprilTags are the fix.
- **`start.sh` now starts the stack with our lab 5 follower.** That was not
  tried on the robot before. The follower starts cleanly by itself; the `follow`
  tool is not part of the game.
