#!/usr/bin/env python3
"""One robot data round: idle -> left motor -> right motor -> idle.

Captures all VL53L5CX channels (distance, ambient_per_spad, signal_per_spad,
reflectance, range_sigma, status, SPADs) into a runner-compatible trial
directory (frames.csv + meta.json), driving each motor for a timed burst via
the RRV2 MOT command so the capture doubles as a motor/EMI interaction check.

Usage: collect_round.py [--pct 80] [--ms 2000] [--trial-id NAME]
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

BASE_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = BASE_DIR / "data"

ZONES = 64
TARGETS = 2  # CSV schema width (runner.py); t1 columns stay blank on 1-target builds

META_COLS = [
    "trial_id", "phase_name", "phase_index", "scene_state", "marker_type",
    "drift_flag", "led_state", "led_duty", "led_transition", "distance_m",
    "bearing", "yaw_deg", "lighting", "sharpener", "target_order",
    "ranging_mode", "integration_ms", "ranging_freq", "seq", "esp_ms",
    "host_ts", "silicon_temp", "tag",
]


def zone_cols() -> list[str]:
    cols = []
    for i in range(ZONES):
        cols += [f"z{i}_amb", f"z{i}_spads", f"z{i}_ntgt"]
    for i in range(ZONES):
        for j in range(TARGETS):
            cols += [f"z{i}_t{j}_sig", f"z{i}_t{j}_sigma", f"z{i}_t{j}_dist",
                     f"z{i}_t{j}_status", f"z{i}_t{j}_refl"]
    return cols


CSV_COLS = META_COLS + zone_cols()

ENC_RE = re.compile(r"ACK ENC L=(-?\d+) R=(-?\d+)")


def read_enc(ln) -> dict[str, int]:
    m = ENC_RE.match(ln.command("ENC"))
    if not m:
        raise SystemExit("unparseable ENC reply")
    return {"L": int(m.group(1)), "R": int(m.group(2))}


def frame_rows(trial_id, phase, frames):
    rows = []
    for f in frames:
        row = {
            "trial_id": trial_id, "phase_name": phase["name"],
            "phase_index": phase["index"], "scene_state": phase["scene_state"],
            "marker_type": "none", "drift_flag": 0,
            "led_state": f.led_state, "led_duty": f.led_duty,
            "led_transition": f.led_transition, "distance_m": "",
            "bearing": "", "yaw_deg": "", "lighting": "bench",
            "sharpener": f.sharpener, "target_order": f.target_order,
            "ranging_mode": f.ranging_mode, "integration_ms": f.integration_ms,
            "ranging_freq": f.ranging_freq, "seq": f.seq, "esp_ms": f.esp_millis,
            "host_ts": f.host_ts, "silicon_temp": f.silicon_temp, "tag": f.tag,
        }
        for i in range(ZONES):
            row[f"z{i}_amb"] = int(f.amb[i])
            row[f"z{i}_spads"] = int(f.spads[i])
            row[f"z{i}_ntgt"] = int(f.ntgt[i])
        for i in range(ZONES):
            for j in range(TARGETS):
                if j < f.targets_per_zone:
                    row[f"z{i}_t{j}_sig"] = int(f.sig[i, j])
                    row[f"z{i}_t{j}_sigma"] = int(f.sigma[i, j])
                    row[f"z{i}_t{j}_dist"] = int(f.dist[i, j])
                    row[f"z{i}_t{j}_status"] = int(f.status[i, j])
                    row[f"z{i}_t{j}_refl"] = int(f.refl[i, j])
                else:
                    for k in ("sig", "sigma", "dist", "status", "refl"):
                        row[f"z{i}_t{j}_{k}"] = ""
        rows.append(row)
    return rows


def phase_summary(frames) -> str:
    seqs = [f.seq for f in frames]
    gaps = sum(1 for a, b in zip(seqs, seqs[1:]) if b != a + 1)
    dist = np.array([f.dist[:, 0] for f in frames], dtype=float)
    status = np.array([f.status[:, 0] for f in frames])
    dist[status != 5] = np.nan
    valid_pct = 100.0 * np.isfinite(dist).mean()
    med = np.nanmedian(dist)
    return (f"seq {seqs[0]}..{seqs[-1]} gaps={gaps}, valid zones {valid_pct:.0f}%, "
            f"median distance {med:.0f} mm")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pct", type=int, default=80, help="motor duty percent")
    ap.add_argument("--ms", type=int, default=2000, help="motor run time per side")
    ap.add_argument("--idle-frames", type=int, default=30)
    ap.add_argument("--motor-frames", type=int, default=18,
                    help="fits inside the motor window at 10 Hz")
    ap.add_argument("--trial-id", default=None)
    args = ap.parse_args()

    trial_id = args.trial_id or time.strftime("robot_round_%Y%m%d_%H%M%S")
    out_dir = DATA_DIR / trial_id
    if out_dir.exists():
        raise SystemExit(f"refusing to overwrite {out_dir}")

    phases = [
        {"index": 0, "name": "idle_pre", "scene_state": "S0", "motor": None,
         "n": args.idle_frames},
        {"index": 1, "name": "motor_left", "scene_state": "S1",
         "motor": f"MOT L {args.pct} {args.ms}", "n": args.motor_frames},
        {"index": 2, "name": "motor_right", "scene_state": "S2",
         "motor": f"MOT R {args.pct} {args.ms}", "n": args.motor_frames},
        {"index": 3, "name": "idle_post", "scene_state": "S3", "motor": None,
         "n": args.idle_frames},
    ]

    ln = linkmod.Link()
    print(f"[collect] port {ln.port}")
    banner = ln.wait_banner(timeout=20)
    if banner.get("sensor_online") != "1":
        raise SystemExit("[collect] sensor offline — aborting")

    all_rows, meta_phases = [], []
    for ph in phases:
        print(f"[collect] phase {ph['name']} ({ph['scene_state']})")
        ln.command(f"TAG {ph['name']}")
        ln.drain(0.4)  # let stale-tag frames flush
        enc_before = read_enc(ln)
        motor_ack = ln.command(ph["motor"]) if ph["motor"] else None
        if motor_ack:
            print(f"[collect]   {motor_ack}")
        frames = ln.read_frames(ph["n"], timeout=30)
        enc_after = read_enc(ln)
        if ph["motor"]:
            # let the auto-stop land before the next phase starts
            ln.drain(max(0.1, args.ms / 1000 - ph["n"] * 0.1 + 0.4))
        bad_tags = [f.tag for f in frames if f.tag != ph["name"]]
        if bad_tags:
            raise SystemExit(f"[collect] tag mismatch in {ph['name']}: {set(bad_tags)}")
        all_rows += frame_rows(trial_id, ph, frames)
        d = {k: enc_after[k] - enc_before[k] for k in ("L", "R")}
        print(f"[collect]   {phase_summary(frames)}")
        print(f"[collect]   enc delta L={d['L']:+d} R={d['R']:+d}")
        meta_phases.append({
            "name": ph["name"], "scene_state": ph["scene_state"],
            "frames": len(frames), "seq_first": frames[0].seq,
            "seq_last": frames[-1].seq, "motor_cmd": ph["motor"],
            "motor_ack": motor_ack, "enc_before": enc_before,
            "enc_after": enc_after, "enc_delta": d,
        })

    out_dir.mkdir(parents=True)
    with open(out_dir / "frames.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=CSV_COLS)
        w.writeheader()
        w.writerows(all_rows)
    meta = {
        "trial_id": trial_id,
        "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "kind": "robot_round (RRV2 collect_round.py)",
        "orientation": "identity (uncalibrated — run orient.py after mounting)",
        "banner": banner,
        "phases": meta_phases,
        "link_stats": ln.stats(),
    }
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2))
    ln.close()

    print(f"[collect] wrote {out_dir}/frames.csv ({len(all_rows)} rows) + meta.json")
    lmoved = abs(meta_phases[1]["enc_delta"]["L"]) > 100
    rmoved = abs(meta_phases[2]["enc_delta"]["R"]) > 100
    print(f"[collect] motor check: left {'MOVED' if lmoved else 'DID NOT MOVE'}, "
          f"right {'MOVED' if rmoved else 'DID NOT MOVE'}")
    print(f"[collect] trial dir: {out_dir}")


if __name__ == "__main__":
    main()
