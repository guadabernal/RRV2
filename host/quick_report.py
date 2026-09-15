#!/usr/bin/env python3
"""Generate the decision figures for the 20-minute marker feasibility test.

The quick trial YAML stores explicit reference/active phase pairs in
``meta.json -> quick_report``.  This script analyzes every pair independently;
it does not collapse repeated scene states or configuration variants.

Outputs in the trial directory:
  quick_maps.png       paired spatial differences for every condition
  quick_bearing.png    commanded vs estimated horizontal bearing
  quick_strength.png   marker-channel peak vs distance/duty
  quick_range.png      tape only: expected vs measured range
  quick_blinding.png   LED only: local SPAD/valid-return degradation
  quick_metrics.csv    one row per reference/active pair
  quick_summary.txt    compact feasibility interpretation

This is intentionally a rapid engineering screen, not an inferential study.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import warnings
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from orient import (ORIENTATION_JSON, VIEWPOINT, apply_transform,
                    load_orientation, resolve_transform)

ZONES = 64
SIDE = 8
DEG_PER_CELL = 45.0 / SIDE
STATUS_VALID = 5

SIG_COLS = [f"z{i}_t0_sig" for i in range(ZONES)]
AMB_COLS = [f"z{i}_amb" for i in range(ZONES)]
SPAD_COLS = [f"z{i}_spads" for i in range(ZONES)]
DIST_COLS = [f"z{i}_t0_dist" for i in range(ZONES)]
STATUS_COLS = [f"z{i}_t0_status" for i in range(ZONES)]


@dataclass
class PhaseData:
    name: str
    n: int
    sig: np.ndarray
    amb: np.ndarray
    spads: np.ndarray
    dist: np.ndarray
    valid_rate: np.ndarray
    led_duty: int


def _nanmedian(a: np.ndarray, axis=0) -> np.ndarray:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)
        return np.nanmedian(a, axis=axis)


def _load_phase(df: pd.DataFrame, name: str) -> PhaseData:
    sel = df[(df["phase_name"] == name) & (df["led_transition"].astype(int) == 0)]
    if sel.empty:
        raise ValueError(f"phase {name!r} has no usable rows")

    def values(cols):
        # copy=True: pandas 3.x copy-on-write may hand back a read-only view,
        # and dist is masked in place below.
        return sel[cols].apply(pd.to_numeric, errors="coerce").to_numpy(dtype=float, copy=True)

    sig = values(SIG_COLS)
    amb = values(AMB_COLS)
    spads = values(SPAD_COLS)
    dist = values(DIST_COLS)
    status = values(STATUS_COLS)
    dist[status != STATUS_VALID] = np.nan
    duty_vals = pd.to_numeric(sel["led_duty"], errors="coerce").dropna()
    duty = int(round(float(duty_vals.median()))) if not duty_vals.empty else -1
    return PhaseData(
        name=name,
        n=len(sel),
        sig=np.nanmedian(sig, axis=0),
        amb=np.nanmedian(amb, axis=0),
        spads=np.nanmedian(spads, axis=0),
        dist=_nanmedian(dist, axis=0),
        valid_rate=np.nanmean(status == STATUS_VALID, axis=0),
        led_duty=duty,
    )


def _orientation_from_meta(meta: dict, override: str | None) -> tuple[str, bool]:
    """Preference order: explicit --transform, then the live
    configs/orientation.json, then the capture-time meta.json snapshot.

    The live file wins over the snapshot so that recalibrating and rerunning
    quick_report on an existing trial picks up the correction — the same rule
    plot_grid.py and analyze.py already follow via load_orientation().
    """
    if override:
        return resolve_transform(override), True
    snapshot = None
    orientation = meta.get("orientation")
    if isinstance(orientation, dict) and orientation.get("transform"):
        snapshot = resolve_transform(str(orientation["transform"]))
    if ORIENTATION_JSON.exists():
        live = load_orientation()
        if snapshot is not None and live != snapshot:
            print(f"[quick_report] orientation: using recalibrated '{live}' from "
                  f"{ORIENTATION_JSON} (capture-time snapshot was '{snapshot}')")
        return live, True
    if snapshot is not None:
        return snapshot, True
    return "identity", False


def _robust_residual(delta: np.ndarray) -> tuple[np.ndarray, float]:
    """Center a 64-zone difference and estimate background-zone noise robustly.

    The arrays are integer-quantized.  It is therefore common for the median
    absolute deviation to be exactly zero even when neighbouring background
    zones differ by one count.  Falling back to the ordinary standard
    deviation is unsafe here because one or two real marker zones then inflate
    the threshold using the signal we are trying to detect.  The 68th
    percentile absolute deviation is a quantization-friendly, outlier-resistant
    fallback; a one-count floor handles a perfectly constant (null)
    background.  The user-specified detection floor is applied separately.
    """
    finite = np.asarray(delta, dtype=float)
    center = float(np.nanmedian(finite))
    residual = finite - center
    abs_dev = np.abs(residual - np.nanmedian(residual))
    mad = float(np.nanmedian(abs_dev))
    noise = 1.4826 * mad
    if not np.isfinite(noise) or noise <= 0:
        noise = float(np.nanquantile(abs_dev, 0.6827))
    if not np.isfinite(noise) or noise <= 0:
        noise = 1.0
    return residual, noise


def _weighted_location(raw_residual: np.ndarray, threshold: float, peak: float,
                       tf_name: str, detected: bool):
    disp = apply_transform(raw_residual.reshape(SIDE, SIDE), tf_name)
    cutoff = max(threshold, 0.25 * peak)
    mask = np.isfinite(disp) & (disp >= cutoff)
    if not detected or not np.any(mask):
        return math.nan, math.nan, math.nan, math.nan, [], []
    weights = np.where(mask, np.clip(disp, 0, None), 0.0)
    total = float(weights.sum())
    if total <= 0:
        return math.nan, math.nan, math.nan, math.nan, [], []
    rr, cc = np.indices((SIDE, SIDE), dtype=float)
    row = float((weights * rr).sum() / total)
    col = float((weights * cc).sum() / total)
    bearing = (col - (SIDE - 1) / 2.0) * DEG_PER_CELL
    elevation = ((SIDE - 1) / 2.0 - row) * DEG_PER_CELL

    raw_blob = np.flatnonzero(raw_residual >= cutoff).astype(int).tolist()
    raw_core = np.flatnonzero(raw_residual >= max(threshold, 0.50 * peak)).astype(int).tolist()
    if not raw_core:
        raw_core = [int(np.nanargmax(raw_residual))]
    return row, col, bearing, elevation, raw_blob, raw_core


def _compare(df: pd.DataFrame, cfg: dict, marker_channel: str,
             floor: float, tf_name: str) -> dict:
    ref = _load_phase(df, cfg["reference"])
    active = _load_phase(df, cfg["active"])

    d_sig = active.sig - ref.sig
    d_amb = active.amb - ref.amb
    d_spads = active.spads - ref.spads
    sig_res, sig_noise = _robust_residual(d_sig)
    amb_res, amb_noise = _robust_residual(d_amb)
    marker_res = sig_res if marker_channel == "signal" else amb_res
    marker_noise = sig_noise if marker_channel == "signal" else amb_noise
    cross_res = amb_res if marker_channel == "signal" else sig_res

    peak_zone = int(np.nanargmax(marker_res))
    peak = float(marker_res[peak_zone])
    threshold = float(max(floor, 6.0 * marker_noise))
    detected = bool(np.isfinite(peak) and peak > threshold)
    row, col, bearing, elevation, blob, core = _weighted_location(
        marker_res, threshold, peak, tf_name, detected)

    if detected:
        core_for_metrics = core if core else [peak_zone]
        range_mm = float(_nanmedian(active.dist[core_for_metrics], axis=None))
        if not np.isfinite(range_mm):
            range_mm = math.nan
        ref_spad = float(np.nanmedian(ref.spads[core_for_metrics]))
        act_spad = float(np.nanmedian(active.spads[core_for_metrics]))
        spad_reduction_pct = ((ref_spad - act_spad) / ref_spad * 100.0
                              if np.isfinite(ref_spad) and ref_spad > 0 else math.nan)
        ref_valid = float(np.nanmean(ref.valid_rate[core_for_metrics]))
        act_valid = float(np.nanmean(active.valid_rate[core_for_metrics]))
        valid_loss_pp = (ref_valid - act_valid) * 100.0
    else:
        # No detection means no marker zones: deriving range/degradation from
        # the noise argmax would present background clutter as marker data in
        # quick_metrics.csv, the summary lines, and the blinding figure.
        range_mm = math.nan
        spad_reduction_pct = math.nan
        ref_valid = act_valid = valid_loss_pp = math.nan

    exp_bearing = float(cfg.get("expected_bearing_deg", math.nan))
    exp_distance = float(cfg.get("expected_distance_m", math.nan))
    bearing_error = bearing - exp_bearing if np.isfinite(bearing) and np.isfinite(exp_bearing) else math.nan
    range_error_cm = (range_mm / 10.0 - exp_distance * 100.0
                      if np.isfinite(range_mm) and np.isfinite(exp_distance) else math.nan)

    metric = {
        "id": cfg["id"],
        "label": cfg.get("label", cfg["id"]),
        "reference_phase": ref.name,
        "active_phase": active.name,
        "reference_frames": ref.n,
        "active_frames": active.n,
        "expected_distance_m": exp_distance,
        "expected_bearing_deg": exp_bearing,
        "bearing_group": bool(cfg.get("bearing_group", False)),
        "expected_duty": cfg.get("expected_duty", ""),
        "actual_duty": active.led_duty,
        "detected": detected,
        "threshold_kcps_per_spad": threshold,
        "noise_kcps_per_spad": marker_noise,
        "peak_delta_kcps_per_spad": peak,
        "peak_snr_robust": peak / max(marker_noise, 1e-9),
        "peak_raw_zone": peak_zone,
        "blob_raw_zones": " ".join(map(str, blob)),
        "core_raw_zones": " ".join(map(str, core)),
        "blob_zone_count": len(blob),
        "core_zone_count": len(core),
        "spill_zone_count": max(0, len(blob) - len(core)),
        "centroid_display_row": row,
        "centroid_display_col": col,
        "estimated_bearing_deg": bearing,
        "bearing_error_deg": bearing_error,
        "estimated_elevation_deg": elevation,
        "active_tof_range_mm": range_mm,
        "measured_range_mm": range_mm if marker_channel == "signal" else math.nan,
        "range_error_cm": range_error_cm if marker_channel == "signal" else math.nan,
        "local_spad_reduction_pct": spad_reduction_pct,
        "local_valid_return_loss_pp": valid_loss_pp,
        "reference_valid_rate": ref_valid,
        "active_valid_rate": act_valid,
    }
    return {
        "cfg": cfg,
        "metric": metric,
        "reference": ref,
        "active": active,
        "marker_residual": marker_res,
        "cross_residual": cross_res,
        "spad_delta": d_spads,
    }


def _finite_abs_max(arrays, default=1.0):
    vals = np.concatenate([np.asarray(a, float).ravel() for a in arrays])
    vals = vals[np.isfinite(vals)]
    if not vals.size:
        return default
    return max(default, float(np.nanmax(np.abs(vals))))


def _plot_maps(records: list[dict], marker_type: str, marker_channel: str,
               tf_name: str, calibrated: bool, out: Path, show: bool):
    import matplotlib
    if not show:
        matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import Normalize, TwoSlopeNorm

    n = len(records)
    fig, axes = plt.subplots(n, 4, figsize=(15.5, 2.85 * n + 1.4), squeeze=False)
    marker_lim = _finite_abs_max([r["marker_residual"] for r in records])
    cross_lim = _finite_abs_max([r["cross_residual"] for r in records])
    spad_lim = _finite_abs_max([r["spad_delta"] for r in records])
    all_dist = np.concatenate([r["active"].dist for r in records])
    finite_dist = all_dist[np.isfinite(all_dist) & (all_dist > 0)]
    dist_max = float(np.nanmax(finite_dist) * 1.05) if finite_dist.size else 2500.0
    dist_max = max(500.0, dist_max)

    columns = [
        ("marker-channel Δ\n(centered)", "marker_residual", "RdBu_r",
         TwoSlopeNorm(vmin=-marker_lim, vcenter=0, vmax=marker_lim), "kcps/SPAD"),
        ("other-channel Δ\n(centered)", "cross_residual", "RdBu_r",
         TwoSlopeNorm(vmin=-cross_lim, vcenter=0, vmax=cross_lim), "kcps/SPAD"),
        ("active distance\n(status 5 only)", "distance", "viridis",
         Normalize(vmin=0, vmax=dist_max), "mm"),
        ("active − reference\nSPADs", "spad_delta", "RdBu_r",
         TwoSlopeNorm(vmin=-spad_lim, vcenter=0, vmax=spad_lim), "SPADs"),
    ]

    for i, rec in enumerate(records):
        m = rec["metric"]
        arrays = {
            "marker_residual": rec["marker_residual"],
            "cross_residual": rec["cross_residual"],
            "distance": rec["active"].dist,
            "spad_delta": rec["spad_delta"],
        }
        for j, (title, key, cmap, norm, unit) in enumerate(columns):
            ax = axes[i, j]
            grid = apply_transform(np.asarray(arrays[key]).reshape(SIDE, SIDE), tf_name)
            grid = np.ma.masked_invalid(grid)
            im = ax.imshow(grid, origin="upper", interpolation="nearest", cmap=cmap, norm=norm)
            ax.set_xticks([])
            ax.set_yticks([])
            if i == 0:
                ax.set_title(title, fontsize=10)
            if j == 0:
                status = "DETECTED" if m["detected"] else "not detected"
                ax.set_ylabel(f"{m['label']}\n{status}", rotation=0, ha="right", va="center",
                              labelpad=40, fontsize=9)
            if m["detected"] and np.isfinite(m["centroid_display_col"]):
                ax.plot(m["centroid_display_col"], m["centroid_display_row"],
                        marker="x", markersize=9, markeredgewidth=2)
            if i == n - 1:
                fig.colorbar(im, ax=[axes[k, j] for k in range(n)], fraction=0.025,
                             pad=0.018, label=unit)

    orient_note = "calibrated" if calibrated else "IDENTITY FALLBACK — run orient.py for signed bearings"
    fig.suptitle(
        f"{marker_type.upper()} quick marker test | marker channel: {marker_channel} | "
        f"orientation: {tf_name} ({orient_note})\nviewpoint: {VIEWPOINT}", fontsize=11)
    fig.savefig(out, dpi=170, bbox_inches="tight")
    if show:
        plt.show()
    plt.close(fig)


def _plot_bearing(records: list[dict], out: Path, show: bool):
    import matplotlib
    if not show:
        matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    chosen = [r["metric"] for r in records if r["metric"]["bearing_group"]]
    fig, ax = plt.subplots(figsize=(6.4, 5.6))
    lim = 23
    ax.plot([-lim, lim], [-lim, lim], linestyle="--", linewidth=1, label="ideal")
    for m in chosen:
        if m["detected"] and np.isfinite(m["estimated_bearing_deg"]):
            ax.scatter(m["expected_bearing_deg"], m["estimated_bearing_deg"], s=55)
            ax.annotate(m["id"], (m["expected_bearing_deg"], m["estimated_bearing_deg"]),
                        xytext=(5, 5), textcoords="offset points", fontsize=9)
    ax.set_xlim(-lim, lim)
    ax.set_ylim(-lim, lim)
    ax.set_aspect("equal", adjustable="box")
    ax.set_xlabel("Placed bearing (deg)")
    ax.set_ylabel("Estimated bearing from 8×8 centroid (deg)")
    ax.set_title("Quick angular-localization check")
    ax.grid(True, alpha=0.3)
    ax.legend()
    fig.savefig(out, dpi=170, bbox_inches="tight")
    if show:
        plt.show()
    plt.close(fig)


def _plot_strength(records: list[dict], marker_channel: str, out: Path, show: bool):
    import matplotlib
    if not show:
        matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(7.4, 5.0))
    for rec in records:
        m = rec["metric"]
        ax.scatter(m["expected_distance_m"], m["peak_delta_kcps_per_spad"], s=55)
        duty = f", duty {m['actual_duty']}" if marker_channel == "ambient" else ""
        ax.annotate(f"{m['id']}{duty}",
                    (m["expected_distance_m"], m["peak_delta_kcps_per_spad"]),
                    xytext=(5, 5), textcoords="offset points", fontsize=8)
    positive = [r["metric"]["peak_delta_kcps_per_spad"] for r in records
                if r["metric"]["peak_delta_kcps_per_spad"] > 0]
    if positive:
        linthresh = max(1.0, min(positive) * 0.25)
        ax.set_yscale("symlog", linthresh=linthresh)
    ax.set_xlabel("Marker distance (m)")
    ax.set_ylabel(f"Peak centered {marker_channel} increase (kcps/SPAD)")
    ax.set_title("Marker response across the quick conditions")
    ax.grid(True, alpha=0.3)
    fig.savefig(out, dpi=170, bbox_inches="tight")
    if show:
        plt.show()
    plt.close(fig)


def _plot_range(records: list[dict], out: Path, show: bool):
    import matplotlib
    if not show:
        matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    vals = [r["metric"] for r in records if r["metric"]["detected"] and
            np.isfinite(r["metric"]["measured_range_mm"])]
    fig, ax = plt.subplots(figsize=(6.2, 5.3))
    lim = max([2.2] + [m["expected_distance_m"] * 1.1 for m in vals])
    ax.plot([0, lim], [0, lim], linestyle="--", linewidth=1, label="ideal")
    for m in vals:
        measured_m = m["measured_range_mm"] / 1000.0
        ax.scatter(m["expected_distance_m"], measured_m, s=55)
        ax.annotate(m["id"], (m["expected_distance_m"], measured_m),
                    xytext=(5, 5), textcoords="offset points", fontsize=9)
    ax.set_xlim(0, lim)
    ax.set_ylim(0, lim)
    ax.set_aspect("equal", adjustable="box")
    ax.set_xlabel("Placed distance (m)")
    ax.set_ylabel("VL53L5CX distance in detected tape zones (m)")
    ax.set_title("Retroreflective-tape range check")
    ax.grid(True, alpha=0.3)
    ax.legend()
    fig.savefig(out, dpi=170, bbox_inches="tight")
    if show:
        plt.show()
    plt.close(fig)


def _plot_blinding(records: list[dict], out: Path, show: bool):
    import matplotlib
    if not show:
        matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    metrics = [r["metric"] for r in records]
    labels = [m["id"] for m in metrics]
    x = np.arange(len(labels), dtype=float)
    width = 0.38
    spad = [m["local_spad_reduction_pct"] for m in metrics]
    valid = [m["local_valid_return_loss_pp"] for m in metrics]
    fig, ax = plt.subplots(figsize=(8.2, 5.0))
    ax.bar(x - width / 2, spad, width, label="SPAD reduction (%)")
    ax.bar(x + width / 2, valid, width, label="valid-return loss (percentage points)")
    ax.axhline(0, linewidth=0.8)
    ax.set_xticks(x, labels, rotation=25, ha="right")
    ax.set_ylabel("Local active-measurement degradation")
    ax.set_title("Does the 940 nm beacon locally degrade ToF ranging?")
    ax.grid(True, axis="y", alpha=0.3)
    ax.legend()
    fig.savefig(out, dpi=170, bbox_inches="tight")
    if show:
        plt.show()
    plt.close(fig)


def _summary(records: list[dict], marker_type: str, marker_channel: str,
             tf_name: str, calibrated: bool) -> str:
    metrics = [r["metric"] for r in records]
    detected = [m for m in metrics if m["detected"]]
    bearing = [m for m in metrics if m["bearing_group"]]
    bearing_detected = [m for m in bearing if m["detected"] and
                        np.isfinite(m["estimated_bearing_deg"])]
    monotonic = False
    bearing_mae = math.nan
    if len(bearing_detected) == len(bearing) and len(bearing) >= 3:
        ordered = sorted(bearing_detected, key=lambda m: m["expected_bearing_deg"])
        estimates = [m["estimated_bearing_deg"] for m in ordered]
        monotonic = all(b > a for a, b in zip(estimates, estimates[1:]))
        bearing_mae = float(np.mean([abs(m["bearing_error_deg"]) for m in bearing_detected]))

    max_distance = max([m["expected_distance_m"] for m in detected], default=math.nan)
    direction_ok = len(bearing_detected) == len(bearing) and monotonic
    if direction_ok:
        verdict = "PROMISING for quick bearing feasibility"
    elif detected:
        verdict = "MIXED: marker is visible, but the left/centre/right bearing check is incomplete"
    else:
        verdict = "NOT DEMONSTRATED in these quick conditions"

    lines = [
        "VL53L5CX MARKER QUICK-TEST SUMMARY",
        "=" * 39,
        f"Marker: {marker_type}",
        f"Primary channel: {marker_channel}",
        f"Orientation transform: {tf_name} ({'calibrated' if calibrated else 'identity fallback; signed bearings are provisional'})",
        f"Overall quick verdict: {verdict}",
        "",
        f"Detected conditions: {len(detected)}/{len(metrics)}",
        f"Maximum tested distance detected: {max_distance:.2f} m" if np.isfinite(max_distance) else "Maximum tested distance detected: none",
        f"Left/centre/right all detected: {'yes' if len(bearing_detected) == len(bearing) and bearing else 'no'}",
        f"Left/centre/right estimate is monotonic: {'yes' if monotonic else 'no'}",
        f"Bearing MAE for the 1 m triplet: {bearing_mae:.2f} deg" if np.isfinite(bearing_mae) else "Bearing MAE for the 1 m triplet: unavailable",
    ]

    if marker_type == "tape":
        range_errs = [abs(m["range_error_cm"]) for m in detected if np.isfinite(m["range_error_cm"])]
        lines += [
            f"Median absolute range error over detected conditions: {np.median(range_errs):.1f} cm" if range_errs else "Tape range: no valid status-5 range in detected zones",
            "Interpretation: tape is useful only if its active-channel blob is localized and the range remains valid.",
        ]
    else:
        low = next((m for m in metrics if m["id"] == "centre_low"), None)
        max_spad = max((m["local_spad_reduction_pct"] for m in metrics
                        if np.isfinite(m["local_spad_reduction_pct"])), default=math.nan)
        max_loss = max((m["local_valid_return_loss_pp"] for m in metrics
                        if np.isfinite(m["local_valid_return_loss_pp"])), default=math.nan)
        lines += [
            f"25% PWM centre condition detected: {'yes' if low and low['detected'] else 'no'}",
            f"Largest local SPAD reduction: {max_spad:.1f}%" if np.isfinite(max_spad) else "Largest local SPAD reduction: unavailable (no detected conditions)",
            f"Largest local valid-return loss: {max_loss:.1f} percentage points" if np.isfinite(max_loss) else "Largest local valid-return loss: unavailable (no detected conditions)",
            "Interpretation: the LED can supply bearing through ambient_per_spad, but it does not supply its own ToF range; inspect the degradation figure before placing beacons where range is needed.",
        ]

    lines += [
        "",
        "Condition details:",
    ]
    for m in metrics:
        bearing_text = (f"bearing={m['estimated_bearing_deg']:.2f} deg, error={m['bearing_error_deg']:+.2f} deg"
                        if np.isfinite(m["estimated_bearing_deg"]) else "bearing=unavailable")
        range_text = (f", range={m['measured_range_mm']:.0f} mm"
                      if marker_type == "tape" and np.isfinite(m["measured_range_mm"]) else "")
        lines.append(
            f"- {m['id']}: {'DETECTED' if m['detected'] else 'not detected'}, "
            f"peak={m['peak_delta_kcps_per_spad']:.1f}, threshold={m['threshold_kcps_per_spad']:.1f}, "
            f"{bearing_text}{range_text}, blob={m['blob_zone_count']} zone(s)")

    lines += [
        "",
        "Scope: rapid engineering feasibility screen. It does not establish a calibrated detection range, false-alarm rate, or publication-grade uncertainty.",
    ]
    return "\n".join(lines) + "\n"


def generate_quick_report(trial_dir: Path, transform: str | None = None,
                          show: bool = True) -> dict:
    trial_dir = Path(trial_dir)
    df = pd.read_csv(trial_dir / "frames.csv", low_memory=False)
    meta = json.loads((trial_dir / "meta.json").read_text(encoding="utf-8"))
    qr = meta.get("quick_report")
    if not isinstance(qr, dict) or not qr.get("comparisons"):
        raise SystemExit("[quick_report] meta.json does not contain a quick_report comparison plan")
    marker_type = str(meta.get("trial", {}).get("marker_type", "unknown"))
    marker_channel = str(qr.get("marker_channel", "signal")).lower()
    if marker_channel not in {"signal", "ambient"}:
        raise SystemExit("[quick_report] marker_channel must be signal or ambient")
    floor = float(qr.get("detection_floor_kcps", 0.0))
    tf_name, calibrated = _orientation_from_meta(meta, transform)

    records = [_compare(df, cfg, marker_channel, floor, tf_name)
               for cfg in qr["comparisons"]]
    metrics = pd.DataFrame([r["metric"] for r in records])
    metrics.to_csv(trial_dir / "quick_metrics.csv", index=False)

    _plot_maps(records, marker_type, marker_channel, tf_name, calibrated,
               trial_dir / "quick_maps.png", show)
    _plot_bearing(records, trial_dir / "quick_bearing.png", show)
    _plot_strength(records, marker_channel, trial_dir / "quick_strength.png", show)
    if marker_type == "tape":
        _plot_range(records, trial_dir / "quick_range.png", show)
    elif marker_type == "led":
        _plot_blinding(records, trial_dir / "quick_blinding.png", show)

    summary = _summary(records, marker_type, marker_channel, tf_name, calibrated)
    (trial_dir / "quick_summary.txt").write_text(summary, encoding="utf-8")
    print(summary)
    print(f"[quick_report] wrote figures and metrics to {trial_dir}")
    return {"records": records, "metrics": metrics, "summary": summary}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("trial_dir", type=Path)
    ap.add_argument("--transform", help="override the transform stored in meta.json")
    ap.add_argument("--no-show", action="store_true")
    args = ap.parse_args()
    try:
        generate_quick_report(args.trial_dir, transform=args.transform,
                              show=not args.no_show)
    except (OSError, ValueError, KeyError) as e:
        raise SystemExit(f"[quick_report] {e}")


if __name__ == "__main__":
    main()
