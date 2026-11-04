#!/usr/bin/env python3
"""3-D depth-map surfaces from a trial directory, one panel per phase.

Per-zone median distance (status==5 masked) rendered as an 8x8 3-D surface,
shared z-limits across panels so phases are comparable. Complements
plot_grid.py's 2-D heatmaps.

Usage: python main/host/marker_study/plot_depth3d.py data/<trial_id> [--transform NAME] [--no-show]
"""

from __future__ import annotations

import argparse
import json
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

from orient import VIEWPOINT, apply_transform, load_orientation

ZONES = 64
SIDE = 8
DIST_COLS = [f"z{i}_t0_dist" for i in range(ZONES)]
STATUS_COLS = [f"z{i}_t0_status" for i in range(ZONES)]


def phase_depth(df: pd.DataFrame, phase: str) -> tuple[np.ndarray, int]:
    sel = df[(df.phase_name == phase) & (df.led_transition == 0)]
    dist = sel[DIST_COLS].to_numpy(dtype=float, copy=True)
    status = sel[STATUS_COLS].to_numpy(dtype=float)
    dist[status != 5] = np.nan
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)
        med = np.nanmedian(dist, axis=0)
    invalid = int(np.isnan(med).sum())
    return med.reshape(SIDE, SIDE), invalid


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("trial_dir", type=Path)
    ap.add_argument("--transform", default=None)
    ap.add_argument("--out-dir", type=Path, default=None)
    ap.add_argument("--no-show", action="store_true")
    args = ap.parse_args()

    df = pd.read_csv(args.trial_dir / "frames.csv", low_memory=False)
    meta = json.loads((args.trial_dir / "meta.json").read_text())
    tf_name = args.transform or load_orientation()
    phases = list(dict.fromkeys(df.phase_name))  # order-preserving unique

    import matplotlib
    if args.no_show:
        matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    grids = []
    for p in phases:
        g, invalid = phase_depth(df, p)
        grids.append((p, apply_transform(g, tf_name), invalid))

    finite = np.concatenate([g.ravel() for _, g, _ in grids])
    finite = finite[np.isfinite(finite)]
    zmin, zmax = (float(finite.min()), float(finite.max())) if finite.size else (0, 1)

    ncols = 2
    nrows = (len(grids) + ncols - 1) // ncols
    fig = plt.figure(figsize=(6.5 * ncols, 5.2 * nrows))
    X, Y = np.meshgrid(np.arange(SIDE), np.arange(SIDE))
    for i, (p, g, invalid) in enumerate(grids):
        ax = fig.add_subplot(nrows, ncols, i + 1, projection="3d")
        z = g.copy()
        fill = np.nanmedian(z) if np.isfinite(z).any() else 0.0
        z[~np.isfinite(z)] = fill  # surfaces cannot render NaN; count shown in title
        surf = ax.plot_surface(X, Y, z, cmap="viridis", vmin=zmin, vmax=zmax,
                               edgecolor="k", linewidth=0.2, antialiased=True)
        ax.set_zlim(zmin, zmax)
        ax.invert_zaxis()  # nearer surfaces render as peaks toward the viewer
        ax.set_title(f"{p}" + (f"  ({invalid} invalid zones filled)" if invalid else ""),
                     fontsize=11)
        ax.set_xlabel("col")
        ax.set_ylabel("row")
        ax.set_zlabel("mm")
        fig.colorbar(surf, ax=ax, fraction=0.03, pad=0.08, label="distance mm")

    fig.suptitle(f"{meta.get('trial_id', args.trial_dir.name)} — 3D depth maps\n"
                 f"orientation transform: {tf_name}  |  viewpoint: {VIEWPOINT}",
                 fontsize=12)
    out_dir = args.out_dir or args.trial_dir
    out_png = out_dir / "depth3d.png"
    fig.savefig(out_png, dpi=150, bbox_inches="tight")
    print(f"[plot_depth3d] wrote {out_png}")
    if not args.no_show:
        plt.show()
    plt.close(fig)


if __name__ == "__main__":
    main()
