// Checks of the hand gestures (gestures.js) with made-up hands: no camera, nothing moves.
//   ~/.local/node/bin/node robot/test_gestures.mjs
import assert from "node:assert/strict";
import { Gestures, HOLD_MS, gestureNow, isFist, isOpen, measure, startPose } from "./gestures.js";

/** A made-up MediaPipe hand: 21 points, palm near (x, y), wrist-to-middle-knuckle = size. */
function hand(x, y, { size = 0.1, fist = false } = {}) {
  const p = Array.from({ length: 21 }, () => ({ x, y }));
  p[0] = { x, y: y + 0.5 * size };                                     // wrist
  [5, 9, 13, 17].forEach((i, k) => (p[i] = { x: x + (k - 1.5) * 0.2 * size, y: y - 0.5 * size }));  // knuckles
  [6, 10, 14, 18].forEach((i, k) => (p[i] = { x: x + (k - 1.5) * 0.2 * size, y: y - 0.9 * size }));  // middle joints
  [8, 12, 16, 20].forEach((i, k) => (p[i] = { x: x + (k - 1.5) * 0.2 * size, y: fist ? y - 0.1 * size : y - 1.3 * size }));
  return p;
}
/** Two open hands 0.4 apart, turned `deg` clockwise as the person sees them. The camera's
 *  picture is not mirrored, so the person's right hand is on the picture's LEFT (small x). */
function turned(deg, spread = 0.4) {
  const r = spread / 2, a = (deg * Math.PI) / 180;
  const right = { x: 0.5 - r * Math.cos(a), y: 0.4 + r * Math.sin(a) };  // clockwise: the right hand goes down
  const left = { x: 0.5 + r * Math.cos(a), y: 0.4 - r * Math.sin(a) };
  return [hand(left.x, left.y), hand(right.x, right.y)];
}
const pair = (spread, { y = 0.4, fist = false, size = 0.1 } = {}) =>
  [hand(0.5 - spread / 2, y, { size, fist }), hand(0.5 + spread / 2, y, { size })];

let n = 0;
function check(name, fn) { fn(); n++; console.log("ok  " + name); }

check("open hands and fists are told apart", () => {
  assert.ok(isOpen(hand(0.5, 0.5)));
  assert.ok(isFist(hand(0.5, 0.5, { fist: true })));
});

check("the start pose needs two open hands, apart", () => {
  assert.equal(startPose([hand(0.3, 0.4)]).ok, false);
  assert.match(startPose(pair(0.4, { fist: true })).why, /Open both hands/);
  assert.match(startPose(pair(0.1)).why, /further apart/);
  const pose = startPose(pair(0.4));
  assert.ok(pose.ok);
  assert.ok(Math.abs(pose.start.spread - 4) < 0.05);  // 0.4 apart, hands about 0.1: about 4 hand sizes
});

check("the gesture in one picture", () => {
  const { start } = startPose(pair(0.4));
  assert.equal(gestureNow(pair(0.4), start), "neutral");
  assert.equal(gestureNow(pair(0.2), start), "together");
  assert.equal(gestureNow(pair(0.6), start), "apart");
  assert.equal(gestureNow(pair(0.4, { y: 0.7 }), start), "down");
  assert.equal(gestureNow(pair(0.4, { fist: true }), start), "fist");
  assert.equal(gestureNow([hand(0.3, 0.4)], start), "lost");
});

check("the same gesture farther from the camera (smaller hands) still reads the same", () => {
  const { start } = startPose(pair(0.4));
  assert.equal(gestureNow(pair(0.2, { size: 0.05 }), start), "neutral");   // half the size, half the gap
  assert.equal(gestureNow(pair(0.1, { size: 0.05 }), start), "together");
});

check("there is a gap between entering and leaving together, so it doesn't flicker", () => {
  const { start } = startPose(pair(0.4));
  assert.equal(gestureNow(pair(0.28), start, "neutral"), "neutral");     // 0.70 of the start: not yet
  assert.equal(gestureNow(pair(0.28), start, "together"), "together");   // ... but stays together
});

check("walking must last HOLD_MS; standing still counts at once", () => {
  const g = new Gestures(startPose(pair(0.4)).start);
  assert.equal(g.update(pair(0.4), 0).hold, "none");
  assert.equal(g.update(pair(0.2), 100).hold, "none");                  // together, but only just
  assert.equal(g.update(pair(0.2), 100 + HOLD_MS - 1).hold, "none");
  assert.equal(g.update(pair(0.2), 100 + HOLD_MS).hold, "up");          // held long enough: walk forward
  assert.equal(g.update(pair(0.4), 500).hold, "none");                  // back to the start: at once
});

check("together straight to apart stands still while apart waits", () => {
  const g = new Gestures(startPose(pair(0.4)).start);
  g.update(pair(0.2), 0); assert.equal(g.update(pair(0.2), HOLD_MS).hold, "up");
  assert.equal(g.update(pair(0.6), 400).hold, "none");                  // not still walking forward
  assert.equal(g.update(pair(0.6), 400 + HOLD_MS).hold, "down");
});

check("a fist jumps once, after HOLD_MS, standing still meanwhile", () => {
  const g = new Gestures(startPose(pair(0.4)).start);
  g.update(pair(0.2), 0); g.update(pair(0.2), HOLD_MS);                 // walking towards each other
  const early = g.update(pair(0.4, { fist: true }), 400);
  assert.deepEqual([early.hold, early.jump], ["none", false]);           // stops walking, doesn't jump yet
  const jumped = g.update(pair(0.4, { fist: true }), 400 + HOLD_MS);
  assert.deepEqual([jumped.gesture, jumped.hold, jumped.jump], ["fist", "none", true]);
  assert.equal(g.update(pair(0.4, { fist: true }), 800).jump, false);    // only once per fist
  g.update(pair(0.4), 900);                                              // open the hand ...
  g.update(pair(0.4, { fist: true }), 1000);
  assert.equal(g.update(pair(0.4, { fist: true }), 1000 + HOLD_MS).jump, true);  // ... and a new fist jumps again
});

