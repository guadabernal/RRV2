"""The angle test: stand trials of an IR emitter, from the captures the website's Shape tab records.

    python shape/analysis/stand.py shape/data/runs/<run>.jsonl[.gz] [more captures...]

Each trial is a capture of its own (or, with python web/server.py --record shape, a stretch of the session's);
give every capture of the test, and ones with no trial in them are passed over. A trial says the robot and
sensor, and where the stand held the emitter, in the
sensor's frame (x along the sensor, y left, z up; azimuth = atan2(y, x), elevation = atan2(z, x); distance from
the sensor to the LED). For each trial this
  - checks the robot stayed still: encoders unchanged, gyro under 0.05 rad/s
  - takes the emitter's footprint: each zone's brightest frames less that zone's dark level
  - gives the footprint's bearing from the zone geometry alone, as shape/analysis/led.py does: 45/8 deg a
    zone, the centroid of the 3x3 zones round the brightest
Then for each robot, sensor and distance with three or more training placements (one emitter, robot still), it
fits the stand calibration (bearings.py) and gives its bearing to every placement the fit left out: each
training placement in turn, and the validation ones. The distances are fitted apart: up close an emitter lights
more of the sensor, and the same angle looks different.

Writes shape/figures/stand/<run>/, named after the first capture: trials.csv, bearings.csv, calibration.json and
bearings.png. Needs numpy and matplotlib.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import csv
import json
import math
from pathlib import Path
import sys
from types import SimpleNamespace

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1]), str(HERE)]      # rrv2, and bearings.py beside this
from rrv2.figures import COLUMN_IN, IEEE, INK, MUTED, robot_names  # noqa: E402
from rrv2.link.capture import load  # noqa: E402
from rrv2.link.fleet import IMU, STATE, TOF  # noqa: E402
import bearings  # noqa: E402

FIGURES = HERE.parent / "figures" / "stand"
STEP_DEG = 45.0 / 8         # one zone
STILL_RADS = 0.05           # gyro above this means the robot moved
MIN_PEAK = 50.0             # kcps/SPAD: a fainter footprint cannot calibrate (bearings.fit_calibration's floor)


def read(path: Path) -> list:
    """The capture's trials, each with its sensor's ToF frames and its robot's motion."""
    trials, open_, run = [], {}, path.name.split(".")[0]
    for r in load(path):
        event = r.get("event")
        if event == "trial" and r.get("action") == "start":
            fields = {k: v for k, v in r.items() if k not in ("event", "action", "host_time")}
            t = SimpleNamespace(**fields, start=r["host_time"], end=None, frames=[], counts=set(), gyro=0.0,
                                rebooted=False, run=run, key=(run, fields["trial"]))
            trials.append(t)
            open_[t.robot_id] = t
        elif event == "trial" and r.get("action") == "end":
            t = open_.pop(r.get("robot_id"), None)
            if t is not None:
                t.end = r["host_time"]
        elif event == "rx" and r.get("robot_id") in open_:
            t, kind, data = open_[r["robot_id"]], r["kind"], r["data"]
            if r.get("session_id") != t.session_id:
                t.rebooted = True
            elif kind == TOF and data.get("sensor") == t.sensor and data.get("resolution") == 64:
                t.frames.append((r["host_time"], data))
            elif kind == STATE:
                t.counts.add((data["encoder_left"], data["encoder_right"]))
            elif kind == IMU:
                t.gyro = max(t.gyro, float(np.linalg.norm(data["gyro_rads"])))
    for t in trials:
        if t.end is None:       # the server stopped without ending it
            t.end = t.frames[-1][0] if t.frames else t.start
    return trials


def footprint(t):
    """The emitter's light on each zone: the median of the brightest frames (2%, at least 3) less each zone's
    10th percentile: the emitters' frames are lit 5 to 7 bits in 15 (shape/transmitter/), so the dimmest tenth is dark."""
    if len(t.frames) < 15:
        return None
    amb = np.array([f["amb"] for _, f in t.frames], float)
    lit = np.maximum(amb - np.quantile(amb, 0.10, axis=0), 0.0)
    top = np.argsort(lit.sum(axis=1))[-max(3, math.ceil(0.02 * len(amb))):]
    return np.median(lit[top], axis=0)


def geometric(fp) -> tuple[float, float, bool]:
    """(azimuth, elevation, at the edge of the view) in degrees from the zone geometry alone, as led.py: the
    centroid of the 3x3 zones round the brightest, ignoring zones under 5% of it. Raw zone z is row z // 8
    (azimuth, + left) and column z % 8 (elevation, + up), as rrv2/sensing/pointcloud.py lays its rays."""
    grid = fp.reshape(8, 8)
    r, c = np.unravel_index(int(np.argmax(grid)), grid.shape)
    rows, cols = np.arange(max(0, r - 1), min(8, r + 2)), np.arange(max(0, c - 1), min(8, c + 2))
    w = grid[np.ix_(rows, cols)]
    w = np.where(w > 0.05 * grid[r, c], w, 0.0)
    az = float((w * (rows[:, None] - 3.5)).sum() / w.sum()) * STEP_DEG
    el = float((w * (3.5 - cols[None, :])).sum() / w.sum()) * STEP_DEG
    return az, el, bool(r in (0, 7) or c in (0, 7))


