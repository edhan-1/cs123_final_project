// Checks of the jump rope timing (rope.js) with made-up wrist circles: no camera, nothing moves.
//   ~/.local/node/bin/node robot/test_rope.mjs
import assert from "node:assert/strict";
import { MAX_HZ, MIN_HZ, Rope } from "./rope.js";

const FPS = 30;
const LEAD = 0.45;

/** A wrist going round: centre (0.6, 0.5), radius r, hz turns a second (positive: the
 *  angle grows, i.e. clockwise in the picture since y grows downwards), starting at angle a0. */
function wristAt(t, { hz = 1.0, r = 0.1, a0 = 0, noise = 0 } = {}) {
  const a = a0 + 2 * Math.PI * hz * t;
  const j = () => (Math.random() - 0.5) * 2 * noise;
  return { x: 0.6 + r * Math.cos(a) + j(), y: 0.5 + r * Math.sin(a) + j(), visibility: 0.9, angle: a };
}

/** Run a rope for `seconds`; returns the hop times and the last status. */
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

/** Times when the wrist is at angle `at` (mod 2 pi), for a constant-speed wrist. */
function crossings(hz, a0, at, until) {
  const out = [];
  const T = 1 / Math.abs(hz);
  let t = (((at - a0) / (2 * Math.PI * hz)) % T + T) % T;
  for (; t < until; t += T) out.push(t);
  return out;
}

let n = 0;
function check(name, fn) { fn(); n++; console.log("ok  " + name); }

check("waits until it has watched the wrist, and then a steady rhythm, before hopping", () => {
  const rope = new Rope({ lead: LEAD });
  const { hops, st } = run(rope, 0.5, (t) => wristAt(t));
  assert.equal(hops.length, 0);
  assert.equal(st.state, "waiting");
});

check("measures the rope's speed", () => {
  for (const hz of [0.6, 1.0, 1.4]) {
    const rope = new Rope({ lead: LEAD });
    const { st } = run(rope, 3, (t) => wristAt(t, { hz }));
    assert.equal(st.state, "turning");
    assert.ok(Math.abs(st.hz - hz) < 0.02 * hz, `${st.hz} vs ${hz}`);
  }
});

check("one hop per turn, LEAD seconds before the rope reaches the bottom", () => {
  const rope = new Rope({ lead: LEAD });
  const { hops } = run(rope, 10, (t) => wristAt(t, { hz: 1.0 }));
  const bottoms = crossings(1.0, 0, Math.PI / 2, 11);  // the bottom of the wrist's circle (default)
  assert.ok(hops.length >= 8 && hops.length <= 9, `${hops.length} hops in 10 s`);
  for (const h of hops) {
    const b = bottoms.find((x) => x > h);
    assert.ok(Math.abs(b - h - LEAD) <= 1.5 / FPS, `hop at ${h.toFixed(3)}: bottom ${(b - h).toFixed(3)} s later, wanted ${LEAD}`);
  }
  for (let i = 1; i < hops.length; i++) assert.ok(hops[i] - hops[i - 1] > 0.8, "never two hops in one turn");
});

check("works turning the other way", () => {
  const rope = new Rope({ lead: LEAD });
  const { hops } = run(rope, 8, (t) => wristAt(t, { hz: -0.8 }));
  const bottoms = crossings(-0.8, 0, Math.PI / 2, 9);
  assert.ok(hops.length >= 4, `${hops.length} hops`);  // after ~2 s of watching and 0.8 s of steady turning
  for (const h of hops) {
    const b = bottoms.find((x) => x > h);
    assert.ok(Math.abs(b - h - LEAD) <= 1.5 / FPS, `hop ${(b - h).toFixed(3)} s before the bottom`);
  }
});

