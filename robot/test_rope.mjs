// Checks of the jump rope timing (rope.js) with made-up wrist motions: no camera, nothing moves.
//   ~/.local/node/bin/node robot/test_rope.mjs
// (robot/rope_replay.mjs checks it against real recordings.)
import assert from "node:assert/strict";
import { LATE_S, MAX_HZ, MIN_HZ, Rope } from "./rope.js";

const FPS = 30;
const LEAD = 0.45;
const TAU = 2 * Math.PI;

/** A wrist going round a circle: centre (0.6, 0.5), radius r, hz turns a second (either
 *  sign), starting at angle a0. Its lowest point (largest y) is at angle pi/2. */
function circle(t, { hz = 1.0, r = 0.1, a0 = 0, noise = 0 } = {}) {
  const a = a0 + TAU * hz * t, j = () => (Math.random() - 0.5) * 2 * noise;
  return { x: 0.6 + r * Math.cos(a) + j(), y: 0.5 + r * Math.sin(a) + j(), visibility: 0.9 };
}
/** Times when such a wrist is at its lowest. */
function circleBottoms(hz, a0, until) {
  const T = 1 / Math.abs(hz), out = [];
  for (let t = (((Math.PI / 2 - a0) / (TAU * hz)) % T + T) % T; t < until; t += T) out.push(t);
  return out;
}

/** Up and down along a line, seen edge-on (like the first real recording): x follows y a
 *  little. The motion lingers at the bottom and flicks over the top when `uneven`. */
function updown(t, { hz = 0.9, amp = 0.16, uneven = false } = {}) {
  const ph = (hz * t) % 1;  // 0..1 through a turn; the lowest point at ph = 0
  // even: a cosine; uneven: a flatter bottom and a sharper top (the phase warped)
  const warped = uneven ? ph + 0.12 * Math.sin(TAU * ph) : ph;
  const y = 0.45 + amp * Math.cos(TAU * warped);
  return { x: 0.95 + 0.4 * (y - 0.45), y, visibility: 1 };
}

/** Run a rope for `seconds` from `start`; returns the hop times and the last status. */
function run(rope, seconds, wrist, { left = () => ({ x: 0.3, y: 0.6, visibility: 0.9 }), start = 0 } = {}) {
  const hops = [];
  let st;
  for (let i = 0; i < seconds * FPS; i++) {
    const t = start + i / FPS;
    st = rope.update(t, { left: left(t), right: wrist(t) });
    if (st.hop) hops.push(t);
  }
  return { hops, st };
}

/** The real lowest points of a sampled motion: where its y peaks. */
function sampledBottoms(wrist, from, until) {
  const ts = [], ys = [];
  for (let t = from; t < until; t += 1 / 600) { ts.push(t); ys.push(wrist(t).y); }
  const out = [];
  for (let i = 1; i < ys.length - 1; i++) if (ys[i] >= ys[i - 1] && ys[i] > ys[i + 1]) out.push(ts[i]);
  return out;
}

/** Each hop must come LEAD before the next lowest point: within 1.5 frames (more with
 *  `slack`), except the first, which may be up to LATE_S late (the steady wait can end
 *  just after its moment). */
function assertOnTime(hops, bottoms, what = "", slack = 1.5) {
  hops.forEach((h, i) => {
    const b = bottoms.find((x) => x > h);
    assert.ok(b !== undefined, `${what} hop ${i + 1} at ${h.toFixed(2)} s: no lowest point after it`);
    const late = LEAD - (b - h);
    const ok = i === 0 ? late <= LATE_S + 1 / FPS && late >= -slack / FPS : Math.abs(late) <= slack / FPS;
    assert.ok(ok, `${what} hop ${i + 1}: ${(b - h).toFixed(3)} s before the lowest point, wanted ${LEAD}`);
  });
}

let n = 0;
function check(name, fn) { fn(); n++; console.log("ok  " + name); }

check("waits until it has watched the wrist, and then a steady rhythm, before hopping", () => {
  const { hops, st } = run(new Rope({ lead: LEAD }), 1.0, (t) => circle(t));
  assert.equal(hops.length, 0);
  assert.equal(st.state, "waiting");
});

check("measures the rope's speed", () => {
  for (const hz of [0.6, 1.0, 1.4]) {
    const { st } = run(new Rope({ lead: LEAD }), 4, (t) => circle(t, { hz }));
    assert.equal(st.state, "turning", `${hz} turns/s: ${st.why}`);
    assert.ok(Math.abs(st.hz - hz) < 0.02 * hz, `${st.hz} vs ${hz}`);
  }
});

check("one hop per turn, LEAD seconds before the wrist is at its lowest (a circle)", () => {
  const { hops } = run(new Rope({ lead: LEAD }), 10, (t) => circle(t, { hz: 1.0 }));
  assert.ok(hops.length >= 7 && hops.length <= 9, `${hops.length} hops in 10 s`);
  assertOnTime(hops, circleBottoms(1.0, 0, 11));
  for (let i = 1; i < hops.length; i++) assert.ok(hops[i] - hops[i - 1] > 0.8, "never two hops in one turn");
});

