// Jump rope timing for the drive page: pure functions, no camera, so node can test them
// (node robot/test_rope.mjs), and replay recordings (node robot/rope_replay.mjs).
//
// The turner's wrist goes up and down once per turn of the rope. Seen side-on, the
// camera may see a full circle; seen edge-on (the first real recording), it sees the
// wrist go up and down along nearly the same path. Either way, the wrist's HEIGHT rises
// and falls once per turn, and the rope is at the bottom when the wrist is at its
// lowest. So only the height is used:
//
//   - the period: how long until the height's wave repeats (the best match of the last
//     WINDOW_S of heights with itself shifted by one period, between 1/MAX_HZ and 1/MIN_HZ);
//   - when the wrist is next at its lowest (the picture's y grows downwards: its highest
//     y): the most recent real lowest point in the window, plus whole periods. That keeps
//     the true shape of the motion (the first recording lingered at the bottom and
//     flicked over the top, which a smooth wave through the middle misses: replayed, it
//     cut the mean error from +0.03 to 0.00 s and the worst from 0.12 to 0.09 s). Until a
//     lowest point is confirmed, a wave of that period fitted to the window says when.
//
// Pupper has to start a hop early: from the command to the middle of its time in the
// air takes LEAD seconds (network, the ready loop, the dip and the push). So each turn,
// when the wrist is predicted to reach its lowest in LEAD seconds, it says "hop" once,
// and Pupper is in the air as the rope passes under its feet.
//
// The page counts down (2, 1, Go!) before tracking starts, so the turner can get into
// position; at Go it calls begin(), which forgets everything seen before.
//
// Beat mode (the Beat class, at the end): the page beeps once per turn at a chosen tempo
// and the turner turns so the rope hits the floor on each beep. Pupper then knows when
// the next bottom is before the rope has turned once, so it can hop from the first beat:
// the follow mode below needs two or three turns to learn the rhythm, and with Pupper
// under the rope the first bottom comes within one turn.
//
// Hops only while the rhythm is steady: the wrist seen recently, a wave big enough, a
// speed between MIN_HZ and MAX_HZ, a wave that repeats well (MIN_MATCH), the time between
// the last real lowest points close to that period (MAX_TURN_SPREAD), all for STEADY_FOR_S. Anything else says no hops (stopping is trigger-happy, hopping has to
// be earned).

export const WINDOW_S = 3.0;  // the period and the phase come from this much of the past
export const MIN_SPAN_S = 1.8;  // ... and need at least this much of it
export const MIN_AMPLITUDE = 0.03;  // picture heights: half the wrist's up-and-down must be at least this
export const MIN_HZ = 0.5, MAX_HZ = 1.6;  // turns a second; a hop takes about 0.6 s
export const MIN_MATCH = 0.6;  // how well the wave must repeat (1 = exactly) to count as steady ...
export const MAX_TURN_SPREAD = 0.12;  // ... and the time between the last lowest points within this share of the period
export const STEADY_FOR_S = 0.5;  // the rhythm must stay steady this long before any hop
export const LOST_S = 0.3;  // no wrist for this long: tracking lost, no hops
export const LATE_S = 0.06;  // a hop more than this late is skipped (the hop is ~0.16 s in the air: the rope must pass mid-hop)
export const MIN_VISIBILITY = 0.5;  // MediaPipe's visibility score for a wrist to count
export const LEFT_WRIST = 15, RIGHT_WRIST = 16;  // MediaPipe pose landmarks (the person's own left and right)
const DT = 1 / 30;  // the heights are resampled to this step before measuring

const TAU = 2 * Math.PI;

/** The heights y(t) on an even DT grid over [t0, t1], by straight lines between samples. */
export function resample(samples, t0, t1) {
  const out = [];
  let j = 0;
  for (let t = t0; t <= t1 + 1e-9; t += DT) {
    while (j < samples.length - 2 && samples[j + 1].t < t) j++;
    const a = samples[j], b = samples[Math.min(j + 1, samples.length - 1)];
    const k = b.t > a.t ? Math.min(1, Math.max(0, (t - a.t) / (b.t - a.t))) : 0;
    out.push(a.y + k * (b.y - a.y));
  }
  return out;
}

