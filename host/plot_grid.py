#!/usr/bin/env python3
"""Scene grid + difference grid from a trial directory. CSV-only — no
hardware, no serial port; runs anywhere the trial data lives.

Figure 1 (grid.png): rows = scene states present (S0..S3), columns =
distance / signal_per_spad / ambient_per_spad / nb_spads_enabled, per-zone
median across the state's frames. Three rules that keep the grid honest:

1. distance masks target_status != 5 as NaN (never zero) — otherwise invalid
   and out-of-range zones render as near targets (the floor at grazing angle,
   especially).
2. signal and ambient are log-scaled — tape returns orders of magnitude above
   everything else; linear gives one white cell and a black frame.
3. color limits are shared down each column across all scene rows —
   independent autoscaling destroys the comparison the grid exists to make.

Figure 2 (diff_grid.png): S1-S0 / S2-S1 / S3-S2 on a diverging colormap
centred at zero (symmetric-log for signal/ambient) — the differences are
where the findings are. Skipped in --phases mode, where explicit phase rows
may repeat scene states and hi-lo differencing is undefined.

Row selection: rows with led_transition == 1 are excluded; each scene state
is represented by its FIRST phase in the trial (config sweeps and
second-distance repeats are analysis material, not grid rows) unless
--phases picks explicit phases.

The dihedral transform from configs/orientation.json is applied and its name
is printed in the figure title, so a stale or wrong orientation is visible on
the plot itself.

Usage:
  python plot_grid.py ../data/<trial_id> [--phases p1,p2,...]
                      [--transform NAME] [--out-dir DIR] [--no-show]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from orient import VIEWPOINT, apply_transform, load_orientation

ZONES = 64
SIDE = 8

DIST_COLS = [f"z{i}_t0_dist" for i in range(ZONES)]
STATUS_COLS = [f"z{i}_t0_status" for i in range(ZONES)]
SIG_COLS = [f"z{i}_t0_sig" for i in range(ZONES)]
AMB_COLS = [f"z{i}_amb" for i in range(ZONES)]
SPAD_COLS = [f"z{i}_spads" for i in range(ZONES)]

SCENE_ORDER = ["S0", "S1", "S2", "S3"]

CHANNELS = [  # (title, colormap, scale, unit)
    ("distance_mm (status==5)", "viridis", "log-off", "mm"),
    ("signal_per_spad (t0)", "inferno", "log", "kcps/SPAD"),
    ("ambient_per_spad", "magma", "log", "kcps/SPAD"),
    ("nb_spads_enabled", "cividis", "log-off", "SPADs"),
]


def load_trial_dir(trial_dir: Path):
    df = pd.read_csv(trial_dir / "frames.csv", low_memory=False)
    meta = json.loads((trial_dir / "meta.json").read_text(encoding="utf-8"))
    return df, meta


def usable(df: pd.DataFrame) -> pd.DataFrame:
    """Drop LED-transition frames (PROTOCOL.md §5) — everywhere, always."""
    return df[df.led_transition == 0]


def rows_for_grid(df: pd.DataFrame, phases: list[str] | None) -> list[tuple[str, str]]:
    """[(row_label_state, phase_name)] — first phase per scene state, or the
    explicit phase list."""
    df = usable(df)
    if phases:
        out = []
        for p in phases:
            sel = df[df.phase_name == p]
            if sel.empty:
                raise SystemExit(f"[plot_grid] phase {p!r} not in this trial")
            out.append((str(sel.scene_state.iloc[0]), p))
        return out
    out = []
    for state in SCENE_ORDER:
        sel = df[df.scene_state == state]
        if not sel.empty:
            out.append((state, str(sel.phase_name.iloc[0])))
    if not out:
        raise SystemExit("[plot_grid] no S0..S3 rows in this trial")
    return out


def phase_medians(df: pd.DataFrame, phase: str) -> dict[str, np.ndarray]:
    """Per-zone medians for one phase: dist (status-masked), sig, amb, spads."""
    sel = usable(df)[usable(df).phase_name == phase]
    if sel.empty:
        raise ValueError(f"no usable rows for phase {phase!r}")
    # copy=True: pandas 3.x copy-on-write may hand back a read-only view,
    # and dist is masked in place below.
    dist = sel[DIST_COLS].to_numpy(dtype=float, copy=True)
    status = sel[STATUS_COLS].to_numpy(dtype=float)
    dist[status != 5] = np.nan
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)  # all-NaN zones
        med_dist = np.nanmedian(dist, axis=0)
    return {
        "dist": med_dist,
        "sig": np.median(sel[SIG_COLS].to_numpy(dtype=float), axis=0),
        "amb": np.median(sel[AMB_COLS].to_numpy(dtype=float), axis=0),
        "spads": np.median(sel[SPAD_COLS].to_numpy(dtype=float), axis=0),
    }


def _column_limits(grids: list[np.ndarray], scale: str):
    """Shared limits per channel column across all rows."""
    stack = np.concatenate([np.asarray(g, dtype=float).ravel() for g in grids])
    finite = stack[np.isfinite(stack)]
    if scale == "log":
        pos = finite[finite > 0]
        if pos.size:
            vmin = float(max(pos.min(), 1.0))
            vmax = float(max(pos.max(), 2.0))
            if vmax <= vmin:
                vmax = vmin * 1.01 + 1e-9
            return vmin, vmax, "log"
        return None, None, "linear"
    if finite.size == 0:
        return None, None, "linear"
    return float(finite.min()), float(finite.max()), "linear"


def make_grid_figure(row_data, tf_name, title, out_png: Path, show: bool,
                     diverging: bool = False):
    """row_data: [(row_label, {channel_key: (64,) array})]."""
    import matplotlib
    if not show:
        matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import LogNorm, Normalize, SymLogNorm

    keys = ["dist", "sig", "amb", "spads"]
    nrows = len(row_data)
    fig, axes = plt.subplots(nrows, 4, figsize=(15, 3.4 * nrows + 1.2),
                             squeeze=False)

    for col, ((ch_title, cmap_name, scale, unit), key) in enumerate(zip(CHANNELS, keys)):
        grids = [rd[1][key] for rd in row_data]
        if diverging:
            stack = np.concatenate([np.asarray(g, float).ravel() for g in grids])
            finite = stack[np.isfinite(stack)]
            m = float(np.max(np.abs(finite))) if finite.size else 1.0
            m = max(m, 1e-9)
            if key in ("sig", "amb"):
                norm = SymLogNorm(linthresh=max(1.0, 0.01 * m), vmin=-m, vmax=m)
                scale_label = "symlog"
            else:
                norm = Normalize(vmin=-m, vmax=m)
                scale_label = "linear"
            cmap_name = "RdBu_r"
        else:
            vmin, vmax, eff = _column_limits(grids, "log" if scale == "log" else "linear")
            if eff == "log":
                norm = LogNorm(vmin=vmin, vmax=vmax)
                scale_label = "log"
            else:
                norm = Normalize(vmin=vmin, vmax=vmax) if vmin is not None else None
                scale_label = "linear"

        for r, (row_label, channels) in enumerate(row_data):
            ax = axes[r][col]
            g = apply_transform(np.asarray(channels[key], float).reshape(SIDE, SIDE),
                                tf_name)
            g = np.ma.masked_invalid(g)
            if scale_label == "log":
                g = np.ma.masked_less_equal(g, 0)
            cmap = matplotlib.colormaps[cmap_name].copy()
            cmap.set_bad("#d9d9d9")
            im = ax.imshow(g, cmap=cmap, norm=norm, origin="upper",
                           interpolation="nearest")
            ax.set_xticks([])
            ax.set_yticks([])
            if r == 0:
                ax.set_title(f"{ch_title}  [{scale_label}]", fontsize=10)
            if col == 0:
                ax.set_ylabel(row_label, fontsize=11, rotation=0,
                              ha="right", va="center", labelpad=28)
            if r == nrows - 1:
                fig.colorbar(im, ax=[axes[i][col] for i in range(nrows)],
                             fraction=0.03, pad=0.02, label=unit)

    fig.suptitle(f"{title}\norientation transform: {tf_name}  |  gray = masked "
                 f"(no status-5 target)  |  viewpoint: {VIEWPOINT}", fontsize=11)

    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_png, dpi=150, bbox_inches="tight")
    print(f"[plot_grid] wrote {out_png}")
    if show:
        plt.show()
    plt.close(fig)


def make_grids(trial_dir: Path, phases: list[str] | None = None,
               transform: str | None = None, out_dir: Path | None = None,
               show: bool = True):
    df, meta = load_trial_dir(trial_dir)
    tf_name = transform or load_orientation()
    out_dir = out_dir or trial_dir
    trial_id = meta.get("trial_id", trial_dir.name)
    drift = " | DRIFT-FLAGGED" if (df.drift_flag.astype(int) != 0).any() else ""

    grid_rows = rows_for_grid(df, phases)
    row_data = [(f"{state}\n{phase}", phase_medians(df, phase))
                for state, phase in grid_rows]
    make_grid_figure(row_data, tf_name,
                     f"{trial_id} — scene grid{drift}",
                     out_dir / "grid.png", show)

    # difference grid: consecutive layer pairs present in the data
    by_state = {state: med for (state, _), (_, med)
                in zip(grid_rows, row_data)} if not phases else {}
    diff_rows = []
    for hi, lo in [("S1", "S0"), ("S2", "S1"), ("S3", "S2")]:
        if hi in by_state and lo in by_state:
            diff_rows.append((f"{hi}−{lo}",
                              {k: by_state[hi][k] - by_state[lo][k]
                               for k in by_state[hi]}))
    if phases:
        print("[plot_grid] diff grid skipped: --phases mode (explicit phase rows "
              "may repeat scene states, so hi-lo layer differencing is undefined)")
    elif diff_rows:
        make_grid_figure(diff_rows, tf_name,
                         f"{trial_id} — layer differences{drift}",
                         out_dir / "diff_grid.png", show, diverging=True)
    else:
        print("[plot_grid] fewer than two consecutive scene states — no diff grid")


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("trial_dir", type=Path, help="data/<trial_id> directory")
    ap.add_argument("--phases", help="comma-separated explicit phase list for the "
                                     "rows (note: suppresses the diff grid)")
    ap.add_argument("--transform", default=None,
                    help="override configs/orientation.json (e.g. for a stale save)")
    ap.add_argument("--out-dir", type=Path, default=None)
    ap.add_argument("--no-show", action="store_true")
    args = ap.parse_args()

    make_grids(args.trial_dir,
               phases=args.phases.split(",") if args.phases else None,
               transform=args.transform, out_dir=args.out_dir,
               show=not args.no_show)


if __name__ == "__main__":
    main()
