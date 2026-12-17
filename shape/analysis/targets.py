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
target and one for two; (c) how far behind the first target the second lies.

    python shape/analysis/targets.py --map <capture with two targets, filmed from above>

maps one run twice from the same frames: by the strongest usable target of each zone, which is what a map takes
(rrv2/sensing/pointcloud.py), and by the nearest. Prints how many cells each makes occupied, doubtful and free, and how
many of them lie within BEHIND_M behind the line of the LEDs, where the floor is bare; draws <run>_map.png, both on the
arena's picture. Needs numpy, scipy and matplotlib.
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
from rrv2.sensing.mapping import FREE, OCC, SUSPECT, UNKNOWN, MapConfig  # noqa: E402
from rrv2.sensing.pointcloud import MIN_MM, WEIGHTS  # noqa: E402
from vine import missions, write_csv  # noqa: E402

FIGURES = HERE.parent / "figures" / "targets"
BEHIND_M = 0.5              # --map: how far behind the vine is looked at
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


def nearest_first(frame: dict) -> dict:
    """A frame with each zone's usable targets put nearest first."""
    out = dict(frame)
    keys = ("sig", "sigma", "dist", "status", "refl")
    orders = [sorted(range(len(d)), key=lambda i: (s[i] not in WEIGHTS or d[i] < MIN_MM, d[i])) for d, s in zip(frame["dist"], frame["status"])]
    out.update({k: [[zone[i] for i in order] for zone, order in zip(frame[k], orders)] for k in keys})
    return out


def mapped(records, pick) -> tuple:
    """(the map's states, its LiveMap, seconds after Start, poses) of one robot's run, every ToF frame put through `pick`."""
    from rrv2.sensing.team import feed, shared_states, team
    mappers = team(records[0]["start_poses"], MapConfig(size_m=8.0), placement="unknown")
    mapper, rows = mappers[min(mappers)], []
    for r in records:
        if r.get("event") == "rx" and r["robot_id"] in mappers:
            feed(mappers, r["robot_id"], r["kind"], pick(r["data"]) if r["kind"] == TOF and r["data"]["resolution"] == 64 else r["data"], r["uptime_ms"], r["host_time"])
            if r["kind"] == STATE and mapper.live.poses:
                rows.append((r["uptime_ms"], *mapper.live.pose))
        elif r.get("event") == "mission" and r.get("look") in mappers:
            live, target = mapper.live, r.get("look_at")
            live.look(live.own((*target, 0.0))[:2] if target is not None else None)
        elif r.get("event") == "mission" and r.get("phase") in ("done", "stopped"):
            break
    rows = np.array(rows)
    return shared_states(mappers)[0], mapper.live, mapper.clock + rows[:, 0] / 1000 - records[0]["host_time"], rows[:, 1:4]


@styled
def draw_maps(run: str, png: Path):
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from overhead import RUNS, Overhead
    from rrv2.sensing.leds import _off_line, census
    piece, truth = missions(list(load(next(RUNS.glob(f"{run}.jsonl*")))))[-1], Overhead(run)
    fig, axes = plt.subplots(1, 2, figsize=(PAGE_IN, 4.5), layout="constrained")
    shades = ((FREE, "#1b7837", 1.8, 0.5), (SUSPECT, "#f0961e", 3.0, 0.9), (OCC, "#b2182b", 3.0, 0.9))
    for ax, (name, pick), letter in zip(axes, (("strongest", lambda d: d), ("nearest", nearest_first)), "ab"):
        states, live, t, poses = mapped(piece, pick)
        fit = truth.fit(t, poses)
        iy, ix = np.nonzero(states != UNKNOWN)
        xy = np.column_stack([ix, iy]) * live.cfg.cell_m + live.origin + live.cfg.cell_m / 2
        line = fit.to_map(truth.leds)
        along = line[-1] - line[0]
        side = np.column_stack([-along[1], along[0]]) / np.hypot(*along)
        robots = np.sign(np.median((poses[:, :2] - line.mean(axis=0)) @ side.ravel()))
        beyond = (xy - line.mean(axis=0)) @ side.ravel() * -robots
        u = (xy - line[0]) @ along / (along @ along)
        behind = (_off_line(xy, line) > 0.16) & (beyond > 0) & (beyond < BEHIND_M) & (u > 0) & (u < 1)
        here = states[iy, ix]
        print(f"{run}, the {name} target: " + ", ".join(f"{n} {k}" for k, n in census(states).items() if k != "unknown")
              + f"; behind the vine {int((here[behind] == OCC).sum())} occupied, {int((here[behind] == SUSPECT).sum())} doubtful, {int((here[behind] == FREE).sum())} free; "
              + f"position {fit.summary()['position_rms_cm']} cm")
        at = np.column_stack([xy, np.ones(len(xy))]) @ fit.to_arena().T
        ax.imshow(plt.imread(Overhead(run).arena))
        for code, color, mark, alpha in shades:
            ax.plot(*at[here == code, :2].T, "s", color=color, markersize=mark * 0.6, markeredgewidth=0, alpha=alpha)
        ax.set_xlim(0, 1080)
        ax.set_ylim(1480, 260)
        ax.set_axis_off()
        ax.text(0.03, 0.97, f"({letter})", transform=ax.transAxes, va="top", fontweight="bold", bbox=dict(facecolor="white", edgecolor="none", pad=1.5))
    fig.legend(handles=[Line2D([], [], color=c, marker="s", linestyle="", markersize=4, markeredgewidth=0, label=n) for c, n in (("#b2182b", "Occupied"), ("#f0961e", "Suspect"), ("#1b7837", "Free"))],
               loc="outside lower center", ncols=3)
    fig.savefig(png)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("captures", type=Path, nargs="+")
    ap.add_argument("--map", action="store_true", help="map each capture by the strongest and by the nearest target of every zone")
    ap.add_argument("--out", type=Path, default=FIGURES)
    a = ap.parse_args()
    if a.map:
        import matplotlib
        matplotlib.use("Agg")
        a.out.mkdir(parents=True, exist_ok=True)
        for path in a.captures:
            run = path.name.split(".")[0]
            draw_maps(run, a.out / f"{run}_map.png")
            print("wrote", a.out / f"{run}_map.png")
        return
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
