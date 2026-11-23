"""Stand trials of the IR emitters, from a shape capture: python web/server.py --record shape, then the Shape tab.

    python shape/analysis/stand.py shape/data/runs/<run>.jsonl[.gz] [--slot-ms MS] [--min-rise K]
                                   [--transmitter <run>_transmitter.csv]

A trial marks a stretch of the capture: the robot and sensor, the emitter's period, and where the stand held
the emitter, in the sensor's frame (x along the sensor, y left, z up; azimuth = atan2(y, x), elevation =
atan2(z, x); distance from the sensor to the LED). For each trial this
  - decodes the trial sensor's frames afresh with rrv2/sensing/ir.py, as the page did live, or with the slot
    and min rise given here: the IDs confirmed, how soon the emitter's own was, whether the light was too broad
  - checks the robot stayed still: encoders unchanged, gyro under 0.05 rad/s
  - takes the emitter's footprint: each zone's brightest frames less that zone's dark level
  - gives the footprint's bearing from the zone geometry alone, as shape/analysis/led.py does: 45/8 deg a
    zone, the centroid of the 3x3 zones round the brightest
Then for each robot and sensor with three or more training placements (one emitter, robot still), it fits the
stand calibration (bearings.py) and gives its bearing to every placement the fit left out: each training
placement in turn, and the validation ones.

Test 1, --transmitter: the CSV shape/transmitter/log.py wrote beside the capture (used without asking when it is
there), a row per switch of the emitter, host_time_s and level (1 on, 0 off) on this PC's clock. Every rising edge the decoder found, in each zone the emitter lit, goes on the PC's
clock (device ms plus the offset of the trial's least-delayed frame, so frame latency is left in) and is matched
to the nearest rising edge the transmitter logged.

Writes shape/figures/stand/<run>/: trials.csv, bearings.csv, calibration.json, bearings.png and, with
--transmitter, timing.csv. Needs numpy and matplotlib.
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
sys.path[:0] = [str(HERE.parents[1]), str(HERE)]      # rrv2, and bearings.py and style.py beside this
from rrv2.link.capture import load  # noqa: E402
from rrv2.link.fleet import IMU, STATE, TOF  # noqa: E402
from rrv2.sensing.ir import AmbientDecoder, trial_config  # noqa: E402
import bearings  # noqa: E402
from style import COLUMN_IN, IEEE, INK, MUTED  # noqa: E402

FIGURES = HERE.parent / "figures" / "stand"
STEP_DEG = 45.0 / 8         # one zone
STILL_RADS = 0.05           # gyro above this means the robot moved
MIN_PEAK = 50.0             # kcps/SPAD: a fainter footprint cannot calibrate (bearings.fit_calibration's floor)
MATCH_S = 0.25              # a decoded edge further than this from every transmitter edge is unmatched


def read(path: Path) -> list:
    """The capture's trials, each with its sensor's ToF frames and its robot's motion."""
    trials, open_ = [], {}
    for r in load(path):
        event = r.get("event")
        if event == "trial" and r.get("action") == "start":
            fields = {k: v for k, v in r.items() if k not in ("event", "action", "host_time")}
            t = SimpleNamespace(**fields, start=r["host_time"], end=None, frames=[], counts=set(), gyro=0.0,
                                rebooted=False, live={})
            trials.append(t)
            open_[t.robot_id] = t
        elif event == "trial" and r.get("action") == "end":
            t = open_.pop(r.get("robot_id"), None)
            if t is not None:
                t.end, t.live = r["host_time"], r.get("confirmed", {})
        elif event == "rx" and r.get("robot_id") in open_:
            t, kind, data = open_[r["robot_id"]], r["kind"], r["data"]
            if r.get("session_id") != t.session_id:
                t.rebooted = True
            elif kind == TOF and data.get("sensor") == t.sensor and data.get("resolution") == 64:
                t.frames.append((r["host_time"], dict(amb=data["amb"], seq=data["seq"], esp_millis=data["esp_millis"],
                                                      ranging_hz=data.get("ranging_hz"))))
            elif kind == STATE:
                t.counts.add((data["encoder_left"], data["encoder_right"]))
            elif kind == IMU:
                t.gyro = max(t.gyro, float(np.linalg.norm(data["gyro_rads"])))
    for t in trials:
        if t.end is None:       # the server stopped without ending it
            t.end = t.frames[-1][0] if t.frames else t.start
    return trials


