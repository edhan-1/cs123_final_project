// Hand control for the drive page: the webcam, MediaPipe's hand tracker, the start
// pose, and the gestures (gestures.js) turned into the page's held key.
//
// Everything runs in the browser on the laptop; only the key ("up", "down",
// "none") and a jump go to drive_both.py, over the page's WebSocket, like the
// arrow keys. drive_both.py limits how long gestures may walk (HANDS_WALK_MAX_S).
//
// Two modes: both hands together steer both robots the same way (Gestures), or
// "One hand each" (EachHand): each hand is a joystick for its own robot, and the
// page sends a key per robot. The right hand steers the second robot card (the one
// on the right) and the left hand the first, until Swap.
//
// Browsers only give a page the camera on https or on localhost: open the page as
// http://localhost:8020 (VS Code's port forwarding, or ssh -L), not by the Pi's address.

import { DrawingUtils, FilesetResolver, HandLandmarker } from "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/vision_bundle.mjs";
import { APART, EachHand, Gestures, STICK, TOGETHER, TURN_DEG, curled, measure, palm, startPose, whichHands } from "./gestures.js";

const WASM = "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/wasm";
const MODEL = "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task";

const SAYS = {  // what the page shows for each gesture
  together: "Hands together: walking towards each other",
  apart: "Hands apart: backing away",
  clockwise: "Turned clockwise: circling clockwise, face to face",
  counterclockwise: "Turned counter-clockwise: circling counter-clockwise, face to face",
  neutral: "Hands at the start: standing still",
  down: "Hands down: standing still",
  fist: "Fist: jump!",
  lost: "Can't see both hands: standing still",
};
const SAYS_ONE = {  // ... and for one hand, in One hand each
  forward: "forward", back: "back", left: "turning left", right: "turning right",
  neutral: "standing still", down: "hand down: standing still", fist: "jump!", lost: "not in view: standing still",
};
const COLOURS = { left: "#e0892b", right: "#4d8bf0" };  // One hand each: how each hand is drawn

export class Hands {
  /** drive: {setHandHold(hold), setHandHolds(holds), command(cmd), jumpOne(k), robotName(k)} from the drive page. */
  constructor(drive, els) {
    this.drive = drive;
    this.els = els;            // {video, canvas, prompt, label, camBtn, stopBtn, confirmBtn, resetBtn}
    this.tracker = null;
    this.phase = "off";        // off -> loading -> start (finding the start pose) -> driving
    this.hands = [];           // the newest picture's hands
    this.labels = [];          // MediaPipe's names for them: "Left" / "Right" (see gestures.js)
    this.gestures = null;      // a Gestures (or an EachHand), once the start is confirmed
    this.each = false;         // One hand each: each hand steers its own robot
    this.robotOf = { left: 0, right: 1 };  // One hand each: which robot (0 = the first card) each hand steers
    this.lastVideoTime = -1;
    this.looping = false;      // loop() is running (it ends once the camera is off)
  }

  /** One hand each on or off. Both stand still; the start pose stays. */
  setEach(on) {
    this.each = on;
    this.drive.setHandHold("none");
    if (this.gestures) this.gestures = on ? new EachHand(this.gestures.start) : new Gestures(this.gestures.start);
    if (this.phase === "driving") this.setPhase("driving", this.drivingPrompt());
  }

  /** One hand each: the hands trade robots. Both stand still meanwhile. */
  swap() {
    this.robotOf = { left: this.robotOf.right, right: this.robotOf.left };
    this.drive.setHandHold("none");
    if (this.gestures) this.gestures = this.each ? new EachHand(this.gestures.start) : new Gestures(this.gestures.start);
    if (this.phase === "driving") this.setPhase("driving", this.drivingPrompt());
  }