check("turning the other way, and from any starting point", () => {
  for (const [hz, a0] of [[-0.8, 0], [1.0, 2.5], [-1.2, 4.0]]) {
    const { hops } = run(new Rope({ lead: LEAD }), 8, (t) => circle(t, { hz, a0 }));
    assert.ok(hops.length >= 4, `${hz} turns/s from ${a0}: ${hops.length} hops`);
    assertOnTime(hops, circleBottoms(hz, a0, 9), `${hz} turns/s from ${a0}:`);
  }
});

check("seen edge-on: up and down along a line (the first real recording)", () => {
  const w = (t) => updown(t, { hz: 0.9 });
  const { hops, st } = run(new Rope({ lead: LEAD }), 10, w, { left: () => null });
  assert.ok(Math.abs(st.hz - 0.9) < 0.03, `${st.hz} turns/s`);
  assert.ok(hops.length >= 6, `${hops.length} hops`);
  assertOnTime(hops, sampledBottoms(w, 0, 11), "edge-on:");
});

check("lingering at the bottom and flicking over the top: hops still land on the real lowest point", () => {
  const w = (t) => updown(t, { hz: 0.9, uneven: true });
  const { hops } = run(new Rope({ lead: LEAD }), 10, w, { left: () => null });
  assert.ok(hops.length >= 6, `${hops.length} hops`);
  assertOnTime(hops, sampledBottoms(w, 0, 11), "uneven:", 2.5);
});

check("Go forgets everything before it (getting into position)", () => {
  const rope = new Rope({ lead: LEAD });
  run(rope, 3, (t) => ({ x: 0.3 + 0.2 * Math.sin(3 * t), y: 0.7 - 0.1 * t, visibility: 0.9 }));  // wandering about
  rope.begin();
  const w = (t) => circle(t - 3);
  const early = run(rope, 1.0, w, { start: 3 });
  assert.equal(early.hops.length, 0, "no hops straight after Go: it watches the new motion first");
  const later = run(rope, 6, w, { start: 4 });
  assert.ok(later.hops.length >= 4);
  assertOnTime(later.hops, circleBottoms(1.0, 0, 8).map((b) => b + 3));
});

check("ready for a live demo: the first hop comes by the fourth turn after Go", () => {
  // about 1.8 s to measure the wave, 0.5 s of steady turning, then the next lowest point
  for (const a0 of [0, 2, 4]) {
    const rope = new Rope({ lead: LEAD });
    rope.begin();
    const { hops } = run(rope, 5, (t) => circle(t, { hz: 1.0, a0 }));
    assert.ok(hops.length && hops[0] <= 4.0, `first hop at ${hops[0]?.toFixed(2)} s after Go`);
  }
});

check("no hops when the wrist is lost; hops again once it's back and steady", () => {
  const rope = new Rope({ lead: LEAD });
  run(rope, 3, (t) => circle(t));
  const lost = run(rope, 1, () => null, { start: 3 });
  assert.equal(lost.hops.length, 0);
  assert.match(lost.st.why, /Can't see/);
  const back = run(rope, 5, (t) => circle(t), { start: 4 });
  assert.ok(back.hops.length >= 2);
});

check("no hops too slow or too fast (not mistaken for half or double the speed)", () => {
  for (const hz of [MIN_HZ - 0.2, MAX_HZ + 0.4]) {
    const { hops, st } = run(new Rope({ lead: LEAD }), 8, (t) => circle(t, { hz }));
    assert.equal(hops.length, 0, `${hz} turns/s: ${hops.length} hops (${st.why})`);
    assert.match(st.why, /Rope speed/);
  }
});

check("no hops when the wrist barely moves up and down", () => {
  const { hops, st } = run(new Rope({ lead: LEAD }), 6, (t) => circle(t, { r: 0.015 }), { left: () => null });
  assert.equal(hops.length, 0);
  assert.match(st.why, /barely moves/);
});

check("no hops while the speed changes a lot (not steady)", () => {
  let a = 0, last = 0;
  const wobbly = (t) => {  // speed jumps between 0.6 and 1.3 turns/s every 0.7 s
    const hz = Math.floor(t / 0.7) % 2 ? 1.3 : 0.6;
    a += TAU * hz * (t - last); last = t;
    return { x: 0.6 + 0.1 * Math.cos(a), y: 0.5 + 0.1 * Math.sin(a), visibility: 0.9 };
  };
  const { hops } = run(new Rope({ lead: LEAD }), 8, wobbly);
  assert.ok(hops.length <= 1, `${hops.length} hops while unsteady`);
});

check("follows whichever arm turns the rope", () => {
  const rope = new Rope({ lead: LEAD });
  const { hops } = run(rope, 6, () => ({ x: 0.8, y: 0.6, visibility: 0.9 }), { left: (t) => circle(t) });
  assert.equal(rope.arm, "left");
  assert.ok(hops.length >= 3);
});

check("a wrist MediaPipe isn't sure of doesn't count", () => {
  const { hops, st } = run(new Rope({ lead: LEAD }), 4, (t) => ({ ...circle(t), visibility: 0.2 }), { left: () => null });
  assert.equal(hops.length, 0);
  assert.match(st.why, /Can't see/);
});

check("a little tracking noise still gives one hop per turn, on time", () => {
  const { hops } = run(new Rope({ lead: LEAD }), 10, (t) => circle(t, { noise: 0.005 }));
  assert.ok(hops.length >= 6 && hops.length <= 9, `${hops.length} hops`);
  assertOnTime(hops, circleBottoms(1.0, 0, 11), "noisy:", 3);
});

console.log(`\n${n} checks passed`);
