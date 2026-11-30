// Jump rope mode for the drive page: the webcam, the blue tape on the turner's wrist
// (tape.js; or MediaPipe's pose tracker, "Track: body"), and rope.js.
// The person turning the rope stands side-on to the laptop's camera, so it sees their
// wrist go up and down. Two timings:
//   beat (the default): the page beeps once per turn at the tempo, after a count-in (low
//     beeps); the turner lands the rope on the high beeps, and Pupper hops just before
//     each one, from the first: nothing to learn first, so it works with Pupper under the
//     rope from the start. The camera checks the rope really turns and follows the turner
//     if they're a little ahead of or behind the beeps (Beat in rope.js).
//   follow: no beeps; a 2 s countdown, then the camera learns the rhythm (two or three
//     turns) and Pupper hops to the wrist's lowest points (Rope in rope.js).
// Everything runs in the browser; only "hop" goes to drive_both.py, over the
// page's WebSocket, and the robots only hop in hop mode (drive_agent.py refuses
// otherwise). drive_both.py allows at most one hop every HOP_GAP_S.
//
// Browsers only give a page the camera on https or on localhost: open the page as
// http://localhost:8020 (VS Code's port forwarding, or ssh -L).

import { DrawingUtils, FilesetResolver, PoseLandmarker } from "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/vision_bundle.mjs";
import { Beat, COUNT_IN, LEFT_WRIST, MIN_AMPLITUDE, RIGHT_WRIST, Rope, TopTrigger } from "./rope.js";
import { TapeTracker, WIDTH as TAPE_WIDTH, findBlobs } from "./tape.js";

const WASM = "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/wasm";
const MODEL = "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task";
const ARM = { left: [11, 13, 15], right: [12, 14, 16] };  // shoulder, elbow, wrist (the person's own sides)
const COUNTDOWN_S = 2;  // seconds from J to Go: time to take the handle and get into position
const LOG_EVERY_S = 1.0;   // recording: send the frames to the Pi this often ...
const SNAPSHOT_EVERY_S = 0.5;  // ... with a small picture of what the tracker saw this often
// The phone or Apple Watch ("Track: phone", watch/README.md; source "watch" here): the upward acceleration of the wrist,
// gravity taken out, in g. Going round a circle, the hand's acceleration points at the
// circle's centre, so it points straight up, at its strongest, at the bottom of each
// turn (and at the bottom of each pass of a swing). So it stands in for the wrist's
// height in the picture, which is also largest at the bottom: y = 0.5 + WATCH_SCALE * up.
const WATCH_SCALE = 0.25;  // picture heights per g: a turn of 0.3 g each way moves "y" 0.075
const WATCH_STALE_S = 0.5;  // no watch data for this long: say so (and Beat stops hopping, LOST_S)
const WATCH_TRACE_S = 4;  // seconds of the watch's motion drawn on the canvas
// Timing: top with the phone: a real turn of the handle swings its upward acceleration over
// 1-8 g; small movements (getting ready, adjusting the grip) over 0.3-0.6 g made hops in
// our first run. So a turn counts only with a swing of at least this much:
const PHONE_MIN_SWING_G = 0.6;
// ... and each hop comes a fixed time after its top: PHONE_TOP_TO_BOTTOM_S - "Hop this early"
// (0.55 - 0.55 = as soon as the top is seen; with the slider at 0, 0.55 s after it).
const PHONE_TOP_TO_BOTTOM_S = 0.55;
// The phone also sends the handle's tilt: gravity along its long side, taped along the
// handle with its top end towards the rope (-1 g: the rope end pointing up, +1 g: down).
// The handle tips up and down once a turn, smoothly at any speed and whatever the jerks,
// so with "tilt" the top trigger uses it instead of the acceleration (which is small when
// the rope is turned by the wrist, and jerky: it came in bursts in our runs).
const PHONE_TILT_SCALE = 0.4;  // picture heights per g of tilt: like the wrist's height, larger is lower
const PHONE_MIN_TILT_G = 0.15;  // the tilt must swing at least this much (over 1.5 s) to count as turning
// ... and each top must come up at least this much from the bottom before it: a real turn
// swung the tilt 1.5-1.8 g in our runs, lifting the rope back over Pupper after it caught
// 0.2-0.6 g (those made the double hops)
const PHONE_MIN_TURN_TILT_G = 0.75;
const WATCH_SYNC_S = 10;  // the sender's clock is matched to this page's over this much of the past
// Beat timing with the watch or phone: keep only the motion at the beat's speed. A slow
// turn is pushed along unevenly, twice a turn, and that is stronger than the push at the
// bottom (which grows with the speed squared): in our recordings at 0.4 turns a second,
// 0.3 g twice a turn against 0.1-0.2 g once a turn, whose peak was on the beeps. Two
// band-pass stages centred on the beat (Q 2 each) cut twice-a-turn motion to a tenth and
// shift nothing at the beat's own speed. After the turner stops, it fades over a beat or two.
const WATCH_BAND_Q = 2;
const WATCH_RATE = 50;  // samples a second from the watch or phone
const WATCH_BAND_SCALE = 1.0;  // picture heights per g after the filter (it is smaller than the raw motion)