/** The period (s) of a wave ys (on the DT grid), and how well it repeats (0-1): the shift
 *  where the wave best matches itself. Shifts from 0.25 s up are tried (not just the
 *  speeds jump rope allows, or a turn too fast to hop to would read as half its speed),
 *  only a real peak counts (not the end of the range), and the shortest shift matching
 *  almost as well as the best is taken, so twice the period isn't. No peak: period
 *  Infinity (a turn slower than the window can show). */
export function findPeriod(ys, minHz = MIN_HZ) {
  const n = ys.length, m = ys.reduce((a, y) => a + y, 0) / n, z = ys.map((y) => y - m);
  const match = (lag) => {
    let num = 0, e1 = 0, e2 = 0;
    for (let i = 0; i + lag < n; i++) { num += z[i] * z[i + lag]; e1 += z[i] * z[i]; e2 += z[i + lag] * z[i + lag]; }
    return e1 > 0 && e2 > 0 ? num / Math.sqrt(e1 * e2) : 0;
  };
  const lo = Math.ceil(0.25 / DT), hi = Math.min(Math.floor(1 / minHz / DT) + 2, Math.floor(n * 0.75));
  if (hi <= lo + 2) return null;
  const r = [];
  for (let lag = lo; lag <= hi; lag++) r.push(match(lag));
  const peaks = r.map((v, k) => k).filter((k) => k > 0 && k < r.length - 1 && r[k] >= r[k - 1] && r[k] > r[k + 1]);
  if (!peaks.length) return { period: Infinity, match: 0 };
  const best = Math.max(...peaks.map((k) => r[k]));
  // the first peak at least 90% as good as the best: the period, not a multiple of it
  const i = peaks.find((k) => r[k] >= 0.9 * best);
  // a little finer than the grid: the top of a parabola through the peak and its neighbours
  let shift = 0;
  if (i > 0 && i < r.length - 1) {
    const d = r[i - 1] - 2 * r[i] + r[i + 1];
    if (d < 0) shift = 0.5 * (r[i - 1] - r[i + 1]) / d;
  }
  return { period: (lo + i + shift) * DT, match: r[i] };
}

/** The times of the wrist's real lowest points in ys (on the DT grid from t0), oldest
 *  first: peaks of y (lightly smoothed) in the lower 40% of the range, each confirmed by a
 *  lower y after it, at least half a period apart; a little finer than the grid. */
export function lowestPoints(ys, t0, period, highest = false) {
  // highest: the wrist's highest points instead (the smallest y), by turning the wave over
  const src = highest ? ys.map((y) => -y) : ys;
  const sm = src.map((_, i) => (src[Math.max(0, i - 1)] + src[i] + src[Math.min(src.length - 1, i + 1)]) / 3);
  const lo = Math.min(...sm), hi = Math.max(...sm);
  const out = [];
  for (let i = 1; i < sm.length - 1; i++) {
    if (!(sm[i] >= sm[i - 1] && sm[i] > sm[i + 1] && sm[i] >= lo + 0.6 * (hi - lo))) continue;
    const d = sm[i - 1] - 2 * sm[i] + sm[i + 1];
    const t = t0 + (i + (d < 0 ? (0.5 * (sm[i - 1] - sm[i + 1])) / d : 0)) * DT;
    if (out.length && t - out.at(-1).t < 0.5 * period) {  // the same bottom twice: keep the lower point
      if (sm[i] > out.at(-1).y) out[out.length - 1] = { t, y: sm[i] };
    } else out.push({ t, y: sm[i] });
  }
  return out.map((p) => p.t);
}

/** Fit y = c + a cos(w t) + b sin(w t) (least squares); returns {c, amp, phase} with
 *  y = c + amp cos(w t - phase). ts relative to now. */
