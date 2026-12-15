"""Two ways of placing the vine's LEDs, against where the phone video shows them.

    python shape/analysis/against_video.py [run ...]      # default: the three runs of 2026-12-14 with LEDs on

For each run, on its map: the LEDs' true places (shape/data/truth/<run>.json, read from the video), and each
method's places with their 95% ellipses, a line joining each to its true place:
  - Schedule-matched back-projection: every map cell given evidence by the frames that show its direction lit
    while an LED's recorded schedule says it is on; an LED is at its best cell (figures/vine/<run>/leds_backprojection.csv,
    kept from that analysis of the runs).
  - Bearings per stand, joint chain: rrv2/sensing/leds.py as shape/analysis/vine.py runs it (figures/vine/<run>/leds.csv).
Prints each method's errors and writes shape/figures/vine/<first run's day>_against_video.png.
"""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1]), str(HERE.parents[1] / "dust" / "analysis"), str(HERE)]
from rrv2.figures import PAGE_IN, TOL_MUTED, styled  # noqa: E402
import vine  # noqa: E402

RUNS = ("12_14_1725", "12_14_1731_2", "12_14_1739")
METHODS = (("Schedule-matched back-projection", "leds_backprojection.csv", TOL_MUTED["rose"], "o"),
           ("Bearings per stand, joint chain", "leds.csv", TOL_MUTED["green"], "s"))
MEASURED = TOL_MUTED["indigo"]
HALF_M = (0.55, 0.42)       # each panel reaches this far from the middle of the LEDs


def placed(path: Path) -> list[dict]:
    """A leds.csv's LEDs that have a place: id, xy, cov, seen."""
    out = []
    for row in csv.DictReader(path.open(encoding="utf-8")):
        if row["x_m"]:
            out.append(dict(id=int(row["id"]), xy=np.array([float(row["x_m"]), float(row["y_m"])]), seen=row.get("basis", "observed") == "observed",
                            cov=np.array([[float(row["cov_xx"]), float(row["cov_xy"])], [float(row["cov_xy"]), float(row["cov_yy"])]])))
    return out


@styled
def draw(runs, png: Path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.patches import Ellipse
    from matplotlib.patheffects import withStroke
    import replay as dust
    fig, axes = plt.subplots(1, len(runs), figsize=(PAGE_IN, 2.9), squeeze=False)
    for ax, run, tag in zip(axes[0], runs, "abcdef"):
        grid, _, paths = vine.kept(vine.FIGURES / run / "replay.npz")
        truth = np.array(json.loads((vine.TRUTH / f"{run}.json").read_text(encoding="utf-8"))["truth_xy"])
        ax.imshow(dust.picture(grid.states), origin="lower", extent=grid.extent, interpolation="nearest")
        ax.grid(False)
        for path in paths.values():
            ax.plot(path[:, 0], path[:, 1], color=dust.ROBOT_COLORS[0], linewidth=0.5, alpha=0.8)
        for name, file, color, mark in METHODS:
            leds = placed(vine.FIGURES / run / file)
            for led in leds:
                values, vectors = np.linalg.eigh(led["cov"])
                wide, high = 2 * math.sqrt(5.991) * np.sqrt(np.maximum(values[::-1], 0))
                ax.add_patch(Ellipse(led["xy"], wide, high, angle=math.degrees(math.atan2(vectors[1, 1], vectors[0, 1])), facecolor="none", edgecolor=color, linewidth=0.6))
                ax.plot(*led["xy"], mark, color=color, markersize=2.6, markeredgewidth=0.6, markerfacecolor=color if led["seen"] else "white")
                ax.plot(*zip(led["xy"], truth[led["id"]]), color=color, linewidth=0.5)
            errors = {led["id"]: 100 * math.dist(led["xy"], truth[led["id"]]) for led in leds}
            print(f"{run}  {name:34s} " + " ".join(f"{errors[k]:5.1f}" if k in errors else "    -" for k in range(len(truth)))
                  + f"   placed {len(errors)} of {len(truth)}, median {np.median(list(errors.values())):.1f} cm")
        ax.plot(*truth.T, "+", color=MEASURED, markersize=5, markeredgewidth=0.9)
        for k, t in enumerate(truth):
            ax.annotate(str(k), t, xytext=(-1, -7.5), textcoords="offset points", fontsize=6, color=MEASURED, ha="center",
                        path_effects=[withStroke(linewidth=1.2, foreground="white")])
        middle = truth.mean(axis=0)
        ax.set_xlim(middle[0] - HALF_M[0], middle[0] + HALF_M[0])
        ax.set_ylim(middle[1] - HALF_M[1], middle[1] + HALF_M[1])
        ax.set_aspect("equal")
        ax.set_xlabel("x (m)")
        ax.text(0.03, 0.96, f"({tag})", transform=ax.transAxes, ha="left", va="top", fontsize=9, fontweight="bold",
                path_effects=[withStroke(linewidth=1.6, foreground="white")])
    axes[0][0].set_ylabel("y (m)")
    handles = dust.state_handles() + [Line2D([], [], color=dust.ROBOT_COLORS[0], linewidth=0.8, label="Robot path"),
                                      Line2D([], [], color=MEASURED, marker="+", linestyle="", markersize=5, markeredgewidth=0.9, label="LED, from the video")]
    handles += [Line2D([], [], color=color, marker=mark, markersize=2.6, markeredgewidth=0, linewidth=0.6, label=f"{name}, 95%") for name, _, color, mark in METHODS]
    handles.append(Line2D([], [], color=METHODS[1][2], marker="s", markersize=2.6, markeredgewidth=0.6, markerfacecolor="white", linestyle="", label="LED never seen, by the chain"))
    fig.legend(handles=handles, loc="lower center", ncol=3, frameon=False, columnspacing=1.2, handlelength=1.6)
    fig.subplots_adjust(left=0.075, right=0.985, top=0.985, bottom=0.36, wspace=0.2)
    fig.savefig(png)
    plt.close(fig)


def main():
    runs = sys.argv[1:] or list(RUNS)
    png = vine.FIGURES / f"{'_'.join(runs[0].split('_')[:2])}_against_video.png"
    draw(runs, png)
    print("wrote", png)


if __name__ == "__main__":
    main()