  drivingPrompt() {
    if (!this.each) return "Driving. Together: walk towards each other. Apart: back away. Turn like a steering wheel: circle. Fist: jump. Hands down: stop.";
    const r = this.drive.robotName(this.robotOf.right), l = this.drive.robotName(this.robotOf.left);
    return `One hand each: right hand ${r}, left hand ${l}. Hand up: forward. A little down: back. Sideways: turn. Fist: jump. Hand dropped: stop.`;
  }

  async turnOn() {
    if (this.phase !== "off") return;
    this.setPhase("loading", "Loading the hand tracker and the camera…");
    try {
      if (!this.tracker) {  // loaded once; a camera turned off and on again keeps it
        const files = await FilesetResolver.forVisionTasks(WASM);
        const options = (delegate) => ({ baseOptions: { modelAssetPath: MODEL, delegate }, runningMode: "VIDEO", numHands: 2 });
        try {
          this.tracker = await HandLandmarker.createFromOptions(files, options("GPU"));
        } catch {  // no usable GPU in this browser: the CPU is slower but works
          this.tracker = await HandLandmarker.createFromOptions(files, options("CPU"));
        }
      }
      const stream = await navigator.mediaDevices.getUserMedia({ video: { width: 640, height: 480 }, audio: false });
      this.els.video.srcObject = stream;
      await this.els.video.play();
    } catch (e) {
      this.setPhase("off", `Couldn't start: ${e.message || e}. The page must be open as http://localhost:8020, and the camera allowed.`);
      return;
    }
    if (this.phase === "off") { this.turnOff(); return; }  // Stop pressed while it loaded
    this.draw = new DrawingUtils(this.els.canvas.getContext("2d"));
    this.startOver();
    if (!this.looping) { this.looping = true; requestAnimationFrame(() => this.loop()); }
  }

  /** The camera off: both stand still, and the start pose must be shown again next time. */
  turnOff() {
    const stream = this.els.video.srcObject;
    if (stream) stream.getTracks().forEach((t) => t.stop());
    this.els.video.srcObject = null;
    this.gestures = null;
    this.hands = [];
    this.drive.setHandHold("none");
    this.els.canvas.getContext("2d").clearRect(0, 0, this.els.canvas.width, this.els.canvas.height);
    this.setPhase("off", "Camera off.");
  }

  startOver() {
    if (!this.tracker || !this.draw) return;  // not loaded yet (R pressed early): nothing to start over
    this.gestures = null;
    this.drive.setHandHold("none");
    this.setPhase("start", "Raise both hands, palms open, about shoulder width apart.");
  }

  confirm() {
    if (this.phase !== "start") return;
    const pose = startPose(this.hands, this.labels);
    if (!pose.ok) { this.els.prompt.textContent = pose.why; return; }
    this.gestures = this.each ? new EachHand(pose.start) : new Gestures(pose.start);
    this.setPhase("driving", this.drivingPrompt());
  }

  setPhase(phase, prompt) {
    this.phase = phase;
    this.els.prompt.textContent = prompt;
    this.els.camBtn.hidden = phase !== "off";
    this.els.stopBtn.hidden = phase === "off";
    this.els.resetBtn.disabled = phase !== "driving";
    this.els.confirmBtn.disabled = phase !== "start";
    this.els.label.textContent = "";
    this.els.debug.textContent = "";
  }

  loop() {
    if (this.phase === "off") { this.looping = false; return; }  // the camera was turned off
    const v = this.els.video;
    if (v.readyState >= 2 && v.currentTime !== this.lastVideoTime) {
      this.lastVideoTime = v.currentTime;
      const now = performance.now();
      const found = this.tracker.detectForVideo(v, now);
      this.hands = found.landmarks;
      this.labels = (found.handedness ?? found.handednesses ?? []).map((h) => h[0]?.categoryName);
      this.show();
      if (this.phase === "start") {
        const pose = startPose(this.hands, this.labels);
        this.els.prompt.textContent = pose.ok ? "Hold that pose and press Enter (or Confirm start)." : pose.why;
        this.els.confirmBtn.disabled = !pose.ok;
        this.drive.setHandHold("none");
      } else if (this.phase === "driving" && this.each) {
        this.driveEach(now);
      } else if (this.phase === "driving") {
        const { gesture, hold, jump } = this.gestures.update(this.hands, now, this.labels);
        if (jump) this.drive.command("jump");  // drive_both.py allows one jump every 2 s at most
        this.drive.setHandHold(hold);  // the page sends it with the next 20-a-second message
        this.els.label.textContent = SAYS[gesture];
        this.els.label.dataset.gesture = gesture;
        this.els.debug.textContent = this.numbers();
      }
    }
    requestAnimationFrame(() => this.loop());
  }

