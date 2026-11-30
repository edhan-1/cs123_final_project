"""Summarize a jump rope recording (the Record button in the drive page's jump rope panel).

    python3 robot/rope_log.py                 the newest recording in ~/rope_logs
    python3 robot/rope_log.py 20261129-142233 that one
    python3 robot/rope_log.py --timeline      also every frame's verdict, 4 a second

What it checks, to find detection problems: the frame rate and its gaps, how often each
wrist was found and how sure MediaPipe was, which arm was taken as the turning one (and
how often that switched), sudden jumps of the wrist (a tracker glitch), the size of the
wrist's circle and the rope's speed, why jump rope mode waited instead of hopping, and
the hops. It names the snapshots (snap-<seconds>.jpg, in the same folder) to look at.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import Counter
from pathlib import Path

ROPE_LOGS = Path.home() / "rope_logs"
POINTS = ["l_shoulder", "r_shoulder", "l_elbow", "r_elbow", "l_wrist", "r_wrist"]  # the order rope_cam.js logs them
MIN_VISIBILITY = 0.5  # as in rope.js
JUMP = 0.08  # picture heights in one frame: faster than any rope turn, so a tracker glitch


def wrist(frame: dict, side: str):
    """(x, y, visibility) of a wrist in a frame, or None. In a blue tape recording the
    tape is the (right) wrist."""
    if frame.get("source") == "tape":
        t = frame.get("tape")
        return (t[0], t[1], 1.0) if (t and side == "right") else None
    arms = frame.get("arms") or []
    p = arms[4 if side == "left" else 5] if len(arms) == 6 else None
    return tuple(p) if p else None


def pct(n: int, d: int) -> str:
    return f"{100 * n / d:.0f}%" if d else "-"


def nearest_snapshot(folder: Path, t: float) -> str:
    snaps = sorted(folder.glob("snap-*.jpg"))
    if not snaps:
        return "(no snapshots)"
    return min(snaps, key=lambda p: abs(float(p.stem[5:]) - t)).name


def summarize(folder: Path, timeline: bool = False) -> None:
    lines = [json.loads(line) for line in (folder / "frames.jsonl").read_text().splitlines() if line.strip()]
    events = [f for f in lines if "event" in f]
    frames = [f for f in lines if "arms" in f]
    if not frames:
        print(f"{folder}: no frames recorded")
        return
    t0 = frames[0]["t"]
    rel = lambda t: t - t0  # noqa: E731  seconds from the start of the recording
    ts = [f["t"] for f in frames]
    dts = [b - a for a, b in zip(ts, ts[1:])]
    print(f"recording {folder.name}: {len(frames)} frames over {ts[-1] - t0:.1f} s, "
          f"{len(list(folder.glob('snap-*.jpg')))} snapshots in {folder}")
    if dts:
        med = statistics.median(dts)
        gaps = [(a, b - a) for a, b in zip(ts, ts[1:]) if b - a > 0.1]
        print(f"frame rate: {1 / med:.1f} a second (median); slowest frame {1000 * max(dts):.0f} ms; "
              f"{len(gaps)} gaps over 100 ms" + (f", first at {rel(gaps[0][0]):.1f} s ({1000 * gaps[0][1]:.0f} ms)" if gaps else ""))
    for e in events:
        extra = "".join(f", {k} {e[k]}" for k in ("timing", "tempo", "lead") if e.get(k) is not None)
        print(f"  event at {rel(e['t']):6.2f} s: {e['event']}{extra}")

    tape_frames = [f for f in frames if f.get("source") == "tape"]
    if tape_frames:
        found = [f["tape"] for f in tape_frames if f.get("tape")]
        cands = [f["tape"][3] for f in tape_frames if f.get("tape")]
        print(f"\nblue tape: tracked in {pct(len(tape_frames), len(frames))} of frames; found in "
              f"{pct(len(found), len(tape_frames))} of those"
              + (f"; size median {100 * statistics.median(t[2] for t in found):.3f}% of the picture, "
                 f"blue candidates per frame median {statistics.median(cands):.0f} (max {max(cands)})" if found else ""))
        missing = [f["t"] for f in tape_frames if not f.get("tape")]
        if missing:
            print(f"  not found first at {rel(missing[0]):.1f} s: look at {nearest_snapshot(folder, missing[0])}")

    print("\nwrists (found = in the frame with visibility >= 0.5; with tape, the right wrist is the tape):")
    for side in ("left", "right"):
        ws = [wrist(f, side) for f in frames]
        found = [w for w in ws if w and w[2] >= MIN_VISIBILITY]
        vis = [w[2] for w in ws if w]
        line = f"  {side:5} found in {pct(len(found), len(frames))} of frames"
        if vis:
            line += f", visibility median {statistics.median(vis):.2f} (lowest {min(vis):.2f})"
        if found:
            xs, ys = [w[0] for w in found], [w[1] for w in found]
            line += f"; moved over {max(xs) - min(xs):.2f} x {max(ys) - min(ys):.2f} picture heights"
        print(line)
        jumps = [(frames[i]["t"], ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5)
                 for i, (a, b) in enumerate(zip(ws[1:], ws), 1)
                 if a and b and a[2] >= MIN_VISIBILITY and b[2] >= MIN_VISIBILITY
                 and ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 > JUMP]
        if jumps:
            print(f"        {len(jumps)} sudden jumps (> {JUMP} in one frame: tracker glitches), e.g. at "
                  + ", ".join(f"{rel(t):.2f} s ({d:.2f})" for t, d in jumps[:4])
                  + f"; look at {nearest_snapshot(folder, jumps[0][0])}")

    arms = [f.get("arm") for f in frames]
    switches = [frames[i]["t"] for i in range(1, len(arms)) if arms[i] != arms[i - 1] and arms[i - 1]]
    print(f"\nturning arm: {dict(Counter(a for a in arms if a))}; switched {len(switches)} times"
          + (f", e.g. at {', '.join(f'{rel(t):.1f} s' for t in switches[:5])}" if switches else ""))

    size_key = "amplitude" if any(f.get("amplitude") is not None for f in frames) else "radius"  # older recordings: "radius"
    turning = [f for f in frames if f.get(size_key) is not None]
    if turning:
        rs = [f[size_key] for f in turning]
        hz = [f["hz"] for f in turning if f.get("hz")]
        what = "up-and-down (half its height)" if size_key == "amplitude" else "circle radius"
        need = 0.03 if size_key == "amplitude" else 0.04
        print(f"{what}: median {statistics.median(rs):.3f}, range {min(rs):.3f}-{max(rs):.3f} picture heights (needs at least {need})")
        ms = [f["match"] for f in turning if f.get("match") is not None]
        if ms:
            print(f"rhythm match: median {statistics.median(ms):.2f} (1 = the same every turn; needs 0.6)")
        if hz:
            print(f"rope speed: median {statistics.median(hz):.2f} turns/s, range {min(hz):.2f}-{max(hz):.2f} (needs 0.4-1.6)")

    print("\nwhat jump rope mode said, share of frames:")
    whys = Counter(f.get("why", "?") for f in frames)
    for why, n in whys.most_common(8):
        first = next(f["t"] for f in frames if f.get("why") == why)
        print(f"  {pct(n, len(frames)):>4}  {why}   (first at {rel(first):.1f} s, {nearest_snapshot(folder, first)})")

    # beat timing: the hops are the beat's (beatHop); follow timing: the rope's (hop)
    hops = [f for f in frames if (f.get("beatHop") if f.get("timing") == "beat" and "beatHop" in f
                                  else f.get("sent") if f.get("timing") == "top" else f.get("hop"))]
    sent = [f for f in hops if f.get("sent")]
    hop_times = ", ".join(f"{rel(h['t']):.2f} s" for h in hops[:10])
    print(f"\nhops: {len(hops)} decided, {len(sent)} sent to the robots" + (f", at {hop_times}" if hops else ""))
    if len(hops) > 1:
        gaps = [b["t"] - a["t"] for a, b in zip(hops, hops[1:])]
        print(f"  time between hops: {', '.join(f'{g:.2f}' for g in gaps[:10])} s")
    beat = [f for f in frames if f.get("timing") == "beat" and f.get("beat") is not None and not f.get("countIn")]
    if beat:
        offs = [f["offset"] for f in beat if f.get("offset") is not None]
        print(f"beat timing: {pct(sum(1 for f in beat if f.get('safe')), len(beat))} of frames after the count-in safe to hop; "
              f"the turner {1000 * statistics.median(offs):+.0f} ms from the beeps (median, + behind)")
        bwhys = Counter(f.get("beatWhy", "?") for f in beat if not f.get("safe"))
        for why, n in bwhys.most_common(4):
            print(f"  {pct(n, len(beat)):>4}  {why}")

    if timeline:
        print("\ntimeline (4 a second): time | turning arm | wrist x, y, visibility | radius | turns/s | verdict")
        nxt = t0
        for f in frames:
            if f["t"] < nxt:
                continue
            nxt = f["t"] + 0.25
            w = wrist(f, f.get("arm") or "right")
            wtxt = f"{w[0]:.2f}, {w[1]:.2f}, {w[2]:.2f}" if w else "not found"
            r = f"{f.get('amplitude', f.get('radius')):.3f}" if f.get("amplitude", f.get("radius")) is not None else "-"
            h = f"{f['hz']:.2f}" if f.get("hz") else "-"
            print(f"  {rel(f['t']):6.2f} s | {f.get('arm') or '-':5} | {wtxt:17} | {r:5} | {h:4} | "
                  f"{'HOP ' if f.get('hop') else ''}{f.get('why', '')}")


def main() -> None:
    p = argparse.ArgumentParser(description="Summarize a jump rope recording from ~/rope_logs.")
    p.add_argument("session", nargs="?", help="the recording's name (default: the newest)")
    p.add_argument("--timeline", action="store_true", help="also every frame's verdict, 4 a second")
    a = p.parse_args()
    sessions = sorted(d for d in ROPE_LOGS.glob("*") if (d / "frames.jsonl").exists()) if ROPE_LOGS.exists() else []
    if not sessions:
        sys.exit(f"no recordings in {ROPE_LOGS}: press Record in the jump rope panel")
    folder = ROPE_LOGS / a.session if a.session else sessions[-1]
    if not (folder / "frames.jsonl").exists():
        sys.exit(f"no recording {folder}; have: {', '.join(d.name for d in sessions)}")
    summarize(folder, a.timeline)


if __name__ == "__main__":
    main()
