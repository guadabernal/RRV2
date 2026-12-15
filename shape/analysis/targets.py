"""Does asking every ToF zone for two targets cost anything? Captures taken with one and with two, side by side.

    python shape/analysis/targets.py <capture> [<capture> ...] [--out shape/figures/targets]

How many targets a zone was asked for is in every frame, so the captures are sorted by it; give at least one of
each, taken under the same conditions (shape/README.md "One target or two"). For each capture it prints, and
writes to targets.csv:
  - the link: ToF frames a second from each sensor, the share lost (gaps in the sensors' own frame count), and
    the longest wait between two frames of a sensor
  - the ranging, over the stretches the robot stood still: the share of zones with a usable range (status 5, 6 or
    9), the scatter of a zone's strongest return from frame to frame, and the sensor's own sigma
  - the second target: the share of zones that had a usable one, and how far apart the two were
  - the map, when the robot drove: how many 1 cm cells its obstacle points fall in for every thousand of them (the
    fewer, the sharper), and how far apart the same wall lies in views 10 s apart (dust/analysis/replay.py)
and draws targets.png: (a) the share of usable ranges and (b) the scatter, against the range, one line for one
target and one for two; (c) how far behind the first target the second lies. Needs numpy, scipy and matplotlib.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import math
from pathlib import Path
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1]), str(HERE.parents[1] / "dust" / "analysis"), str(HERE)]
from rrv2.figures import PAGE_IN, TOL_MUTED, panel_label, styled  # noqa: E402
from rrv2.link.capture import load  # noqa: E402
from rrv2.link.fleet import STATE, TOF  # noqa: E402
from rrv2.sensing.mapping import MapConfig  # noqa: E402
from rrv2.sensing.pointcloud import MIN_MM, WEIGHTS  # noqa: E402
from vine import missions, write_csv  # noqa: E402

FIGURES = HERE.parent / "figures" / "targets"
STILL_S = 0.5               # the encoders unchanged for this long: the robot stands
STRETCH = (10, 100)         # frames of a stretch standing still that a zone's scatter is worked out over
RANGES_MM = np.arange(0, 2100, 150)
COLORS = {1: TOL_MUTED["indigo"], 2: TOL_MUTED["rose"]}


def frames(piece) -> dict:
    """(robot, sensor) -> (times, frame counts, distances (N, 64, targets), usable, sigmas, the robot stood)."""
    rows, moved, counts = defaultdict(list), {}, {}
    for r in piece:
        if r.get("event") != "rx":
            continue
        rid = r["robot_id"]
        if r["kind"] == STATE:
            now = (r["data"]["encoder_left"], r["data"]["encoder_right"])
            if counts.get(rid) != now:
                counts[rid], moved[rid] = now, r["host_time"]
        elif r["kind"] == TOF and r["data"]["resolution"] == 64:
            d = r["data"]
            rows[rid, d["sensor"]].append((r["host_time"], d["seq"], np.reshape(d["dist"], (64, -1)), np.reshape(d["status"], (64, -1)),
                                           np.reshape(d["sigma"], (64, -1)), r["host_time"] - moved.get(rid, r["host_time"]) >= STILL_S))
    out = {}
    for key, found in rows.items():
        t, seq, dist, status, sigma, stood = (np.array(v) for v in zip(*found))
        dist = dist.astype(float)
        out[key] = (t, seq.astype(np.int64), dist, np.isin(status, tuple(WEIGHTS)) & (dist >= MIN_MM), sigma.astype(float), stood)
    return out


def standing(stood: np.ndarray) -> list[slice]:
    edges = np.flatnonzero(np.diff(np.concatenate([[0], stood.astype(int), [0]])))
    out = []
    for lo, hi in zip(edges[::2], edges[1::2]):
        out += [slice(a, min(a + STRETCH[1], hi)) for a in range(lo, hi, STRETCH[1]) if min(a + STRETCH[1], hi) - a >= STRETCH[0]]
    return out


def measure(path: Path) -> tuple[dict, dict]:
    """(a row of the table, per standing zone: its range, share usable, scatter; and the second targets' distances behind the first)."""
    piece = missions(list(load(path)))[-1]
    sensors = frames(piece)
    if not sensors:
        raise SystemExit(f"{path.name}: no 8x8 ToF frames")
    targets = {f[2].shape[2] for f in sensors.values()}
    if len(targets) > 1:
        raise SystemExit(f"{path.name}: robots asked for different numbers of targets in one capture: compare them one robot a capture")
    zones, behind, rates, lost, waits, second = [], [], [], [], [], []
    for t, seq, dist, usable, sigma, stood in sensors.values():
        steps = np.diff(seq)
        steps = steps[(steps > 0) & (steps < 1000)]
        rates.append((len(t) - 1) / (t[-1] - t[0]))
        lost.append(1 - len(steps) / max(1, steps.sum()))
        waits.append(np.diff(t).max())
        if dist.shape[2] > 1:
            both = usable[:, :, 0] & usable[:, :, 1:].any(axis=2)
            second.append(both.mean())
            other = np.where(usable[:, :, 1], dist[:, :, 1], np.nan)
            behind.append(np.abs(other - dist[:, :, 0])[both])
        for part in standing(stood):
            ok, d = usable[part][:, :, 0], np.where(usable[part][:, :, 0], dist[part][:, :, 0], np.nan)
            any_ok = usable[part].any(axis=2).mean(axis=0)
            for z in np.flatnonzero(ok.sum(axis=0) >= 5):
                middle = np.nanmedian(d[:, z])
                zones.append((middle, any_ok[z], 1.4826 * np.nanmedian(np.abs(d[:, z] - middle)), np.nanmedian(np.where(ok[:, z], sigma[part][:, z, 0], np.nan))))
            zones += [(math.nan, any_ok[z], math.nan, math.nan) for z in np.flatnonzero(ok.sum(axis=0) < 5)]
    zones = np.array(zones).reshape(-1, 4)
    n = targets.pop()
    row = dict(run=path.name.split(".")[0], targets=n, frames_a_second=round(float(np.mean(rates)), 2), lost_percent=round(100 * float(np.mean(lost)), 2),
               longest_wait_ms=round(1000 * max(waits)), standing_zones=len(zones))
    if len(zones):
        row.update(usable_percent=round(100 * float(zones[:, 1].mean()), 1), scatter_mm=round(float(np.nanmedian(zones[:, 2])), 2), sigma_mm=round(float(np.nanmedian(zones[:, 3])), 1))
    if second:
        gaps = np.concatenate(behind)
        row.update(second_percent=round(100 * float(np.mean(second)), 1), second_behind_mm=round(float(np.median(gaps))) if len(gaps) else None,
                   second_nearest_mm=round(float(np.percentile(gaps, 5))) if len(gaps) else None)
    if piece[0].get("event") == "mission":
        import replay
        mappers = replay.replay(piece, MapConfig(size_m=8.0, keep_hits=True), to_end=False)
        points = [replay.obstacle_points(m.live) for m in mappers.values() if m.live.hits]
        if points and sum(map(len, points)) > 1000:
            points = np.vstack(points)
            near, _, _ = replay.agreement(points)
            row.update(cells_per_1000=round(replay.sharpness(points)), apart_mm=round(1000 * near, 1) if math.isfinite(near) else None)
    return row, dict(zones=zones, behind=np.concatenate(behind) if behind else np.zeros(0))


@styled
def draw(found: dict, png: Path):
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, 3, figsize=(PAGE_IN, 2.1), layout="constrained")
    middles = (RANGES_MM[:-1] + RANGES_MM[1:]) / 2
    for n, parts in sorted(found.items()):
        zones = np.vstack([p["zones"] for p in parts])
        which = np.digitize(zones[:, 0], RANGES_MM) - 1
        for ax, column, scale in ((axes[0], 1, 100), (axes[1], 2, 1)):
            values = np.array([np.nanmedian(zones[which == k, column]) if column == 2 and (which == k).sum() >= 10 else
                               zones[which == k, column].mean() if (which == k).sum() >= 10 else np.nan for k in range(len(middles))])
            ax.plot(middles / 1000, scale * values, "-o", color=COLORS.get(n, "black"), markersize=2.5, linewidth=0.9, label=f"{n} target{'s' * (n > 1)} a zone")
        if n > 1:
            axes[2].hist(np.concatenate([p["behind"] for p in parts]) / 1000, bins=np.arange(0, 2.05, 0.05), color=COLORS.get(n, "black"))
    axes[0].set_ylabel("Usable ranges (%)")
    axes[1].set_ylabel("Scatter (mm)")
    axes[2].set_ylabel("Zones read")
    for ax, name in zip(axes, ("Range (m)", "Range (m)", "Second target behind the first (m)")):
        ax.set_xlabel(name)
        ax.set_ylim(0, None)
    for ax, letter in zip(axes, "abc"):
        panel_label(ax, f"({letter})")
    fig.legend(*axes[0].get_legend_handles_labels(), loc="outside upper center", ncols=2)
    fig.savefig(png)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("captures", type=Path, nargs="+")
    ap.add_argument("--out", type=Path, default=FIGURES)
    a = ap.parse_args()
    rows, found = [], defaultdict(list)
    for path in a.captures:
        row, parts = measure(path)
        rows.append(row)
        found[row["targets"]].append(parts)
        print("  ".join(f"{k} {v}" for k, v in row.items()))
    if len(found) < 2:
        print(f"every capture given asked for {min(found)} target(s) a zone: nothing to compare yet")
    a.out.mkdir(parents=True, exist_ok=True)
    write_csv(a.out / "targets.csv", sorted(rows, key=lambda r: r["targets"]))
    import matplotlib
    matplotlib.use("Agg")
    draw(found, a.out / "targets.png")
    print(f"wrote {a.out}")


if __name__ == "__main__":
    main()
