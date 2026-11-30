// Checks of beat mode (Beat in rope.js) with a made-up turner: no camera, nothing moves.
//   ~/.local/node/bin/node robot/test_beat.mjs
import assert from "node:assert/strict";
import { Beat, COUNT_IN, GRACE_BEATS, LATE_S, LOST_S, Rope } from "./rope.js";

const FPS = 30, LEAD = 0.45, TEMPO = 0.9, P = 1 / TEMPO, TAU = 2 * Math.PI;
const FIRST = COUNT_IN * P;  // the first beat the rope should land on (the count-in starts at 0)

/** A turner: the wrist held low and still until `startAt`, then up and down once per turn,
 *  at its lowest `lag` seconds after each beat (plus `jitter`), at `hz` turns a second. */
function turner({ startAt = 1.5, lag = 0, hz = TEMPO, amp = 0.15, jitter = 0, stopAt = Infinity, lostFrom = Infinity, lostTo = -1 } = {}) {
  const wobble = new Map();
  return (t) => {
    if (t >= lostFrom && t < lostTo) return null;
    let y;
    if (t < startAt || t >= stopAt) y = 0.6;  // held low, still
    else {
      const turn = Math.floor((t - (FIRST + lag)) * hz);
      if (!wobble.has(turn)) wobble.set(turn, (Math.random() - 0.5) * 2 * jitter);
      y = 0.45 + amp * Math.cos(TAU * hz * (t - FIRST - lag - wobble.get(turn)));
    }
    return { x: 0.95, y, visibility: 1 };
  };
}

/** Run beat mode for `seconds` (count-in starting at t = 0); hop times and the last result. */
function run(wrist, seconds, { tempo = TEMPO } = {}) {
  const rope = new Rope({ lead: LEAD }), beat = new Beat({ tempo, lead: LEAD });
  rope.begin();
  beat.start(0);
  const hops = [];
  let b;
  for (let i = 0; i < seconds * FPS; i++) {
    const t = i / FPS, w = wrist(t);
    const st = rope.update(t, { left: null, right: w });
    b = beat.update(t, rope, st);
    if (b.hop) hops.push({ t, beat: b.beat, offset: b.offset });
  }
  return { hops, last: b, beat };
}
const beatAt = (k) => FIRST + k * P;

let n = 0;
function check(name, fn) { fn(); n++; console.log("ok  " + name); }

check("no hops during the count-in", () => {
  const { hops } = run(turner(), FIRST - LEAD - 0.1);
  assert.equal(hops.length, 0);
});

check("the first hop comes before the first beat: no warm-up turns needed", () => {
  const { hops } = run(turner({ startAt: 1.5 }), FIRST + 1);
  assert.ok(hops.length >= 1, "a hop for beat 0");
  assert.equal(hops[0].beat, 0);
  assert.ok(Math.abs(beatAt(0) - hops[0].t - LEAD) <= 1 / FPS + 1e-9, `hop ${(beatAt(0) - hops[0].t).toFixed(3)} s before beat 0`);
});

check("one hop per beat, each LEAD before it, while the turner keeps the beat", () => {
  const { hops } = run(turner({ jitter: 0.02 }), FIRST + 7.5 * P);  // beat 8's hop would come 0.45 s before it
  assert.deepEqual(hops.map((h) => h.beat), [0, 1, 2, 3, 4, 5, 6, 7]);
  for (const h of hops) assert.ok(Math.abs(beatAt(h.beat) + h.offset - h.t - LEAD) <= 1 / FPS + 1e-9);
});

check("a turner 0.3 s ahead of the beeps (as ours was) is followed: hops LEAD before the real bottom", () => {
  const lag = -0.3;
  const { hops } = run(turner({ lag, jitter: 0.03 }), FIRST + 10 * P);
  assert.ok(hops.length >= 8, `${hops.length} hops: ${hops.map((h) => h.beat)}`);
  for (const h of hops.filter((h) => h.beat >= 4)) {
    const realBottom = beatAt(h.beat) + lag;
    assert.ok(Math.abs(realBottom - h.t - LEAD) <= 0.08, `beat ${h.beat}: hop ${(realBottom - h.t).toFixed(3)} s before the real bottom`);
  }
});

check("a turner 0.07 s behind the beeps is followed within a few beats", () => {
  const lag = 0.07;
  const { hops } = run(turner({ lag }), FIRST + 9 * P);
  assert.ok(hops.length >= 8, `${hops.length} hops`);
  for (const h of hops.filter((h) => h.beat >= 4)) {
    const realBottom = beatAt(h.beat) + lag;
    // within a camera frame (a hop fires on the first picture inside the lead) and a little
    assert.ok(Math.abs(realBottom - h.t - LEAD) <= 1 / FPS + 0.01, `beat ${h.beat}: hop ${(realBottom - h.t).toFixed(3)} s before the real bottom`);
  }
});

check("no hops on beats while the turning wrist is out of view; back again once it returns", () => {
  const lostFrom = beatAt(3) - LEAD - LOST_S - 0.1, lostTo = beatAt(5) + 0.1;  // lost (LOST_S) before beat 3's hop moment
  const { hops } = run(turner({ lostFrom, lostTo }), FIRST + 10 * P);
  const beats = hops.map((h) => h.beat);
  assert.ok(!beats.includes(3) && !beats.includes(4), `hopped on beats ${beats}`);
  assert.ok(beats.some((k) => k >= 7), `no hops after the wrist came back: ${beats}`);
});