export function fitWave(ts, ys, w) {
  const s = [0, 0, 0, 0, 0, 0, 0, 0, 0], v = [0, 0, 0];  // normal equations for (c, a, b)
  for (let i = 0; i < ts.length; i++) {
    const f = [1, Math.cos(w * ts[i]), Math.sin(w * ts[i])];
    for (let r = 0; r < 3; r++) { v[r] += f[r] * ys[i]; for (let q = 0; q < 3; q++) s[3 * r + q] += f[r] * f[q]; }
  }
  const M = [s.slice(0, 3), s.slice(3, 6), s.slice(6, 9)];
  const det = (m) => m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1]) - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
    + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]);
  const d = det(M);
  if (Math.abs(d) < 1e-12) return null;
  const solve = (k) => det(M.map((row, i) => row.map((x, j) => (j === k ? v[i] : x)))) / d;
  const [c, a, b] = [solve(0), solve(1), solve(2)];
  return { c, amp: Math.hypot(a, b), phase: Math.atan2(b, a) };
}

/** Follows one wrist going up and down, and says when to hop. */
export class Rope {
  constructor({ lead = 0.45 } = {}) {
    this.lead = lead;  // s: from the hop command to the middle of Pupper's time in the air
    this.setSlowest(MIN_HZ);
    this.begin();
    this.status = { state: "waiting", why: "Start turning the rope." };
  }

  /** The slowest rope (turns or swings a second) to follow. Slower than MIN_HZ, the window
   *  and the span it needs grow in proportion, so a slow turn fits in them as a fast one does. */
  setSlowest(hz) {
    this.minHz = Math.min(MIN_HZ, hz);
    this.windowS = WINDOW_S * MIN_HZ / this.minHz;
    this.minSpanS = MIN_SPAN_S * MIN_HZ / this.minHz;
  }

  /** Go: forget everything seen so far. */
  begin() {
    Object.assign(this, {
      samples: [], _all: [], arm: null, lastSeen: -Infinity, steadySince: null, hoppedBottom: -Infinity,
      status: { state: "waiting", why: "Go! Start turning the rope." },
    });
  }

  /** Pick the wrist moving more over the window (both are tracked). */
  static chooseArm(left, right) {
    const spread = (pts) => (pts.length < 5 ? 0 : Math.hypot(...[0, 1].map((k) => {
      const v = pts.map((p) => (k ? p.y : p.x)), m = v.reduce((a, x) => a + x, 0) / v.length;
      return Math.sqrt(v.reduce((a, x) => a + (x - m) ** 2, 0) / v.length);
    })));
    return spread(left) >= spread(right) ? "left" : "right";
  }

  /** One camera picture. t: seconds; wrists: {left, right}, each {x, y, visibility} with x
   *  and y in picture heights, or null. Returns {hop, state, why, hz, nextBottomIn,
   *  amplitude, match, phase}: hop is true on the one picture of each turn when Pupper
   *  should start its hop. */
  update(t, { left = null, right = null } = {}) {
    const seen = (w) => w && (w.visibility ?? 1) >= MIN_VISIBILITY;
    this._all = this._all.filter((s) => s.t > t - this.windowS);
    this._all.push({ t, left: seen(left) ? { x: left.x, y: left.y } : null, right: seen(right) ? { x: right.x, y: right.y } : null });
    const pts = (side) => this._all.filter((s) => s[side]).map((s) => ({ t: s.t, ...s[side] }));
    const arm = Rope.chooseArm(pts("left"), pts("right"));
    if (arm !== this.arm) { this.arm = arm; this.hoppedBottom = -Infinity; }
    this.samples = pts(arm);
    if (seen(arm === "left" ? left : right)) this.lastSeen = t;
    return (this.status = this._judge(t));
  }

  _judge(t) {
    const st = this._measure(t);
    if (st.state !== "turning") { this.steadySince = null; return st; }
    this.steadySince ??= t;
    if (t - this.steadySince < STEADY_FOR_S) return { ...st, state: "waiting", why: "Steady… keep turning." };
    return this._schedule(t, st);
  }

