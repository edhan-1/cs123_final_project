// Jump rope timing for the drive page: pure functions, no camera, so node can test them
// (node robot/test_rope.mjs).
//
// The person turning the rope faces the laptop's webcam. Their wrist goes round in a
// circle once per turn of the rope, so the wrist's angle around that circle's centre
// says where the rope is in its turn, and how fast the angle changes says how fast the
// rope turns. Pupper has to start a hop early: from the command to the middle of its
// time in the air takes LEAD seconds (network, the ready loop, the dip and the push).
// So each turn, when the rope is predicted to reach the bottom in LEAD seconds, it says
// "hop" once.
//
// Where in the wrist's circle the rope is at the bottom: by default, when the wrist is
// at the bottom of its circle. Calibration corrects it: press B as the rope hits the
// floor for a few turns, and the average wrist angle at those moments is used instead.
//
// Hops only while the rhythm is steady: a wrist seen recently, a circle big enough, a
// speed between MIN_HZ and MAX_HZ, and turns of about the same length. Anything else
// says no hops (stopping is trigger-happy, hopping has to be earned).

export const WINDOW_S = 1.6;   // the circle's centre and the speed come from this much of the past
export const MIN_RADIUS = 0.04;  // the circle must be at least this big (picture heights)
export const MIN_HZ = 0.4, MAX_HZ = 1.6;  // turns a second; a hop takes about 0.6 s
export const MAX_SPEED_SPREAD = 0.35;  // the speed may vary this much (share of the mean) within the window
export const STEADY_FOR_S = 0.8;  // the rhythm must stay steady this long before any hop
export const LOST_S = 0.3;  // no wrist for this long: tracking lost, no hops
export const LATE_S = 0.12;  // a hop that would start this much later than LEAD is skipped
export const MIN_VISIBILITY = 0.5;  // MediaPipe's visibility score for a wrist to count
export const LEFT_WRIST = 15, RIGHT_WRIST = 16;  // MediaPipe pose landmarks (the person's own left and right)

const TAU = 2 * Math.PI;
const wrap = (a) => ((a % TAU) + TAU) % TAU;  // into [0, 2*pi)

/** The angle at the circular mean of angles (radians). */
export function circularMean(angles) {
  const s = angles.reduce((a, x) => a + Math.sin(x), 0), c = angles.reduce((a, x) => a + Math.cos(x), 0);
  return wrap(Math.atan2(s, c));
}

/** Least-squares slope of y over t. */
function slope(ts, ys) {
  const n = ts.length, mt = ts.reduce((a, x) => a + x, 0) / n, my = ys.reduce((a, x) => a + x, 0) / n;
  let num = 0, den = 0;
  for (let i = 0; i < n; i++) { num += (ts[i] - mt) * (ys[i] - my); den += (ts[i] - mt) ** 2; }
  return den > 0 ? num / den : 0;
}

/** The circle through points {x, y}, by least squares (Kasa's fit: x^2 + y^2 + D x + E y + F = 0).
 *  Unlike the average of the points, it finds the centre whatever part of the circle the
 *  points cover (1.6 turns in the window would pull an average towards the extra 0.6). */
export function fitCircle(pts) {
  // normal equations for D, E, F
  let sxx = 0, sxy = 0, syy = 0, sx = 0, sy = 0, sxz = 0, syz = 0, sz = 0;
  for (const { x, y } of pts) {
    const z = x * x + y * y;
    sxx += x * x; sxy += x * y; syy += y * y; sx += x; sy += y; sxz += x * z; syz += y * z; sz += z;
  }
  const n = pts.length;
  const A = [[sxx, sxy, sx], [sxy, syy, sy], [sx, sy, n]], b = [-sxz, -syz, -sz];
  const det = (m) => m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1]) - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
    + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]);
  const d = det(A);
  if (Math.abs(d) < 1e-12) return null;  // the points are on a line (or one point)
  const solve = (k) => det(A.map((row, i) => row.map((v, j) => (j === k ? b[i] : v)))) / d;
  const [D, E, F] = [solve(0), solve(1), solve(2)];
  const cx = -D / 2, cy = -E / 2, r2 = cx * cx + cy * cy - F;
  return r2 > 0 ? { cx, cy, r: Math.sqrt(r2) } : null;
}

/** Follows one wrist going round, and says when to hop. */
export class Rope {
  constructor({ lead = 0.45 } = {}) {
    this.lead = lead;        // s: from the hop command to the middle of Pupper's time in the air
    this.samples = [];       // {t, x, y} of the turning wrist, the last WINDOW_S
    this.arm = null;         // "left" or "right": the wrist making the bigger circle
    this.lastSeen = -Infinity;
    this.marks = [];         // wrist angles when B was pressed (the rope at the bottom)
    this.bottom = null;      // the calibrated angle; null: the bottom of the wrist's circle
    this.hoppedFor = null;   // the bottom (as an unwrapped angle) already given its hop
    this.unwrapped = null;   // the wrist's angle, counting whole turns, kept from picture to picture
    this.lastAngle = null;   // the last picture's angle, to keep counting
    this.steadySince = null; // when the rhythm became steady (hops only after STEADY_FOR_S)
    this.status = { state: "waiting", why: "Start turning the rope." };
  }