check("the rope stops turning: no more hops", () => {
  const stopAt = beatAt(4);
  const { hops } = run(turner({ stopAt }), FIRST + 9 * P);
  assert.ok(hops.every((h) => h.t < stopAt + P), `hops after the rope stopped: ${hops.map((h) => h.beat)}`);
});

check("the turner never starts: no hops (not even on the first beats)", () => {
  const { hops, last } = run(turner({ startAt: Infinity }), FIRST + 4 * P);
  assert.equal(hops.length, 0);
  assert.match(last.why, /Start turning|No hops/);
});

check("turning at a very different speed from the beeps: no hops after the first beats", () => {
  const { hops } = run(turner({ hz: 0.6 }), FIRST + 8 * P);
  assert.ok(hops.every((h) => h.beat < GRACE_BEATS), `hops on beats ${hops.map((h) => h.beat)}`);
});

check("half a turn off the beat: no hops after the first beats", () => {
  const { hops } = run(turner({ lag: P / 2 }), FIRST + 8 * P);
  assert.ok(hops.every((h) => h.beat < GRACE_BEATS + 1), `hops on beats ${hops.map((h) => h.beat)}`);
});

check("a slow picture never makes a hop later than LATE_S", () => {
  const rope = new Rope({ lead: LEAD }), beat = new Beat({ tempo: TEMPO, lead: LEAD });
  rope.begin(); beat.start(0);
  const wrist = turner();
  for (let t = 0; t < FIRST + 4 * P; t += t > beatAt(2) - LEAD - 0.2 && t < beatAt(2) ? 0.15 : 1 / FPS) {  // 150 ms frames near beat 2
    const b = beat.update(t, rope, rope.update(t, { left: null, right: wrist(t) }));
    if (b.hop) assert.ok(beatAt(b.beat) + b.offset - t >= LEAD - LATE_S - 1e-9, `beat ${b.beat}: hop ${(beatAt(b.beat) - t).toFixed(3)} s before`);
  }
});

check("the jump: a slow swing (0.38 a second) gets one jump per beat, and none once it stops", () => {
  const tempo = 0.38, lead = 0.40, period = 1 / tempo, first = COUNT_IN * period, stopAt = first + 8 * period;
  const rope = new Rope({ lead }), beat = new Beat({ tempo, lead });
  rope.setSlowest(0.7 * tempo);  // as rope_cam.js does on J
  rope.begin(); beat.start(0);
  const jumps = [];
  for (let i = 0; i < (first + 11 * period) * FPS; i++) {
    const t = i / FPS;
    const y = t < 3 || t >= stopAt ? 0.6 : 0.45 + 0.15 * Math.cos(TAU * tempo * (t - first));  // lowest on the beats
    const b = beat.update(t, rope, rope.update(t, { left: null, right: { x: 0.9, y, visibility: 1 } }));
    if (b.hop) jumps.push(b.beat);
  }
  assert.deepEqual(jumps.filter((k) => k < 8), [0, 1, 2, 3, 4, 5, 6, 7], `jumped on beats ${jumps}`);
  assert.ok(jumps.every((k) => k <= 8), `jumps after the swing stopped: ${jumps}`);
  // a quick jump keeps Pupper busy about 2.2 s (with turning back): the beat must leave room for the next
  assert.ok(period > 2.2 + 0.3);
});

check("a slow beat doesn't change the usual rope: follow timing still wants 0.5 turns/s or more", () => {
  const rope = new Rope();
  rope.setSlowest(0.2); rope.setSlowest(Infinity);
  assert.equal(rope.minHz, 0.5);
  assert.equal(rope.windowS, 3.0);
});

check("the Apple Watch: noisy upward acceleration at 50 a second gets a hop for every beat", () => {
  // as rope_cam.js feeds it: y = 0.5 + 0.25 * up, up in g, strongest at the bottom of each turn
  const rope = new Rope({ lead: LEAD }), beat = new Beat({ tempo: TEMPO, lead: LEAD });
  rope.begin(); beat.start(0);
  const hops = [];
  let fed = 0;
  for (let i = 0; i < (FIRST + 7.5 * P) * 60; i++) {  // the page's pictures, 60 a second
    const t = i / 60;
    for (; fed / 50 <= t - 0.12; fed++) {  // samples arrive about 0.12 s late, in their own times
      const ts = fed / 50;
      const up = ts < 1.5 ? 0.02 * (Math.random() - 0.5) : 0.3 * Math.cos(TAU * TEMPO * (ts - FIRST)) + 0.08 * (Math.random() - 0.5);
      rope.update(ts, { left: null, right: { x: 0.5, y: 0.5 + 0.25 * up, visibility: 1 } });
    }
    const b = beat.update(t, rope, rope.status);
    if (b.hop) hops.push(b.beat);
  }
  assert.deepEqual(hops, [0, 1, 2, 3, 4, 5, 6, 7], `hopped on beats ${hops}`);
});

console.log(`\n${n} checks passed`);