  _measure(t) {
    const quiet = (why, extra = {}) => ({ hop: false, state: "waiting", why, ...extra });
    if (t - this.lastSeen > LOST_S) return quiet("Can't see the turning wrist.");
    const s = this.samples;
    if (s.length < 10 || s.at(-1).t - s[0].t < this.minSpanS) return quiet("Watching the wrist…");
    const ys = resample(s, s[0].t, s.at(-1).t);
    const sorted = [...ys].sort((a, b) => a - b);
    const amplitude = (sorted[Math.floor(0.9 * (sorted.length - 1))] - sorted[Math.floor(0.1 * (sorted.length - 1))]) / 2;
    if (amplitude < MIN_AMPLITUDE) return quiet("Turn the rope: the wrist barely moves up and down.", { amplitude });
    const found = findPeriod(ys, this.minHz);
    if (!found) return quiet("Watching the wrist…", { amplitude });
    const hz = 1 / found.period, info = { hz, amplitude, match: found.match };
    if (hz < this.minHz || hz > MAX_HZ) return quiet(`Rope speed ${hz.toFixed(2)} turns/s: needs ${this.minHz.toFixed(2)} to ${MAX_HZ}.`, info);
    if (found.match < MIN_MATCH) return quiet("Keep the rope turning steadily.", info);
    const w = TAU / found.period;
    // steady: the time between the last real lowest points must match the period
    const bottoms = lowestPoints(ys, s[0].t, found.period);
    const gaps = bottoms.slice(1).map((b, i) => b - bottoms[i]).slice(-2);
    if (gaps.some((g) => Math.abs(g - found.period) > MAX_TURN_SPREAD * found.period)) return quiet("Keep the rope turning steadily.", info);
    // when the wrist is next at its lowest: from the freshest real turning point. The top
    // of a turn comes about half a turn before the next bottom, so if the wrist has passed
    // a top since its last bottom, the next bottom is that top plus the usual time from a
    // top to the following bottom (measured on the last turns: a turn need not be even);
    // otherwise the last bottom plus whole periods; with neither, a fitted wave.
    const tops = lowestPoints(ys, s[0].t, found.period, true);
    const topToBottom = tops.map((tp) => bottoms.find((b) => b > tp) - tp).filter((d) => d > 0 && d < found.period);
    // steady also means each turn has the same shape: the last top-to-bottom times agree
    const last2 = topToBottom.slice(-2);
    if (last2.length === 2 && Math.abs(last2[0] - last2[1]) > MAX_TURN_SPREAD * found.period) return quiet("Keep the rope turning steadily.", info);
    const lastBottom = bottoms.length ? bottoms.at(-1) : null, lastTop = tops.length ? tops.at(-1) : null;
    let lowest = lastBottom;
    if (lastTop !== null && (lastBottom === null || lastTop > lastBottom) && topToBottom.length) {
      lowest = lastTop + topToBottom.slice(-2).reduce((a, d) => a + d, 0) / Math.min(2, topToBottom.length);
    }
    let phase;  // the wave's highest y (the wrist's lowest point) is where w (time - now) = phase
    if (lowest !== null) phase = w * (lowest - t);
    else {
      const wave = fitWave(s.map((p) => p.t - t), s.map((p) => p.y), w);
      if (!wave) return quiet("Watching the wrist…", info);
      phase = wave.phase;
    }
    return { hop: false, state: "turning", why: "Turning steadily.", w, phase, ...info };
  }

  _schedule(t, st) {
    // the wave's highest y (the wrist's lowest point) is where w t - phase = 0 (mod 2 pi)
    const period = TAU / st.w;
    const nextBottomIn = (((st.phase / st.w) % period) + period) % period;
    const bottomAt = t + nextBottomIn;
    let hop = false;
    if (nextBottomIn <= this.lead && bottomAt - this.hoppedBottom > 0.5 * period) {  // one hop per bottom
      this.hoppedBottom = bottomAt;
      hop = nextBottomIn >= this.lead - LATE_S;  // too late for this one: skip it, wait for the next
    }
    return { ...st, hop, why: hop ? "Hop!" : "Turning steadily.", nextBottomIn };
  }
}