def decode(t, slot_ms: float | None, min_rise: float | None):
    """The decoder over the trial's frames: the IDs it confirmed, when it first confirmed the emitter's own (s
    after the trial started), whether any track was too broad to place, and each zone's rising edges (device ms)."""
    decoder = AmbientDecoder(trial_config(slot_ms or t.slot_ms, t.periods, min_rise or t.min_rise))
    confirmed, first, broad = set(), None, False
    edges, last = defaultdict(list), [None] * 64
    for host, frame in t.frames:
        out = decoder.feed(frame)
        for track in out["tracks"]:
            broad |= "broad_spatial_footprint" in track["quality"]
            if track["state"] == "confirmed":
                confirmed.add(track["period_slots"])
                if track["period_slots"] == t.period_slots and first is None:
                    first = host - t.start
        for z, zone in enumerate(decoder.zones):
            if zone.edges and zone.edges[-1] is not last[z]:
                last[z] = zone.edges[-1]
                edges[z].append(zone.edges[-1][0])
    others = [p for p in confirmed if p != t.period_slots]
    outcome = ("no frames" if not t.frames else "wrong" if others else "matched" if t.period_slots in confirmed
               else "broad" if broad else "unconfirmed")
    return SimpleNamespace(confirmed=sorted(confirmed), first=first, broad=broad, edges=edges, outcome=outcome)


def footprint(t):
    """The emitter's light on each zone: the median of the brightest frames (2%, at least 3) less each zone's
    10th percentile. A P=21 emitter is on under 5% of the time, so a higher percentile would miss it."""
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
             single_emitter=True, robot_id=t.robot_id, sensor=t.sensor, trial_id=str(t.trial))
    if t.angle_sigma_deg is not None:
        s["angular_sigma_deg"] = t.angle_sigma_deg
    if t.distance_m:
        s["distance_m"] = t.distance_m
    return s


def placements(samples) -> set:
    return {(round(s["azimuth_deg"], 6), round(s["elevation_deg"], 6)) for s in samples}


def calibrate(trials, fps):
    """Per robot and sensor: the calibration fitted on its training trials, and every used trial's bearing from a
    fit that left its placement out. Returns (models, rows of bearings.csv)."""
    groups = defaultdict(list)
    for t in trials:
        if t.use == "used":
            groups[(t.robot_id, t.sensor)].append(t)
    models, rows = [], []
    for (robot, sensor), group in sorted(groups.items()):
        training = [t for t in group if t.role == "training"]
        train = [sample(t, fps[t.trial]) for t in training]
        model = None
        if len(placements(train)) >= 3:
            model = bearings.fit_calibration(train, robot, sensor)
            models.append(model)
        for t in group:
            if t.role == "training":
                rest = [s for s, u in zip(train, training) if (round(u.azimuth_deg, 6), round(u.elevation_deg or 0.0, 6))
                        != (round(t.azimuth_deg, 6), round(t.elevation_deg or 0.0, 6))]
                fit = bearings.fit_calibration(rest, robot, sensor) if len(placements(rest)) >= 3 else None
            else:
                fit = model
            az, el, edge = geometric(fps[t.trial])
            row = dict(trial=t.trial, robot=robot, sensor="ABC"[sensor], role=t.role, distance_m=t.distance_m,
                       azimuth_deg=t.azimuth_deg, elevation_deg=t.elevation_deg or 0.0,
                       geometric_azimuth_deg=round(az, 2), geometric_elevation_deg=round(el, 2),
                       geometric_azimuth_error_deg=round(az - t.azimuth_deg, 2),
                       geometric_elevation_error_deg=round(el - (t.elevation_deg or 0.0), 2), view_edge=edge)
            if fit is not None:
                e = bearings.estimate_bearing(fps[t.trial], fit)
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