/** One band-pass stage (the usual biquad, 0 dB and no phase shift at its centre). */
function bandPass(hz, rate, q) {
  const w0 = 2 * Math.PI * hz / rate, alpha = Math.sin(w0) / (2 * q), a0 = 1 + alpha;
  const b0 = alpha / a0, b2 = -alpha / a0, a1 = -2 * Math.cos(w0) / a0, a2 = (1 - alpha) / a0;
  let x1 = 0, x2 = 0, y1 = 0, y2 = 0;
  return (x) => {
    const y = b0 * x + b2 * x2 - a1 * y1 - a2 * y2;
    x2 = x1; x1 = x; y2 = y1; y1 = y;
    return y;
  };
}
const ARM_POINTS = [11, 12, 13, 14, 15, 16];  // both shoulders, elbows and wrists, logged every frame

export class RopeCam {
  /** drive: {ropeHop()} from the drive page; els: {video, canvas, prompt, status, camBtn, stopBtn}. */
  constructor(drive, els) {
    this.drive = drive;
    this.els = els;
    this.rope = new Rope();
    this.active = false;  // jump rope mode on: hops are sent (after the countdown)
    this.goAt = null;     // follow timing: when the countdown ends (performance.now() ms); null: none running
    this.timing = "top";  // "top" (hop as the wrist comes over the top), "beat" or "follow" (see the top of this file)
    this.top = new TopTrigger({ lead: this.rope.lead });
    this.beat = new Beat();
    this.beatStatus = null;  // the beat this picture: {hop, beat, nextBeatIn, countIn, offset, safe, why}
    this.nextBeep = null;    // the next beat to schedule a beep for (negative: the count-in)
    this.audio = null;    // for the beeps
    this.recording = null;  // while recording: {session, frames, snapshots, sentAt, snapAt, count}
    this.source = "tape";   // what marks the wrist: "tape" (blue tape on it), "body" (the pose tracker) or "watch"
    this.lead = this.rope.lead;  // "Hop this early"
    this.watch = { pending: [], lastAt: -Infinity, lastT: -Infinity, delay: null, fed: [] };  // the watch's samples
    this.looping = false;
    this.tapeTracker = new TapeTracker();
    this.tape = null;       // the tape in the last frame: {x, y, area, candidates}, x and y 0-1 across the picture
    this.tracker = null;
    this.lastVideoTime = -1;
    this.status = this.rope.status;
  }