  /** One hand each: a key per robot from its hand, and a jump for that robot alone. */
  driveEach(now) {
    const out = this.gestures.update(this.hands, now, this.labels);
    const holds = ["none", "none"];
    for (const side of ["left", "right"]) {
      const k = this.robotOf[side];
      holds[k] = out[side].hold;
      if (out[side].jump) this.drive.jumpOne(k);  // drive_both.py allows one jump every 2 s per robot
    }
    this.drive.setHandHolds(holds);
    const says = (side) => `${side === "right" ? "Right" : "Left"} hand → ${this.drive.robotName(this.robotOf[side])}: ${SAYS_ONE[out[side].gesture]}`;
    this.els.label.textContent = `${says("right")}  ·  ${says("left")}`;
    const moving = ["left", "right"].map((s) => out[s].gesture).find((g) => g !== "neutral" && g !== "down" && g !== "lost");
    this.els.label.dataset.gesture = moving === "fist" ? "fist" : moving ? "together" : "neutral";  // the colours of the hands-together labels
    this.els.debug.textContent = this.eachNumbers();
  }

  /** One hand each: how far each hand is from its start, in hand sizes. */
  eachNumbers() {
    const start = this.gestures.start;
    const which = whichHands(this.hands, this.labels, start);
    const parts = ["right", "left"].map((side) => {
      const hand = this.hands[which.indexOf(side)];
      if (!hand) return `${side}: not in view`;
      const p = palm(hand), home = start.palms[side], size = start.sizes[side];
      const up = (home.y - p.y) / size, left = (p.x - home.x) / size;
      return `${side}: up ${up.toFixed(1)}, left ${left.toFixed(1)}, fingers curled ${curled(hand)}`;
    });
    return `${parts.join(" · ")} (hand sizes from the start; a move needs ${STICK})`;
  }

  /** The numbers behind the gesture, under the video: to see why it read what it read. */
  numbers() {
    if (this.hands.length < 2) return `${this.hands.length} hand${this.hands.length === 1 ? "" : "s"} in view`;
    const start = this.gestures.start;
    const m = measure(this.hands, this.labels, start.leftLabel);
    const turn = m.angle - start.angle;
    return `turn ${turn >= 0 ? "+" : ""}${turn.toFixed(0)}° (circle past ±${TURN_DEG}°, + = clockwise)` +
      ` · spread ${(m.spread / start.spread).toFixed(2)}× (together < ${TOGETHER}, apart > ${APART})` +
      ` · fingers curled ${this.hands.map(curled).join(" and ")} (a fist is 3+)` +
      ` · hands told apart by ${m.by === "names" ? "MediaPipe's left/right" : "their places (no left/right names)"}`;
  }

  show() {
    const { canvas, video } = this.els;
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    // One hand each: each hand in its own colour, so you can see which is which
    const which = this.each && this.gestures ? whichHands(this.hands, this.labels, this.gestures.start) : [];
    this.hands.forEach((hand, i) => {
      const colour = COLOURS[which[i]] || "#4d8bf0";
      this.draw.drawConnectors(hand, HandLandmarker.HAND_CONNECTIONS, { color: colour, lineWidth: 4 });
      this.draw.drawLandmarks(hand, { color: "#ffffff", fillColor: colour, radius: 4 });
    });
  }
}
