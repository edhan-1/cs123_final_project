// Hand control for the drive page: the webcam, MediaPipe's hand tracker, the start
// pose, and the gestures (gestures.js) turned into the page's held key.
//
// Everything runs in the browser on the laptop; only the key ("up", "down",
// "none") and a jump go to drive_both.py, over the page's WebSocket, like the
// arrow keys. drive_both.py limits how long gestures may walk (HANDS_WALK_MAX_S).
//
// Browsers only give a page the camera on https or on localhost: open the page as
// http://localhost:8020 (VS Code's port forwarding, or ssh -L), not by the Pi's address.

import { DrawingUtils, FilesetResolver, HandLandmarker } from "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/vision_bundle.mjs";
import { APART, Gestures, TOGETHER, TURN_DEG, curled, measure, startPose } from "./gestures.js";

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

export class Hands {
  /** drive: {setHandHold(hold), command(cmd)} from the drive page. */
  constructor(drive, els) {
    this.drive = drive;
    this.els = els;            // {video, canvas, prompt, label, camBtn, confirmBtn, resetBtn}
    this.tracker = null;
    this.phase = "off";        // off -> loading -> start (finding the start pose) -> driving
    this.hands = [];           // the newest picture's hands
    this.labels = [];          // MediaPipe's names for them: "Left" / "Right" (see gestures.js)
    this.gestures = null;      // a Gestures, once the start is confirmed
    this.lastVideoTime = -1;
  }

  async turnOn() {
    if (this.phase !== "off") return;
    this.setPhase("loading", "Loading the hand tracker and the camera…");
    try {
      const files = await FilesetResolver.forVisionTasks(WASM);
      const options = (delegate) => ({ baseOptions: { modelAssetPath: MODEL, delegate }, runningMode: "VIDEO", numHands: 2 });
      try {
        this.tracker = await HandLandmarker.createFromOptions(files, options("GPU"));
      } catch {  // no usable GPU in this browser: the CPU is slower but works
        this.tracker = await HandLandmarker.createFromOptions(files, options("CPU"));
      }
      const stream = await navigator.mediaDevices.getUserMedia({ video: { width: 640, height: 480 }, audio: false });
      this.els.video.srcObject = stream;
      await this.els.video.play();
    } catch (e) {
      this.setPhase("off", `Couldn't start: ${e.message || e}. The page must be open as http://localhost:8020, and the camera allowed.`);
      return;
    }
    this.draw = new DrawingUtils(this.els.canvas.getContext("2d"));
    this.startOver();
    requestAnimationFrame(() => this.loop());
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
    this.gestures = new Gestures(pose.start);
    this.setPhase("driving", "Driving. Together: walk towards each other. Apart: back away. Turn like a steering wheel: circle. Fist: jump. Hands down: stop.");
  }

  setPhase(phase, prompt) {
    this.phase = phase;
    this.els.prompt.textContent = prompt;
    this.els.camBtn.disabled = phase !== "off";
    this.els.resetBtn.disabled = phase !== "driving";
    this.els.confirmBtn.disabled = phase !== "start";
    this.els.label.textContent = "";
    this.els.debug.textContent = "";
  }

  loop() {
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
    for (const hand of this.hands) {
      this.draw.drawConnectors(hand, HandLandmarker.HAND_CONNECTIONS, { color: "#4d8bf0", lineWidth: 4 });
      this.draw.drawLandmarks(hand, { color: "#ffffff", fillColor: "#4d8bf0", radius: 4 });
    }
  }
}