  async turnOn() {
    if (this.tracker || this.loading) return;
    this.loading = true;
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
      this.loading = false;
      this.els.camBtn.disabled = false;
      this.els.prompt.textContent = `Couldn't start: ${e.message || e}. The page must be open as http://localhost:8020, and the camera allowed.`;
      return;
    }
    this.loading = false;
    this.els.camBtn.disabled = false;
    this.els.camBtn.hidden = true;
    this.els.stopBtn.hidden = false;
    this.draw = new DrawingUtils(this.els.canvas.getContext("2d"));
    this.els.prompt.textContent = "Stand side-on to the camera, turning arm towards it. Press J: in 2 seconds, at the beep, start turning from the bottom.";
    this.ensureLoop();
  }

  /** The camera off. Jump rope mode can't use it until it is on again (the phone still can). */
  turnOff() {
    if (!this.tracker) return;
    const stream = this.els.video.srcObject;
    if (stream) stream.getTracks().forEach((t) => t.stop());
    this.els.video.srcObject = null;
    this.tracker = null;  // loop() waits until there is one again
    this.els.camBtn.hidden = false;
    this.els.stopBtn.hidden = true;
    this.els.canvas.getContext("2d").clearRect(0, 0, this.els.canvas.width, this.els.canvas.height);
    this.els.prompt.textContent = "Camera off.";
  }

  ensureLoop() {
    if (this.looping) return;
    this.looping = true;
    requestAnimationFrame(() => this.loop());
  }

  /** Ready for jump rope mode: the camera running, or the watch chosen. */
  ready() { return !!this.tracker || this.source === "watch"; }

  /** A batch from the watch or phone (relayed by drive_both.py): {t: [its clock, s], up: [g],
   *  sent: its clock, s}. Its clock and this laptop's can disagree, by seconds even, so its
   *  times move onto this page's clock by the quickest delivery of the last WATCH_SYNC_S:
   *  offset = the least (arrival here - sent) lately. That leaves the samples late by only
   *  the quickest the network has been (a few ms on the Wi-Fi, plus the tunnel to here). */
  addWatch(batch) {
    if (this.source !== "watch") return;
    const arrival = performance.now() / 1000, w = this.watch;
    w.offsets = (w.offsets || []).filter((o) => o.at > arrival - WATCH_SYNC_S);
    w.offsets.push({ at: arrival, off: arrival - batch.sent });
    const offset = Math.min(...w.offsets.map((o) => o.off));
    // The sender sends a batch the moment its last sample comes in, so that sample was taken
    // at "sent"; the samples' own times are used only for the gaps between them. (The phone's
    // motion timestamps count from its start-up, and its conversion to clock time was once
    // 2.6 s off; every hop was then dropped as "can't see the wrist".)
    const newest = batch.t[batch.t.length - 1];
    for (let i = 0; i < batch.t.length; i++)
      w.pending.push({ t: batch.sent + offset - (newest - batch.t[i]), up: batch.up[i], tilt: batch.tilt ? batch.tilt[i] : undefined });
    const late = arrival - batch.sent - offset;  // this batch, later than the quickest
    w.delay = w.delay === null ? late : 0.9 * w.delay + 0.1 * late;
    w.clockGap = Date.now() / 1000 - batch.sent;  // this laptop's clock minus the sender's, plus the trip
    w.lastAt = arrival;
  }

  /** Feed the watch samples that came since the last picture to the rope, oldest first. */
  watchStep(now) {
    const nowS = now / 1000, w = this.watch;
    const fresh = w.pending.sort((a, b) => a.t - b.t).filter((q) => q.t > w.lastT);
    w.pending = [];
    w.fed = fresh;
    // follow timing decides at each sample's time, which is the delay behind now: hop that much sooner
    this.rope.lead = this.lead + (this.timing === "follow" && fresh.length ? Math.max(0, nowS - fresh.at(-1).t) : 0);
    // beat timing: only the motion at the beat's speed (WATCH_BAND_Q); otherwise all of it
    const band = this.timing === "beat" && this.active && this.beat.t0 !== null ? w.band : null;
    let hop = false;
    for (const q of fresh) {
      w.lastT = q.t;
      const tilt = q.tilt !== undefined && !band;  // the handle's tilt, from the phone (not in beat timing)
      q.y = band ? 0.5 + WATCH_BAND_SCALE * band(q.up) : tilt ? 0.5 + PHONE_TILT_SCALE * q.tilt : 0.5 + WATCH_SCALE * q.up;
      if (this.timing === "top") {  // its top: the rope end pointing highest, or the upward acceleration most negative
        w.recent = [...(w.recent || []).slice(-2), tilt ? q.tilt : q.up];  // lightly smoothed: 3 samples
        const mean = w.recent.reduce((a, x) => a + x, 0) / w.recent.length;
        this.top.halfTurn = true;  // the bottom is half a turn after the top (TopTrigger)
        this.top.minRange = tilt ? PHONE_MIN_TILT_G * PHONE_TILT_SCALE : PHONE_MIN_SWING_G * WATCH_SCALE;  // ignore small movements
        this.top.minSwing = tilt ? PHONE_MIN_TURN_TILT_G * PHONE_TILT_SCALE : 0;  // ... and small lifts of the rope
        this.top.fixedToBottom = PHONE_TOP_TO_BOTTOM_S;  // the same wait after every top
        this.top.update(q.t, 0.5 + (tilt ? PHONE_TILT_SCALE : WATCH_SCALE) * mean);
      }
      this.status = this.rope.update(q.t, { left: null, right: { x: 0.5, y: q.y, visibility: 1 } });
      hop ||= !!this.status.hop;
    }
    if (hop) this.status = { ...this.status, hop: true };
    if (nowS - w.lastAt > WATCH_STALE_S)
      this.status = { ...this.status, hop: false, state: "waiting", why: "No motion from the phone: is the RopeWatch app connected, with \"Send this phone's motion\" on?" };
  }

  setLead(seconds) { this.lead = seconds; this.rope.lead = seconds; this.beat.lead = seconds; this.top.lead = seconds; }
  setTempo(turnsPerSecond) { this.beat.tempo = turnsPerSecond; }  // from the next J
  setTiming(timing) { this.timing = timing; }  // the page turns jump rope mode off first

  /** "tape", "body" or "watch": what follows the turning wrist. */
  setSource(source) {
    this.source = source;
    this.tapeTracker = new TapeTracker();
    this.tape = null;
    this.rope.begin();
    this.rope.lead = this.lead;
    this.watch = { pending: [], lastAt: -Infinity, lastT: -Infinity, delay: null, fed: [] };
    if (source === "watch") {
      this.els.prompt.textContent = "In the RopeWatch app on the phone: Connect, with \"Send this phone's motion\" on. Stand Pupper up (S), then J.";
      this.ensureLoop();  // no camera needed
    }
  }

  /** The blue tape in this frame (tape.js), via a small copy of the picture. */
  findTape(now) {
    const v = this.els.video;
    const small = (this.tapeCanvas ??= document.createElement("canvas"));
    small.width = TAPE_WIDTH;
    small.height = Math.round(TAPE_WIDTH * v.videoHeight / v.videoWidth);
    const ctx = small.getContext("2d", { willReadFrequently: true });
    ctx.drawImage(v, 0, 0, small.width, small.height);
    const blobs = findBlobs(ctx.getImageData(0, 0, small.width, small.height).data, small.width, small.height);
    return this.tapeTracker.update(now / 1000, blobs, v.videoWidth / v.videoHeight);
  }

  /** Jump rope mode on (from J, a key press: the browser then allows sound) or off.
   *  Beat timing: the count-in starts now, and the beats follow. Follow timing: the
   *  countdown starts now; Go comes COUNTDOWN_S later, in loop(). */
  setActive(on) {
    this.active = on;
    const now = performance.now() / 1000;
    if (on) try { this.audio ??= new AudioContext(); this.audio.resume?.(); } catch { /* no sound: the counts still show */ }
    if (this.timing === "top") {  // no beeps, no countdown: the first top after J hops
      this.goAt = null;
      this.beat.stop();
      this.nextBeep = null;
      this.beatStatus = null;
      this.rope.setSlowest(Infinity);
      this.top.begin();
    } else if (on && this.timing === "beat") {
      this.goAt = null;
      this.rope.setSlowest(0.7 * this.beat.tempo);  // a slow beat (the jump): follow a slow rope too
      this.rope.begin();
      this.beat.start(now + 0.3);  // the first count-in beep in 0.3 s
      const one = bandPass(this.beat.runTempo, WATCH_RATE, WATCH_BAND_Q), two = bandPass(this.beat.runTempo, WATCH_RATE, WATCH_BAND_Q);
      this.watch.band = (x) => two(one(x));  // a fresh filter for this run, at its beat
      this.nextBeep = -COUNT_IN;
    } else {
      this.beat.stop();
      this.rope.setSlowest(Infinity);  // follow timing: the usual speeds (MIN_HZ and up)
      this.nextBeep = null;
      this.beatStatus = null;
      this.goAt = on ? performance.now() + COUNTDOWN_S * 1000 : null;
      if (on) this.beep(440, 0.08);
    }
    if (this.recording) {
      const event = on ? (this.timing === "beat" ? "count-in" : this.timing === "top" ? "top on" : "J on") : "J off";
      this.recording.frames.push({ t: Number(now.toFixed(3)), event, timing: this.timing, tempo: this.beat.runTempo,
                                   lead: this.rope.lead, ...(on && this.timing === "beat" ? { firstBeat: Number(this.beat.firstBeat.toFixed(3)) } : {}) });
    }
  }

  /** Beat timing: schedule the beeps due in the next 0.3 s on the audio clock, so they are
   *  exactly on the beat (low for the count-in, high for the beats the rope lands on). */
  scheduleBeeps(nowSec) {
    if (this.nextBeep === null || !this.audio) return;
    while (this.beat.beatTime(this.nextBeep) - nowSec < 0.3) {
      const k = this.nextBeep++;
      const delay = Math.max(0, this.beat.beatTime(k) - nowSec);
      this.beep(k < 0 ? 520 : 1040, k < 0 ? 0.08 : 0.12, this.audio.currentTime + delay);
    }
  }

  /** Record (or stop): every frame's arm points and verdict, and two pictures a second,
   *  go to the Pi (drive_both.py saves them in ~/rope_logs/<session>/). */
  setRecording(on) {
    if (on && !this.recording) {
      const session = new Date().toISOString().replace(/[-:]/g, "").replace("T", "-").slice(0, 15);
      this.recording = { session, frames: [], snapshots: [], sentAt: performance.now(), snapAt: 0, count: 0 };
    } else if (!on && this.recording) {
      this.flush();
      this.recording = null;
    }
    return this.recording?.session ?? null;
  }

  flush() {
    const r = this.recording;
    if (!r || (!r.frames.length && !r.snapshots.length)) return;
    this.drive.sendLog({ session: r.session, frames: r.frames, snapshots: r.snapshots });
    r.frames = [];
    r.snapshots = [];
    r.sentAt = performance.now();
  }

  record(now, pose, aspect, event) {
    const r = this.recording;
    if (!r) return;
    const st = this.status;
    const round = (x, k = 4) => (x === undefined || x === null ? null : Number(x.toFixed(k)));
    r.frames.push({
      t: round(now / 1000, 3),
      arms: ARM_POINTS.map((i) => (pose && pose[i] ? [round(pose[i].x * aspect), round(pose[i].y), round(pose[i].visibility ?? 1, 2)] : null)),
      source: this.source,
      tape: this.tape ? [round(this.tape.x * aspect), round(this.tape.y), round(this.tape.area, 5), this.tape.candidates] : null,
      ...(this.source === "watch" ? { watch: this.watch.fed.map((q) => [round(q.t, 3), round(q.y), round(q.up), q.tilt === undefined ? null : round(q.tilt)]), watchDelay: round(this.watch.delay, 3) } : {}),
      arm: this.rope.arm, state: st.state, why: st.why, hz: round(st.hz, 3), amplitude: round(st.amplitude), match: round(st.match, 3),
      next: round(st.nextBottomIn, 3), hop: !!st.hop, sent: !!this.sent,
      active: this.active, countdown: this.goAt !== null, lead: this.rope.lead, timing: this.timing,
      ...(this.beatStatus && this.timing === "beat" ? { beat: this.beatStatus.beat ?? null, beatIn: round(this.beatStatus.nextBeatIn, 3),
        countIn: this.beatStatus.countIn ?? null, offset: round(this.beatStatus.offset, 3), safe: !!this.beatStatus.safe,
        beatHop: !!this.beatStatus.hop, beatWhy: this.beatStatus.why } : {}),
      ...(this.timing === "top" ? { topWhy: this.top.why, topTurn: round(this.top.turn, 3), topToBottom: round(this.top.topToBottom, 3) } : {}),
      ...(event ? { event } : {}),
    });
    r.count++;
    if (now - r.snapAt >= SNAPSHOT_EVERY_S * 1000) {  // the camera picture with the overlay, small
      r.snapAt = now;
      const { video, canvas } = this.els;
      const snap = (this.snapCanvas ??= document.createElement("canvas"));
      const watch = this.source === "watch";  // no picture then: the trace alone
      snap.width = 320;
      snap.height = watch ? 240 : Math.round(320 * video.videoHeight / video.videoWidth);
      const ctx = snap.getContext("2d");
      if (!watch) ctx.drawImage(video, 0, 0, snap.width, snap.height);
      ctx.drawImage(canvas, 0, 0, snap.width, snap.height);
      r.snapshots.push({ t: round(now / 1000, 3), jpg: snap.toDataURL("image/jpeg", 0.6).split(",")[1] });
    }
    if (now - r.sentAt >= LOG_EVERY_S * 1000) this.flush();
  }

  beep(hz, seconds, when = null) {
    if (!this.audio) return;
    const at = when ?? this.audio.currentTime;
    const osc = this.audio.createOscillator(), gain = this.audio.createGain();
    osc.frequency.value = hz;
    gain.gain.value = 0.2;
    osc.connect(gain).connect(this.audio.destination);
    osc.start(at);
    osc.stop(at + seconds);
  }

  loop() {
    const v = this.els.video, watch = this.source === "watch";
    if (watch || (this.tracker && v.readyState >= 2 && v.currentTime !== this.lastVideoTime)) {
      const now = performance.now();
      if (!watch) this.lastVideoTime = v.currentTime;
      // x in picture heights, so the wrist's circle isn't squashed by the picture's shape
      const aspect = watch ? 4 / 3 : v.videoWidth / v.videoHeight;
      let pose = null, wrists = null;
      if (watch) { /* its samples go to the rope below */ }
      else if (this.source === "tape") {  // the blue tape is the turning wrist; no pose tracking needed
        this.tape = this.findTape(now);
        wrists = { left: null, right: this.tape ? { x: this.tape.x * aspect, y: this.tape.y, visibility: 1 } : null };
      } else {
        pose = this.tracker.detectForVideo(v, now).landmarks[0];
        const wrist = (i) => (pose && pose[i] ? { x: pose[i].x * aspect, y: pose[i].y, visibility: pose[i].visibility ?? 1 } : null);
        wrists = { left: wrist(LEFT_WRIST), right: wrist(RIGHT_WRIST) };
      }
      let event = null;
      if (this.goAt !== null && now >= this.goAt) {  // Go: the wrists' positions now are the bottom
        this.goAt = null;
        this.rope.begin();
        this.beep(880, 0.2);
        event = "go";
      }
      if (watch) this.watchStep(now);
      else {
        this.status = this.rope.update(now / 1000, wrists);
        if (this.timing === "top") {  // the turning wrist's height (the rope picks the arm), if seen
          this.top.halfTurn = false;  // the camera sees the real height: use the turner's own top-to-bottom time
          this.top.minRange = 2 * MIN_AMPLITUDE;
          this.top.fixedToBottom = null;
          this.top.minSwing = 0;
          const w = this.rope.arm && wrists ? wrists[this.rope.arm] : null;
          this.top.update(now / 1000, w && (w.visibility ?? 1) >= 0.5 ? w.y : null);
        }
      }
      this.sent = false;
      if (this.timing === "top") {
        if (this.top.poll(now / 1000) && this.active) { this.drive.ropeHop(); this.sent = true; }
      } else if (this.active && this.timing === "beat" && this.beat.t0 !== null) {
        this.beatStatus = this.beat.update(now / 1000, this.rope, this.status);
        this.scheduleBeeps(now / 1000);
        if (this.beatStatus.hop) { this.drive.ropeHop(); this.sent = true; }
      } else if (this.active && this.goAt === null && this.status.hop) { this.drive.ropeHop(); this.sent = true; }
      this.show(pose, aspect);
      this.record(now, pose, aspect, event);
    }
    requestAnimationFrame(() => this.loop());
  }

  show(pose, aspect) {
    const { canvas, video, status: line, prompt } = this.els;
    const watch = this.source === "watch";
    canvas.width = watch ? 640 : video.videoWidth;
    canvas.height = watch ? 480 : video.videoHeight;
    const ctx = canvas.getContext("2d");
    if (watch) {  // no picture: the watch's upward acceleration, newest at the right (the canvas is shown mirrored)
      ctx.fillStyle = "#14161a";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.strokeStyle = "rgba(255,255,255,.25)";
      ctx.beginPath(); ctx.moveTo(0, canvas.height / 2); ctx.lineTo(canvas.width, canvas.height / 2); ctx.stroke();
      const nowS = performance.now() / 1000, pts = this.rope.samples.filter((q) => nowS - q.t < WATCH_TRACE_S);
      ctx.strokeStyle = "rgba(240,160,48,.9)";
      ctx.lineWidth = 3;
      ctx.beginPath();
      pts.forEach((q, i) => (i ? ctx.lineTo : ctx.moveTo).call(ctx, canvas.width * (nowS - q.t) / WATCH_TRACE_S,
        Math.min(1, Math.max(0, q.y)) * canvas.height));  // lower on the canvas: pushing up harder, the bottom of a turn
      ctx.stroke();
    }
    if (pose) {
      for (const side of ["left", "right"]) {  // the arms; the one turning the rope in orange
        const pts = ARM[side].map((i) => pose[i]);
        const color = side === this.rope.arm ? "#f0a030" : "#3cb371";  // not blue: blue is what the tape finder looks for
        this.draw.drawConnectors(pts, [{ start: 0, end: 1 }, { start: 1, end: 2 }], { color, lineWidth: 4 });
        this.draw.drawLandmarks(pts, { color: "#ffffff", fillColor: color, radius: 4 });
      }
    }
    const s = watch ? [] : this.rope.samples;  // the turning wrist's recent path
    if (s.length > 1) {
      ctx.strokeStyle = "rgba(240,160,48,.8)";
      ctx.lineWidth = 2;
      ctx.beginPath();
      s.forEach((p, i) => (i ? ctx.lineTo : ctx.moveTo).call(ctx, (p.x / aspect) * canvas.width, p.y * canvas.height));
      ctx.stroke();
    }
    // beat timing: the count-in's digits change on its beeps, and the last ("1") stays up
    // until the first high beep (Beat itself stops counting in a little earlier, to hop for it)
    const untilFirst = this.timing === "beat" && this.active && this.beat.t0 !== null ? this.beat.firstBeat - performance.now() / 1000 : -1;
    const counting = this.goAt !== null || untilFirst > 0;
    if (counting) {  // the countdown or the count-in, big, in the middle of the picture
      const left = this.goAt !== null ? Math.ceil((this.goAt - performance.now()) / 1000)
        : Math.min(COUNT_IN, Math.ceil(untilFirst * this.beat.runTempo));
      ctx.save();
      ctx.scale(-1, 1);  // the canvas is shown mirrored; keep the digits readable
      ctx.font = "bold 160px system-ui, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillStyle = "rgba(240,160,48,.9)";
      ctx.fillText(String(Math.max(left, 1)), -canvas.width / 2, canvas.height / 2);
      ctx.restore();
      line.textContent = this.goAt !== null ? "Get into position. Start turning at the beep."
        : `Count-in at ${this.beat.runTempo.toFixed(2)} turns a second: land the rope on the high beeps that follow.`;
      prompt.textContent = this.goAt !== null ? `Jump rope: Go in ${Math.max(left, 1)}…` : `Jump rope: ${Math.max(left, 1)}…`;
      return;
    }
    // framing: the pose tracker needs the turner's body (head to hips), not just an arm
    const inView = (i) => pose && pose[i] && pose[i].x >= 0 && pose[i].x <= 1 && pose[i].y >= 0 && pose[i].y <= 1
      && (pose[i].visibility ?? 1) >= 0.5;
    const framing = watch
      ? (performance.now() / 1000 - this.watch.lastAt > WATCH_STALE_S ? "No motion from the phone: is the RopeWatch app connected, with \"Send this phone's motion\" on?" : null)
      : this.source === "tape"
      ? (this.tape ? null : "Can't see the blue tape: keep your taped wrist in the picture.")
      : !pose ? "Can't see a person: step back or move the laptop so your head to hips are in the picture."
      : !(inView(11) && inView(12)) ? "Your shoulders are out of the picture: step back or into the middle." : null;
    if (this.tape) {  // a ring round the tape
      ctx.strokeStyle = "rgba(240,160,48,.95)";
      ctx.lineWidth = 3;
      ctx.beginPath();
      ctx.arc(this.tape.x * canvas.width, this.tape.y * canvas.height, 14, 0, 2 * Math.PI);
      ctx.stroke();
    }
    if (framing) {  // a red frame round the picture, so it's seen from across the room
      ctx.strokeStyle = "rgba(208,52,44,.95)";
      ctx.lineWidth = 12;
      ctx.strokeRect(6, 6, canvas.width - 12, canvas.height - 12);
    }
    const st = this.status;
    const b = this.timing === "beat" && this.active ? this.beatStatus : null;
    const tp = this.timing === "top" ? this.top : null;
    const main = b ? b.why : tp ? tp.why : st.why;
    const parts = [main];  // the framing problem, if any, is in the prompt above
    if (tp && tp.turn) parts.push(`a turn every ${tp.turn.toFixed(2)} s`);
    // a lead of nearly a whole turn lands the hop at the bottom before: it looks like no lead at all
    if (tp && tp.turns.length && this.lead > 0.8 * Math.min(...tp.turns))
      parts.unshift(`"Hop this early" (${this.lead.toFixed(2)} s) is nearly a whole turn (${Math.min(...tp.turns).toFixed(2)} s): lower it, or turn slower.`);
    if (tp && tp.topToBottom) parts.push(`top to bottom ${tp.topToBottom.toFixed(2)} s${tp.topToBottom < this.lead + 0.1 ? " (turn a little slower: too short to hop on time)" : ""}`);
    if (b) parts.push(`beat ${b.beat} in ${b.nextBeatIn.toFixed(2)} s`, `you're ${Math.round(1000 * b.offset)} ms ${b.offset >= 0 ? "behind" : "ahead of"} the beeps`);
    if (st.hz) parts.push(`${st.hz.toFixed(2)} turns/s`);
    if (st.nextBottomIn !== undefined && st.state === "turning") parts.push(`wrist at its lowest in ${st.nextBottomIn.toFixed(2)} s`);
    if (st.match !== undefined) parts.push(`rhythm match ${st.match.toFixed(2)}`);
    if (watch && this.watch.delay !== null)
      parts.push(`phone ${Math.round(1000 * this.watch.delay)} ms behind its quickest; clocks ${(this.watch.clockGap).toFixed(2)} s apart`);
    line.textContent = parts.join(" · ");
    if (framing) prompt.textContent = framing;
    else if (b) prompt.textContent = b.safe ? "Jump rope (beat): hopping on the high beeps." : `Jump rope (beat): ${b.why}`;
    else if (tp) prompt.textContent = this.active ? "Jump rope: hopping as your wrist comes over the top." : "Press J: Pupper hops each time your wrist comes over the top.";
    else if (st.state === "turning") prompt.textContent = this.active ? "Jump rope mode: hopping to your rope." : "Tracking your rope. Turn jump rope mode on (J) to hop.";
  }
}
