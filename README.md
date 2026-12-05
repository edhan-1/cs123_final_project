# Pupper School

*Teaching robots to work with each other, and with us.*

**CS 123 (Stanford, Fall 2026) final project.** Two Pupper quadruped robots
driven from one browser page: steer them with **hand gestures** in front of a
webcam, have one **jump rope** to a beat, or let a **crowd of phones** tilt and
walk it.

**Project website:** https://edhan-1.github.io/cs123_final_project/

[![Demo video](docs/media/hero.jpg)](https://edhan-1.github.io/cs123_final_project/#videos)

## What it does

| Mode | What you do | What the Puppers do |
| --- | --- | --- |
| **Hands** | Hold both hands up to a laptop webcam, like a steering wheel | Both walk toward or away from each other, circle face to face, and jump when you make a fist. "One hand each" turns each hand into a joystick for its own Pupper. |
| **Jump rope** | Turn a rope while the page beeps a rhythm (or just turn it, and the camera learns your rhythm) | Pupper hops over the rope on the beat, using a small fast hop we trained in simulation |
| **Crowd control** | Everyone in the room scans a QR code and tilts their phone | Pupper leans to the crowd's average tilt (up to 31° forward/back, 24° sideways), or walks where the crowd steers it |

Everything runs from one command (`pup demo`) and one page with an
always-visible **E-STOP**.

## How it works

```
laptop (Chrome): robot/drive_both.html
   hand tracking (MediaPipe, in the browser)  ·  rope timing (rope.js)  ·  keys / buttons
   │  WebSocket, 20 commands a second
   ▼
pupper2: robot/drive_both.py ── the same command to both robots at once ──┐
   │                                                                ssh │
   ▼                                                                    ▼
pupper2: robot/drive_agent.py                            pupper1: robot/drive_agent.py
   │  Pupper robot API (gemini_pupper)                                   │
   ▼                                                                     ▼
the legs                                                              the legs

phones ── QR code / https tunnel ──▶ crowd/server.py ──▶ crowd/tilt_agent.py ──▶ the legs
```

- **Hand gestures:** Google's MediaPipe hand tracker runs in the browser (no
  video leaves the laptop). `robot/gestures.js` turns the hands into commands,
  measured from a start pose you set once.
