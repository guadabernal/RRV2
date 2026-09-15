#!/usr/bin/env python3
"""Trial analysis — layer differencing + per-trial metrics. CSV-only, no
hardware. Prints a table and writes data/<trial_id>/metrics.csv.

Metrics (definitions in README §"Analysis metrics"; the marker channel is
signal_per_spad for tape and Δambient_per_spad for the LED):

- marker zone set + core blob, from the S3−S2 delta in the marker channel
- contrast ratio, marker zones vs background zones
- blob centroid (raw + display coords) and bearing/elevation in degrees
- contamination count: above-threshold neighbours of the core blob (blooming)
- target_status distribution, marker vs background zones (S3)
- nb_spads_enabled delta (S3−S2) in marker zones
- distance error in tape zones vs recorded ground-truth distance_m
- AMBIENT-LEAK CHECK (tape): ambient in the tape zones must be statistically
  identical between S2 (covered) and S3 (exposed) — tape emits nothing. A
  rise means active-measurement light is leaking into the ambient window
  (SPAD recovery at very high return rates being the plausible mechanism) and
  the two-markers-are-independent-channels assumption needs qualifying at
  high signal levels. Reported PASS/FAIL with the numbers (permutation test).

Usage:
  python analyze.py ../data/<trial_id> [--transform NAME] [--out metrics.csv]
                    [--threshold KCPS]

The `top_zones_by_delta` metric is always reported, detection or not, so a
too-high threshold is a number you read off and pass back via --threshold —
never a dead end.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from orient import apply_transform, load_orientation
from plot_grid import (AMB_COLS, DIST_COLS, SIG_COLS, SPAD_COLS, STATUS_COLS,
                       ZONES, SIDE, load_trial_dir, phase_medians,
                       rows_for_grid, usable)

# FoV geometry: 45° x 45° (the frame is ~2*tan(22.5°) ≈ 0.83 x distance wide);
# one of the 8 columns/rows subtends ≈ 45/8 = 5.625° ≈ 0.10 x distance.
DEG_PER_CELL = 45.0 / 8.0

# detection thresholds: delta must clear max(K_MAD * MAD(delta), floor)
K_MAD = 8.0
SIG_FLOOR_KCPS = 250.0
AMB_FLOOR_KCPS = 8.0

CORE_FRACTION = 0.5      # zones above this fraction of the peak delta = core blob


# ---------------------------------------------------------------------------
# generic helpers (importable)
# ---------------------------------------------------------------------------

def scene_medians(df: pd.DataFrame) -> dict[str, dict[str, np.ndarray]]:
    """{scene_state: channel medians} using the first phase per state —
    identical row selection to plot_grid."""
    return {state: phase_medians(df, phase)
            for state, phase in rows_for_grid(df, None)}


def layer_diffs(df: pd.DataFrame) -> dict[str, dict[str, np.ndarray]]:
    """S1−S0 / S2−S1 / S3−S2 per channel, for the layers present."""
    med = scene_medians(df)
    out = {}
    for hi, lo in [("S1", "S0"), ("S2", "S1"), ("S3", "S2")]:
        if hi in med and lo in med:
            out[f"{hi}-{lo}"] = {k: med[hi][k] - med[lo][k] for k in med[hi]}
    return out


def detect_marker_zones(delta: np.ndarray, floor: float):
    """Marker detection on the CENTERED delta.

    The median of the delta is removed first and detection runs on the
    residual — this makes the detector immune to a grid-wide offset (a bright
    LED also raises ambient in *every* zone via diffuse room bounce; without
    centering that uniform rise would make all 64 zones 'marker zones'). The
    removed offset is returned so it can be reported as its own metric.

    Returns (detected, core, thresh, resid, offset); core is restricted to
    detected zones at >= CORE_FRACTION of the peak |residual|.
    """
    delta = np.asarray(delta, dtype=float)
    offset = float(np.median(delta))
    resid = delta - offset
    mad = float(np.median(np.abs(resid)))
    thresh = max(K_MAD * mad, floor)
    detected = np.where(np.abs(resid) > thresh)[0]
    if detected.size == 0:
        return detected, np.array([], dtype=int), thresh, resid, offset
    peak = float(np.max(np.abs(resid[detected])))
    core = detected[np.abs(resid[detected]) >= CORE_FRACTION * peak]
    return detected, core, thresh, resid, offset


def neighbours_of(zones: np.ndarray) -> set[int]:
    """8-connected neighbours in the physical grid (dihedral transforms
    preserve adjacency, so raw coordinates are fine)."""
    out = set()
    for z in zones:
        r, c = divmod(int(z), SIDE)
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                rr, cc = r + dr, c + dc
                if 0 <= rr < SIDE and 0 <= cc < SIDE and (dr or dc):
                    out.add(rr * SIDE + cc)
    return out - set(int(z) for z in zones)


def centroid_and_bearing(delta: np.ndarray, zones: np.ndarray, tf_name: str):
    """Delta-weighted centroid over the detected zones; bearing/elevation in
    scene orientation (display coords; viewpoint: from behind the sensor,
    looking out along its optical axis; +bearing = right, +elevation = up)."""
    w = np.abs(np.asarray(delta, dtype=float)[zones])
    w = w / w.sum()
    rows = zones // SIDE
    cols = zones % SIDE
    raw_r, raw_c = float((rows * w).sum()), float((cols * w).sum())

    # map the raw centroid through the transform via the index grid
    disp_idx = apply_transform(np.arange(ZONES).reshape(SIDE, SIDE), tf_name)
    disp_pos = {int(disp_idx[r, c]): (r, c) for r in range(SIDE) for c in range(SIDE)}
    disp_pts = np.array([disp_pos[int(z)] for z in zones], dtype=float)
    disp_r = float((disp_pts[:, 0] * w).sum())
    disp_c = float((disp_pts[:, 1] * w).sum())

    bearing = (disp_c - (SIDE - 1) / 2.0) * DEG_PER_CELL
    elevation = ((SIDE - 1) / 2.0 - disp_r) * DEG_PER_CELL
    return (raw_r, raw_c), (disp_r, disp_c), bearing, elevation


def permutation_test(a: np.ndarray, b: np.ndarray, n_perm: int = 5000,
                     seed: int = 42) -> float:
    """Two-sided permutation test on the difference of medians (numpy-only)."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    obs = abs(float(np.median(b) - np.median(a)))
    pooled = np.concatenate([a, b])
    rng = np.random.default_rng(seed)
    hits = 0
    for _ in range(n_perm):
        perm = rng.permutation(pooled)
        d = abs(float(np.median(perm[len(a):]) - np.median(perm[:len(a)])))
        if d >= obs:
            hits += 1
    return (hits + 1) / (n_perm + 1)


