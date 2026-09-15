#!/usr/bin/env python3
"""Gapless robot data round for video playback: idle -> BOTH motors -> idle.

One continuous 10 Hz stream with no dropped frames between phases (fresh=False
after the first read), so the whole collection plays back as an unbroken
timeline. Both motors are driven simultaneously with the firmware's MOT B
command (sub-ms skew between sides).

Usage: collect_video_round.py [--pct 80] [--ms 500] [--trial-id NAME]
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import time
from pathlib import Path

import numpy as np

import link as linkmod
from collect_round import CSV_COLS, frame_rows, phase_summary, read_enc

BASE_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = BASE_DIR / "data"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    # sides are mirror-mounted: robot-forward = L negative, R positive
    ap.add_argument("--left-pct", type=int, default=-80)
    ap.add_argument("--right-pct", type=int, default=80)
    ap.add_argument("--ms", type=int, default=500)
    ap.add_argument("--no-motor", action="store_true",
                    help="same timeline, but the robot stays still")
    ap.add_argument("--pre-frames", type=int, default=20)
    ap.add_argument("--motor-frames", type=int, default=10,
                    help="1 s window at 10 Hz around the 0.5 s burst")
    ap.add_argument("--post-frames", type=int, default=20)
    ap.add_argument("--trial-id", default=None)
    args = ap.parse_args()

    trial_id = args.trial_id or time.strftime("robot_video_%Y%m%d_%H%M%S")
    out_dir = DATA_DIR / trial_id
    if out_dir.exists():
        raise SystemExit(f"refusing to overwrite {out_dir}")

    ln = linkmod.Link()
    print(f"[collect] port {ln.port}")
    banner = ln.wait_banner(timeout=20)
    if banner.get("sensor_online") != "1":
        raise SystemExit("[collect] sensor offline — aborting")

    all_rows, meta_phases = [], []

    def capture(name, state, index, n, fresh, motor_cmd=None):
        ln.command(f"TAG {name}")
        if fresh:
            ln.drain(0.4)  # pre-video flush only; later blocks keep every frame
        enc_before = read_enc(ln)
        ack = ln.command(motor_cmd) if motor_cmd else None
        if ack:
            print(f"[collect]   {ack}")
        frames = ln.read_frames(n, timeout=30, fresh=fresh)
        enc_after = read_enc(ln)
        ph = {"index": index, "name": name, "scene_state": state}
        all_rows.extend(frame_rows(trial_id, ph, frames))
        d = {k: enc_after[k] - enc_before[k] for k in ("L", "R")}
        print(f"[collect] phase {name}: {phase_summary(frames)}")
        print(f"[collect]   enc delta L={d['L']:+d} R={d['R']:+d}")
        meta_phases.append({
            "name": name, "scene_state": state, "frames": len(frames),
            "seq_first": frames[0].seq, "seq_last": frames[-1].seq,
            "motor_cmd": motor_cmd, "motor_ack": ack,
            "enc_before": enc_before, "enc_after": enc_after, "enc_delta": d,
        })
        return frames

    capture("idle_pre", "S0", 0, args.pre_frames, fresh=True)
    if args.no_motor:
        capture("still", "S1", 1, args.motor_frames, fresh=False)
    else:
        capture("both_motors", "S1", 1, args.motor_frames, fresh=False,
                motor_cmd=f"MOT B {args.left_pct} {args.right_pct} {args.ms}")
    capture("idle_post", "S2", 2, args.post_frames, fresh=False)

    seqs = [r["seq"] for r in all_rows]
    total_gaps = sum(1 for a, b in zip(seqs, seqs[1:]) if b != a + 1)
    print(f"[collect] full timeline: seq {seqs[0]}..{seqs[-1]}, "
          f"{len(seqs)} frames, gaps={total_gaps} "
          f"({'GAPLESS' if total_gaps == 0 else 'FRAMES LOST'})")

    out_dir.mkdir(parents=True)
    with open(out_dir / "frames.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=CSV_COLS)
        w.writeheader()
        w.writerows(all_rows)
    meta = {
        "trial_id": trial_id,
        "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "kind": "robot_video_round (RRV2 collect_video_round.py, gapless)",
        "orientation": "identity (uncalibrated — run orient.py after mounting)",
        "timeline_gaps": total_gaps,
        "banner": banner,
        "phases": meta_phases,
        "link_stats": ln.stats(),
    }
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2))
    ln.close()

    if args.no_motor:
        d = {k: sum(abs(p["enc_delta"][k]) for p in meta_phases) for k in ("L", "R")}
        still = d["L"] == 0 and d["R"] == 0
        print(f"[collect] stillness check: {'STILL (no encoder motion)' if still else 'PROBLEM: ' + str(d)}")
    else:
        d = meta_phases[1]["enc_delta"]
        both = abs(d["L"]) > 100 and abs(d["R"]) > 100
        print(f"[collect] motor check: both simultaneous -> "
              f"{'MOVED (L and R)' if both else 'PROBLEM: ' + str(d)}")
    print(f"[collect] wrote {out_dir}")


if __name__ == "__main__":
    main()
