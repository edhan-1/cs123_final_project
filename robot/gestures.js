// Hand gestures for the drive page (drive_both.html): pure functions, no camera,
// so node can test them (node robot/test_gestures.mjs).
//
// MediaPipe's hand tracker gives 21 points per hand, x and y from 0 to 1 across
// the picture (y grows downwards). Everything here is measured against the start
// pose the person confirmed, and in hand sizes, so it works near or far from the
// camera:
//
//   spread   distance between the two palms, in hand sizes
//   height   how high the palms are (0 = top of the picture)
//   angle    how far the hands are turned like a steering wheel, in degrees, from
//            which hand is higher: positive when the person's RIGHT hand is lower
//            (turned clockwise, as they see it), negative when their left is lower
//
// Which hand is which: MediaPipe names each hand "Left" or "Right" (its handedness),
// which stays right when the hands are stacked or crossed, where "the one further
// left in the picture" goes wrong. But it names them as if the picture were
// mirrored, so on some cameras its "Left" is the person's right hand. So the start
// pose, where the hands are side by side, learns which name the person's left hand
// has (start.leftLabel). If both hands get the same name, or none, we fall back to
// their places in the picture.
//
// Gestures, and what the robots do (they start facing each other):
//   together   palms closer than TOGETHER x the start      both walk forward: towards each other
//   apart      palms farther than APART x the start        both walk back: away from each other
//   clockwise  hands turned TURN_DEG clockwise, like a     both circle clockwise (seen from
//              steering wheel                              above), still face to face
//   counterclockwise  the same, the other way
//   neutral    about the start spread                      stand still
//   down       palms DROP below the start                  stand still
//   fist       either hand a fist                          jump, once per fist
//   lost       fewer than two hands in view                stand still
//
// Stopping is trigger-happy, moving has to be earned: a stopping gesture counts
// at once; walking and the jump only after they have lasted HOLD_MS, and the
// robots stand still while they wait. Hands down wins over a fist (hands often
// close as they drop), so dropping them always stops, never jumps.

export const TOGETHER = 0.65, APART = 1.35;            // enter "together" / "apart" (x the start spread)
export const LEAVE_TOGETHER = 0.75, LEAVE_APART = 1.25; // ...and leave them (a gap, so it doesn't flicker)
export const TURN_DEG = 20, LEAVE_TURN_DEG = 14;        // enter / leave a turn (degrees from the start)
export const DROP = 0.2;     // palms this much lower than the start (of the picture's height): hands down
export const HOLD_MS = 300;  // walking and the jump must last this long to count

const WRIST = 0, MIDDLE_KNUCKLE = 9;
const PALM = [0, 5, 9, 13, 17];        // wrist and the four knuckles
const TIPS = [8, 12, 16, 20], MIDDLE_JOINTS = [6, 10, 14, 18];  // index, middle, ring, little finger

// gesture -> the drive page's key (up = forward; cw/ccw = circle, see MOVES in drive_both.py)
const WALK = { together: "up", apart: "down", clockwise: "cw", counterclockwise: "ccw" };
const MOVING = new Set([...Object.keys(WALK), "fist"]);  // the gestures that must last HOLD_MS

export function dist(a, b) { return Math.hypot(a.x - b.x, a.y - b.y); }

export function palm(hand) {
  const x = PALM.reduce((s, i) => s + hand[i].x, 0) / PALM.length;
  const y = PALM.reduce((s, i) => s + hand[i].y, 0) / PALM.length;
  return { x, y };
}

export function handSize(hand) { return dist(hand[WRIST], hand[MIDDLE_KNUCKLE]); }

/** How many fingers are curled in: the fingertip is nearer the wrist than its middle joint. */
export function curled(hand) {
  return TIPS.filter((tip, i) => dist(hand[tip], hand[WRIST]) < dist(hand[MIDDLE_JOINTS[i]], hand[WRIST])).length;
}
export const isFist = (hand) => curled(hand) >= 3;
export const isOpen = (hand) => curled(hand) <= 1;

/** The person's [left hand, right hand], and how they were told apart ("names" or "places").
 *  labels: MediaPipe's names for the two hands; leftLabel: the name of the left hand in the start pose. */