def timing(trials, fps, decoded, path: Path):
    """Rows of timing.csv: per trial and lit zone, how far the decoded rising edges fall from the transmitter's."""
    with path.open(newline="", encoding="utf-8") as fh:
        tx = np.array(sorted(float(r["host_time_s"]) for r in csv.DictReader(fh) if float(r["level"]) > 0.5))
    rows = []
    if not len(tx):
        return rows
    for t in trials:
        fp, d = fps.get(t.trial), decoded[t.trial]
        if fp is None or not t.frames:
            continue
        offset = min(host - f["esp_millis"] / 1000 for host, f in t.frames)
        for z in np.flatnonzero(fp >= 0.25 * fp.max()):
            e = np.array(d.edges.get(int(z), [])) / 1000 + offset
            if not len(e):
                continue
            i = np.clip(np.searchsorted(tx, e), 1, len(tx) - 1)
            nearest = np.where(np.abs(e - tx[i - 1]) < np.abs(e - tx[i]), tx[i - 1], tx[i])
            err = (e - nearest)[np.abs(e - nearest) <= MATCH_S] * 1000
            rows.append(dict(trial=t.trial, sensor="ABC"[t.sensor], zone=int(z), row=int(z) // 8, col=int(z) % 8,
                             decoded_edges=len(e), matched=len(err),
                             median_ms=round(float(np.median(err)), 1) if len(err) else None,
                             spread_ms=round(float(np.percentile(np.abs(err - np.median(err)), 90)), 1) if len(err) else None))
    return rows


def write_csv(path: Path, rows: list[dict]):
    columns = list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=columns)
        w.writeheader()
        w.writerows(rows)


