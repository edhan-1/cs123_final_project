// Jump rope mode for the drive page: the webcam, MediaPipe's pose tracker, and rope.js.
// The person turning the rope faces the laptop's camera; their wrist's circle times the
// hops. Everything runs in the browser; only "hop" goes to drive_both.py, over the
// page's WebSocket, and the robots only hop in hop mode (drive_agent.py refuses
// otherwise). drive_both.py allows at most one hop every HOP_GAP_S.
//
// Browsers only give a page the camera on https or on localhost: open the page as
// http://localhost:8020 (VS Code's port forwarding, or ssh -L).

import { DrawingUtils, FilesetResolver, PoseLandmarker } from "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/vision_bundle.mjs";
import { LEFT_WRIST, RIGHT_WRIST, Rope } from "./rope.js";

const WASM = "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/wasm";
const MODEL = "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task";
const ARM = { left: [11, 13, 15], right: [12, 14, 16] };  // shoulder, elbow, wrist (the person's own sides)

export class RopeCam {
  /** drive: {ropeHop()} from the drive page; els: {video, canvas, prompt, status, camBtn}. */
  constructor(drive, els) {
    this.drive = drive;
    this.els = els;
    this.rope = new Rope();
    this.active = false;  // jump rope mode on: hops are sent
    this.tracker = null;
    this.lastVideoTime = -1;
    this.status = this.rope.status;
  }

  async turnOn() {
    if (this.tracker) return;
    this.els.camBtn.disabled = true;
    this.els.prompt.textContent = "Loading the pose tracker and the camera…";
    try {
      const files = await FilesetResolver.forVisionTasks(WASM);
      const options = (delegate) => ({ baseOptions: { modelAssetPath: MODEL, delegate }, runningMode: "VIDEO", numPoses: 1 });
      try {
        this.tracker = await PoseLandmarker.createFromOptions(files, options("GPU"));
      } catch {  // no usable GPU in this browser: the CPU is slower but works
        this.tracker = await PoseLandmarker.createFromOptions(files, options("CPU"));
      }
      const stream = await navigator.mediaDevices.getUserMedia({ video: { width: 640, height: 480, frameRate: 30 }, audio: false });
      this.els.video.srcObject = stream;
      await this.els.video.play();
    } catch (e) {
      this.tracker = null;
      this.els.camBtn.disabled = false;
      this.els.prompt.textContent = `Couldn't start: ${e.message || e}. The page must be open as http://localhost:8020, and the camera allowed.`;
      return;
    }
    this.draw = new DrawingUtils(this.els.canvas.getContext("2d"));
    this.els.prompt.textContent = "Stand facing the camera with the rope's handle, and start turning.";
    requestAnimationFrame(() => this.loop());
  }

  setLead(seconds) { this.rope.lead = seconds; }
  markBottom() { return this.rope.markBottom(); }
  recalibrate() { this.rope.marks = []; this.rope.bottom = null; }

  loop() {
    const v = this.els.video;
    if (v.readyState >= 2 && v.currentTime !== this.lastVideoTime) {
      this.lastVideoTime = v.currentTime;
      const now = performance.now();
      const pose = this.tracker.detectForVideo(v, now).landmarks[0];
      // x in picture heights, so the wrist's circle isn't squashed by the picture's shape
      const aspect = v.videoWidth / v.videoHeight;
      const wrist = (i) => (pose && pose[i] ? { x: pose[i].x * aspect, y: pose[i].y, visibility: pose[i].visibility ?? 1 } : null);
      this.status = this.rope.update(now / 1000, { left: wrist(LEFT_WRIST), right: wrist(RIGHT_WRIST) });
      if (this.active && this.status.hop) this.drive.ropeHop();
      this.show(pose, aspect);
    }
    requestAnimationFrame(() => this.loop());
  }

  show(pose, aspect) {
    const { canvas, video, status: line, prompt } = this.els;
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    const ctx = canvas.getContext("2d");
    if (pose) {
      for (const side of ["left", "right"]) {  // the arms; the one turning the rope in orange
        const pts = ARM[side].map((i) => pose[i]);
        const color = side === this.rope.arm ? "#f0a030" : "#4d8bf0";
        this.draw.drawConnectors(pts, [{ start: 0, end: 1 }, { start: 1, end: 2 }], { color, lineWidth: 4 });
        this.draw.drawLandmarks(pts, { color: "#ffffff", fillColor: color, radius: 4 });
      }
    }
    const s = this.rope.samples;  // the turning wrist's recent path
    if (s.length > 1) {
      ctx.strokeStyle = "rgba(240,160,48,.8)";
      ctx.lineWidth = 2;
      ctx.beginPath();
      s.forEach((p, i) => (i ? ctx.lineTo : ctx.moveTo).call(ctx, (p.x / aspect) * canvas.width, p.y * canvas.height));
      ctx.stroke();
    }
    const st = this.status;
    const parts = [st.why];
    if (st.hz) parts.push(`${st.hz.toFixed(2)} turns/s`);
    if (st.nextBottomIn !== undefined && st.state === "turning") parts.push(`rope at the bottom in ${st.nextBottomIn.toFixed(2)} s`);
    parts.push(this.rope.bottom === null ? "bottom: wrist low (press B as the rope hits the floor to calibrate)"
                                         : `bottom: calibrated from ${this.rope.marks.length} presses`);
    line.textContent = parts.join(" · ");
    if (st.state === "turning") prompt.textContent = this.active ? "Jump rope mode: hopping to your rope." : "Tracking your rope. Turn jump rope mode on (J) to hop.";
  }
}