check("calibration: B as the rope hits the floor moves the hops to that moment", () => {
  const rope = new Rope({ lead: LEAD });
  const ropeBottom = 0.3;  // here the rope hits the floor when the wrist is at angle 0.3, not the circle's bottom
  const marks = crossings(1.0, 0, ropeBottom, 6).filter((x) => x > 2);
  let i = 0, st;
  for (; i < 6 * FPS; i++) {
    const t = i / FPS;
    st = rope.update(t, { left: { x: 0.3, y: 0.6, visibility: 0.9 }, right: wristAt(t) });
    if (marks.length && t >= marks[0]) { rope.markBottom(); marks.shift(); }
  }
  assert.ok(rope.bottom !== null && Math.abs(rope.bottom - ropeBottom) < 0.25, `calibrated to ${rope.bottom}`);
  const { hops } = run(rope, 5, (t) => wristAt(t), { start: 6 });
  const bottoms = crossings(1.0, 0, rope.bottom, 12);
  for (const h of hops) {
    const b = bottoms.find((x) => x > h);
    assert.ok(Math.abs(b - h - LEAD) <= 1.5 / FPS);
  }
});

check("no hops when the wrist is lost; hops again once it's back and steady", () => {
  const rope = new Rope({ lead: LEAD });
  run(rope, 3, (t) => wristAt(t));
  const lost = run(rope, 1, () => null, { start: 3 });
  assert.equal(lost.hops.length, 0);
  assert.match(lost.st.why, /Can't see/);
  const back = run(rope, 4, (t) => wristAt(t), { start: 4 });
  assert.ok(back.hops.length >= 2);
});

check("no hops too slow or too fast", () => {
  for (const hz of [MIN_HZ - 0.15, MAX_HZ + 0.4]) {
    const rope = new Rope({ lead: LEAD });
    const { hops, st } = run(rope, 6, (t) => wristAt(t, { hz }));
    assert.equal(hops.length, 0, `${hz} turns/s`);
    assert.match(st.why, /Rope speed/);
  }
});

check("no hops when the circle is too small (a wrist just shaking)", () => {
  const rope = new Rope({ lead: LEAD });
  const { hops } = run(rope, 5, (t) => wristAt(t, { r: 0.02 }), { left: () => null });
  assert.equal(hops.length, 0);
});

check("no hops while the speed changes a lot (not steady)", () => {
  const rope = new Rope({ lead: LEAD });
  let a = 0, last = 0;
  const wobbly = (t) => {  // speed jumps between 0.6 and 1.3 turns/s every 0.7 s
    const hz = Math.floor(t / 0.7) % 2 ? 1.3 : 0.6;
    a += 2 * Math.PI * hz * (t - last); last = t;
    return { x: 0.6 + 0.1 * Math.cos(a), y: 0.5 + 0.1 * Math.sin(a), visibility: 0.9 };
  };
  const { hops } = run(rope, 6, wobbly);
  assert.ok(hops.length <= 1, `${hops.length} hops while unsteady`);
});

check("follows whichever arm turns the rope", () => {
  const rope = new Rope({ lead: LEAD });
  const { hops } = run(rope, 6, () => ({ x: 0.8, y: 0.6, visibility: 0.9 }), { left: (t) => wristAt(t) });
  assert.equal(rope.arm, "left");
  assert.ok(hops.length >= 3);
});

check("a wrist MediaPipe isn't sure of doesn't count", () => {
  const rope = new Rope({ lead: LEAD });
  const { hops, st } = run(rope, 4, (t) => ({ ...wristAt(t), visibility: 0.2 }), { left: () => null });
  assert.equal(hops.length, 0);
  assert.match(st.why, /Can't see/);
});

check("a little tracking noise still gives one hop per turn, on time", () => {
  const rope = new Rope({ lead: LEAD });
  const { hops } = run(rope, 10, (t) => wristAt(t, { noise: 0.005 }));
  const bottoms = crossings(1.0, 0, Math.PI / 2, 11);
  assert.ok(hops.length >= 7 && hops.length <= 9, `${hops.length} hops`);
  for (const h of hops) {
    const b = bottoms.find((x) => x > h);
    assert.ok(Math.abs(b - h - LEAD) <= 3 / FPS, `${(b - h).toFixed(3)} s before the bottom`);
  }
});

console.log(`\n${n} checks passed`);
