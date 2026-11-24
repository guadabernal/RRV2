"""What a moving run saw of the IR emitters: each freeze for IR, and every frame of the LEDs' codes read.

    python shape/analysis/freezes.py shape/data/runs/<run>.jsonl[.gz] [--calibration <calibration.json>]

A robot frozen for IR stands still with an emitter in view, which is a stand trial without the stand: for each
freeze (seconds after Start) and each sensor that saw the emitter, this gives
  - whether the robot stayed still, as stand.py checks it
  - the emitter's footprint (stand.py `footprint`): its peak over the zone's dark level, the zones it lights,
    and its bearing in the sensor's frame from the zone geometry alone, or by a stand calibration when one is
    given for that robot and sensor (bearings.py)
  - which LED it was (rrv2/sensing/ir.py `read_frames`)
  - the zones that showed a pulse a ToF frame after the first zone did, of the pulses each saw: a sensor does
    not read its zones at the same moment
Where the emitter really was is not in a capture, so a bearing here is checked against nothing. Then every frame
of the codes read in the run, frozen or not.

Writes shape/figures/<run>_freezes.csv. Needs numpy.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import math
from pathlib import Path
import sys
from types import SimpleNamespace

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1]), str(HERE)]      # rrv2, and stand.py and bearings.py beside this
from rrv2.link.capture import load  # noqa: E402
from rrv2.link.fleet import IMU, STATE, TOF  # noqa: E402
from rrv2.sensing.ir import MIN_RISE, PulseDetector, read_frames  # noqa: E402
import bearings  # noqa: E402
import stand  # noqa: E402

FIGURES = HERE.parent / "figures"
SETTLE_S = 1.0          # the robot is still this long after a freeze starts: the wheels ease to a stop
SEEN = 0.25             # a sensor saw the emitter if its footprint peaks at this share of the rise asked, or more
LATE_MS = 50            # a zone that shows a pulse this long after the first zone shows it a frame late


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("capture", type=Path)
    ap.add_argument("--calibration", type=Path, help="stand.py's calibration.json, for calibrated bearings")
    ap.add_argument("--out", type=Path, default=FIGURES, help="folder for the CSV (default: shape/figures)")
    a = ap.parse_args()
    run = a.capture.name.split(".")[0]
    records = list(load(a.capture))
    starts = [r for r in records if r.get("event") == "mission" and r.get("phase") in ("spin", "route")]
    if not starts:
        raise SystemExit(f"{run}: no Explore start in this capture")
    t0, rise = starts[-1]["host_time"], starts[-1].get("ir_min_rise") or MIN_RISE

    # Every sensor's frames through a detector, as freezing for IR ran them: what was lit, and each zone's pulses.
    detectors, seen, first = {}, defaultdict(lambda: SimpleNamespace(t=[], on=[], frames=[], pulses=defaultdict(list))), {}
    motion, freezes = defaultdict(list), []
    for r in records:
        if r.get("event") == "mission" and "ir_hold" in r:
            if r.get("action") == "start":
                freezes.append(SimpleNamespace(robot=r["ir_hold"], start=r["host_time"], end=None, pulsing=None))
            else:
                for f in freezes:
                    if f.robot == r["ir_hold"] and f.end is None:
                        f.end, f.pulsing = r["host_time"], r.get("pulsing_s")
        if r.get("event") != "rx" or r["host_time"] < t0 - 5:
            continue
        kind, data = r["kind"], r["data"]
        if kind == STATE:
            motion[r["robot_id"]].append((r["host_time"], (data["encoder_left"], data["encoder_right"]), None))
        elif kind == IMU:
            motion[r["robot_id"]].append((r["host_time"], None, float(np.linalg.norm(data["gyro_rads"]))))
        elif kind == TOF and data.get("resolution") == 64:
            key = (r["robot_id"], r["session_id"], data["sensor"])
            out = detectors.setdefault(key, PulseDetector(rise)).feed(data)
            if out is None:
                continue
            first.setdefault(key, (out["ms"], r["host_time"]))
            at = (out["ms"] - first[key][0]) / 1000 + first[key][1]      # the sensor's clock, set by its first frame
            s = seen[key[0], key[2]]
            s.t.append(at), s.on.append(out["on"]), s.frames.append((r["host_time"], data))
            for z in out["edges"]:
                s.pulses[z].append(at)
    read = {key: read_frames(s.t, np.array(s.on)) for key, s in seen.items()}
    models = {}

    def calibrated(robot, sensor, fp):
        if not a.calibration:
            return None
        if (robot, sensor) not in models:
            try:
                models[robot, sensor] = bearings.load_calibration(a.calibration, robot, sensor)
            except ValueError:
                models[robot, sensor] = None
        model = models[robot, sensor]
        e = bearings.estimate_bearing(fp, model) if model else None
        return e if e and e["calibrated"] else None

    rows = []
    print(f"{run}: {len(freezes)} freezes at rise {rise:g} kcps/SPAD")
    for f in freezes:
        f.end = f.end or max(t for t, *_ in motion[f.robot])
        still = [(c, g) for t, c, g in motion[f.robot] if f.start + SETTLE_S <= t <= f.end]
        counts, gyro = {c for c, _ in still if c}, max((g for _, g in still if g is not None), default=0.0)
        moved = len(counts) > 1 or gyro > stand.STILL_RADS
        print(f"  {f.start - t0:6.1f} s, held {f.end - f.start:4.1f} s, {f.robot[:4]} {'moved' if moved else 'still'}")
        shown = False
        for (robot, sensor), s in sorted(seen.items()):
            if robot != f.robot:
                continue
            frames = [(t, d) for t, d in s.frames if f.start <= t <= f.end]
            fp = stand.footprint(SimpleNamespace(frames=frames))
            if fp is None or fp.max() < SEEN * rise:
                continue
            shown = True
            az, el, edge = stand.geometric(fp)
            lit = np.flatnonzero(fp >= 0.25 * fp.max())
            pulses = {int(z): [t for t in s.pulses[int(z)] if f.start - 1 <= t <= f.end] for z in lit}
            brightest = pulses.get(int(np.argmax(fp)), [])
            late = {}
            for p in brightest:         # each pulse of the brightest zone, in the zones that showed it too
                same = {z: min(ts, key=lambda t: abs(t - p)) for z, ts in pulses.items() if ts}
                same = {z: t for z, t in same.items() if abs(t - p) <= 0.15}
                for z, t in same.items():
                    n, of = late.get(z, (0, 0))
                    late[z] = (n + (1000 * (t - min(same.values())) > LATE_MS), of + 1)
            leds = sorted({c["led"] for c in read[robot, sensor] if c["led"] is not None and f.start - 2 <= c["start"] <= f.end})
            cal = calibrated(robot, sensor, fp)
            row = dict(run=run, freeze_s=round(f.start - t0, 1), held_s=round(f.end - f.start, 1), pulsing_s=f.pulsing,
                       robot=robot, robot_state="moved" if moved else "still", max_gyro_rads=round(gyro, 3),
                       sensor="ABC"[sensor], peak_kcps=round(float(fp.max())), lit_zones=len(lit),
                       geometric_azimuth_deg=round(az, 2), geometric_elevation_deg=round(el, 2), view_edge=edge,
                       calibrated_azimuth_deg=round(math.degrees(cal["azimuth_rad"]), 2) if cal else None,
                       calibrated_elevation_deg=round(math.degrees(cal["elevation_rad"]), 2) if cal else None,
                       leds=" ".join(map(str, leds)), pulses=len(brightest),
                       zones_a_frame_late=" ".join(f"{z}:{n}/{of}" for z, (n, of) in sorted(late.items()) if n))
            rows.append(row)
            print(f"      sensor {row['sensor']}: peak {row['peak_kcps']} kcps/SPAD over {len(lit)} zones; azimuth {az:+.1f}, "
                  f"elevation {el:+.1f} by geometry" + (" (edge of the view)" if edge else "")
                  + (f", {row['calibrated_azimuth_deg']:+.1f}, {row['calibrated_elevation_deg']:+.1f} calibrated" if cal else "")
                  + (f"; LED {row['leds']}" if leds else "; no LED read") + f"; {len(brightest)} pulses"
                  + (f", a frame late in zones {row['zones_a_frame_late']}" if row["zones_a_frame_late"] else ""))
        if not shown:
            print("      nothing bright stayed in view: a single pulse")
    print("frames of the LEDs' codes read:")
    for (robot, sensor), found in sorted(read.items()):
        for c in found:
            print(f"  {c['start'] - t0:6.1f} s {robot[:4]} {'ABC'[sensor]} {c['word']} "
                  + (f"LED {c['led']}" if c["led"] is not None else f"no LED ({c['errors']} bits from the nearest)"))
    if rows:
        a.out.mkdir(parents=True, exist_ok=True)
        stand.write_csv(a.out / f"{run}_freezes.csv", rows)
        print(f"wrote {a.out / (run + '_freezes.csv')}")


if __name__ == "__main__":
    main()