  /** Pick the wrist making the bigger circle over the window (both are tracked). */
  static chooseArm(left, right) {
    const spread = (pts) => (pts.length < 5 ? 0 : Math.hypot(...[0, 1].map((k) => {
      const v = pts.map((p) => (k ? p.y : p.x)), m = v.reduce((a, x) => a + x, 0) / v.length;
      return Math.sqrt(v.reduce((a, x) => a + (x - m) ** 2, 0) / v.length);
    })));
    return spread(left) >= spread(right) ? "left" : "right";
  }

  /** B pressed: the rope is at the bottom now. */
  markBottom() {
    if (this.status.angle === undefined) return false;
    this.marks.push(this.status.angle);
    this.marks = this.marks.slice(-6);
    if (this.marks.length >= 3) this.bottom = circularMean(this.marks);
    return true;
  }

  /** One camera picture. t: seconds; wrists: {left, right}, each {x, y, visibility} with x
   *  and y in picture heights (x scaled by the picture's width/height), or null.
   *  Returns {hop, state, why, hz, nextBottomIn, angle}: hop is true on the one picture
   *  of each turn when Pupper should start its hop. */
  update(t, { left = null, right = null } = {}) {
    const seen = (w) => w && (w.visibility ?? 1) >= MIN_VISIBILITY;
    this._all = (this._all || []).filter((s) => s.t > t - WINDOW_S);
    this._all.push({ t, left: seen(left) ? { x: left.x, y: left.y } : null, right: seen(right) ? { x: right.x, y: right.y } : null });
    const pts = (side) => this._all.filter((s) => s[side]).map((s) => ({ t: s.t, ...s[side] }));
    const arm = Rope.chooseArm(pts("left"), pts("right"));
    if (arm !== this.arm) { this.arm = arm; this.unwrapped = null; this.hoppedFor = null; }
    this.samples = pts(arm);
    const wrist = arm === "left" ? left : right;
    if (seen(wrist)) this.lastSeen = t;
    return (this.status = this._judge(t));
  }

  _judge(t) {
    const st = this._measure(t);
    if (st.state !== "turning") { this.steadySince = null; return st; }
    this.steadySince ??= t;
    if (t - this.steadySince < STEADY_FOR_S) return { ...st, hop: false, state: "waiting", why: "Steady… keep turning." };
    return this._schedule(st);
  }

  _measure(t) {
    const quiet = (why, extra = {}) => ({ hop: false, state: "waiting", why, ...extra });
    if (t - this.lastSeen > LOST_S) { this.unwrapped = null; this.hoppedFor = null; return quiet("Can't see the turning wrist."); }
    const s = this.samples;
    if (s.length < 8 || s.at(-1).t - s[0].t < 0.8 * WINDOW_S) return quiet("Watching the wrist…");
    const circle = fitCircle(s);
    if (!circle) return quiet("Turn the rope: the wrist isn't going round.");
    const { cx, cy } = circle;
    const radius = s.reduce((a, p) => a + Math.hypot(p.x - cx, p.y - cy), 0) / s.length;
    // the wrist's angle around the centre, unwrapped (y grows downwards: +pi/2 is the bottom)
    const raw = s.map((p) => Math.atan2(p.y - cy, p.x - cx));
    const un = [raw[0]];
    for (let i = 1; i < raw.length; i++) {
      let d = raw[i] - raw[i - 1];
      d -= TAU * Math.round(d / TAU);
      un.push(un[i - 1] + d);
    }
    const ts = s.map((p) => p.t);
    const omega = slope(ts, un);  // rad/s, signed: the turning direction
    const hz = Math.abs(omega) / TAU;
    const angle = wrap(raw.at(-1));
    // keep counting whole turns from picture to picture (the window's own unwrapping restarts
    // each picture as the window slides, so it can't say which bottom is which)
    if (this.unwrapped === null) this.unwrapped = angle;
    else { let d = angle - this.lastAngle; d -= TAU * Math.round(d / TAU); this.unwrapped += d; }
    this.lastAngle = angle;
    const info = { hz, angle, radius };
    if (radius < MIN_RADIUS) return quiet("Turn the rope: the wrist's circle is too small to follow.", info);
    if (hz < MIN_HZ || hz > MAX_HZ) return quiet(`Rope speed ${hz.toFixed(2)} turns/s: needs ${MIN_HZ} to ${MAX_HZ}.`, info);
    // steadiness: the speed in the window's first and second half must agree
    const half = Math.floor(s.length / 2);
    const w1 = Math.abs(slope(ts.slice(0, half), un.slice(0, half))), w2 = Math.abs(slope(ts.slice(half), un.slice(half)));
    if (Math.abs(w1 - w2) / Math.abs(omega) > MAX_SPEED_SPREAD) return quiet("Keep the rope turning steadily.", info);
    return { hop: false, state: "turning", why: "Turning steadily.", omega, ...info };
  }

  _schedule(st) {
    const { omega, angle } = st;
    // when does the rope next reach the bottom?
    const bottom = this.bottom ?? Math.PI / 2;
    const dir = Math.sign(omega);
    const ahead = wrap((bottom - angle) * dir);  // radians still to go, in the turning direction
    const nextBottomIn = ahead / Math.abs(omega);
    // that bottom, counted in whole turns, so each one gets one hop
    const key = Math.round((this.unwrapped + dir * ahead - bottom) / TAU);
    let hop = false;
    if (nextBottomIn <= this.lead && this.hoppedFor !== key) {
      this.hoppedFor = key;
      hop = nextBottomIn >= this.lead - LATE_S;  // too late for this turn: skip it, wait for the next
    }
    return { ...st, hop, why: hop ? "Hop!" : "Turning steadily.", nextBottomIn };
  }
}