def draw(rows: list[dict], png: Path):
    """Bearing error against the stand's azimuth, per robot and sensor: geometry alone (open) and calibrated
    with that placement left out of the fit (filled)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    groups = defaultdict(list)
    for r in rows:
        groups[(r["robot"], r["sensor"])].append(r)
    with matplotlib.rc_context(IEEE):
        fig, axes = plt.subplots(len(groups), 1, figsize=(COLUMN_IN, 1.6 * len(groups)), squeeze=False,
                                 layout="constrained")
        for ax, ((robot, sensor), group) in zip(axes[:, 0], sorted(groups.items())):
            ax.axhline(0, color=MUTED, linewidth=0.5)
            for role, marker in (("training", "o"), ("validation", "s")):
                g = [r for r in group if r["role"] == role]
                ax.scatter([r["azimuth_deg"] for r in g], [r["geometric_azimuth_error_deg"] for r in g], s=10,
                           marker=marker, facecolors="none", edgecolors=MUTED, linewidths=0.6,
                           label=f"geometry, {role}")
                c = [r for r in g if r.get("calibrated_azimuth_error_deg") is not None]
                ax.scatter([r["azimuth_deg"] for r in c], [r["calibrated_azimuth_error_deg"] for r in c], s=10,
                           marker=marker, color=INK, label=f"calibrated, {role}")
            ax.set_title(f"{robot} sensor {sensor}")
            ax.set_ylabel("azimuth error (deg)")
            ax.spines[["top", "right"]].set_visible(False)
        axes[-1, 0].set_xlabel("stand azimuth (deg, + left)")
        fig.legend(*axes[0, 0].get_legend_handles_labels(), loc="outside lower center", ncols=2, frameon=False,
                   fontsize=6)
        fig.savefig(png)
        plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("capture", type=Path)
    ap.add_argument("--slot-ms", type=float, help="decode with this slot instead of each trial's")
    ap.add_argument("--min-rise", type=float, help="decode with this min rise (kcps/SPAD) instead of each trial's")
    ap.add_argument("--transmitter", type=Path, help="the transmitter's log of its edges, for Test 1 "
                    "(default: <run>_transmitter.csv beside the capture, if there)")
    ap.add_argument("--out", type=Path, default=FIGURES, help="folder for the run's folder (default: shape/figures/stand)")
    a = ap.parse_args()
    run = a.capture.name.split(".")[0]
    trials = read(a.capture)
    if not trials:
        raise SystemExit(f"{run}: no trials (start and end them on the Shape tab)")
    out = a.out / run
    out.mkdir(parents=True, exist_ok=True)

    fps, decoded, table = {}, {}, []
    print(f"{run}: {len(trials)} trials")
    for t in trials:
        d = decoded[t.trial] = decode(t, a.slot_ms, a.min_rise)
        fp = fps[t.trial] = footprint(t)
        t.use = calibration_use(t, fp)
        geo = geometric(fp) if fp is not None and fp.max() > 0 else None
        still = "rebooted" if t.rebooted else "moved" if len(t.counts) > 1 or t.gyro > STILL_RADS else "still"
        table.append(dict(trial=t.trial, robot=t.robot_id, sensor="ABC"[t.sensor], period_slots=t.period_slots,
                          slot_ms=a.slot_ms or t.slot_ms, min_rise=a.min_rise or t.min_rise, role=t.role,
                          single_emitter=t.single_emitter, distance_m=t.distance_m, azimuth_deg=t.azimuth_deg,
                          elevation_deg=t.elevation_deg, seconds=round(t.end - t.start, 1), frames=len(t.frames),
                          robot_state=still, max_gyro_rads=round(t.gyro, 3), outcome=d.outcome,
                          confirmed=" ".join(f"P{p}" for p in d.confirmed),
                          live_confirmed=" ".join(f"P{p}" for p in t.live.get("ABC"[t.sensor], [])),
                          confirmed_after_s=round(d.first, 1) if d.first is not None else None,
                          peak_kcps=round(float(fp.max())) if fp is not None else None,
                          lit_zones=int((fp >= 0.25 * fp.max()).sum()) if fp is not None and fp.max() > 0 else None,
                          geometric_azimuth_deg=round(geo[0], 2) if geo else None,
                          geometric_elevation_deg=round(geo[1], 2) if geo else None,
                          calibration=t.use, note=t.note))
        r = table[-1]
        print(f"  trial {t.trial:>3} {t.robot_id[-4:]} {r['sensor']} P{t.period_slots}: {d.outcome}"
              + (f" in {d.first:.1f} s" if d.first is not None else "")
              + (f", also {r['confirmed']}" if d.outcome == "wrong" else "")
              + f"; {r['seconds']} s, {r['frames']} frames, robot {still}"
              + (f"; peak {r['peak_kcps']} kcps/SPAD over {r['lit_zones']} zones" if fp is not None else "")
              + (f"; stand az {t.azimuth_deg:+.1f}, geometry {geo[0]:+.1f}" if geo and t.azimuth_deg is not None else "")
              + ("" if t.use == "used" else f"; not for calibration: {t.use}"))
    write_csv(out / "trials.csv", table)
    outcomes = defaultdict(int)
    for r in table:
        outcomes[r["outcome"]] += 1
    print("  outcomes: " + ", ".join(f"{k} {v}" for k, v in sorted(outcomes.items())))

    models, rows = calibrate(trials, fps)
    if rows:
        write_csv(out / "bearings.csv", rows)
        draw(rows, out / "bearings.png")
        print("bearing error, RMS (calibrated: each placement left out of its fit)")
        for (robot, sensor) in sorted({(r["robot"], r["sensor"]) for r in rows}):
            for role in ("training", "validation"):
                g = [r for r in rows if (r["robot"], r["sensor"], r["role"]) == (robot, sensor, role)]
                if g:
                    print(f"  {robot} {sensor} {role}: azimuth geometry {rms([r['geometric_azimuth_error_deg'] for r in g])}, "
                          f"calibrated {rms([r.get('calibrated_azimuth_error_deg') for r in g])}; elevation geometry "
                          f"{rms([r['geometric_elevation_error_deg'] for r in g])}, "
                          f"calibrated {rms([r.get('calibrated_elevation_error_deg') for r in g])}")
    if models:
        bundle = dict(schema=bearings.BUNDLE_SCHEMA, calibrations=models, source_capture=a.capture.name)
        (out / "calibration.json").write_text(json.dumps(bundle, indent=1, allow_nan=False) + "\n", encoding="utf-8")
    else:
        print("no calibration: it needs three or more training placements of one robot's sensor "
              "(one emitter, robot still, footprint peak at least 50 kcps/SPAD)")

    transmitter = a.transmitter or a.capture.with_name(run + "_transmitter.csv")
    if a.transmitter or transmitter.exists():
        rows = timing(trials, fps, decoded, transmitter)
        if rows:
            write_csv(out / "timing.csv", rows)
            err = [r["median_ms"] for r in rows if r["median_ms"] is not None]
            print(f"edge timing against the transmitter: {len(rows)} trial zones; per-zone median offsets from "
                  f"{min(err):+.0f} to {max(err):+.0f} ms (median {np.median(err):+.0f} ms)" if err
                  else "edge timing: no decoded edge matched a transmitter edge")
        else:
            print("edge timing: nothing to compare (no transmitter rising edges, or no decoded edges)")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