def calibration_use(t, fp) -> str:
    """'used', or why the trial cannot calibrate."""
    if not t.single_emitter:
        return "several emitters"
    if t.azimuth_deg is None:
        return "no placement"
    if t.rebooted or len(t.counts) > 1 or t.gyro > STILL_RADS:
        return "robot moved or rebooted"
    if fp is None or fp.max() < MIN_PEAK:
        return "footprint too faint"
    return "used"


def sample(t, fp) -> dict:
    """A trial as bearings.fit_calibration takes it."""
    s = dict(footprint=fp.tolist(), azimuth_deg=t.azimuth_deg, elevation_deg=t.elevation_deg or 0.0,
             single_emitter=True, robot_id=t.robot_id, sensor=t.sensor, trial_id=f"{t.run}:{t.trial}")
    if t.angle_sigma_deg is not None:
        s["angular_sigma_deg"] = t.angle_sigma_deg
    if t.distance_m:
        s["distance_m"] = t.distance_m
    return s


def placements(samples) -> set:
    return {(round(s["azimuth_deg"], 6), round(s["elevation_deg"], 6)) for s in samples}


def calibrate(trials, fps):
    """Per robot, sensor and distance: the calibration fitted on its training trials, and every used trial's
    bearing from a fit that left its placement out. Returns (models, rows of bearings.csv)."""
    groups = defaultdict(list)
    for t in trials:
        if t.use == "used":
            groups[(t.robot_id, t.sensor, t.distance_m)].append(t)
    models, rows = [], []
    for (robot, sensor, distance), group in sorted(groups.items(), key=lambda g: (g[0][0], g[0][1], g[0][2] or 0.0)):
        training = [t for t in group if t.role == "training"]
        train = [sample(t, fps[t.key]) for t in training]
        model = None
        if len(placements(train)) >= 3:
            model = dict(bearings.fit_calibration(train, robot, sensor), distance_m=distance)
            models.append(model)
        for t in group:
            if t.role == "training":
                rest = [s for s, u in zip(train, training) if (round(u.azimuth_deg, 6), round(u.elevation_deg or 0.0, 6))
                        != (round(t.azimuth_deg, 6), round(t.elevation_deg or 0.0, 6))]
                fit = bearings.fit_calibration(rest, robot, sensor) if len(placements(rest)) >= 3 else None
            else:
                fit = model
            az, el, edge = geometric(fps[t.key])
            row = dict(run=t.run, trial=t.trial, robot=robot, sensor="ABC"[sensor], role=t.role, distance_m=t.distance_m,
                       azimuth_deg=t.azimuth_deg, elevation_deg=t.elevation_deg or 0.0,
                       geometric_azimuth_deg=round(az, 2), geometric_elevation_deg=round(el, 2),
                       geometric_azimuth_error_deg=round(az - t.azimuth_deg, 2),
                       geometric_elevation_error_deg=round(el - (t.elevation_deg or 0.0), 2), view_edge=edge)
            if fit is not None:
                e = bearings.estimate_bearing(fps[t.key], fit)
                caz, cel = math.degrees(e["azimuth_rad"]), math.degrees(e["elevation_rad"])
                row.update(calibrated=e["calibrated"], calibrated_azimuth_deg=round(caz, 2),
                           calibrated_elevation_deg=round(cel, 2),
                           calibrated_azimuth_error_deg=round(caz - t.azimuth_deg, 2),
                           calibrated_elevation_error_deg=round(cel - (t.elevation_deg or 0.0), 2))
            rows.append(row)
    return models, rows


def rms(values) -> str:
    values = [v for v in values if v is not None]
    return f"{math.sqrt(sum(v * v for v in values) / len(values)):.2f} deg (n={len(values)})" if values else "-"


def write_csv(path: Path, rows: list[dict]):
    columns = list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=columns)
        w.writeheader()
        w.writerows(rows)


