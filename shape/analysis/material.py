"""Experiment 0: does a ToF sensor range to a material's surface, or through it to the wall behind?

    python shape/analysis/material.py <recording> [more recordings...] [--label name ...] [--sensor B]
        [--expect name=surface_mm,wall_mm ...] [--zones centre|all] [--from s] [--to s] [--robot id] [--out dir]

The robot stands still, a sample of the material (or the inflated tube) is held a measured distance in front of
a sensor, and a wall stands a measured, larger distance behind it. Each recording is one such layout: a ToF
recording from the website's Test tab (shape/data/tof/<run>.csv) or a capture (shape/data/runs/<run>.jsonl[.gz]:
every ToF frame of its robot, or those between --from and --to seconds after its first record; --robot picks one
of several). Give the wall with nothing in front of it first. --label names the recordings in their order
(default: the file's name), and --sensor keeps one sensor (default: every one in the recording).

For each recording and sensor, over the central 4x4 zones (--zones all: every zone), this prints per zone the
median range, its spread (the MAD over the frames, and the sigma the sensor reports), the share of frames with a
usable status (5, 6 or 9 and 20 mm or more, as rrv2/sensing/pointcloud.py), the signal, reflectance, ambient and
targets detected, and the statuses by how often they came. The range of a zone is its first target's; when the
firmware sends several targets a zone, the second one's range is given too: a clear film in front of a wall may
show as two targets.

--expect name=surface_mm,wall_mm gives a recording's measured layout (name is its label; leave the surface out for
the bare wall: wall=,600). Without it, a capture may give it: the note typed at Start on the Explore tab (or a
trial's), such as "film 200 mm, wall 60 cm". Every zone-frame then ranges to the surface, to the wall
behind (each within --tol-mm or --tol-pct of the distance, whichever is more: 15 mm, 8%), in between (a mixed
pixel), elsewhere or nowhere, and the recording gets a verdict from the class that holds 70% of them. The sensor
gives depth along its axis, so measure both distances from the face of the sensor the sample is in front of, and
name it with --sensor: the wall is at a slant to the other two.

Every recording after the first is also compared with the first, zone by zone: how much nearer its medians are,
and the share of zone-frames that read as the first did, nearer or farther. And its ranges are split in two
where they split best, to say whether they have two modes.

Writes shape/figures/material/<first recording>/: summary.csv, a row per recording and sensor, and ranges.png, a
row per recording: the histogram of the counted zones' ranges (the expected surface and wall marked) and each
sensor's median range per zone, laid out as the sensor sees them at roll 0 (zone row*8+col: row runs to the
left, col down). Needs numpy and matplotlib.
"""
from __future__ import annotations

import argparse
import csv
from itertools import groupby
from operator import itemgetter
from pathlib import Path
import re
import sys
from types import SimpleNamespace
import warnings

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from rrv2.figures import BAND, COLUMN_IN, INK, PAGE_IN, TOL_MUTED, styled  # noqa: E402
from rrv2.link.capture import load  # noqa: E402
from rrv2.link.fleet import TOF  # noqa: E402
from rrv2.sensing.pointcloud import FOV_DEG, MIN_MM, WEIGHTS  # noqa: E402

FIGURES = Path(__file__).resolve().parents[1] / "figures" / "material"
VALID = tuple(WEIGHTS)      # usable statuses
TOL_MM, TOL_PCT = 15.0, 8.0     # a range is at an expected distance within the larger of these
DECIDE = 0.7                # the share of zone-frames a class needs to be the verdict
BIN_MM = 5.0                # bins the ranges are split in two on
BIMODAL_D = 4.0             # Ashman's D between the two parts: one spread-out mode cut in half gives up to 3.5
MIN_MODE = 0.05             # and the smaller part holds this share of the ranges or more
MISSING = "#c8c8c8"         # zones with no usable range
COLORS = {"A": TOL_MUTED["indigo"], "B": TOL_MUTED["rose"], "C": TOL_MUTED["teal"]}
SURFACE, WALL, BETWEEN, ELSEWHERE, NOTHING = range(5)
CLASSES = ("surface", "wall behind", "between", "elsewhere", "nothing")
SAYS = ("the sensor ranges to its surface", "the sensor sees through it",
        "the sensor ranges between the two (mixed returns)", "the sensor ranges to neither the surface nor the wall",
        "the sensor gets no usable range")