export function leftRight([a, b], labels = [], leftLabel = null) {
  const [la, lb] = labels;
  if (leftLabel && la && lb && la !== lb) return { hands: la === leftLabel ? [a, b] : [b, a], by: "names" };
  // By place: the camera's picture is not mirrored, so the person's left hand has the larger x.
  return { hands: palm(a).x > palm(b).x ? [a, b] : [b, a], by: "places" };
}

/** spread, height and angle of two hands (see the top of this file), and how they were told apart. */
export function measure(hands, labels = [], leftLabel = null) {
  const { hands: [left, right], by } = leftRight(hands, labels, leftLabel);
  const pl = palm(left), pr = palm(right);
  return {
    spread: dist(pl, pr) / ((handSize(left) + handSize(right)) / 2),
    height: (pl.y + pr.y) / 2,
    // Which hand is higher decides the direction; |dx| keeps it right even with the hands crossed.
    angle: (Math.atan2(pr.y - pl.y, Math.abs(pr.x - pl.x)) * 180) / Math.PI,
    by,
  };
}

/** Can these hands be the start pose? {ok: true, start} or {ok: false, why}.
 *  start also has leftLabel: MediaPipe's name for the person's left hand (null if it gave none). */
export function startPose(hands, labels = []) {
  if (hands.length < 2) return { ok: false, why: "Raise both hands so the camera sees them." };
  if (!hands.every(isOpen)) return { ok: false, why: "Open both hands, palms to the camera." };
  const start = measure(hands);  // side by side: told apart by their places
  if (start.spread < 2) return { ok: false, why: "Move your hands further apart, about shoulder width." };
  const [la, lb] = labels;
  const leftIsA = leftRight(hands).hands[0] === hands[0];
  start.leftLabel = la && lb && la !== lb ? (leftIsA ? la : lb) : null;
  return { ok: true, start };
}

/** The gesture in one picture, before the HOLD_MS wait. `was` is the gesture shown now (for the gap);
 *  labels: MediaPipe's names for the hands. */
export function gestureNow(hands, start, was = "neutral", labels = []) {
  if (hands.length < 2) return "lost";
  const m = measure(hands, labels, start.leftLabel);
  if (m.height > start.height + DROP) return "down";  // before the fist: dropping hands never jumps
  if (hands.some(isFist)) return "fist";
  const turn = m.angle - start.angle;  // turning wins over together/apart: turning hands keep their spread
  if (turn > (was === "clockwise" ? LEAVE_TURN_DEG : TURN_DEG)) return "clockwise";
  if (turn < -(was === "counterclockwise" ? LEAVE_TURN_DEG : TURN_DEG)) return "counterclockwise";
  const ratio = m.spread / start.spread;
  if (ratio < (was === "together" ? LEAVE_TOGETHER : TOGETHER)) return "together";
  if (ratio > (was === "apart" ? LEAVE_APART : APART)) return "apart";
  return "neutral";
}

/** Follows the hands picture by picture, and says what the robots should do. */
export class Gestures {
  constructor(start) {
    this.start = start;      // from startPose
    this.shown = "neutral";  // the gesture that counts now
    this.next = null;        // a moving gesture waiting out HOLD_MS ...
    this.nextSince = 0;      // ... since this time
  }

  /** hands: MediaPipe's landmarks for this picture; now: ms; labels: its names for the hands.
   *  Returns {gesture, hold, jump}: hold is the drive page's key ("up", "down", "cw", "ccw"
   *  or "none"), jump is true once, on the picture where a fist first counts. */
  update(hands, now, labels = []) {
    const seen = gestureNow(hands, this.start, this.shown, labels);
    const before = this.shown;
    if (!MOVING.has(seen)) {           // stopping gestures count at once
      this.shown = seen;
      this.next = null;
    } else if (seen !== this.shown) {  // moving gestures must last HOLD_MS, standing still meanwhile
      if (MOVING.has(this.shown)) this.shown = "neutral";
      if (this.next !== seen) { this.next = seen; this.nextSince = now; }
      if (now - this.nextSince >= HOLD_MS) { this.shown = seen; this.next = null; }
    }
    return { gesture: this.shown, hold: WALK[this.shown] || "none", jump: this.shown === "fist" && before !== "fist" };
  }
}