check("a quick fist doesn't jump", () => {
  const g = new Gestures(startPose(pair(0.4)).start);
  g.update(pair(0.4, { fist: true }), 0);
  assert.equal(g.update(pair(0.4, { fist: true }), HOLD_MS - 50).jump, false);
  assert.equal(g.update(pair(0.4), HOLD_MS).jump, false);                // opened before HOLD_MS
  assert.equal(g.update(pair(0.4), 2 * HOLD_MS).jump, false);
});

check("hands dropped with a fist stand still, never jump", () => {
  const { start } = startPose(pair(0.4));
  assert.equal(gestureNow(pair(0.4, { y: 0.7, fist: true }), start), "down");
  const g = new Gestures(start);
  g.update(pair(0.4, { y: 0.7, fist: true }), 0);
  assert.equal(g.update(pair(0.4, { y: 0.7, fist: true }), HOLD_MS).jump, false);
});

check("hands down or lost stand still at once", () => {
  const g = new Gestures(startPose(pair(0.4)).start);
  g.update(pair(0.2), 500); g.update(pair(0.2), 500 + HOLD_MS);
  assert.equal(g.update(pair(0.2, { y: 0.7 }), 900).hold, "none");      // hands down
  g.update(pair(0.2), 1000); g.update(pair(0.2), 1000 + HOLD_MS);
  assert.equal(g.update([hand(0.3, 0.4)], 1400).hold, "none");          // one hand left the picture
});

check("hands turned like a steering wheel circle the puppers", () => {
  const { start } = startPose(pair(0.4));
  assert.equal(gestureNow(turned(10), start), "neutral");             // a little: not yet
  assert.equal(gestureNow(turned(30), start), "clockwise");           // person's right hand down
  assert.equal(gestureNow(turned(-30), start), "counterclockwise");
  assert.equal(gestureNow(turned(17), start, "clockwise"), "clockwise");  // the gap: stays turning
  assert.equal(gestureNow(turned(17), start, "neutral"), "neutral");
});

check("turning is measured from the start pose, not from level", () => {
  const { start } = startPose(turned(15));                             // hands started a bit tilted
  assert.equal(gestureNow(turned(30), start), "neutral");              // only 15 more
  assert.equal(gestureNow(turned(40), start), "clockwise");
});

check("a turn walks only after HOLD_MS, as cw / ccw", () => {
  const g = new Gestures(startPose(pair(0.4)).start);
  assert.equal(g.update(turned(30), 0).hold, "none");
  assert.equal(g.update(turned(30), HOLD_MS).hold, "cw");
  assert.equal(g.update(turned(-30), 400).hold, "none");                // other way: stand still first
  assert.equal(g.update(turned(-30), 400 + HOLD_MS).hold, "ccw");
});

// turned() lists [left hand, right hand]. MediaPipe may call the left hand "Left" or,
// on a camera whose picture isn't mirrored, "Right": both must work.
const NAMES = [["Left", "Right"], ["Right", "Left"]];

check("the start pose learns which name MediaPipe gives the left hand", () => {
  for (const names of NAMES) {
    assert.equal(startPose(turned(0), names).start.leftLabel, names[0]);
    const [l, r] = turned(0);
    assert.equal(startPose([r, l], [names[1], names[0]]).start.leftLabel, names[0]);  // listed the other way round
  }
  assert.equal(startPose(turned(0), ["Left", "Left"]).start.leftLabel, null);           // no two names: none learned
  assert.equal(startPose(turned(0)).start.leftLabel, null);
});

check("which hand is higher decides the turn, even past vertical", () => {
  for (const names of NAMES) {
    const { start } = startPose(turned(0), names);
    assert.equal(gestureNow(turned(30), start, "neutral", names), "clockwise");          // right hand lower
    assert.equal(gestureNow(turned(-30), start, "neutral", names), "counterclockwise");  // left hand lower
    assert.equal(gestureNow(turned(100), start, "neutral", names), "clockwise");         // right hand below the left, crossed
    assert.equal(gestureNow(turned(-100), start, "neutral", names), "counterclockwise");
    const [l, r] = turned(100);
    assert.equal(gestureNow([r, l], start, "neutral", [names[1], names[0]]), "clockwise");  // any order
  }
});

check("by places alone, past vertical reads backwards: why the names help", () => {
  const { start } = startPose(turned(0));                                  // no names
  assert.equal(measure(turned(30)).by, "places");
  assert.equal(gestureNow(turned(30), start), "clockwise");                // fine while side by side ...
  assert.equal(gestureNow(turned(100), start), "counterclockwise");        // ... wrong once crossed
});

check("if MediaPipe names both hands the same, the places decide", () => {
  const { start } = startPose(turned(0), ["Left", "Right"]);
  assert.equal(measure(turned(30), ["Left", "Left"], start.leftLabel).by, "places");
  assert.equal(gestureNow(turned(30), start, "neutral", ["Left", "Left"]), "clockwise");
  assert.equal(measure(turned(30), ["Left", "Right"], start.leftLabel).by, "names");
});

console.log(`\n${n} checks passed`);