def draw(rows: list[dict], png: Path):
    """Bearing error against the stand's azimuth, per robot, sensor and distance: geometry alone (open) and
    calibrated with that placement left out of the fit (filled)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    groups = defaultdict(list)
    for r in rows:
        groups[(r["robot"], r["sensor"], r["distance_m"] or 0.0)].append(r)
    robots = sorted({robot for robot, _, _ in groups})
    names = dict(zip(robots, robot_names(len(robots))))
    with matplotlib.rc_context(IEEE):
        fig, axes = plt.subplots(len(groups), 1, figsize=(COLUMN_IN, 1.8 * len(groups)), squeeze=False,
                                 layout="constrained")
        for ax, ((robot, sensor, distance), group) in zip(axes[:, 0], sorted(groups.items())):
            ax.axhline(0, color=MUTED, linewidth=0.5)
            for role, marker in (("training", "o"), ("validation", "s")):
                g = [r for r in group if r["role"] == role]
                ax.scatter([r["azimuth_deg"] for r in g], [r["geometric_azimuth_error_deg"] for r in g], s=10,
                           marker=marker, facecolors="none", edgecolors=MUTED, linewidths=0.6,
                           label=f"Geometry, {role}")
                c = [r for r in g if r.get("calibrated_azimuth_error_deg") is not None]
                ax.scatter([r["azimuth_deg"] for r in c], [r["calibrated_azimuth_error_deg"] for r in c], s=10,
                           marker=marker, color=INK, label=f"Calibrated, {role}")
            ax.set_title(f"{names[robot]}, sensor {sensor}" + (f", {100 * distance:g} cm" if distance else ""))
            ax.set_ylabel("Azimuth error (deg)")
        axes[-1, 0].set_xlabel("Stand azimuth, + left (deg)")
        fig.legend(*axes[0, 0].get_legend_handles_labels(), loc="outside lower center", ncols=2)
        fig.savefig(png)
        plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("captures", type=Path, nargs="+")
    ap.add_argument("--out", type=Path, default=FIGURES, help="folder for the run's folder (default: shape/figures/stand)")
    a = ap.parse_args()
    trials = [t for capture in sorted(a.captures) for t in read(capture)]
    if not trials:
        raise SystemExit("no trials in these captures (start and end them on the Shape tab)")
    run = trials[0].run
    out = a.out / run
    out.mkdir(parents=True, exist_ok=True)

    fps, table = {}, []
    print(f"{len(trials)} trials in {len({t.run for t in trials})} captures, from {run}")
    for t in trials:
        fp = fps[t.key] = footprint(t)
        t.use = calibration_use(t, fp)
        geo = geometric(fp) if fp is not None and fp.max() > 0 else None
        still = "rebooted" if t.rebooted else "moved" if len(t.counts) > 1 or t.gyro > STILL_RADS else "still"
        table.append(dict(run=t.run, trial=t.trial, robot=t.robot_id, sensor="ABC"[t.sensor], role=t.role,
                          single_emitter=t.single_emitter, distance_m=t.distance_m, azimuth_deg=t.azimuth_deg,
                          elevation_deg=t.elevation_deg, seconds=round(t.end - t.start, 1), frames=len(t.frames),
                          robot_state=still, max_gyro_rads=round(t.gyro, 3),
                          peak_kcps=round(float(fp.max())) if fp is not None else None,
                          lit_zones=int((fp >= 0.25 * fp.max()).sum()) if fp is not None and fp.max() > 0 else None,
                          geometric_azimuth_deg=round(geo[0], 2) if geo else None,
                          geometric_elevation_deg=round(geo[1], 2) if geo else None,
                          calibration=t.use, note=t.note))
        r = table[-1]
        print(f"  trial {t.trial:>3} {t.robot_id[-4:]} {r['sensor']}"
              + (f" at {100 * t.distance_m:g} cm" if t.distance_m else "")
              + f": {r['seconds']} s, {r['frames']} frames, robot {still}"
              + (f"; peak {r['peak_kcps']} kcps/SPAD over {r['lit_zones']} zones" if fp is not None else "")
              + (f"; stand az {t.azimuth_deg:+.1f}, geometry {geo[0]:+.1f}" if geo and t.azimuth_deg is not None else "")
              + ("" if t.use == "used" else f"; not for calibration: {t.use}"))
    write_csv(out / "trials.csv", table)

    models, rows = calibrate(trials, fps)
    if rows:
        write_csv(out / "bearings.csv", rows)
        draw(rows, out / "bearings.png")
        print("bearing error, RMS (calibrated: each placement left out of its fit)")
        for (robot, sensor, distance) in sorted({(r["robot"], r["sensor"], r["distance_m"] or 0.0) for r in rows}):
            for role in ("training", "validation"):
                g = [r for r in rows if (r["robot"], r["sensor"], r["distance_m"] or 0.0, r["role"]) == (robot, sensor, distance, role)]
                if g:
                    print(f"  {robot} {sensor} {100 * distance:g} cm {role}: azimuth geometry {rms([r['geometric_azimuth_error_deg'] for r in g])}, "
                          f"calibrated {rms([r.get('calibrated_azimuth_error_deg') for r in g])}; elevation geometry "
                          f"{rms([r['geometric_elevation_error_deg'] for r in g])}, "
                          f"calibrated {rms([r.get('calibrated_elevation_error_deg') for r in g])}")
    if models:
        bundle = dict(schema=bearings.BUNDLE_SCHEMA, calibrations=models, source_captures=sorted({t.run for t in trials}))
        (out / "calibration.json").write_text(json.dumps(bundle, indent=1, allow_nan=False) + "\n", encoding="utf-8")
    else:
        print("no calibration: it needs three or more training placements of one robot's sensor at one distance "
              "(one emitter, robot still, footprint peak at least 50 kcps/SPAD)")

    print(f"wrote {out}")


if __name__ == "__main__":
    main()
