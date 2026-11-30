// Checks of "Timing: top" (TopTrigger in rope.js) with a made-up turning wrist: no camera, nothing moves.
//   ~/.local/node/bin/node robot/test_top.mjs
import assert from "node:assert/strict";
import { LOST_S, TopTrigger } from "./rope.js";

const FPS = 30, LEAD = 0.55, TAU = 2 * Math.PI;

/** A wrist going round at hz turns a second from `start`, at its lowest (largest y) at
 *  start + k / hz; `shape` > 0 makes it linger at the bottom and flick over the top. */
function wrist({ hz = 0.75, start = 1, amp = 0.12, noise = 0.003, shape = 0, stopAt = Infinity, lostFrom = Infinity, lostTo = -1 } = {}) {
  return (t) => {
    if (t >= lostFrom && t < lostTo) return null;
    if (t < start || t >= stopAt) return 0.6;
    const ph = TAU * hz * (t - start), warped = ph + shape * Math.sin(ph);  // 0 at a bottom
    return 0.45 + amp * Math.cos(warped) + noise * (Math.random() - 0.5);
  };
}

/** Run it; the hop times, and the real bottoms (largest y) after the first turn. */
function run(w, seconds, { hz = 0.75, start = 1 } = {}) {
  const top = new TopTrigger({ lead: LEAD }), hops = [];
  for (let i = 0; i < seconds * FPS; i++) {
    const t = i / FPS;
    top.update(t, w(t));
    if (top.poll(t)) hops.push(t);
  }
  const bottoms = [];
  for (let k = 1; start + k / hz < seconds; k++) bottoms.push(start + k / hz);
  return { hops, bottoms, top };
}

let n = 0;
function check(name, fn) { fn(); n++; console.log("ok  " + name); }

check("a hop for every turn, from the first, each about LEAD before the bottom", () => {
  const { hops, bottoms } = run(wrist(), 9);
  assert.ok(hops.length >= bottoms.length - 1, `${hops.length} hops for ${bottoms.length} bottoms`);
  assert.ok(hops[0] < 1 + 1 / 0.75, `first hop at ${hops[0].toFixed(2)} s: not before the first bottom`);
  for (const h of hops.slice(2)) {  // after two turns it knows the top-to-bottom time
    const b = bottoms.find((x) => x > h);
    if (b === undefined) continue;  // the run ended before that bottom
    // from the rhythm: a top read a frame off and the turn's estimate add up to about 0.1 s
    assert.ok(Math.abs(b - h - LEAD) <= 0.1, `hop ${(b - h).toFixed(3)} s before the bottom`);
  }
});

check("a turn that flicks over the top (top to bottom shorter than LEAD): still a hop each turn, as early as can be", () => {
  // the top comes less than LEAD before the bottom, so no hop that waits for the top can be
  // LEAD early: it should go as soon as the top is seen, well before the bottom
  const { hops, bottoms } = run(wrist({ shape: 0.5 }), 9);
  assert.ok(hops.length >= bottoms.length - 1, `${hops.length} hops for ${bottoms.length} bottoms`);
  for (const h of hops.slice(1)) {
    const b = bottoms.find((x) => x > h);
    if (b === undefined) continue;  // the run ended before that bottom
    assert.ok(b - h >= 0.3 && b - h <= LEAD + 0.12, `hop ${(b - h).toFixed(3)} s before the bottom`);
  }
});

check("one hop per turn, not more, with a noisy wrist", () => {
  const { hops, bottoms } = run(wrist({ noise: 0.012 }), 9);
  assert.ok(hops.length <= bottoms.length + 1, `${hops.length} hops for ${bottoms.length} turns`);
  for (let i = 1; i < hops.length; i++) assert.ok(hops[i] - hops[i - 1] > 0.6, `hops ${(hops[i] - hops[i - 1]).toFixed(2)} s apart`);
});

check("a pause of one turn, then turning again: back to one hop per turn (not every other)", () => {
  // still for one turn at 4.0-5.3 s (a turn spans the pause), then turning again in step
  const base = wrist(), w = (t) => (t >= 4.0 && t < 5.33 ? 0.45 + 0.12 * Math.cos(TAU * 0.75 * (4.0 - 1)) : base(t));
  const { hops } = run(w, 14);
  const late = hops.filter((h) => h > 7);
  for (let i = 1; i < late.length; i++) assert.ok(late[i] - late[i - 1] < 1.6, `hops ${(late[i] - late[i - 1]).toFixed(2)} s apart after the pause`);
  assert.ok(late.length >= 4, `${late.length} hops after 7 s (about 5 turns at 0.75 a second)`);
});

check("a lead longer than half a turn (0.8 s at a turn a second): from the rhythm, each hop 0.8 s before its bottom", () => {
  const hz = 1, w = wrist({ hz }), tr = new TopTrigger({ lead: 0.8, halfTurn: true, fixedToBottom: 0.55 }), hops = [];
  for (let i = 0; i < 12 * FPS; i++) { const t = i / FPS; tr.update(t, w(t)); if (tr.poll(t)) hops.push(t); }
  const bottoms = Array.from({ length: 12 }, (_, k) => 1 + (k + 1) / hz);
  const steadyHops = hops.filter((h) => h > 4.5);  // after a few turns: the rhythm is known
  assert.ok(steadyHops.length >= 6, `${steadyHops.length} hops after 4.5 s`);
  for (const h of steadyHops) {
    const b = bottoms.find((x) => x > h);
    if (b === undefined) continue;
    assert.ok(Math.abs(b - h - 0.8) <= 0.1, `hop ${(b - h).toFixed(3)} s before the bottom`);
  }
  for (let i = 1; i < hops.length; i++) assert.ok(hops[i] - hops[i - 1] > 0.6, `two hops ${(hops[i] - hops[i - 1]).toFixed(2)} s apart`);
});

check("a still wrist: no hops", () => {
  assert.equal(run(wrist({ start: Infinity }), 6).hops.length, 0);
});

check("the wrist out of view: no hops then", () => {
  const lostFrom = 4, lostTo = 6;
  const { hops } = run(wrist({ lostFrom, lostTo }), 9);
  assert.ok(hops.every((h) => h < lostFrom || h > lostTo + 0.1), `hops at ${hops.map((h) => h.toFixed(2))}`);
});

check("the rope stops: no more hops (but one planned from the rhythm may still go, within a turn)", () => {
  const { hops } = run(wrist({ stopAt: 5 }), 9);
  assert.ok(hops.filter((h) => h > 5.3).length <= 1 && hops.every((h) => h < 5 + 1 / 0.75), `hops at ${hops.map((h) => h.toFixed(2))}`);
});

console.log(`\n${n} checks passed`);