// ---------------------------------------------------------------- beat mode
export const COUNT_IN = 3;  // beeps before the first beat the rope should land on ("3, 2, 1")
export const GRACE_BEATS = 2;  // the first beats: the camera is still learning, so a moving wrist is enough
export const MOVING_S = 0.8;  // ... moving: the wrist's height spans 2 x MIN_AMPLITUDE over this much of the past
export const TEMPO_TOLERANCE = 0.25;  // after that: the camera's measured speed within this share of the tempo
export const MAX_OFFSET = 0.25;  // the turner may be this share of a turn ahead of or behind the beeps
export const MAX_OFFSET_S = 0.3;  // ... but never more than this many seconds (see Beat.maxOffset)
// People turn a little ahead of a click, as musicians play ahead of one: our turner's rope
// came 0.25-0.35 s before the beeps at 0.9 turns a second. So the hops follow the turner:
// each bottom moves the beat towards it, and "off the beat" is measured from where the
// turner has been, not from the beep. On the first GRACE_BEATS + 1 bottoms it follows
// faster (FIRST_FOLLOW) and further (FIRST_WINDOW of a turn), to take up the turner's lead.
// The followed beat stays within MAX_FOLLOW of a turn of the beeps.
export const FOLLOW = 0.5, FIRST_FOLLOW = 0.8;  // how far towards each bottom the beat moves
export const FIRST_WINDOW = 0.45;  // of a turn: how far off a bottom may be and still be followed, at first
export const MAX_FOLLOW = 0.45;  // of a turn: the most the followed beat may be from the beeps

/** Beat mode: hops on a beat grid known in advance, checked and nudged by the camera.
 *
 *  start(t0) begins the count-in at t0: COUNT_IN beeps, one period apart, then the rope
 *  should land on every beat after them (beat 0, 1, 2, ...). Each beat gets one hop,
 *  LEAD seconds before it (plus the correction), from beat 0 on, if it is safe:
 *    - the first GRACE_BEATS: the turning wrist in view and moving up and down;
 *    - after that: the camera sees a steady rhythm (the follow mode's checks) at about
 *      the tempo, and the turner's last lowest point not far off the beat.
 *  The correction: each real lowest point the camera finds is compared with the nearest
 *  beat, and the hops follow the turner (smoothed, at most MAX_OFFSET of a turn); the
 *  beeps stay on the grid, for the turner to follow. */
export class Beat {
  constructor({ tempo = 0.9, lead = 0.45 } = {}) {
    this.tempo = tempo;  // turns a second: one beep per turn
    this.lead = lead;
    this.t0 = null;      // when the count-in started; null: not started
  }

  /** The tempo of the run going on (fixed at start(): a slider moved mid-run would stretch
   *  the beat grid under the turner), else the one set. */
  get runTempo() { return this.t0 === null ? this.tempo : this._runTempo; }
  get period() { return 1 / this.runTempo; }

  start(t0) {
    this._runTempo = this.tempo;
    Object.assign(this, { t0, firstBeat: t0 + COUNT_IN / this.tempo, offset: 0, hoppedBeat: -1, usedBottom: -Infinity, lastError: null });
  }

  stop() { this.t0 = null; }

  /** How far off the beat the rope may land: a quarter of a turn, but never more than
   *  MAX_OFFSET_S (a slow turn's quarter is far wider than a jump can take). */
  get maxOffset() { return Math.min(MAX_OFFSET * this.period, MAX_OFFSET_S); }

  /** When beat k is (k < 0: the count-in beeps, k = -COUNT_IN the first of them). */
  beatTime(k) { return this.firstBeat + k * this.period; }

  /** t: seconds; rope: the Rope following the wrist (its samples); st: its status this picture.
   *  Returns {hop, beat, nextBeatIn, countIn, offset, safe, why}. */
  update(t, rope, st) {
    const P = this.period;
    if (this.t0 === null) return { hop: false, safe: false, why: "Press J to start the count-in." };
    if (t < this.firstBeat - this.lead - P / 2) {  // still counting in
      const left = Math.min(COUNT_IN, Math.ceil((this.firstBeat - t) / P));  // 3 until the second beep, ...
      return { hop: false, safe: false, countIn: left, nextBeatIn: this.firstBeat - t, offset: 0, why: `Count-in: ${left}…` };
    }
    this._correct(rope);
    // the next beat whose (corrected) moment hasn't passed
    const k = Math.max(0, Math.ceil((t - this.firstBeat - this.offset) / P));
    const at = this.beatTime(k) + this.offset;
    const { safe, why } = this._safe(t, k, rope, st);
    let hop = false;
    if (at - t <= this.lead && k > this.hoppedBeat) {  // its hop time has come: one hop per beat
      this.hoppedBeat = k;
      hop = safe && at - t >= this.lead - LATE_S;  // too late (a slow picture): skip this beat
    }
    return { hop, safe, beat: k, nextBeatIn: at - t, countIn: 0, offset: this.offset, why: hop ? "Hop!" : why };
  }

