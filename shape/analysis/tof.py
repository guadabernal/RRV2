"""Draw what a ToF recording from the website's Test tab collected (shape/data/tof/<run>.csv).

    python shape/analysis/tof.py shape/data/tof/<run>.csv [more recordings...]   (2026-11-16's: shape/archive/2026-11-16/tof/)

Writes shape/figures/raw_runs/<run>_zones.png: for each sensor (a row), the median over the
recording of every zone's distance, signal and ambient, laid out as the sensor's zone grid
(zone = row * side + column, as the sensor numbers them). Distance counts only valid ranges
(status 5, 6 or 9, as rrv2/sensing/pointcloud.py). Needs numpy and matplotlib.
"""
from __future__ import annotations

import argparse
import csv
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from rrv2.figures import PAGE_IN, styled  # noqa: E402

FIGURES = Path(__file__).resolve().parents[1] / "figures"
VALID = {5, 6, 9}
MISSING = "#c8c8c8"      # zones with no valid range
CHANNELS = (("distance_mm", "Distance (mm)"), ("signal_kcps_per_spad", "Signal (kcps/SPAD)"),
            ("ambient_kcps_per_spad", "Ambient (kcps/SPAD)"))


def medians(path: Path) -> dict[str, dict[str, np.ndarray]]:
    """{sensor: {channel: (side, side) per-zone median}} over every frame of the first target."""
    values: dict[str, dict[str, dict[int, list[float]]]] = {}
    sides = {}
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row["target"] != "0":
                continue
            sensor, zone = row["sensor"], int(row["zone"])
            sides[sensor] = int(round(int(row["resolution"]) ** 0.5))
            channels = values.setdefault(sensor, {name: {} for name, _ in CHANNELS})
            for name, _ in CHANNELS:
                if name == "distance_mm" and int(row["status"]) not in VALID:
                    continue
                channels[name].setdefault(zone, []).append(float(row[name]))
    out = {}
    for sensor in sorted(values):
        side = sides[sensor]
        out[sensor] = {}
        for name, _ in CHANNELS:
            grid = np.full(side * side, np.nan)
            for zone, v in values[sensor][name].items():
                grid[zone] = np.median(v)
            out[sensor][name] = grid.reshape(side, side)
    return out


@styled
def draw(path: Path, out: Path) -> Path | None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    grids = medians(path)
    if not grids:
        return None
    from matplotlib.patches import Patch
    rows = len(grids)
    cmap = matplotlib.colormaps["Blues"].copy()
    cmap.set_bad(MISSING)
    fig, axes = plt.subplots(rows, len(CHANNELS), figsize=(PAGE_IN, 1.85 * rows + 0.35), squeeze=False,
                             layout="constrained")
    for r, (sensor, channels) in enumerate(grids.items()):
        for c, (name, label) in enumerate(CHANNELS):
            ax = axes[r][c]
            image = ax.imshow(channels[name], cmap=cmap, interpolation="nearest")
            ax.grid(False)
            fig.colorbar(image, ax=ax, shrink=0.9).set_label(label)
            if r == rows - 1:
                ax.set_xlabel("Zone column")
            if c == 0:
                ax.set_ylabel(f"Sensor {sensor}, zone row")
    fig.legend(handles=[Patch(facecolor=MISSING, label="No valid range")], loc="outside lower center")
    out.mkdir(parents=True, exist_ok=True)
    png = out / f"{path.name.split('.')[0]}_zones.png"
    fig.savefig(png)
    plt.close(fig)
    return png


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("recordings", type=Path, nargs="+")
    ap.add_argument("--out", type=Path, default=FIGURES / "raw_runs", help="figure folder (default: shape/figures/raw_runs)")
    a = ap.parse_args()
    for path in a.recordings:
        png = draw(path, a.out)
        print("wrote", png) if png else print(f"{path}: no frames")


if __name__ == "__main__":
    main()
