#!/usr/bin/env python3
"""ORIENTATION CHECK — run this before trusting any other plot or analysis.

The RX lens inverts the image relative to the SPAD array, and the zone
numbering convention adds its own mapping on top, so the raw zone grid is NOT
scene orientation. Which of the 8 dihedral transforms (4 rotations, 4
reflections) corrects it is established EMPIRICALLY here — it is not assumed
or derived, because the lens inversion alone does not determine it.

Viewpoint convention — every scene direction in this tool, its prompts, and
its plots means: **from behind the sensor, looking out along its optical
axis.**

Two-position protocol. A single observed corner is not enough: for any one
corner there are always exactly two transforms (one rotation, one reflection)
that put it in the right place. A second, different corner breaks the tie:

  1. python orient.py
  2. Follow the prompts: baseline capture (scene empty), then an object held
     in the scene TOP-RIGHT, then in the scene TOP-LEFT.
  3. The tool prints, for all 8 transforms, which display cell each observed
     peak lands in, and names the unique transform (if any) that puts the
     TOP-RIGHT object top-right AND the TOP-LEFT object top-left.
  4. Save it at the confirmation prompt, or non-interactively with --save.

`python orient.py --view [--transform NAME]` skips the wizard: one capture,
raw terminal grid, 4-panel plot.

The transform is applied ON THE HOST ONLY, at plot/analysis time. Firmware
and CSVs always carry raw zone indices (PROTOCOL.md §3.4).
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

import link as linkmod
import protocol

BASE_DIR = Path(__file__).resolve().parents[1]          # marker_study/
CONFIGS_DIR = BASE_DIR / "configs"
DATA_DIR = BASE_DIR / "data"
ORIENTATION_JSON = CONFIGS_DIR / "orientation.json"

VIEWPOINT = "from behind the sensor, looking out along its optical axis"

# ---------------------------------------------------------------------------
# The 8 dihedral transforms of a square grid.
# np.rot90 rotates counterclockwise; "flip-h" mirrors left<->right.
# ---------------------------------------------------------------------------
TRANSFORMS = {
    "identity":       lambda g: np.asarray(g),
    "rot90":          lambda g: np.rot90(g, 1),
    "rot180":         lambda g: np.rot90(g, 2),
    "rot270":         lambda g: np.rot90(g, 3),
    "flip-h":         lambda g: np.fliplr(g),
    "flip-v":         lambda g: np.flipud(g),
    "transpose":      lambda g: np.asarray(g).T,
    "anti-transpose": lambda g: np.flipud(np.fliplr(np.asarray(g))).T,
}
ALIASES = {"flip-both": "rot180"}  # flipping both axes == 180° rotation


def resolve_transform(name: str) -> str:
    name = ALIASES.get(name, name)
    if name not in TRANSFORMS:
        raise SystemExit(f"unknown transform {name!r} — options: "
                         f"{', '.join(TRANSFORMS)} (alias: flip-both)")
    return name


def apply_transform(grid: np.ndarray, name: str) -> np.ndarray:
    return TRANSFORMS[resolve_transform(name)](grid)


def load_orientation(default: str = "identity") -> str:
    """Read the saved transform. Other scripts (plot_grid, analyze) use this."""
    if ORIENTATION_JSON.exists():
        with open(ORIENTATION_JSON, encoding="utf-8") as f:
            return resolve_transform(json.load(f)["transform"])
    print(f"[orient] WARNING: {ORIENTATION_JSON} not found — run the orient.py "
          f"wizard first. Falling back to '{default}'.", file=sys.stderr)
    return default


def save_orientation(name: str, frames_used: int):
    CONFIGS_DIR.mkdir(parents=True, exist_ok=True)
    doc = {
        "transform": resolve_transform(name),
        "saved_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tool": "orient.py",
        "frames_used": frames_used,
        "viewpoint": VIEWPOINT,
        "note": "applied on the host at plot/analysis time; CSVs stay raw",
    }
    with open(ORIENTATION_JSON, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2)
        f.write("\n")
    print(f"[orient] saved transform '{doc['transform']}' -> {ORIENTATION_JSON}")


# ---------------------------------------------------------------------------
# landing-table machinery (pure functions)
# ---------------------------------------------------------------------------

def landing_cell(zone: int, tf_name: str, side: int = 8) -> tuple[int, int]:
    """Display cell (row, col) where a raw zone index lands under a transform."""
    disp = apply_transform(np.arange(side * side).reshape(side, side), tf_name)
    r, c = np.argwhere(disp == zone)[0]
    return int(r), int(c)


def quadrant(r: int, c: int, side: int = 8) -> str:
    return ("top" if r < side / 2 else "bottom") + "-" + \
           ("right" if c >= side / 2 else "left")


def transform_landing_table(peak_tr_zone: int, peak_tl_zone: int,
                            side: int = 8) -> list[dict]:
    """For every transform: where the two observed peaks land, and whether the
    pair matches (TR-object in the top-right quadrant AND TL-object in the
    top-left quadrant). Exactly one transform matches if the observations are
    clean; two would match if only one position had been observed."""
    rows = []
    for name in TRANSFORMS:
        ar, ac = landing_cell(peak_tr_zone, name, side)
        br, bc = landing_cell(peak_tl_zone, name, side)
        qa, qb = quadrant(ar, ac, side), quadrant(br, bc, side)
        rows.append({
            "transform": name,
            "tr_cell": (ar, ac), "tr_quad": qa,
            "tl_cell": (br, bc), "tl_quad": qb,
            "match": qa == "top-right" and qb == "top-left",
        })
    return rows


def print_landing_table(rows: list[dict]) -> list[str]:
    print(f"\nWhere each transform puts the observed peaks on the display grid "
          f"(scene directions: {VIEWPOINT}):\n")
    print(f"  {'transform':<15} {'TR-object lands':<26} {'TL-object lands':<26}")
    for row in rows:
        a = f"({row['tr_cell'][0]},{row['tr_cell'][1]}) {row['tr_quad']}"
        b = f"({row['tl_cell'][0]},{row['tl_cell'][1]}) {row['tl_quad']}"
        marker = "  <== MATCH" if row["match"] else ""
        print(f"  {row['transform']:<15} {a:<26} {b:<26}{marker}")
    return [row["transform"] for row in rows if row["match"]]


# ---------------------------------------------------------------------------
# capture + reduce
# ---------------------------------------------------------------------------

@dataclass
class Capture:
    n: int
    res: int
    side: int
    dist: np.ndarray    # per-zone median, target 0, NaN where status != 5
    sig: np.ndarray     # per-zone median signal_per_spad, target 0
    amb: np.ndarray     # per-zone median ambient_per_spad
    spads: np.ndarray   # per-zone median nb_spads_enabled


def capture_medians(lk: linkmod.Link, n_frames: int) -> Capture:
    frames = lk.read_frames(n_frames)                     # fresh=True: flushes backlog
    frames = [f for f in frames if not f.led_transition]  # always 0 in M1; future-proof
    res, side = frames[0].resolution, frames[0].grid_side

    # distance masked on status != 5 — else invalid/out-of-range zones
    # masquerade as near targets (the floor at grazing angle, especially)
    dist = np.full((len(frames), res), np.nan)
    for i, f in enumerate(frames):
        d = f.dist[:, 0].astype(float)
        d[f.status[:, 0] != protocol.STATUS_VALID] = np.nan
        dist[i] = d
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)  # all-NaN zones
        med_dist = np.nanmedian(dist, axis=0)

    return Capture(
        n=len(frames), res=res, side=side, dist=med_dist,
        sig=np.median(np.stack([f.sig[:, 0] for f in frames]), axis=0),
        amb=np.median(np.stack([f.amb for f in frames]), axis=0),
        spads=np.median(np.stack([f.spads for f in frames]), axis=0),
    )


def find_peak(delta_sig: np.ndarray) -> tuple[int, float, bool]:
    """Strongest per-zone signal increase vs baseline; `ok` is False when the
    peak is not clearly above the noise (object too far / not in view)."""
    z = int(np.argmax(delta_sig))
    mag = float(delta_sig[z])
    med = float(np.median(delta_sig))
    mad = float(np.median(np.abs(delta_sig - med)))
    return z, mag, mag > max(8.0 * mad, 20.0)


def print_raw_distance(cap: Capture):
    side = cap.side
    print(f"\nraw distance_mm (per-zone median of {cap.n} frames, target 0, "
          f"'----' = no status-5 return), RAW layout: zone = row*{side}+col:\n")
    for r in range(side):
        cells = []
        for c in range(side):
            i = r * side + c
            v = cap.dist[i]
            cells.append(f"z{i:02d}=----" if np.isnan(v) else f"z{i:02d}={int(v):4d}")
        print("   " + "  ".join(cells))
    print()


# ---------------------------------------------------------------------------
# plotting
# ---------------------------------------------------------------------------

def plot_panels(tf_name: str, cap: Capture, out_png: Path, show: bool):
    import matplotlib
    if not show:
        matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import LogNorm
    import matplotlib.patheffects as pe

    side = cap.side

    def grid(v):
        return apply_transform(np.asarray(v).reshape(side, side), tf_name)

    idx_disp = apply_transform(np.arange(side * side).reshape(side, side), tf_name)

    panels = [
        ("distance_mm (status==5 only)", grid(cap.dist), "viridis", "linear", "mm"),
        ("signal_per_spad (target 0)",   grid(cap.sig),  "inferno", "log", "kcps/SPAD"),
        ("ambient_per_spad",             grid(cap.amb),  "magma",   "log", "kcps/SPAD"),
        ("nb_spads_enabled",             grid(cap.spads), "cividis", "linear", "SPADs"),
    ]

    fig, axes = plt.subplots(2, 2, figsize=(12.5, 11))
    for ax, (title, g, cmap_name, scale, unit) in zip(axes.flat, panels):
        cmap = matplotlib.colormaps[cmap_name].copy()  # plt.get_cmap is removed in newer matplotlib
        cmap.set_bad("#d9d9d9")  # masked cells: neutral gray, never a fake value
        g = np.ma.masked_invalid(np.asarray(g, dtype=float))

        norm = None
        if scale == "log":
            pos = g.compressed()
            pos = pos[pos > 0]
            if pos.size:  # log scale: tape signal spans orders of magnitude
                norm = LogNorm(vmin=max(pos.min(), 1.0), vmax=max(pos.max(), 2.0))
                g = np.ma.masked_less_equal(g, 0)
                title += "  [log]"
            else:  # nothing positive to take a log of — label honestly
                title += "  [linear — no positive values]"

        im = ax.imshow(g, cmap=cmap, norm=norm, origin="upper",
                       interpolation="nearest")
        ax.set_title(title, fontsize=11)
        ax.set_xticks([])
        ax.set_yticks([])
        # raw zone index on every cell — the indices ride the transform with the data
        for r in range(side):
            for c in range(side):
                ax.text(c - 0.42, r - 0.24, str(idx_disp[r, c]),
                        fontsize=6.5, color="white",
                        path_effects=[pe.withStroke(linewidth=1.6, foreground="black")],
                        ha="left", va="top")
        fig.colorbar(im, ax=ax, fraction=0.046, pad=0.03, label=unit)

    fig.suptitle(
        f"orientation check — transform: {tf_name}\n"
        f"Viewpoint: {VIEWPOINT}.\n"
        f"Under the correct transform, an object in the scene's top-right "
        f"appears at the plot's top-right.",
        fontsize=11.5)
    fig.tight_layout(rect=(0, 0, 1, 0.93))

    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_png, dpi=150)
    print(f"[orient] wrote {out_png}")
    if show:
        plt.show()
    plt.close(fig)


# ---------------------------------------------------------------------------
# modes
# ---------------------------------------------------------------------------

def _prompt(msg: str):
    input(f"\n{msg}\n  [Enter to capture] ")


def run_wizard(lk: linkmod.Link, args) -> tuple[str | None, Capture]:
    """Two-position protocol. Returns (determined transform or None, TR capture)."""
    print(f"\nTwo-position orientation protocol — all scene directions are "
          f"stated {VIEWPOINT}.")

    _prompt("Step 1/3 — BASELINE: clear the scene (no object in view).")
    base = capture_medians(lk, args.frames)

    _prompt(f"Step 2/3 — hold an object (hand is fine) in the scene TOP-RIGHT "
            f"({VIEWPOINT}), roughly 30-60 cm out. Hold steady.")
    cap_tr = capture_medians(lk, args.frames)

    _prompt(f"Step 3/3 — move the object to the scene TOP-LEFT ({VIEWPOINT}). "
            f"Hold steady.")
    cap_tl = capture_medians(lk, args.frames)

    peak_tr, mag_tr, ok_tr = find_peak(cap_tr.sig - base.sig)
    peak_tl, mag_tl, ok_tl = find_peak(cap_tl.sig - base.sig)
    print(f"\n[orient] TR-object peak: raw zone {peak_tr} "
          f"(d_signal {mag_tr:.0f} kcps/SPAD){'' if ok_tr else '  ** WEAK — redo? **'}")
    print(f"[orient] TL-object peak: raw zone {peak_tl} "
          f"(d_signal {mag_tl:.0f} kcps/SPAD){'' if ok_tl else '  ** WEAK — redo? **'}")

    matches = print_landing_table(
        transform_landing_table(peak_tr, peak_tl, cap_tr.side))

    if len(matches) == 1:
        if not (ok_tr and ok_tl):
            # A weak peak is often just the argmax of noise (object outside the
            # 45° FoV) — a unique-but-spurious match is common in that regime,
            # and quick_test saves the result without its own confirmation gate.
            resp = input("\n[orient] one or both peaks were WEAK — the match may "
                         "be noise. Accept anyway? [y/N] ")
            if resp.strip().lower() not in ("y", "yes"):
                print("[orient] not accepted — re-run with the object clearly "
                      "inside the named corner, 30-60 cm out.")
                return None, cap_tr
        print(f"\n[orient] unique match: '{matches[0]}'")
        return matches[0], cap_tr
    if not matches:
        print("\n[orient] NO transform matches both observations — peaks were "
              "probably weak or the object wasn't clearly in the named corner. "
              "Re-run the wizard.")
    else:
        print(f"\n[orient] AMBIGUOUS ({', '.join(matches)}) — this should not "
              f"happen with two distinct corners; re-run with the object placed "
              f"decisively in each corner.")
    return None, cap_tr


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", help="serial port (default: auto-discover /dev/cu.usbmodem*)")
    ap.add_argument("--frames", type=int, default=5, help="frames per capture (default 5)")
    ap.add_argument("--view", action="store_true",
                    help="skip the wizard: single capture, terminal grid, 4-panel plot")
    ap.add_argument("--transform", default=None,
                    help="dihedral transform: with --view selects the display "
                         "transform; in the wizard overrides the detected one. "
                         "Options: " + ", ".join(TRANSFORMS) + ", flip-both")
    ap.add_argument("--save", action="store_true",
                    help="write the determined transform to configs/orientation.json "
                         "without asking (wizard: the unique match or --transform; "
                         "--view: requires --transform)")
    ap.add_argument("--out", type=Path, default=None, help="output PNG path")
    ap.add_argument("--no-show", action="store_true", help="save PNG only, no window")
    ap.add_argument("--list-transforms", action="store_true")
    args = ap.parse_args()

    if args.list_transforms:
        for name in TRANSFORMS:
            print(name)
        print("flip-both (alias of rot180)")
        return

    forced = resolve_transform(args.transform) if args.transform else None
    if args.view and args.save and not forced:
        raise SystemExit("[orient] in --view mode, --save requires an explicit "
                         "--transform so the wrong mapping can't be frozen by accident")

    try:
        with linkmod.Link(args.port) as lk:
            print(f"[orient] port: {lk.port} (opening resets the board — waiting for banner)")
            banner = lk.wait_banner()
            linkmod.print_banner(banner)

            reply = lk.command("PING")
            if "PONG" not in reply:
                raise linkmod.LinkError(f"unexpected PING reply: {reply!r}")
            print(f"[orient] PING -> {reply}")

            if args.view:
                cap = capture_medians(lk, args.frames)
                determined = forced or (load_orientation() if ORIENTATION_JSON.exists()
                                        else "identity")
            else:
                detected, cap = run_wizard(lk, args)
                if forced and detected and forced != detected:
                    print(f"[orient] NOTE: --transform {forced} overrides the "
                          f"detected '{detected}'")
                determined = forced or detected
    except linkmod.LinkError as e:
        raise SystemExit(f"[orient] {e}")

    print_raw_distance(cap)

    tf_for_plot = determined or "identity"
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_png = args.out or (DATA_DIR / f"orient_{stamp}_{tf_for_plot}.png")
    plot_panels(tf_for_plot, cap, out_png, show=not args.no_show)

    if args.save:
        if determined is None:
            raise SystemExit("[orient] --save given but no unambiguous transform "
                             "was determined; nothing saved")
        save_orientation(determined, args.frames)
    elif determined and not args.view and sys.stdin.isatty():
        ans = input(f"\nSave transform '{determined}' to "
                    f"{ORIENTATION_JSON.name}? [y/N] ").strip().lower()
        if ans == "y":
            save_orientation(determined, args.frames)
        else:
            print(f"[orient] not saved — later: "
                  f"python orient.py --view --transform {determined} --save")


if __name__ == "__main__":
    main()