NOTE = re.compile(r"(surface|material|film|fabric|plastic|tube|sample|wall)\D{0,12}?(\d+(?:\.\d+)?)\s*(mm|cm|m)?\b")
UNITS = {"mm": 1.0, "cm": 10.0, "m": 1000.0}
CSV_FIELDS = dict(amb="ambient_kcps_per_spad", ntgt="targets_detected", dist="distance_mm", status="status",
                  sig="signal_kcps_per_spad", sigma="sigma_mm", refl="reflectance_pct")


def csv_frames(path: Path):
    """A Test tab recording as a capture holds its frames: (host time, robot, sensor, frame as unpack_tof gives it)."""
    key = itemgetter("host_time_s", "robot_id", "sensor", "frame_seq", "esp_millis")
    with path.open(newline="", encoding="utf-8") as fh:
        for (t, robot, sensor, _, millis), rows in groupby(csv.DictReader(fh), key=key):
            rows = list(rows)
            zones = int(rows[0]["resolution"])
            if len(rows) % zones:       # the recording stopped inside this frame
                continue
            frame = {k: np.array([float(r[name]) for r in rows]).reshape(zones, -1) for k, name in CSV_FIELDS.items()}
            yield float(t), robot, sensor, dict(frame, resolution=zones, esp_millis=int(millis),
                                                amb=frame["amb"][:, 0], ntgt=frame["ntgt"][:, 0])


def layout(record: dict):
    """(surface mm, wall mm) as a trial or experiment record gives them, None for one it does not say: its
    surface_mm and wall_mm, else its note; a trial's distance_m is the surface when the note gives the wall."""
    found = {k: float(record[k + "_mm"]) for k in ("surface", "wall") if isinstance(record.get(k + "_mm"), (int, float))}
    for what, value, unit in NOTE.findall(str(record.get("note", "")).lower()):
        found.setdefault("wall" if what == "wall" else "surface", float(value) * UNITS[unit or "mm"])
    if "wall" in found and isinstance(record.get("distance_m"), (int, float)):
        found.setdefault("surface", 1000.0 * record["distance_m"])
    return (found.get("surface"), found.get("wall")) if found else None


def read(path: Path, label: str | None, a):
    """A recording: per sensor, its frames as arrays (frame, zone[, target]); and the layout its records give."""
    name = path.name.split(".")[0]
    rec = SimpleNamespace(name=name, label=label or name, named=bool(label), path=path, layout=None, sensors={}, robot=None)
    start, frames = None, []
    if path.suffix == ".csv":
        frames = list(csv_frames(path))
    else:
        for r in load(path):
            start = r.get("host_time") if start is None else start
            if r.get("event") in ("trial", "experiment"):
                rec.layout = rec.layout or layout(r)
            elif r.get("event") == "mission" and isinstance(r.get("experiment"), dict):      # a Start's label and note
                rec.layout = rec.layout or layout(r["experiment"])
            elif r.get("event") == "rx" and r.get("kind") == TOF:
                i = r["data"]["sensor"]
                frames.append((r["host_time"], r["robot_id"], "ABC"[i] if i < 3 else str(i), r["data"]))
    if not frames:
        return rec
    start = frames[0][0] if start is None else start
    robots = sorted({f[1] for f in frames})
    mine = [r for r in robots if a.robot is None or a.robot in r]
    if len(mine) != 1:
        raise SystemExit(f"{path.name} holds robots {', '.join(robots)}: pick one with --robot")
    rec.robot = mine[0]
    frames = [f for f in frames if f[1] == rec.robot and (a.from_s is None or f[0] - start >= a.from_s)
              and (a.to_s is None or f[0] - start <= a.to_s)]
    for sensor in sorted({f[2] for f in frames}):
        own = [(t, f) for t, _, s, f in frames if s == sensor]
        zones = own[0][1]["resolution"]
        own = [(t, f) for t, f in own if f["resolution"] == zones]
        field = lambda k: np.array([np.reshape(f[k], (zones, -1)) for _, f in own], float)  # noqa: E731
        rec.sensors[sensor] = SimpleNamespace(
            t=np.array([t for t, _ in own]), millis=np.array([f["esp_millis"] for _, f in own], float),
            amb=field("amb")[:, :, 0], ntgt=field("ntgt")[:, :, 0], dist=field("dist"), status=field("status"),
            sig=field("sig"), sigma=field("sigma"), refl=field("refl"))
    return rec