# ---------------------------------------------------------------------------
# the per-trial metric run
# ---------------------------------------------------------------------------

def analyze_trial(trial_dir: Path, transform: str | None = None,
                  out_csv: Path | None = None,
                  floor_override: float | None = None) -> list[dict]:
    df, meta = load_trial_dir(trial_dir)
    tf_name = transform or load_orientation()
    marker_type = str(meta.get("trial", {}).get("marker_type", "none"))
    metrics: list[dict] = []

    def add(metric, value, unit="", detail=""):
        metrics.append({"metric": metric, "value": value, "unit": unit,
                        "detail": detail})

    add("marker_type", marker_type)
    add("orientation_transform", tf_name)
    add("drift_flagged", int((usable(df).drift_flag.astype(int) != 0).any()))

    med = scene_medians(df)
    if "S3" not in med or "S2" not in med:
        add("ERROR", "trial lacks S2/S3 layers — no marker metrics possible")
        _emit(metrics, trial_dir, out_csv)
        return metrics

    # -- marker detection in the marker channel -----------------------------
    if marker_type == "led":
        delta = med["S3"]["amb"] - med["S2"]["amb"]
        channel, default_floor = "d_ambient S3-S2", AMB_FLOOR_KCPS
    else:
        delta = med["S3"]["sig"] - med["S2"]["sig"]
        channel, default_floor = "d_signal S3-S2", SIG_FLOOR_KCPS
    floor = default_floor if floor_override is None else float(floor_override)

    detected, core, thresh, resid, offset = detect_marker_zones(delta, floor)
    add("detection_channel", channel, "kcps/SPAD")
    add("detection_threshold", round(thresh, 1), "kcps/SPAD",
        f"max({K_MAD}*MAD, {floor:g}"
        + (" — --threshold override" if floor_override is not None else "")
        + ") on the centered delta")
    add("channel_offset", round(offset, 2), "kcps/SPAD",
        "grid-wide median delta removed before detection (LED: diffuse room bounce)")

    # Always reported, detection or not: a too-high threshold must be a number
    # you read off and adjust, never a dead end at the bench.
    order = np.argsort(np.abs(resid))[::-1][:8]
    add("top_zones_by_delta",
        " ".join(f"z{int(z)}:{resid[int(z)]:+.1f}" for z in order), "kcps/SPAD",
        "top 8 |centered delta| — recalibrate --threshold from these")

    add("marker_zones", " ".join(map(str, detected.tolist())) or "NONE", "",
        "raw zone indices")
    add("core_zones", " ".join(map(str, core.tolist())) or "NONE", "",
        f">= {CORE_FRACTION:.0%} of peak delta")

    if detected.size == 0:
        add("ERROR", "no marker zones detected — read top_zones_by_delta above "
                     "and rerun with a lower --threshold")
        _emit(metrics, trial_dir, out_csv)
        return metrics

    background = np.setdiff1d(np.arange(ZONES),
                              np.union1d(detected, list(neighbours_of(detected))))

    # -- contrast ------------------------------------------------------------
    if background.size == 0:
        add("contrast_ratio", "UNDEFINED", "",
            "background empty — marker + neighbour ring covers the whole grid")
    elif marker_type == "led":
        bg_spread = max(float(np.median(np.abs(resid[background]))), 0.5)
        contrast = float(np.median(resid[detected])) / bg_spread
        add("contrast_ratio", round(contrast, 1), "",
            "median marker d_ambient residual / median |background residual|")
    else:
        bg = float(np.median(med["S3"]["sig"][background]))
        contrast = float(np.median(med["S3"]["sig"][detected])) / max(bg, 1e-9)
        add("contrast_ratio", round(contrast, 1), "",
            "median marker signal / median background signal (S3)")

    # -- geometry ------------------------------------------------------------
    (raw_r, raw_c), (disp_r, disp_c), bearing, elevation = \
        centroid_and_bearing(resid, detected, tf_name)
    add("centroid_raw", f"({raw_r:.2f},{raw_c:.2f})", "zone (row,col)")
    add("centroid_display", f"({disp_r:.2f},{disp_c:.2f})", "zone (row,col)",
        f"transform {tf_name}")
    add("bearing", round(bearing, 2), "deg", "+right, viewpoint: behind sensor")
    add("elevation", round(elevation, 2), "deg", "+up")

    # -- contamination (blooming) -------------------------------------------
    ring = np.array(sorted(neighbours_of(core)), dtype=int)
    contaminated = ring[np.abs(resid[ring]) > thresh] if ring.size else ring
    add("contamination_count", int(contaminated.size), "zones",
        "core-adjacent zones pushed above the detection threshold")
    add("contaminated_zones", " ".join(map(str, contaminated.tolist())) or "NONE")

    # -- status distribution + SPAD delta ------------------------------------
    s3_rows = usable(df)[usable(df).scene_state == "S3"]
    s3_rows = s3_rows[s3_rows.phase_name == s3_rows.phase_name.iloc[0]]
    status = s3_rows[STATUS_COLS].to_numpy(dtype=float)
    add("status_marker", _dist_str(status[:, detected]), "",
        "target_status distribution in marker zones (S3)")
    add("status_background",
        _dist_str(status[:, background]) if background.size else "UNDEFINED (empty background)")
    spad_delta = med["S3"]["spads"][detected] - med["S2"]["spads"][detected]
    add("nb_spads_delta", round(float(np.median(spad_delta)), 0), "SPADs",
        "median over marker zones, S3-S2 (LED blinding shows as a drop)")

    # -- distance error (tape) ----------------------------------------------
    if marker_type == "tape":
        gt_mm = float(s3_rows.distance_m.iloc[0]) * 1000.0
        dist = s3_rows[DIST_COLS].to_numpy(dtype=float)[:, detected]
        stat = status[:, detected]
        valid = dist[stat == 5]
        if valid.size:
            err = valid - gt_mm
            add("distance_error_mean", round(float(err.mean()), 1), "mm",
                f"tape zones vs ground truth {gt_mm:.0f} mm")
            add("distance_error_std", round(float(err.std()), 1), "mm")
        else:
            add("distance_error_mean", "NO_VALID_RETURNS", "mm",
                "no status-5 returns in marker zones")

    # -- ambient-leak check (tape) -------------------------------------------
    if marker_type == "tape":
        s2_rows = usable(df)[usable(df).scene_state == "S2"]
        s2_rows = s2_rows[s2_rows.phase_name == s2_rows.phase_name.iloc[0]]
        amb_s2 = s2_rows[AMB_COLS].to_numpy(dtype=float)[:, detected].mean(axis=1)
        amb_s3 = s3_rows[AMB_COLS].to_numpy(dtype=float)[:, detected].mean(axis=1)
        d_amb = float(np.median(amb_s3) - np.median(amb_s2))
        p = permutation_test(amb_s2, amb_s3)
        leak = d_amb > 2.0 and p < 0.05  # a *rise* that is statistically real
        add("ambient_leak_check", "FAIL" if leak else "PASS", "",
            f"tape-zone ambient S3 vs S2: d_median={d_amb:+.2f} kcps/SPAD, "
            f"p={p:.4f} (perm. test, n=5000); FAIL = active light leaking "
            f"into the ambient window — channels not independent at high signal")
        add("ambient_leak_d_median", round(d_amb, 3), "kcps/SPAD")
        add("ambient_leak_p_value", round(p, 4))

    _emit(metrics, trial_dir, out_csv)
    return metrics


