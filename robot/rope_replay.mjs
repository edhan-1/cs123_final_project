// Replay a jump rope recording (the Record button) through rope.js, and check its hops
// against the wrist's real lowest points in the recording. Nothing moves.
//
//   ~/.local/node/bin/node robot/rope_replay.mjs                    the newest recording
//   ~/.local/node/bin/node robot/rope_replay.mjs 20261129-212331    that one
//   ... --lead 0.45                                                 "Hop this early", in seconds
//
// For each hop, rope.js predicts the wrist will be at its lowest LEAD seconds later. The
// real lowest points are found afterwards, from the whole recording: the peaks of the
// turning wrist's y (the picture's y grows downwards). "error" is how much later than
// predicted the real lowest point came (+ later, - earlier). Pupper's hop is about 0.16 s
// in the air, so within about +-0.08 s the rope passes while it is up.

import { readFileSync, readdirSync, existsSync } from "node:fs";
import { homedir } from "node:os";
import { Beat, COUNT_IN, Rope } from "./rope.js";

const args = process.argv.slice(2);
const leadAt = args.indexOf("--lead");
const lead = leadAt >= 0 ? Number(args[leadAt + 1]) : 0.45;
const named = args.find((a, i) => !a.startsWith("--") && !(leadAt >= 0 && i === leadAt + 1));  // not --lead's value
const root = `${homedir()}/rope_logs`;
const sessions = existsSync(root) ? readdirSync(root).filter((d) => existsSync(`${root}/${d}/frames.jsonl`)).sort() : [];
const session = named ?? sessions.at(-1);
if (!session) { console.error(`no recordings in ${root}`); process.exit(1); }

const lines = readFileSync(`${root}/${session}/frames.jsonl`, "utf8").split("\n").filter(Boolean).map((l) => JSON.parse(l));
const frames = lines.filter((f) => "arms" in f);
// beat timing: replayed from the count-in, with its tempo; follow timing: from Go
const countIn = lines.findLast((f) => f.event === "count-in");
const go = countIn?.t ?? lines.find((f) => f.event === "go")?.t ?? frames[0].t;
const wristsOf = (f) => {
  if (f.source === "tape") return { left: null, right: f.tape ? { x: f.tape[0], y: f.tape[1], visibility: 1 } : null };
  const w = (i) => (f.arms[i] ? { x: f.arms[i][0], y: f.arms[i][1], visibility: f.arms[i][2] } : null);
  return { left: w(4), right: w(5) };  // the logged order: shoulders, elbows, wrists (left, right)
};

// 1. replay, from Go
const rope = new Rope({ lead });
const beat = countIn ? new Beat({ tempo: countIn.tempo, lead }) : null;
if (beat) { rope.begin(); beat.start(countIn.firstBeat - COUNT_IN / countIn.tempo); }  // the recorded beat grid
const hops = [], whys = new Map();
let firstSteady = null;
for (const f of frames.filter((f) => f.t >= go)) {
  const st = rope.update(f.t, wristsOf(f));
  const b = beat ? beat.update(f.t, rope, st) : null;
  const why = (b ? b.why : st.why).replace(/[\d.]+ turns\/s/g, "N turns/s");
  whys.set(why, (whys.get(why) || 0) + 1);
  if ((b ? b.safe && b.beat >= 0 && !b.countIn : st.state === "turning") && firstSteady === null) firstSteady = f.t;
  if (b ? b.hop : st.hop) hops.push({ t: f.t, hz: st.hz ?? beat.runTempo, next: b ? b.nextBeatIn : st.nextBottomIn });
}

// 2. the real lowest points: peaks of the turning wrist's y, from the whole recording after Go
const arm = rope.arm ?? "right";
const series = frames.filter((f) => f.t >= go).map((f) => ({ t: f.t, w: wristsOf(f)[arm] })).filter((p) => p.w);
const ys = series.map((p) => p.w.y);
const smooth = ys.map((_, i) => { const a = ys.slice(Math.max(0, i - 1), i + 2); return a.reduce((s, y) => s + y, 0) / a.length; });
const lo = Math.min(...smooth), hi = Math.max(...smooth);
const bottoms = [];
for (let i = 1; i < smooth.length - 1; i++) {
  if (smooth[i] < smooth[i - 1] || smooth[i] < smooth[i + 1]) continue;
  if (smooth[i] < lo + 0.6 * (hi - lo)) continue;  // only the real lowest points, not wobbles near the top
  const t = series[i].t;
  if (bottoms.length && t - bottoms.at(-1).t < 0.4) { if (smooth[i] > bottoms.at(-1).y) bottoms[bottoms.length - 1] = { t, y: smooth[i] }; continue; }
  bottoms.push({ t, y: smooth[i] });
}

// 3. compare
console.log(`replay of ${session}: ${frames.length} frames, ${beat ? `beat timing at ${beat.runTempo} turns/s, count-in` : "Go"} at `
  + `${(go - frames[0].t).toFixed(1)} s, lead ${lead} s, turning arm ${arm}`);
console.log(`the wrist's real lowest points after Go: ${bottoms.length}, every ${bottoms.length > 1 ? ((bottoms.at(-1).t - bottoms[0].t) / (bottoms.length - 1)).toFixed(2) : "?"} s on average`);
console.log(`steady from ${firstSteady ? (firstSteady - go).toFixed(1) + " s after Go" : "never"}; ${hops.length} hops`);
const errors = [];
const end = frames.at(-1).t;
for (const h of hops) {
  const predicted = h.t + h.next;
  if (predicted > end - 0.15) { console.log(`  hop at ${(h.t - go).toFixed(2)} s: its lowest point comes after the recording ends`); continue; }
  const real = bottoms.reduce((best, b) => (Math.abs(b.t - predicted) < Math.abs(best.t - predicted) ? b : best), bottoms[0]);
  const err = real ? real.t - predicted : NaN;
  errors.push(err);
  console.log(`  hop at ${(h.t - go).toFixed(2)} s (${h.hz.toFixed(2)} turns/s): predicted lowest at ${(predicted - go).toFixed(2)} s, `
    + `real at ${real ? (real.t - go).toFixed(2) : "?"} s, error ${err >= 0 ? "+" : ""}${err.toFixed(3)} s ${Math.abs(err) <= 0.08 ? "ok" : "MISS"}`);
}
if (errors.length) {
  const abs = errors.map(Math.abs);
  const covered = bottoms.filter((b) => firstSteady && b.t > firstSteady + lead).length;
  console.log(`error: mean ${(errors.reduce((a, e) => a + e, 0) / errors.length).toFixed(3)} s, worst ${Math.max(...abs).toFixed(3)} s; `
    + `${abs.filter((e) => e <= 0.08).length} of ${errors.length} within 0.08 s; hops for ${errors.length} of ${covered} lowest points after it got steady`);
}
console.log("what it said, share of frames after Go:");
const total = [...whys.values()].reduce((a, n) => a + n, 0);
for (const [why, n] of [...whys].sort((a, b) => b[1] - a[1]).slice(0, 6)) console.log(`  ${(100 * n / total).toFixed(0).padStart(3)}%  ${why}`);
