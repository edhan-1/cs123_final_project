// Checks of the blue tape finder (tape.js) with made-up pictures: no camera, nothing moves.
//   ~/.local/node/bin/node robot/test_tape.mjs
import assert from "node:assert/strict";
import { STATIC_S, TapeTracker, WIDTH, findBlobs, findTape, hsv, isTapeColour } from "./tape.js";

const W = WIDTH, H = (WIDTH * 3) / 4;  // 320 x 240, as the page looks

/** A picture filled with one colour, with rectangles painted on: [x0, y0, x1, y1, [r, g, b]]. */
function picture(background, rects = []) {
  const d = new Uint8ClampedArray(W * H * 4);
  for (let i = 0; i < W * H; i++) d.set([...background, 255], 4 * i);
  for (const [x0, y0, x1, y1, c] of rects)
    for (let y = Math.max(0, y0); y < Math.min(H, y1); y++)
      for (let x = Math.max(0, x0); x < Math.min(W, x1); x++) d.set([...c, 255], 4 * (y * W + x));
  return d;
}
const GREY = [128, 128, 128];
const TAPE = [60, 120, 230];        // painter's tape blue
const LIGHT_TAPE = [110, 170, 235]; // a paler blue tape
const TEAL = [20, 110, 120];        // the room's wall stripe (hue ~185)
const TEAL_EDGE = [40, 140, 170];   // its bluer edge (hue ~197)
const NAVY_SHADOW = [10, 10, 30];   // too dark to tell
const tapeAt = (cx, cy, c = TAPE) => [cx - 3, cy - 4, cx + 3, cy + 4, c];  // a 6 x 8 strip

let n = 0;
function check(name, fn) { fn(); n++; console.log("ok  " + name); }

check("tape blues count as tape; teal (and its edges), grey, skin and near-black don't", () => {
  assert.ok(isTapeColour(...TAPE) && isTapeColour(...LIGHT_TAPE));
  for (const c of [TEAL, TEAL_EDGE, GREY, NAVY_SHADOW, [220, 170, 140]])
    assert.ok(!isTapeColour(...c), `${c} (hue ${hsv(...c).h.toFixed(0)}) taken for tape`);
});

check("finds a strip of tape, at its centre", () => {
  const t = findTape(picture(GREY, [tapeAt(200, 90)]), W, H);
  assert.ok(t, "found");
  assert.ok(Math.abs(t.x - 200 / W) < 0.01 && Math.abs(t.y - 90 / H) < 0.01, `${t.x}, ${t.y}`);
});

check("nothing blue: no tape", () => {
  assert.equal(findTape(picture(GREY, [[10, 10, 30, 30, [200, 50, 50]]]), W, H), null);
});

check("the teal wall stripe is ignored, the tape is found", () => {
  const t = findTape(picture(GREY, [[0, 40, W, 90, TEAL], [0, 90, W, 94, TEAL_EDGE], tapeAt(120, 160)]), W, H);
  assert.ok(t && Math.abs(t.x - 120 / W) < 0.01 && Math.abs(t.y - 160 / H) < 0.01);
});

check("a big blue thing (a wall, a chair) is too big to be tape; specks are too small", () => {
  assert.equal(findTape(picture(GREY, [[0, 0, W, 80, TAPE]]), W, H), null);
  assert.equal(findTape(picture(GREY, [[50, 50, 52, 52, TAPE], [90, 20, 91, 22, TAPE]]), W, H), null);
});

check("quick enough for every frame (320 x 240)", () => {
  const pic = picture(GREY, [[0, 40, W, 90, TEAL], tapeAt(120, 160)]);
  const t0 = performance.now();
  for (let i = 0; i < 50; i++) findBlobs(pic, W, H);
  const ms = (performance.now() - t0) / 50;
  assert.ok(ms < 15, `${ms.toFixed(1)} ms a frame`);
  console.log(`    (${ms.toFixed(2)} ms a frame on this Pi; a laptop is faster)`);
});

// The tracker: the tape going round a circle, sometimes with a blue room object about.
const FPS = 30;
function circle(t, { cx = 160, cy = 130, r = 40, hz = 1 } = {}) {
  const a = Math.PI / 2 + 2 * Math.PI * hz * t;
  return [Math.round(cx + r * Math.cos(a)), Math.round(cy + r * Math.sin(a))];
}
const near = (tape, [px, py]) => tape && Math.abs(tape.x * W - px) < 3 && Math.abs(tape.y * H - py) < 3;

check("follows the tape round its circle, past a bigger blue room object", () => {
  // the first pick may be the bigger object (nothing tells them apart yet); once the
  // object has stood still for STATIC_S, the tracker moves to the tape going round
  const tr = new TapeTracker();
  const object = [270, 60, 282, 72, TAPE];  // a bigger blue thing on a shelf
  let onTape = 0, frames = 0;
  for (let i = 0; i < (STATIC_S + 3) * FPS; i++) {
    const t = i / FPS, [x, y] = circle(t);
    const tape = tr.update(t, findBlobs(picture(GREY, [object, tapeAt(x, y)]), W, H));
    if (t > STATIC_S + 0.5) { frames++; if (near(tape, [x, y])) onTape++; }
  }
  assert.ok(onTape / frames >= 0.95, `on the tape in ${onTape} of ${frames} frames`);
});

check("once following the tape, a room object never steals it", () => {
  const tr = new TapeTracker();
  let lost = 0;
  for (let i = 0; i < 4 * FPS; i++) {
    const t = i / FPS, [x, y] = circle(t);
    const rects = i < FPS ? [tapeAt(x, y)] : [[270, 60, 282, 72, TAPE], tapeAt(x, y)];  // the object appears after 1 s
    const tape = tr.update(t, findBlobs(picture(GREY, rects), W, H));
    if (!near(tape, [x, y])) lost++;
  }
  assert.equal(lost, 0, `off the tape in ${lost} frames`);
});

check("finding it again: a room object that has sat still (even flickering) isn't taken for the tape", () => {
  const tr = new TapeTracker();
  const object = [270, 60, 282, 72, TAPE];
  let t = 0;
  for (; t < STATIC_S + 1; t += 1 / FPS) {  // only the object, flickering: seen 2 frames in 3
    const show = Math.round(t * FPS) % 3 !== 0;
    tr.update(t, findBlobs(picture(GREY, show ? [object] : []), W, H));
  }
  const tape = tr.update(t, findBlobs(picture(GREY, [object, tapeAt(100, 180)]), W, H));
  assert.ok(near(tape, [100, 180]), `took ${tape && [tape.x * W, tape.y * H]}`);
});

check("only room objects in view: no tape", () => {
  const tr = new TapeTracker();
  let tape;
  for (let t = 0; t < STATIC_S + 2; t += 1 / FPS) tape = tr.update(t, findBlobs(picture(GREY, [[270, 60, 282, 72, TAPE]]), W, H));
  assert.equal(tape, null);
});

check("keeps the tape while the wrist rests (the countdown), then as it turns", () => {
  const tr = new TapeTracker();
  let off = 0;
  for (let i = 0; i < 6 * FPS; i++) {
    const t = i / FPS;
    const [x, y] = t < 3 ? [160, 170] : circle(t - 3);  // resting at the bottom for 3 s, then turning
    const tape = tr.update(t, findBlobs(picture(GREY, [tapeAt(x, y)]), W, H));
    if (!near(tape, [x, y])) off++;
  }
  assert.equal(off, 0, `off the tape in ${off} frames`);
});

console.log(`\n${n} checks passed`);
