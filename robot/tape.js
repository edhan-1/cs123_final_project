// Find the blue tape on the turner's wrist in a camera picture: pure functions, no
// camera, so node can test them (node robot/test_tape.mjs).
//
// Jump rope mode can follow a strip of blue tape on the wrist instead of the turner's
// body: the pose tracker needs the head to hips in view, the tape only needs itself.
// A pixel counts as tape when its colour is a clear blue: hue HUE_MIN-HUE_MAX degrees
// (the room's teal wall stripe peaks at 185-190, with edges to about 200), saturated
// enough and not too dark. Groups of such pixels touching each other are candidates, as
// long as they are the size of a strip of tape: big flat blue things are too big.
//
// Colour alone isn't enough (the first room had small blue things about the tape's
// size), so TapeTracker follows the tape over time: once it has it, it keeps the
// candidate nearest where the tape just was; when it has to find it again, it skips
// candidates that have sat in the same place for STATIC_S (room objects don't move).
// And if what it follows hasn't moved for STATIC_S either (it locked on a room object
// before the tape came into view), it switches to a candidate that isn't standing still.
//
// It works on a smaller picture (the page shrinks the camera frame to WIDTH pixels wide
// first): at 2-3 m a strip of tape on a wrist is then about 4 x 6 pixels.

export const WIDTH = 320;  // the page shrinks each frame to this width before looking
export const HUE_MIN = 200, HUE_MAX = 250;  // degrees: blue (cyan is 180, the teal wall ~185-200, violet ~270)
export const SAT_MIN = 0.45;  // 0-1: a clear colour, not grey
export const VAL_MIN = 0.25;  // 0-1: not too dark to tell
export const MIN_AREA = 0.00015, MAX_AREA = 0.03;  // share of the picture: a strip of tape, not a wall
export const MAX_STEP = 0.15;  // picture heights the tape may move between frames and still be "the same"
export const LOST_S = 0.3;  // not seen for this long: find it again
export const STATIC_S = 4;  // a candidate in the same place this long is a room object, not the tape ...
export const FORGET_S = 1;  // ... even if it flickers: a place is only forgotten after this long empty
export const STILL_EPS = 0.02;  // picture heights: moving less than this counts as standing still
const GRID = 16;  // places for STATIC_S: the picture cut into GRID x GRID cells

/** Hue (degrees), saturation and value (0-1) of an RGB colour (0-255). */
export function hsv(r, g, b) {
  const max = Math.max(r, g, b), min = Math.min(r, g, b), d = max - min;
  let h = 0;
  if (d > 0) {
    if (max === r) h = 60 * (((g - b) / d) % 6);
    else if (max === g) h = 60 * ((b - r) / d + 2);
    else h = 60 * ((r - g) / d + 4);
  }
  return { h: (h + 360) % 360, s: max ? d / max : 0, v: max / 255 };
}

export const isTapeColour = (r, g, b) => {
  const { h, s, v } = hsv(r, g, b);
  return h >= HUE_MIN && h <= HUE_MAX && s >= SAT_MIN && v >= VAL_MIN;
};

/** The tape-sized blue groups in an RGBA picture (data: width*height*4 bytes, as
 *  ImageData.data), biggest first: [{x, y, area, pixels}], x and y from 0 to 1 across the
 *  picture (each group's centre), area its share of the picture. */
export function findBlobs(data, width, height) {
  const n = width * height;
  const blue = new Uint8Array(n);
  for (let i = 0; i < n; i++) blue[i] = isTapeColour(data[4 * i], data[4 * i + 1], data[4 * i + 2]) ? 1 : 0;
  // groups of touching blue pixels (4-neighbours), by flood fill
  const seen = new Uint8Array(n), stack = new Int32Array(n);
  const found = [];
  for (let start = 0; start < n; start++) {
    if (!blue[start] || seen[start]) continue;
    let top = 0, count = 0, sx = 0, sy = 0;
    stack[top++] = start;
    seen[start] = 1;
    while (top) {
      const i = stack[--top], x = i % width, y = (i - x) / width;
      count++; sx += x; sy += y;
      for (const j of [x > 0 ? i - 1 : -1, x < width - 1 ? i + 1 : -1, y > 0 ? i - width : -1, y < height - 1 ? i + width : -1]) {
        if (j >= 0 && blue[j] && !seen[j]) { seen[j] = 1; stack[top++] = j; }
      }
    }
    const area = count / n;
    if (area < MIN_AREA || area > MAX_AREA) continue;  // a speck, or a wall
    found.push({ x: (sx / count + 0.5) / width, y: (sy / count + 0.5) / height, area, pixels: count });
  }
  return found.sort((a, b) => b.pixels - a.pixels);
}

/** The biggest tape-sized blue group, or null (one picture on its own: TapeTracker is better). */
export function findTape(data, width, height) {
  const blobs = findBlobs(data, width, height);
  return blobs.length ? { ...blobs[0], blobs: blobs.length } : null;
}

/** Follows the tape from picture to picture (see the top of this file). */
export class TapeTracker {
  constructor() {
    this.last = null;           // {x, y} where the tape was last seen
    this.lastAt = -Infinity;
    this.places = new Map();    // grid cell -> {since, seen}: candidates there since, last seen
    this.anchor = null;         // where what it follows was when it last moved ...
    this.stillSince = -Infinity; // ... and since when it hasn't
  }

  /** t: seconds; blobs: findBlobs() of this picture; aspect: the picture's width / height
   *  (distances in picture heights). Returns the tape {x, y, area, candidates}, or null. */
  update(t, blobs, aspect = 4 / 3) {
    const cell = (b) => `${Math.min(GRID - 1, Math.floor(b.x * GRID))},${Math.min(GRID - 1, Math.floor(b.y * GRID))}`;
    for (const b of blobs) {
      const p = this.places.get(cell(b));
      if (p) p.seen = t; else this.places.set(cell(b), { since: t, seen: t });
    }
    for (const [k, p] of [...this.places]) if (t - p.seen > FORGET_S) this.places.delete(k);  // empty a while: forget
    const dist = (a, b) => Math.hypot((a.x - b.x) * aspect, a.y - b.y);
    let pick = null;
    const moving = (b) => t - this.places.get(cell(b)).since < STATIC_S;  // not a room object
    const following = this.last && t - this.lastAt <= LOST_S;
    if (following) {  // the candidate nearest where it was
      const near = blobs.filter((b) => dist(b, this.last) <= MAX_STEP).sort((a, b) => dist(a, this.last) - dist(b, this.last));
      pick = near[0] || null;
      // what it follows hasn't moved for STATIC_S: a room object, most likely; take a moving one if there is one
      if (pick && t - this.stillSince >= STATIC_S) pick = blobs.find((b) => b !== pick && moving(b)) || pick;
    } else {  // finding it again: the biggest that isn't a room object
      pick = blobs.find(moving) || null;
    }
    if (pick) {
      if (!this.anchor || dist(pick, this.anchor) > STILL_EPS || !following) { this.anchor = { x: pick.x, y: pick.y }; this.stillSince = t; }
      this.last = { x: pick.x, y: pick.y };
      this.lastAt = t;
      // still for STATIC_S with nothing moving to switch to: keep following it (a resting
      // wrist is shown again the moment it moves), but don't call it the tape
      if (t - this.stillSince >= STATIC_S) return null;
    }
    return pick ? { x: pick.x, y: pick.y, area: pick.area, candidates: blobs.length } : null;
  }
}