def _dist_str(status_block: np.ndarray) -> str:
    vals, counts = np.unique(status_block[np.isfinite(status_block)].astype(int),
                             return_counts=True)
    total = counts.sum()
    return " ".join(f"{v}:{c / total:.0%}" for v, c in
                    sorted(zip(vals.tolist(), counts.tolist()),
                           key=lambda t: -t[1]))


def _emit(metrics: list[dict], trial_dir: Path, out_csv: Path | None):
    width = max(len(m["metric"]) for m in metrics)
    print(f"\n== metrics: {trial_dir.name} ==")
    for m in metrics:
        unit = f" {m['unit']}" if m["unit"] else ""
        detail = f"   ({m['detail']})" if m["detail"] else ""
        print(f"  {m['metric']:<{width}}  {m['value']}{unit}{detail}")
    out = out_csv or (trial_dir / "metrics.csv")
    pd.DataFrame(metrics).to_csv(out, index=False)
    print(f"\n[analyze] wrote {out}")


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("trial_dir", type=Path, help="data/<trial_id> directory")
    ap.add_argument("--transform", default=None,
                    help="override configs/orientation.json")
    ap.add_argument("--out", type=Path, default=None,
                    help="metrics CSV path (default <trial_dir>/metrics.csv)")
    ap.add_argument("--threshold", type=float, default=None,
                    help="override the detection floor (kcps/SPAD) for the marker "
                         "channel — pick it from a previous run's top_zones_by_delta")
    args = ap.parse_args()
    analyze_trial(args.trial_dir, transform=args.transform, out_csv=args.out,
                  floor_override=args.threshold)


if __name__ == "__main__":
    main()