  /** Follow the turner: compare the newest real lowest point with the nearest beat. */
  _correct(rope) {
    const s = rope.samples;
    if (s.length < 10) return;
    const bottoms = lowestPoints(resample(s, s[0].t, s.at(-1).t), s[0].t, this.period);
    const b = bottoms.at(-1);
    // each bottom once (its estimated time moves a little from picture to picture)
    if (b === undefined || b <= this.usedBottom + this.period / 2 || b < this.firstBeat - this.period / 2) return;
    this.usedBottom = b;
    // the beat this bottom belongs to, and how far it is from where the turner has been
    const k = Math.round((b - this.firstBeat - this.offset) / this.period);
    const error = b - (this.beatTime(k) + this.offset);
    this.lastError = error;
    const first = k <= GRACE_BEATS;  // the first bottoms: take up the turner's lead
    if (Math.abs(error) > (first ? FIRST_WINDOW * this.period : this.maxOffset)) return;  // off the beat: _safe says so
    const limit = MAX_FOLLOW * this.period;
    this.offset = Math.max(-limit, Math.min(limit, this.offset + (first ? FIRST_FOLLOW : FOLLOW) * error));
  }

  _safe(t, k, rope, st) {
    const s = rope.samples;
    if (!s.length || t - rope.lastSeen > LOST_S) return { safe: false, why: "Can't see the turning wrist: no hops." };
    if (k < GRACE_BEATS) {  // first beats: the wrist must be going up and down
      const recent = s.filter((p) => p.t >= t - Math.max(MOVING_S, this.period / 2)).map((p) => p.y);  // a slow rope: half a turn
      const moving = recent.length > 3 && Math.max(...recent) - Math.min(...recent) >= 2 * MIN_AMPLITUDE;
      return moving ? { safe: true, why: "On the beat." } : { safe: false, why: "Start turning: the rope lands on the high beeps." };
    }
    const steady = st.state === "turning" || /^Steady/.test(st.why);
    if (!steady) return { safe: false, why: `No hops: ${st.why}` };
    if (!st.hz || Math.abs(st.hz - this.runTempo) > TEMPO_TOLERANCE * this.runTempo)
      return { safe: false, why: `No hops: you're turning at ${st.hz ? st.hz.toFixed(2) : "?"} turns/s, the beeps are ${this.runTempo.toFixed(2)}.` };
    if (this.lastError !== null && Math.abs(this.lastError) > this.maxOffset)
      return { safe: false, why: "No hops: off the beat. Land the rope on the high beeps." };
    return { safe: true, why: "On the beat." };
  }
}

