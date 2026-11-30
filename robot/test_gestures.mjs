// Checks of the hand gestures (gestures.js) with made-up hands: no camera, nothing moves.
//   ~/.local/node/bin/node robot/test_gestures.mjs
import assert from "node:assert/strict";
import { DROP_HANDS, EachHand, Gestures, HOLD_MS, gestureNow, isFist, isOpen, measure, startPose, stickNow, whichHands } from "./gestures.js";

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

// ---------------------------------------------------------------- one hand each
// The start: pair(0.4), so the person's right hand at x 0.3 (the picture's left) and their left
// hand at x 0.7, both at y 0.4, hands 0.1 big: one hand size is 0.1 of the picture.
const R0 = { x: 0.3, y: 0.4 }, L0 = { x: 0.7, y: 0.4 };
const both = (l, r, opt = {}) => [hand(l.x, l.y, opt.left), hand(r.x, r.y, opt.right)];  // [left, right]
const moved = (p, dx, dy) => ({ x: p.x + dx, y: p.y + dy });

check("one hand each: the start pose remembers where each hand was", () => {
  const { start } = startPose(pair(0.4));
  assert.ok(Math.abs(start.palms.right.x - 0.3) < 0.01 && Math.abs(start.palms.left.x - 0.7) < 0.01);
  assert.ok(Math.abs(start.sizes.left - 0.1) < 0.001 && Math.abs(start.middleX - 0.5) < 0.001);
});

check("one hand each: a hand is a joystick, measured from its start, in hand sizes", () => {
  const { start } = startPose(pair(0.4));
  const home = start.palms.right, size = start.sizes.right;
  const at = (dx, dy, opt) => stickNow(hand(R0.x + dx, R0.y + dy, opt), home, size);  // moved from where it was drawn
  assert.equal(at(0, 0), "neutral");
  assert.equal(at(0, -0.05), "neutral");                    // half a hand up: not yet
  assert.equal(at(0, -0.12), "forward");                    // up
  assert.equal(at(0, 0.12), "back");                        // a little down
  assert.equal(at(0, 0.1 * DROP_HANDS + 0.02), "down");     // dropped: stand still
  assert.equal(at(0.12, 0), "left");                        // larger x: the person's left
  assert.equal(at(-0.12, 0), "right");
  assert.equal(at(0.12, -0.2), "forward");                  // both ways: the bigger one wins
  assert.equal(at(0, 0, { fist: true }), "fist");
  assert.equal(at(0, 0.4, { fist: true }), "down");         // dropped with a fist: never a jump
  assert.equal(stickNow(undefined, home, size), "lost");
  assert.equal(stickNow(hand(R0.x, R0.y - 0.08), home, size, "forward"), "forward");  // the gap: stays
  assert.equal(stickNow(hand(R0.x, R0.y - 0.08), home, size, "neutral"), "neutral");
});

check("one hand each: which hand is which, with one or two in view", () => {
  for (const names of NAMES) {
    const { start } = startPose(both(L0, R0), names);
    assert.deepEqual(whichHands(both(L0, R0), names, start), ["left", "right"]);
    assert.deepEqual(whichHands([hand(R0.x, R0.y)], [names[1]], start), ["right"]);
    // the right hand alone, crossed over to the left half: its name still says right
    assert.deepEqual(whichHands([hand(0.8, 0.4)], [names[1]], start), ["right"]);
  }
  const { start } = startPose(both(L0, R0));                 // no names: by which half it is in
  assert.deepEqual(whichHands([hand(0.35, 0.4)], [], start), ["right"]);
  assert.deepEqual(whichHands([hand(0.65, 0.4)], [], start), ["left"]);
});

check("one hand each: each hand steers its own robot, each waiting out HOLD_MS", () => {
  const e = new EachHand(startPose(both(L0, R0), ["Left", "Right"]).start);
  const names = ["Left", "Right"];
  const pic = both(moved(L0, 0, -0.15), moved(R0, -0.15, 0));  // left hand up, right hand to the right
  let out = e.update(pic, 0, names);
  assert.deepEqual([out.left.hold, out.right.hold], ["none", "none"]);
  out = e.update(pic, HOLD_MS, names);
  assert.deepEqual([out.left.hold, out.right.hold], ["up", "right"]);
  out = e.update(both(moved(L0, 0, -0.15), R0), 400, names);   // right hand back home: it stops at once
  assert.deepEqual([out.left.hold, out.right.hold], ["up", "none"]);
});

check("one hand each: a hand out of view stops only its own robot", () => {
  const e = new EachHand(startPose(both(L0, R0), ["Left", "Right"]).start);
  e.update(both(moved(L0, 0, -0.15), moved(R0, 0, -0.15)), 0, ["Left", "Right"]);
  e.update(both(moved(L0, 0, -0.15), moved(R0, 0, -0.15)), HOLD_MS, ["Left", "Right"]);
  const out = e.update([hand(R0.x, R0.y - 0.15)], 400, ["Right"]);  // the left hand left the picture
  assert.deepEqual([out.left.gesture, out.left.hold, out.right.hold], ["lost", "none", "up"]);
});

check("one hand each: a fist jumps only that hand's robot, once", () => {
  const e = new EachHand(startPose(both(L0, R0)).start);
  const fist = both(L0, R0, { right: { fist: true } });
  e.update(fist, 0);
  const out = e.update(fist, HOLD_MS);
  assert.deepEqual([out.left.jump, out.right.jump, out.right.hold], [false, true, "none"]);
  assert.equal(e.update(fist, HOLD_MS + 50).right.jump, false);
});

console.log(`\n${n} checks passed`);