- **Jump rope:** the walking policy's built-in jump was too slow and big, so we
  designed and trained a new **hop** trick with reinforcement learning in
  [pupper-mjlab](https://github.com/cs123-stanford/pupper-mjlab)
  (`training/hop_trick.ipynb`). It took four reward designs before the
  simulated robot actually left the ground (the trick is: pay for flight, not
  just for looking like the reference). The page times hops with a metronome,
  and the webcam (blue tape on the turner's wrist), or an Apple Watch, checks
  the rope is really turning.
- **Crowd tilt:** the walking policies can't lean, so `crowd/tilt_agent.py`
  plants the feet and drives the joints with plain position controllers,
  limited to 25°/s and clipped to safe angles. Any number of phones can join;
  each counts for at most 30°, and silence for 0.5 s means level.

**Safety.** The robots stand still within 0.25 s if the page closes or the
laptop loses the network, within 0.3 s if the controller dies, and the agent
caps speed at 0.4 m/s and 60°/s. The gamepad e-stop and the page's E-STOP
work the whole time.

## Installation

### What you need

- One or two **Pupper v3** robots with the course's software (ROS 2 Jazzy and
  `pupperv3-monorepo`), on the same network as your laptop
- **[gemini_pupper](https://github.com/cs123-stanford/gemini_pupper)** (the course's robot
  API and tricks) cloned **next to** this repo, set up with its
  `robot/setup.sh`, with the trained `hop` trick in `gemini_pupper/tricks/hop/`
- A laptop with **Chrome** and a webcam (for Hands and Jump rope)
- Phones with a browser (for Crowd control)

### On each Pupper

```bash
cd ~/labs        # the folder that holds gemini_pupper
git clone https://github.com/edhan-1/cs123_final_project.git
cd cs123_final_project
pip install -r requirements.txt
./pup setup      # checks what git doesn't carry (trained tricks, cloudflared) and links the `pup` command
```

If `gemini_pupper` is somewhere else, set `GEMINI_PUPPER_DIR`.

For Crowd control over the internet, `pup setup` prints the command to install
`cloudflared` (Cloudflare's free tunnel, no account needed).

### Optional

- **Train the hop yourself:** open `training/hop_trick.ipynb` in Google Colab
  with a GPU and Run all (needs a Weights & Biases account). Fetch the result
  with gemini_pupper's `robot/get_trick.py`. New policies need a TA's OK
  before their first run on a robot.
- **Apple Watch for jump rope:** see [watch/README.md](watch/README.md).

## Running the demo

```bash
pup demo          # on the Pupper: checks the robot, starts everything
                  # then open http://localhost:8020 in Chrome on the laptop
pup demo two      # the same with a second Pupper (reached by ssh as pupper1)
pup stop          # everything off
pup phones        # the page with no robot: nothing moves
```

To reach port 8020 from the laptop, VS Code forwards it by itself (Ports tab),
or run `ssh -N -L 8020:localhost:8020 pi@<pupper>` first. The camera only works
on `localhost`.

The page has tabs in demo order: **Hands**, **Jump rope**, **Crowd control**
(and **More**, for keyboard driving and testing). Stand up (S), Stop (X), Lie
down (L) and **E-STOP** (Backspace) are always at the bottom. Leaving a tab ends
whatever it was doing.

> **The robots move.** Keep a person at each one with a hand near its gamepad.
> Pressing the right stick is the e-stop. Run `pup check` before testing.

## Tests (no robot needed)

```bash
python3 robot/test_drive_both.py   # what each robot is told: keys, both hands, one hand each
node robot/test_gestures.mjs       # hand gestures, with made-up hands
node robot/test_rope.mjs           # jump rope timing, with made-up wrist motions
node robot/test_beat.mjs           # beat timing: count-in, a hop on every beat
node robot/test_tape.mjs           # the blue-tape tracker
python3 crowd/test_crowd.py        # crowd tilt: averaging, limits, games
```

## Repository layout

```
pup                     one command for everything (pup demo, pup stop, pup setup, ...)
requirements.txt        Python packages
robot/
  drive_both.py/.html   the controller and the page (port 8020)
  drive_agent.py        runs on each robot: page commands -> robot API calls
  hands.js, gestures.js hand tracking and gestures
  rope_cam.js, rope.js, tape.js   jump rope: camera, timing, wrist tracker
  move_pupper.py        hands the legs between driving and crowd tilt
  estop_agent.py        the page's E-STOP
  preflight.py          go / no-go check before testing (pup check)
  setup_check.py        what a new Pupper is missing (pup setup)
crowd/
  server.py, phone.html, screen.html   the phones' page and the projector screen
  tilt_agent.py, tilter.py, body_tilt.py   leaning the body with the feet planted
training/
  hop_trick.ipynb       Colab notebook: design and train the hop trick
watch/                  Apple Watch + iPhone apps for jump rope timing
docs/
  index.html            the project website (GitHub Pages)
  operating-guide.md    the full manual: every key, gesture, limit and measurement
```

`game/`, `web/` and a few files in `robot/` (`game_server.py`, `eye.py`,
`pose.py`) are from our earlier red light, green light project and aren't used
by the demo.

## Limits and next steps

- Driving is open loop: nothing measures where the robots are, so circling
  assumes they're about 1.5 m apart. Next step: AprilTags on each robot so they
  can see each other.
- The largest crowd leans (31° / 24°) were validated in MuJoCo simulation;
  start with gentle tilts on a real robot.

Full details, measurements and troubleshooting: [docs/operating-guide.md](docs/operating-guide.md).

## Team

Edward Han, Bo Hou and Keshav Narang

Built on the CS 123 course's Pupper v3, `gemini_pupper` and `pupper-mjlab`.