// ---------------------------------------------------------------- Timing: top
// No beeps and no rhythm to learn: Pupper hops when the wrist has just come over the top
// of its turn. The rope comes down to Pupper's feet about half a turn later, from the
// very first turn. A top is seen once the wrist has come down TOP_RISE of its recent
// range from its highest point (y grows downwards: the top is the smallest y), about
// 0.1 s after it. The hop then starts "Hop this early" (lead) before the bottom the top
// foretells: the top plus the turner's own top-to-bottom time, measured on the last
// turns (at first, half the last turn; on the very first top, at once). With the watch or
// phone, the top is where the upward acceleration is most negative (a circle's
// acceleration points at its centre), which is also the smallest y.
export const TOP_RISE = 0.08;  // of the recent range: how far down from its highest the wrist must come
// The limit: the hop can only start once the top is seen, so it is on time only while the
// top-to-bottom time is at least lead + about 0.1 s: half a turn of 0.65 s or more at the
// hop's 0.55 s lead, so 0.75 turns a second or slower. Faster, the hops come late.
export const TOP_RANGE_S = 1.5;  // the recent range is measured over this much of the past
export const TOP_MIN_GAP_S = 0.5;  // tops closer together than this are wobbles, not turns
export const TOP_MAX_TURN_S = 2.5;  // a "turn" longer than this isn't one: hop at once on that top
// A real top is the wrist's highest point, near the top of its recent range. The watch and
// phone also feel the hand being pushed along twice a turn, which makes shallow extra
// "tops" half a turn apart; so a top counts only within TOP_DEPTH of the range from the
// highest, and not sooner than TOP_SOONEST of the shortest of the last three turns after
// the previous top. (Of the last turn alone, one long turn, across a pause, made every real
// top after it look too soon: Pupper then hopped on every other turn until the next pause.)
export const TOP_DEPTH = 0.33;
// A lead longer than the top-to-bottom time (the hop needs more warning than half a turn):
// each top then plans the hop for the next turn's bottom, from the rhythm, while the last
// turns agree within TOP_STEADY of each other. TOP_LATE_S: how late a hop may still go.
export const TOP_STEADY = 1.25;
export const TOP_LATE_S = 0.03;
export const TOP_SEEN_S = 0.2;  // about how long after a top it is seen (the rise, and the phone's 80 ms batches)
export const TOP_SOONEST = 0.65;

export class TopTrigger {
  /** halfTurn: take the bottom as half a turn after the top (the middle of the last three
   *  turns), not the measured top-to-bottom time. For the watch and phone: their
   *  acceleration is lopsided in an uneven turn, so its lowest and highest points are not
   *  half a turn apart even when the hand's are. */
  /** fixedToBottom: take the bottom as this long after each top (s), whatever the turns
   *  measure: the hop then comes fixedToBottom - lead after its top, the same every turn.
   *  For the phone, whose turn estimates were erratic (0.7-2.2 s for 1 s turns). */
  /** minSwing: each top must come at least this far up from the bottom just before it
   *  (in y). The range over TOP_RANGE_S still holds a big turn a second later, so a small
   *  lift of the rope (back over Pupper after it caught) passed it; this doesn't. */
  constructor({ lead = 0.55, halfTurn = false, minRange = 2 * MIN_AMPLITUDE, fixedToBottom = null, minSwing = 0 } = {}) {
    this.fixedToBottom = fixedToBottom;
    this.minSwing = minSwing;
    this.lead = lead;  // s: from the hop command to the middle of Pupper's time in the air
    this.halfTurn = halfTurn;
    this.minRange = minRange;  // the wrist's up-and-down over TOP_RANGE_S must be at least this to count as turning
    this.begin();
  }

  begin() {
    Object.assign(this, {
      pts: [], seeking: "top", high: null, low: null, lastTop: null, turn: null, turns: [], topToBottom: null,
      hops: [], sent: [], lastBottomY: null, lastSeen: -Infinity, why: "Start turning: Pupper hops as your wrist comes over the top.",
    });
  }