def median(values, axis=None):
    """The median of what is not NaN; NaN, with no warning, where everything is."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        return np.nanmedian(values, axis=axis)


def tolerance(mm, tol):
    return np.maximum(tol[0], tol[1] / 100 * np.asarray(mm, float))


def histogram(status) -> str:
    """Statuses by how often they came: "5:91% 255:9%"."""
    codes, counts = np.unique(status.astype(int), return_counts=True)
    return " ".join(f"{c}:{100 * n / status.size:.0f}%" for n, c in sorted(zip(counts.tolist(), codes.tolist()), reverse=True))


def classify(mm, surface, wall, tol):
    """Each range as SURFACE, WALL, BETWEEN or ELSEWHERE (the nearer of surface and wall when within both's
    tolerance); NOTHING where it is NaN."""
    off = [np.abs(mm - x) / tolerance(x, tol) if x is not None else np.full(mm.shape, np.inf) for x in (surface, wall)]
    kinds = np.full(mm.shape, ELSEWHERE)
    if surface is not None and wall is not None:
        kinds[(mm > surface) & (mm < wall)] = BETWEEN
    kinds[(off[1] <= 1) & (off[1] <= off[0])] = WALL
    kinds[(off[0] <= 1) & (off[0] < off[1])] = SURFACE
    kinds[np.isnan(mm)] = NOTHING
    return kinds


def two_modes(mm, tol):
    """The ranges split in two where that leaves the parts tightest (Otsu's, on BIN_MM bins): (near part's
    median, far part's median, share in the near part, whether they are two modes), or None for too few."""
    if len(mm) < 20 or np.ptp(mm) < BIN_MM:
        return None
    edges = np.arange(mm.min(), mm.max() + BIN_MM, BIN_MM)
    n = np.histogram(mm, edges)[0]
    w, s = np.cumsum(n)[:-1], np.cumsum(n * (edges[:-1] + edges[1:]) / 2)
    cut = edges[1 + int(np.argmax(w * (len(mm) - w) * (s[:-1] / w - (s[-1] - s[:-1]) / (len(mm) - w)) ** 2))]
    near, far = mm[mm < cut], mm[mm >= cut]
    spread = lambda v: max(1.0, 1.4826 * float(np.median(np.abs(v - np.median(v)))))  # noqa: E731
    lo, hi, share = float(np.median(near)), float(np.median(far)), len(near) / len(mm)
    d = 2 ** 0.5 * (hi - lo) / np.hypot(spread(near), spread(far))
    return lo, hi, share, bool(d >= BIMODAL_D and min(share, 1 - share) >= MIN_MODE and hi - lo >= 2 * tolerance(lo, tol))


def measure(rec, sensor: str, zones: str, tol):
    """What one sensor read over a recording: per-zone figures, the counted zones' ranges, and summary.csv's row."""
    s = rec.sensors[sensor]
    side = int(round(s.dist.shape[1] ** 0.5))
    inset = side // 4 if zones == "centre" else 0
    pick = np.array([r * side + c for r in range(inset, side - inset) for c in range(inset, side - inset)])
    usable = np.isin(s.status, VALID) & (s.dist >= MIN_MM)      # (frame, zone, target)
    mm = np.where(usable, s.dist, np.nan)
    first = mm[:, :, 0]
    good = lambda values: median(np.where(usable[:, :, 0], values[:, :, 0], np.nan), 0)  # noqa: E731
    zone = dict(median_mm=median(first, 0), mad_mm=median(np.abs(first - median(first, 0)), 0), sigma_mm=good(s.sigma),
                usable=usable[:, :, 0].mean(0), signal=good(s.sig), reflectance=good(s.refl), ambient=np.median(s.amb, 0),
                targets=s.ntgt.mean(0))
    if mm.shape[2] > 1:
        zone.update(second_mm=median(mm[:, :, 1], 0), second=usable[:, :, 1].mean(0))
    ranges, others = first[:, pick], mm[:, pick, 1:]
    m = SimpleNamespace(side=side, inset=inset, pick=pick, zone=zone, first=first, count=ranges.size,
                        ranges=ranges[np.isfinite(ranges)], others=others[np.isfinite(others)], lines=[])
    seconds = float(s.t[-1] - s.t[0])
    rate = 1000 / float(np.median(np.diff(s.millis))) if len(s.millis) > 1 else float("nan")
    m.modes = two_modes(m.ranges, tol)
    m.row = dict(recording=rec.name, label=rec.label, sensor=sensor, robot=rec.robot, frames=len(s.t), seconds=round(seconds, 1),
                 rate_hz=cell(rate), zones=len(pick), targets_per_zone=mm.shape[2],
                 usable_pct=cell(100 * usable[:, pick, 0].mean()), median_mm=cell(median(ranges)),
                 zone_median_min_mm=cell(np.nanmin(zone["median_mm"][pick], initial=np.inf)),
                 zone_median_max_mm=cell(np.nanmax(zone["median_mm"][pick], initial=-np.inf)),
                 mad_mm=cell(median(zone["mad_mm"][pick])), sigma_mm=cell(median(zone["sigma_mm"][pick])),
                 signal_kcps_per_spad=cell(median(zone["signal"][pick])), reflectance_pct=cell(median(zone["reflectance"][pick])),
                 ambient_kcps_per_spad=cell(np.median(zone["ambient"][pick])), targets_detected=cell(zone["targets"][pick].mean(), 2),
                 status=histogram(s.status[:, pick, 0]))
    if mm.shape[2] > 1:
        m.row.update(second_target_pct=cell(100 * usable[:, pick, 1].mean()), second_target_median_mm=cell(median(mm[:, pick, 1])))
    m.lines.append(f"{rec.label}, sensor {sensor}: {len(s.t)} frames in {seconds:.1f} s ({rate:.1f} Hz), {len(pick)} zones, "
                   f"{mm.shape[2]} target{'s' if mm.shape[2] > 1 else ''} a zone; median {text(median(ranges))} mm, "
                   f"{100 * usable[:, pick, 0].mean():.0f}% usable; statuses {m.row['status']}")
    second = "second_mm" in zone
    m.lines.append("  zone  median    MAD  sigma  usable  signal  refl  ambient  targets" + ("  second  seen" if second else "") + "  statuses")
    for z in pick:
        m.lines.append(f"  {z:>4}  {text(zone['median_mm'][z]):>6}  {text(zone['mad_mm'][z], 1):>5}  {text(zone['sigma_mm'][z], 1):>5}"
                       f"  {100 * zone['usable'][z]:>5.0f}%  {text(zone['signal'][z]):>6}  {text(zone['reflectance'][z]):>4}"
                       f"  {text(zone['ambient'][z]):>7}  {zone['targets'][z]:>7.2f}"
                       + (f"  {text(zone['second_mm'][z]):>6}  {100 * zone['second'][z]:>3.0f}%" if second else "")
                       + f"  {histogram(s.status[:, z, 0])}")
    if rec.layout:
        judge(rec, m, classify(mm[:, pick], *rec.layout, tol))
    if m.modes:
        lo, hi, share, two = m.modes
        m.row.update(bimodal=two, near_mode_mm=cell(lo), far_mode_mm=cell(hi), near_mode_pct=cell(100 * share))
        m.lines.append(f"  ranges split best at {lo:.0f} mm ({100 * share:.0f}%) and {hi:.0f} mm ({100 - 100 * share:.0f}%): "
                       + ("two modes" if two else "one mode, not two"))
    return m


def judge(rec, m, kinds):
    """The shares of zone-frames whose first target is at the surface, the wall and so on, and the verdict."""
    surface, wall = rec.layout
    share = [float((kinds[:, :, 0] == k).mean()) for k in range(len(CLASSES))]
    both = float(((kinds == SURFACE).any(2) & (kinds == WALL).any(2)).mean())
    shown = [k for k in range(len(CLASSES)) if share[k] >= 0.005 or k < BETWEEN and rec.layout[k] is not None]
    top = int(np.argmax(share))
    if share[top] < DECIDE:
        says = f"mixed, none of these holds {100 * DECIDE:.0f}%"
    elif surface is None:
        says = "the wall reads where it was measured" if top == WALL else "the wall does not read where it was measured"
    else:
        says = SAYS[top]
    names = CLASSES if surface is not None else ("surface", "wall") + CLASSES[2:]
    m.verdict = (f"{rec.label} at {surface:g} mm" if surface is not None else f"{rec.label}, wall at {wall:g} mm") + ": " \
        + ", ".join(f"{100 * share[k]:.0f}% {names[k]}" for k in shown) + f": {says}" \
        + (f"; {100 * both:.0f}% of zone-frames show surface and wall as two targets" if both >= 0.005 else "")
    m.row.update(surface_mm=surface, wall_mm=wall, **{f"{CLASSES[k].split()[0]}_pct": cell(100 * share[k]) for k in range(len(CLASSES))},
                 both_targets_pct=cell(100 * both), verdict=m.verdict)
    m.lines.append("  " + m.verdict)


def against(base, m, label: str, tol):
    """m beside the first recording's same sensor, zone by zone: how much nearer its medians are, and the share
    of its zone-frames that read as the first recording's zone median, nearer, farther or nothing."""
    if base.zone["median_mm"].shape != m.zone["median_mm"].shape:
        return
    ref = base.zone["median_mm"][m.pick]
    known = np.isfinite(ref)
    nearer = ref - m.zone["median_mm"][m.pick]
    if not np.isfinite(nearer).any():
        m.lines.append(f"  against {label}: no zone with a usable range in both")
        return
    delta, t = ref[known] - m.first[:, m.pick[known]], tolerance(ref[known], tol)
    share = [100 * float(x.mean()) for x in (np.abs(delta) <= t, delta > t, delta < -t, np.isnan(delta))]
    by = float(median(nearer))
    m.row.update(dict(zip(("as_first_pct", "nearer_pct", "farther_pct", "nothing_vs_first_pct"), map(cell, share))),
                 medians_nearer_mm=cell(by), zones_compared=int(np.isfinite(nearer).sum()))
    m.lines.append(f"  against {label}: zone medians {abs(by):.0f} mm {'nearer' if by >= 0 else 'farther'} (median of "
                   f"{int(np.isfinite(nearer).sum())} zones, {np.nanmin(nearer):+.0f} to {np.nanmax(nearer):+.0f} mm nearer); "
                   f"{share[0]:.0f}% of zone-frames read as there, {share[1]:.0f}% nearer, {share[2]:.0f}% farther, {share[3]:.0f}% nothing")


def cell(value, digits: int = 1):
    """A number for summary.csv: rounded, empty when there is none."""
    return round(float(value), digits) if np.isfinite(value) else None


def text(value, digits: int = 0) -> str:
    return f"{value:.{digits}f}" if np.isfinite(value) else "-"


@styled
def draw(rows: list, sensors: list[str], tol, png: Path):
    """A row per recording (shown name, layout, {sensor: measure}): the counted zones' ranges, then each sensor's zones."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import Normalize
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch, Rectangle
    measures = [m for _, _, by in rows for m in by.values()]
    pooled = np.concatenate([np.zeros(0)] + [np.concatenate([m.ranges, m.others]) for m in measures])
    marks = [float(x + tolerance(x, tol)) for _, at, _ in rows for x in at or () if x is not None]
    top = 1.08 * max([float(np.percentile(pooled, 99.5)) if len(pooled) else 100.0] + marks)
    step = next(b for b in (2, 5, 10, 20, 50, 100, 1000, 10000) if top / b <= 120)
    edges, half = np.arange(0, top + step, step), FOV_DEG / 2
    cmap = matplotlib.colormaps["Blues"].copy()
    cmap.set_bad(MISSING)
    wide = len(sensors) > 1
    fig, axes = plt.subplots(len(rows), 1 + len(sensors), figsize=(PAGE_IN if wide else COLUMN_IN, 1.35 * len(rows) + 0.85),
                             squeeze=False, layout="constrained",
                             gridspec_kw={"width_ratios": [2.6 if wide else 1.5] + [1] * len(sensors)})
    for r, (shown, at, by) in enumerate(rows):
        ax = axes[r][0]
        for x, style in zip(at or (), ("--", ":")):
            if x is not None:
                ax.axvspan(x - tolerance(x, tol), x + tolerance(x, tol), color=BAND, linewidth=0, zorder=0)
                ax.axvline(x, color=INK, linestyle=style, linewidth=0.7)
        for s, m in by.items():
            ax.stairs(100 * np.histogram(m.ranges, edges)[0] / m.count, edges, color=COLORS.get(s, INK))
            if len(m.others):
                ax.stairs(100 * np.histogram(m.others, edges)[0] / m.count, edges, color=COLORS.get(s, INK), linestyle=":", linewidth=0.7)
        ax.set_xlim(0, top)
        ax.set_ylim(bottom=0)
        ax.set_ylabel(shown, fontsize=8)
        if r:
            ax.sharex(axes[0][0])
        ax.tick_params(labelbottom=r == len(rows) - 1)
        for c, s in enumerate(sensors, 1):
            ax = axes[r][c]
            if s not in by:
                ax.set_axis_off()
                continue
            m = by[s]
            z = np.arange(m.side * m.side)
            grid = np.full((m.side, m.side), np.nan)
            grid[z % m.side, m.side - 1 - z // m.side] = m.zone["median_mm"]
            image = ax.imshow(grid, cmap=cmap, norm=Normalize(0, top), extent=(half, -half, -half, half), interpolation="nearest")
            if m.inset:
                edge = half - m.inset * FOV_DEG / m.side
                ax.add_patch(Rectangle((-edge, -edge), 2 * edge, 2 * edge, fill=False, edgecolor=INK, linewidth=0.6))
            ax.grid(False)
            ax.set_xticks([20, 0, -20]); ax.set_yticks([-20, 0, 20])
            ax.tick_params(labelbottom=r == len(rows) - 1, labelleft=c == 1)
            if r == 0 and wide:
                ax.annotate(f"Sensor {s}", (0.5, 1), xycoords="axes fraction", xytext=(0, 3), textcoords="offset points",
                            ha="center", va="bottom", fontsize=7)
            if c == 1:
                ax.set_ylabel("Elevation (deg)", fontsize=8)
    axes[-1][0].set_xlabel("Range (mm)")
    axes[-1][(len(sensors) + 1) // 2].set_xlabel("Azimuth, + left (deg)", fontsize=8)
    fig.supylabel("Share of zone-frames (%)", fontsize=9)
    fig.colorbar(image, ax=axes[:, 1:], shrink=0.9, pad=0.03).set_label("Median range (mm)", fontsize=8)
    handles = [Line2D([], [], color=COLORS.get(s, INK), label=f"Sensor {s}") for s in sensors]
    if any(len(m.others) for m in measures):
        handles.append(Line2D([], [], color=INK, linestyle=":", linewidth=0.7, label="Second target"))
    for i, (style, what) in enumerate((("--", "Expected surface"), (":", "Expected wall"))):
        if any(at and at[i] is not None for _, at, _ in rows):
            handles.append(Line2D([], [], color=INK, linestyle=style, linewidth=0.7, label=what))
    if any(m.inset for m in measures):
        handles.append(Line2D([], [], marker="s", linestyle="", markerfacecolor="none", markeredgecolor=INK, markersize=5, label="Zones counted"))
    handles.append(Patch(facecolor=MISSING, label="No usable range"))
    fig.legend(handles=handles, loc="outside lower center", ncols=4 if wide else 2, handletextpad=0.4, columnspacing=1.2)
    fig.savefig(png)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("recordings", type=Path, nargs="+")
    ap.add_argument("--label", nargs="*", default=[], help="a name for each recording, in their order (default: the file's name)")
    ap.add_argument("--sensor", choices=("A", "B", "C"), help="the sensor the sample is in front of (default: every sensor)")
    ap.add_argument("--expect", nargs="*", default=[], metavar="name=surface_mm,wall_mm",
                    help="a recording's measured layout; the bare wall: name=,wall_mm")
    ap.add_argument("--zones", choices=("centre", "all"), default="centre", help="the zones counted (default: the central 4x4)")
    ap.add_argument("--from", dest="from_s", type=float, help="seconds after a recording's first record to start at")
    ap.add_argument("--to", dest="to_s", type=float, help="seconds after a recording's first record to stop at")
    ap.add_argument("--robot", help="the robot, or part of its ID, when a capture holds several")
    ap.add_argument("--tol-mm", type=float, default=TOL_MM, help=f"a range is at a distance within this (default {TOL_MM:g})")
    ap.add_argument("--tol-pct", type=float, default=TOL_PCT, help=f"or within this share of it, whichever is more (default {TOL_PCT:g})")
    ap.add_argument("--out", type=Path, default=FIGURES, help="folder for the run's folder (default: shape/figures/material)")
    a = ap.parse_args()
    tol = (a.tol_mm, a.tol_pct)
    recs = [read(path, a.label[i] if i < len(a.label) else None, a) for i, path in enumerate(a.recordings)]
    for given in a.expect:
        name, _, values = given.rpartition("=")
        mine = [rec for rec in recs if name in (rec.label, rec.name)]
        try:
            surface, wall = (float(v) if v.strip() not in ("", "-") else None for v in values.split(","))
        except ValueError:
            mine = []
        if not mine:
            raise SystemExit(f"--expect {given}: write name=surface_mm,wall_mm, name one of {', '.join(rec.label for rec in recs)}")
        for rec in mine:
            rec.layout = (surface, wall)

    rows, measured, first = [], [], {}
    for i, rec in enumerate(recs):
        if not rec.sensors:
            print(f"{rec.label}: no ToF frames")
            continue
        shown = rec.label if rec.named else f"({chr(97 + i)})"
        print(f"{shown} {rec.path}" + (f": surface {text(rec.layout[0] or np.nan)} mm, wall {text(rec.layout[1] or np.nan)} mm" if rec.layout else ""))
        by = {}
        for sensor in [a.sensor] if a.sensor else sorted(rec.sensors):
            if sensor not in rec.sensors:
                print(f"{rec.label}: no sensor {sensor}")
                continue
            m = by[sensor] = measure(rec, sensor, a.zones, tol)
            if i and sensor in first:
                against(first[sensor], m, recs[0].label, tol)
            elif not i:
                first[sensor] = m
            print("\n".join(m.lines))
            measured.append(m.row)
        rows.append((shown, rec.layout, by))
    if not measured:
        raise SystemExit("no ToF frames in these recordings")
    out = a.out / recs[0].name
    out.mkdir(parents=True, exist_ok=True)
    columns = list(dict.fromkeys(k for row in measured for k in row))
    with (out / "summary.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=columns)
        w.writeheader()
        w.writerows(measured)
    draw(rows, sorted({s for _, _, by in rows for s in by}), tol, out / "ranges.png")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