  /** One wrist height: t in s, y in picture heights (larger is lower), or null if not seen. */
  update(t, y) {
    if (y === null || y === undefined) return;
    this.lastSeen = t;
    this.pts.push({ t, y });
    while (this.pts.length && this.pts[0].t <= t - TOP_RANGE_S) this.pts.shift();
    const ys = this.pts.map((p) => p.y), range = Math.max(...ys) - Math.min(...ys);
    if (this.pts.length < 5 || range < this.minRange) {
      this.high = this.low = null;
      this.turns = [];  // the turning stopped: start over (no old turn to compare with)
      this.hops = [];  // and no hops planned from the rhythm
      this.why = "Turn the rope: the wrist barely moves.";
      return;
    }
    const rise = TOP_RISE * range;
    if (this.seeking === "top") {
      if (!this.high || y < this.high.y) this.high = { t, y };
      if (y - this.high.y >= rise) {
        // a real turn: near the top of the recent range, and up enough from the bottom before it
        const deep = this.high.y <= Math.min(...ys) + TOP_DEPTH * range
          && (this.lastBottomY === null || this.lastBottomY - this.high.y >= this.minSwing);
        const soon = this.lastTop !== null && this.turns.length && this.high.t - this.lastTop < TOP_SOONEST * Math.min(...this.turns);
        if (deep && !soon) this._top(this.high.t, t, y);
        else this.high = { t, y };  // a shallow or early wobble: keep looking for the real top
      }
    } else {
      if (!this.low || y > this.low.y) this.low = { t, y };
      if (this.low.y - y >= rise) {  // a bottom: how long it took from the top, for the next turns
        const d = this.low.t - this.lastTop;
        if (this.turn === null || d < this.turn) this.topToBottom = this.topToBottom === null ? d : 0.5 * this.topToBottom + 0.5 * d;
        this.lastBottomY = this.low.y;
        this.seeking = "top";
        this.high = { t, y };
      }
    }
  }

  _top(top, t, y) {
    const turn = this.lastTop === null ? null : top - this.lastTop;
    this.seeking = "bottom";
    this.low = { t, y };
    if (turn !== null && turn < TOP_MIN_GAP_S) return;  // a wobble near the top, not a new turn
    this.lastTop = top;
    this.turn = turn !== null && turn <= TOP_MAX_TURN_S ? turn : null;
    if (this.turn !== null) this.turns = [...this.turns.slice(-2), this.turn];
    const period = this.turns.length ? [...this.turns].sort((a, b) => a - b)[this.turns.length >> 1] : null;
    // steady: the last turns agree within TOP_STEADY; then the rhythm can be trusted
    const steady = this.turns.length >= 2 && Math.max(...this.turns) <= TOP_STEADY * Math.min(...this.turns);
    // when the rope will be at the bottom: the turner's own top-to-bottom time (the camera);
    // half a steady turn, else fixedToBottom (the phone); with neither, half a turn
    const toBottom = this.halfTurn ? (steady ? period / 2 : (this.fixedToBottom ?? (period && period / 2)))
      : (this.topToBottom ?? (period && period / 2));
    if (toBottom === null) {
      this._plan(t, t + 0.3, period);
      this.why = "Over the top: hop now (first turn).";
      return;
    }
    // hop "lead" before this turn's bottom (unless a hop for it is planned or sent already,
    // from the rhythm a turn ago). A lead that the top-to-bottom time can't give, once the
    // top has been seen (TOP_SEEN_S), comes from the rhythm: plan the next turn's hop too.
    const at = top + toBottom - this.lead;
    const predict = steady && this.lead > toBottom - TOP_SEEN_S;
    this._plan(Math.max(t, at), top + toBottom, period);
    if (predict) this._plan(at + period, top + toBottom + period, period);
    this.why = predict ? `Turning steadily: each hop ${this.lead.toFixed(2)} s before the bottom, from your rhythm.`
      : `Over the top: hop ${(Math.max(t, at) - top).toFixed(2)} s after it${at >= t - TOP_LATE_S ? "" : " (as soon as seen: late)"}.`;
  }

  /** Plan a hop at `at` for the bottom at `bottom`, unless that bottom has one planned or
   *  sent already (one hop per bottom: a hop planned from the rhythm a turn ago, and this
   *  top's own late one, would be two for the same bottom). */
  _plan(at, bottom, period) {
    const same = (h) => Math.abs(h.bottom - bottom) < 0.6 * (period ?? 1);  // consecutive bottoms are a turn apart
    if (this.hops.some(same) || this.sent.some(same)) return;
    this.hops = [...this.hops, { at, bottom }].sort((a, b) => a.at - b.at);
  }

  /** Is it time to send a planned hop? (never with the wrist out of view) */
  poll(now) {
    if (!this.hops.length || now < this.hops[0].at) return false;
    this.sent = [...this.sent.slice(-2), this.hops[0]];
    this.hops = this.hops.slice(1);
    if (now - this.lastSeen > LOST_S) { this.why = "Can't see the turning wrist: no hop."; return false; }
    return true;
  }
}
