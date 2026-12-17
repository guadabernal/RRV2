"""Rebuild the map of a run in dust/data/runs/, exactly as it was built live, report on the run, and draw it.

    python dust/analysis/replay.py dust/data/runs/<run>.jsonl.gz [more runs...]

The website's mission and this replay feed the same Mapper (rrv2/sensing/mapper.py) the same packets in the
same order, so the map here is the map the mission planned on, as long as the code and
rrv2/robots/profiles.py have not changed since (the capture records the code version and each robot's
calibration; a different calibration is reported). A capture holds one mission per Start: the last
one is replayed, up to where it ended, unless --mission picks another or --all carries on to the end
of the capture. Every robot starts at the start pose the mission recorded, and its map is laid in
the shared frame where and when the mission laid it (the capture records each correction of the
pose graph, `slam`; a capture without one lays each map where its robot was put down). --slam
instead solves the pose graph afresh, as the mission would have, every ALIGN_S and once more at the
end: for a capture from before the mission did, or to try other settings; with --unknown-starts
every robot starts at its own origin, as the page's "unknown" starting poses have it. --align works out the earlier rigid
fit afresh, to compare. A capture without a mission (robots driven by hand) is replayed whole,
every robot at the origin. dust/analysis/experiments.py replays a run all these ways at once and
tables how they compare.

The report, per robot:
- what went into the map and what it holds;
- pose trouble: time without the IMU, and tilts (the robot against something), with how far the
  wheels turned meanwhile;
- how well the map agrees with itself: obstacle points seen at least 10 s apart that lie within
  0.1 m of each other should be the same thing, so their distance is drift. Points with nothing that
  near are left out, so this is agreement, not how right the map is. No shape is assumed.
- whether placing frames a little earlier or later would sharpen the map (POSE_LAG_MS);
- where its map was laid in the shared frame, how sure that was, and how its returns then sit
  against the other robots': the share that lie on theirs, and deep in what they hold free.
From a mission it also lists what each robot did and why: its states with their reasons and the
guard's verdicts, as recorded.

Figures, named after the run (--out moves them):
  dust/figures/<run>_map.png              the map with each robot's path
  dust/figures/raw_runs/<run>_points.png  what the run collected: obstacle points and paths
  dust/figures/raw_runs/<run>_motion.png  wheel speeds and IMU heading over time
--npz also writes <run>_map.npz beside the map: the states, each robot's path (corrected), its
`corrections` and their `covariances`, which joined map it is on, and `observations` (which frames
went into the map and the pose each was placed at), and what made the map (capture, code,
calibration versions, settings). Needs numpy, scipy and matplotlib.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import math
from pathlib import Path
import sys
import time

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from rrv2.figures import COLUMN_IN, MUTED, PAGE_IN, robot_names, styled  # noqa: E402
from rrv2.link.capture import code_version, load  # noqa: E402
from rrv2.sensing.cloud import HIT  # noqa: E402
from rrv2.sensing import align as fitting  # noqa: E402
from rrv2.link.fleet import IMU, STATE  # noqa: E402
from rrv2.sensing.mapper import POSES, TILT_DEG, Mapper  # noqa: E402
from rrv2.sensing.team import (ALIGN_S, adopt, align, begin_gyros, due, evidence, feed, shared_states, team, slam_snapshot,  # noqa: E402
                               slam_solve, slam_adopt, slam_place, robot_states)
from rrv2.sensing.mapping import FREE, OCC, SUSPECT, UNKNOWN, MapConfig  # noqa: E402
from rrv2.sensing.odometry import count_delta, yaw_from_quat  # noqa: E402
from rrv2.robots.profiles import profile_for  # noqa: E402

def missions(records) -> list[list[dict]]:
    """Split a capture at each mission start (exploring, a route, or driven by hand with the map kept).
    Without one, the whole capture is one piece."""
    pieces, head = [], []
    for r in records:
        if r.get("event") == "mission" and r.get("phase") in ("spin", "route", "manual") and "start_poses" in r:
            pieces.append([r])
        elif pieces:
            pieces[-1].append(r)
        else:
            head.append(r)
    return pieces or [head]


def replay(records, cfg: MapConfig | None = None, to_end: bool = True, afresh: bool = False,
           slam: bool = False, placement: str | None = None, starts: dict | None = None,
           solves: list | None = None, watch=None) -> dict[str, Mapper]:
    """Rebuild every robot's map from the records of one mission (or of a capture without one),
    stopping where the mission ended unless `to_end`. Each map is laid in the shared frame as the
    capture says the mission laid it, or as worked out here every ALIGN_S of the capture: by the pose
    graph with `slam` (`placement` "unknown": no start poses), by the earlier rigid fit with `afresh`.
    The corrections a capture recorded are for the poses its mission worked out: from one made before the poses were
    worked out as they are now (mapper.POSES) they are not used, and the pose graph is solved afresh.
    `starts` replaces the start poses the mission recorded; `solves` gets how long each fit took (s); `watch`
    is called with each packet and the mappers, once they have it."""
    records = list(records)
    if slam and afresh:
        raise ValueError("the pose graph or the earlier rigid fit, not both")
    start = records[0] if records and records[0].get("event") == "mission" else {}
    poses = starts or start.get("start_poses") or {r["robot_id"]: (0.0, 0.0, 0.0) for r in records if r.get("event") == "rx"}
    has_graph = any(r.get("event") == "mission" and "slam" in r for r in records)
    if has_graph and start.get("poses") != POSES and not afresh:
        slam = True         # its corrections were solved for poses worked out another way: they are solved again for these
    mode = (placement or start.get("placement", "approximate")) if slam or has_graph else "legacy"
    mappers = team(poses, cfg, placement=mode)
    begin_gyros(mappers, start)
    again = None
    for r in records:
        if r.get("event") == "rx":
            feed(mappers, r["robot_id"], r["kind"], r["data"], r["uptime_ms"], r.get("host_time"))
            if watch is not None:
                watch(r, mappers)
            again = again or r.get("host_time", 0.0) + ALIGN_S
            if (afresh or slam) and r.get("host_time", 0.0) >= again:
                again = r["host_time"] + ALIGN_S
                began = time.perf_counter()
                if slam:
                    slam_adopt(mappers, slam_solve(slam_snapshot(mappers)))
                else:
                    adopt(mappers, align(due(mappers)))
                if solves is not None:
                    solves.append(time.perf_counter() - began)
        elif r.get("event") == "mission" and "slam" in r and not (afresh or slam):
            slam_place(mappers, r["slam"])
        elif r.get("event") == "mission" and r.get("look") in mappers:
            live = mappers[r["look"]].live
            target = r.get("look_at")
            live.look(live.own((*target, 0.0))[:2] if target is not None else None)
        elif r.get("event") == "mission" and r.get("phase") in ("done", "stopped") and not to_end:
            break
    if slam:
        began = time.perf_counter()
        slam_adopt(mappers, slam_solve(slam_snapshot(mappers, finalize=True)))
        if solves is not None:
            solves.append(time.perf_counter() - began)
    return mappers


def until_done(records) -> list[dict]:
    """The records of a mission up to where it ended."""
    for i, r in enumerate(records):
        if r.get("event") == "mission" and r.get("phase") in ("done", "stopped"):
            return records[:i + 1]
    return records


# ---- the report ----
def sharpness(points: np.ndarray) -> float:
    """1 cm cells per 1000 obstacle points: the lower, the sharper the map."""
    return 1000 * len(np.unique(np.floor(points[:, :2] / 0.01).astype(int), axis=0)) / max(1, len(points))


def agreement(points: np.ndarray, apart_ms: float = 10000.0, within_m: float = 0.1):
    """Obstacle points (x, y, t_ms) seen `apart_ms` apart and lying within `within_m` of each other
    are taken to be the same thing; their distance is how far the map has drifted between visits.
    Points with nothing within `within_m` are left out: this is how well the map agrees with itself.
    Returns (median m, 90th percentile m, share of the later points that had an earlier one near)."""
    window = np.floor((points[:, 2] - points[:, 2].min()) / (apart_ms / 2)).astype(int)
    found, tried = [], 0
    for w in range(2, window.max() + 1):
        later = points[window == w, :2]
        earlier = np.unique(np.round(points[window <= w - 2, :2] / 0.005), axis=0) * 0.005
        if not len(later) or not len(earlier):
            continue
        later = later[:: max(1, len(later) // 1500)]
        tried += len(later)
        for i in range(0, len(later), 200):
            d = np.hypot(later[i:i + 200, None, 0] - earlier[None, :, 0], later[i:i + 200, None, 1] - earlier[None, :, 1]).min(axis=1)
            found.append(d[d < within_m])
    d = np.concatenate(found) if found else np.zeros(0)
    return (float(np.median(d)), float(np.percentile(d, 90)), len(d) / tried) if len(d) else None


def laid(mapper: Mapper, mappers: dict[str, Mapper]) -> list[str]:
    """Where a robot's map lies in the shared frame, and how its returns sit against the other robots'."""
    live, lines = mapper.live, []
    if len(mappers) < 2:
        return lines
    x, y, turn = live.shared(live.start, ms=0)
    where = f"start at ({x:+.3f}, {y:+.3f}) facing {math.degrees(turn):+.1f} deg, placed at ({live.start[0]:+.3f}, {live.start[1]:+.3f}) facing {math.degrees(live.start[2]):+.1f}"
    if mapper.laid or mapper.fit:
        fit, at = mapper.laid or mapper.fit
        lines.append(("laid in the shared frame by its fit" if mapper.laid else "left as placed, the fit was never sure; the last") + f" {at:.0f} s into its run: {where}; "
                     f"the fit +-{1000 * fit.sigma[0]:.0f} mm, +-{1000 * fit.sigma[1]:.0f} mm, +-{math.degrees(fit.sigma[2]):.1f} deg, "
                     f"{fit.agree:.0f} cells agreeing, the next best place {100 * fit.rival:.0f}% as good")
    elif len(live.corrections):
        covariance = live.covariance_at()
        lines.append(f"laid in the shared frame by the pose graph, {len(live.corrections)} corrections over the run: {where}; "
                     f"at the end +-{1000 * np.sqrt(np.diag(covariance)[:2]).max():.0f} mm, "
                     f"+-{math.degrees(math.sqrt(covariance[2, 2])):.1f} deg (from noise assumed, not measured)")
    elif live.anchor:
        lines.append(f"laid in the shared frame as the mission laid it: {where}")
    if not any(m is not mapper and m.component == mapper.component for m in mappers.values()):
        lines.append("never joined to the other robots' maps: kept out of the shared map")
        return lines
    seen = against(mapper, mappers)
    if seen:
        lines.append(f"against the others: {100 * seen[0]:.0f}% of its {seen[2]} marks lie on theirs seen from the same side, "
                     f"{100 * seen[1]:.1f}% deep in what they hold free")
    return lines


def against(mapper: Mapper, mappers: dict[str, Mapper]):
    """How a robot's returns sit against those of the robots on the same joined map: (the share of its marks
    that lie on theirs seen from the same side, the share deep in what they hold free, how many marks).
    None when no other robot is on its map, or one of them has nothing on it yet."""
    marks, _ = evidence(mapper)
    rest = [evidence(m) for m in mappers.values() if m is not mapper and m.component == mapper.component]
    if not rest or not len(marks):
        return None
    theirs = (np.vstack([e[0] for e in rest]), np.vstack([e[1] for e in rest]))
    if not len(theirs[0]):
        return None
    field = fitting.Field(theirs[0], theirs[1], 0.1)
    agree, deep = field.score(marks[:, :2], fitting.sides(marks[:, 2]), fitting.SIGMA_M)
    return float((agree > 0.5).mean()), float(deep.mean()), len(marks)


def obstacle_points(live) -> np.ndarray:
    """Every obstacle point that went into a robot's map, (x, y, t_ms), each frame laid in the shared
    frame by its own correction."""
    rows = []
    for entry in live.log:
        if entry[0] == "frame":
            _, pose, cloud, keep, _ = entry
            body = cloud.points[keep][cloud.kind[keep] == HIT]
            if len(body):
                xy = live.to_world(body, live.shared(pose, cloud.t_ms))
                rows.append(np.column_stack([xy, np.full(len(xy), cloud.t_ms)]))
    return np.vstack(rows) if rows else np.zeros((0, 3))


def report(mapper: Mapper) -> list[str]:
    live, lines = mapper.live, []
    s = live.snapshot()
    state, _ = robot_states(mapper)
    s.update(occupied=int((state == OCC).sum()), suspect=int((state == SUSPECT).sum()), free=int((state == FREE).sum()))
    lines.append(f"{s['frames']} frames, {s['integrated']} in the map; cells: {s['occupied']} occupied ({s['no_floor']} of them missing "
                 f"floor), {s['suspect']} suspect, {s['free']} free")
    trouble = []
    if mapper.odometry.lost_m:
        trouble.append(f"the wheels turned {1000 * mapper.odometry.lost_m:.0f} mm that the pose did not follow (no IMU, or tilted)")
    if mapper.odometry.slip_m > 0.005:
        trouble.append(f"the wheels slipped {1000 * mapper.odometry.slip_m:.0f} mm that was seen and left out, "
                       f"{100 * mapper.odometry.slip_m / (mapper.odometry.moved_m + mapper.odometry.slip_m):.0f}% of their travel")
    if mapper.fixes:
        trouble.append(f"moved {mapper.fixes} time(s) to fit what the robot saw, {1000 * mapper.fixed_m:.0f} mm in all")
    if mapper.stucks:
        trouble.append(f"the wheels turned and the robot did not {mapper.stucks} time(s), {mapper.stuck_ms / 1000:.0f} s in all")
    if mapper.tilts:
        trouble.append(f"tilted more than {TILT_DEG:.0f} deg {mapper.tilts} time(s), {mapper.tilt_frames} frames set aside")
    lines.append("pose: " + ("; ".join(trouble) if trouble else "no trouble"))
    if live.hits:
        points = obstacle_points(live)
        seen = agreement(points)
        lines.append(f"map: {sharpness(points):.1f} cells per 1000 obstacle points" + (
            f"; things seen again 10 s or more later lie {1000 * seen[0]:.0f} mm away (median; 90% within {1000 * seen[1]:.0f} mm; "
            f"{100 * seen[2]:.0f}% of points were seen again)" if seen else "; nothing was seen twice 10 s apart"))
        # would the frames sit better a little earlier or later?
        track = np.array(live.track)
        t, heading = track[:, 0], np.unwrap(track[:, 3])
        scores = {}
        for dt in (-40, -20, 0, 20, 40):
            placed = []
            for entry in live.log:
                if entry[0] == "frame":
                    cloud = entry[2]
                    body = cloud.points[entry[3]][cloud.kind[entry[3]] == HIT]
                    if len(body):
                        at = cloud.t_ms + dt
                        pose = live.in_map(float(np.interp(at, t, track[:, 1])), float(np.interp(at, t, track[:, 2])), float(np.interp(at, t, heading)))
                        placed.append(live.to_world(body, pose))
            scores[dt] = sharpness(np.vstack(placed)) if placed else 0.0
        best = min(scores, key=scores.get)
        lines.append("frame timing: " + ("as sharp as it gets" if scores[best] > 0.99 * scores[0] else
                                         f"{best:+d} ms would be sharper ({scores[best]:.1f} against {scores[0]:.1f}): POSE_LAG_MS in rrv2/sensing/pointcloud.py"))
    return lines


def story(records, t0: float) -> list[str]:
    """What each robot did and why, from the mission's records."""
    lines = []
    for r in records:
        if r.get("event") != "mission":
            continue
        t = r["host_time"] - t0
        if "runner" in r:
            lines.append(f"{t:7.1f} s  {r['runner'][:4]} {r['state']}" + (f": {r['reason']}" if r.get("reason") else ""))
        elif "guard" in r:
            lines.append(f"{t:7.1f} s  {r['guard'][:4]} guard: {r['verdict']}")
        elif "waypoint" in r:
            lines.append(f"{t:7.1f} s  {r['waypoint'][:4]} waypoint {r['reached']} of {r['of']}, {r['off_mm']:+d} mm off the leg")
        elif "phase" in r:
            lines.append(f"{t:7.1f} s  mission {r['phase']}" + (f": {r['reason']}" if r.get("reason") else ""))
    return lines


# ---- figures ----
FIGURES = Path(__file__).resolve().parents[1] / "figures"
ROBOT_COLORS = ("#2a78d6", "#1baf7a", "#6250d6", "#e87ba4")    # blue, aqua, violet, magenta: the map itself uses orange
ROBOT_LINES = ("-", (0, (4, 1.5)), (0, (1, 1)), "-.")
WHEEL_STYLES = {"left": "-", "right": "--"}
STATE_COLORS = {OCC: "#000000", SUSPECT: "#f0961e", FREE: "#ebebeb", UNKNOWN: "#666666"}
STATE_NAMES = {OCC: "Occupied", SUSPECT: "Suspect", FREE: "Free", UNKNOWN: "Unknown"}
MARGIN_M = 0.06


def run_name(path: Path) -> str:
    return path.name.split(".")[0]


def draw_path(ax, path: np.ndarray, color: str, markersize: float = 5, line="-"):
    """A robot's path, an open circle where it started and a square where it ended."""
    ax.plot(path[:, 0], path[:, 1], color=color, linestyle=line)
    ax.plot(path[0, 0], path[0, 1], "o", color=color, markersize=markersize, markerfacecolor="white")
    ax.plot(path[-1, 0], path[-1, 1], "s", color=color, markersize=0.55 * markersize, markeredgewidth=0)


def state_handles() -> list:
    from matplotlib.patches import Patch
    return [Patch(facecolor=color, edgecolor="#9a9a9a", linewidth=0.5, label=STATE_NAMES[state]) for state, color in STATE_COLORS.items()]


def path_handles(names: list[str]) -> list:
    """The legend for draw_path: each robot's color (a robot named None is left out), then start and end."""
    from matplotlib.lines import Line2D
    return ([Line2D([], [], color=color, linestyle=line, label=name) for name, color, line in zip(names, ROBOT_COLORS, ROBOT_LINES) if name]
            + [Line2D([], [], marker="o", color=MUTED, linestyle="", markersize=5, markerfacecolor="white", label="Start"),
               Line2D([], [], marker="s", color=MUTED, linestyle="", markersize=2.75, markeredgewidth=0, label="End")])


def plot_paths(ax, mappers: dict[str, Mapper]):
    component = mappers[min(mappers)].component
    for mapper, color, line in zip(mappers.values(), ROBOT_COLORS, ROBOT_LINES):
        if mapper.component == component:
            draw_path(ax, np.array(mapper.live.shared_path()) if mapper.live.path else np.zeros((1, 2)), color, line=line)
    return path_handles([name if m.component == component else None for name, m in zip(robot_names(len(mappers)), mappers.values())])


def corrected_extent(mappers, states=None, margin_m: float = 0.20):
    """(x0, x1, y0, y1) of what the shared map holds, with `margin_m` round it: by the corrected map, not by
    where each robot's own map was touched before it was laid."""
    first = mappers[min(mappers)].live
    states = shared_states(mappers)[0] if states is None else states
    rows, cols = np.nonzero(states != UNKNOWN)
    if not len(rows):
        return first.extent()
    margin = max(1, round(margin_m / first.cfg.cell_m))
    ix0, ix1 = max(0, int(cols.min()) - margin), min(first.n, int(cols.max()) + margin + 1)
    iy0, iy1 = max(0, int(rows.min()) - margin), min(first.n, int(rows.max()) + margin + 1)
    c, o = first.cfg.cell_m, first.origin
    return o + ix0 * c, o + ix1 * c, o + iy0 * c, o + iy1 * c


def plan_view(extent, beside: float = 0.85):
    """A figure one column wide with axes to scale over `extent`, and `beside` inches to their right for the legend."""
    import matplotlib.pyplot as plt
    from matplotlib.ticker import MaxNLocator
    x0, x1, y0, y1 = extent
    left, bottom, top = 0.6, 0.37, 0.05
    wide = COLUMN_IN - left - beside
    high = wide * (y1 - y0) / max(1e-6, x1 - x0)
    fig = plt.figure(figsize=(COLUMN_IN, bottom + high + top))
    ax = fig.add_axes((left / COLUMN_IN, bottom / (bottom + high + top), wide / COLUMN_IN, high / (bottom + high + top)))
    ax.set_xlim(x0, x1); ax.set_ylim(y0, y1); ax.set_aspect("equal")
    ax.xaxis.set_major_locator(MaxNLocator(5, steps=[1, 2, 5, 10])); ax.yaxis.set_major_locator(MaxNLocator(5, steps=[1, 2, 5, 10]))
    ax.set_xlabel("x (m)"); ax.set_ylabel("y (m)")
    return fig, ax


def beside_legend(ax, handles: list):
    ax.legend(handles=handles, loc="upper left", bbox_to_anchor=(1.0, 1.0), borderaxespad=0.6, borderpad=0, frameon=False,
              handlelength=1.6, labelspacing=0.45)


@styled
def draw_map(mappers: dict[str, Mapper], png: Path):
    """The shared map, each cell's state, with the robots' paths."""
    import matplotlib.pyplot as plt
    lives = [m.live for m in mappers.values()]
    x0, x1, y0, y1 = corrected_extent(mappers, margin_m=MARGIN_M)
    c, o = lives[0].cfg.cell_m, lives[0].origin
    ix0, ix1, iy0, iy1 = (int(round((v - o) / c)) for v in (x0, x1, y0, y1))
    states = shared_states(mappers)[0][iy0:iy1, ix0:ix1]
    fig, ax = plan_view((x0, x1, y0, y1))
    ax.imshow(picture(states), origin="lower", extent=(x0, x1, y0, y1), interpolation="nearest")
    ax.grid(False)
    beside_legend(ax, state_handles() + plot_paths(ax, mappers))
    fig.savefig(png); plt.close(fig)


def picture(states: np.ndarray) -> np.ndarray:
    """Map cell states as an RGB image, in STATE_COLORS."""
    image = np.zeros(states.shape + (3,))
    for state, color in STATE_COLORS.items():
        image[states == state] = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return image


@styled
def draw_points(mappers: dict[str, Mapper], png: Path):
    """Every obstacle point the robots saw, where the pose put it, with their paths."""
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    component = mappers[min(mappers)].component
    clouds = [obstacle_points(m.live)[:, :2] for m in mappers.values() if m.component == component]
    points = np.vstack(clouds) if clouds else np.zeros((0, 2))
    points = points if len(points) else np.array([[np.nan, np.nan]])
    fig, ax = plan_view(corrected_extent(mappers, margin_m=MARGIN_M), beside=1.1)
    ax.scatter(points[:, 0], points[:, 1], s=0.4, color="#0b0b0b", alpha=.25, linewidths=0)
    ax.set_axisbelow(True)
    handles = [Line2D([], [], marker="o", color="#0b0b0b", linestyle="", markersize=2.5, label="Obstacle points")]
    beside_legend(ax, handles + plot_paths(ax, mappers))
    fig.savefig(png); plt.close(fig)


@styled
def draw_motion(records, png: Path) -> bool:
    """Each robot's wheel speeds (from the encoder counts) and IMU heading over the run."""
    import matplotlib.pyplot as plt
    t0 = records[0].get("host_time", 0.0)
    counts, headings = {}, {}
    for r in records:
        if r.get("event") != "rx":
            continue
        if r["kind"] == STATE:
            counts.setdefault(r["robot_id"], []).append((r["host_time"] - t0, r["data"]["encoder_left"], r["data"]["encoder_right"]))
        elif r["kind"] == IMU:
            headings.setdefault(r["robot_id"], []).append((r["host_time"] - t0, math.degrees(yaw_from_quat(*r["data"]["quat"]))))
    if not counts:
        return False
    fig, (top, bottom) = plt.subplots(2, 1, figsize=(PAGE_IN, 3.4), sharex=True, layout="constrained")
    for (rid, rows), color, robot in zip(sorted(counts.items()), ROBOT_COLORS, robot_names(len(counts))):
        p, rows = profile_for(rid), np.array(rows, float)
        metres = math.pi * p.wheel_diameter_m
        travelled = {name: np.concatenate([[0.0], np.cumsum([count_delta(int(b), int(a)) for a, b in zip(rows[:-1, col], rows[1:, col])])])
                     * sign * metres / per_rev
                     for name, col, sign, per_rev in (("left", 1, p.encoder_sign_left, p.counts_per_rev_left),
                                                      ("right", 2, p.encoder_sign_right, p.counts_per_rev_right))}
        grid = np.arange(rows[0, 0], rows[-1, 0], 0.1)
        for name, distance in travelled.items():     # speed over 0.2 s
            speed = (np.interp(grid + 0.1, rows[:, 0], distance) - np.interp(grid - 0.1, rows[:, 0], distance)) / 0.2
            top.plot(grid, speed, WHEEL_STYLES[name], color=color, label=f"{robot}, {name} wheel")
        if rid in headings:
            h = np.array(headings[rid])
            bottom.plot(h[:, 0], np.degrees(np.unwrap(np.radians(h[:, 1]))), color=color, label=robot)
    top.set_ylabel("Wheel speed (m/s)"); top.legend(ncols=len(counts))
    bottom.set_ylabel("IMU heading (deg)"); bottom.set_xlabel("Time (s)")
    if headings:
        bottom.legend()
    fig.align_ylabels((top, bottom))
    fig.savefig(png); plt.close(fig)
    return True


def replay_one(capture: Path, a) -> list[Path]:
    records = list(load(capture))
    pieces = missions(records)
    piece = pieces[(a.mission or len(pieces)) - 1]
    # The live maps are rrv2/explore/world.py's: 8 m, everything else the defaults.
    mappers = replay(piece, MapConfig(size_m=8.0, keep_hits=True), to_end=a.all, afresh=a.align,
                     slam=a.slam, placement="unknown" if a.unknown_starts else None)
    if not any(m.live.rays for m in mappers.values()):
        print(f"{capture}: no usable ToF zones with a pose")
        return []
    recorded = {r["robot_id"]: r.get("calibration") for r in records if r.get("event") == "hello"}
    code = next((r["code"] for r in records if r.get("event") == "host"), None)
    here = code_version()       # which code is drawing this map now: not always the code that drove the robot
    print(f"== {capture.name}: recorded by code {code or 'unknown'}, replayed by code {here}")
    print(f"mission {pieces.index(piece) + 1} of {len(pieces)}" if piece[0].get("event") == "mission" else "no mission in this capture")
    for rid, m in mappers.items():
        was = recorded.get(rid)
        print(f"{m.profile.name}, calibration {m.profile.version}"
              + ("" if was in (None, m.profile.version) else f" (it ran with {was}: the map differs from the live one)"))
        for line in report(m) + laid(m, mappers):
            print("  " + line)
    for line in story(piece, piece[0].get("host_time", 0.0)):
        print(line)
    import matplotlib
    matplotlib.use("Agg")
    out = a.out or FIGURES
    raw = out / "raw_runs"
    raw.mkdir(parents=True, exist_ok=True)
    name = run_name(capture)
    written = [out / f"{name}_map.png", raw / f"{name}_points.png"]
    draw_map(mappers, written[0])
    draw_points(mappers, written[1])
    if draw_motion(piece if a.all else until_done(piece), raw / f"{name}_motion.png"):
        written.append(raw / f"{name}_motion.png")
    if a.npz:
        first = next(iter(mappers.values())).live
        # With what made it: a map differs with the code, the profile and the settings as much as with the run.
        np.savez_compressed(out / f"{name}_map.npz", states=shared_states(mappers)[0], free=FREE, occupied=OCC, suspect=SUSPECT,
                            cell_m=first.cfg.cell_m, origin=first.origin,
                            capture=capture.name, mission=pieces.index(piece) + 1, recorded_by=code or "unknown", replayed_by=here or "unknown",
                            profiles=json.dumps({rid: m.profile.version for rid, m in mappers.items()}), config=json.dumps(asdict(first.cfg)),
                            components=json.dumps({rid: m.component for rid, m in mappers.items()}),
                            **{f"path_{rid}": np.array(m.live.shared_path()) for rid, m in mappers.items()},
                            **{f"corrections_{rid}": m.live.corrections for rid, m in mappers.items()},
                            **{f"covariances_{rid}": m.live.correction_covariances for rid, m in mappers.items()},
                            **{f"observations_{rid}": np.array(m.live.observations) for rid, m in mappers.items()})
        written.append(out / f"{name}_map.npz")
    return written


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("captures", type=Path, nargs="+")
    ap.add_argument("--mission", type=int, help="which Start in the capture, from 1; default: the last")
    ap.add_argument("--all", action="store_true", help="carry on after the mission ended, to the end of the capture")
    ap.add_argument("--out", type=Path, help="figure folder (default: dust/figures)")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--align", action="store_true", help="work out the earlier rigid fit of each map afresh, to compare")
    mode.add_argument("--slam", action="store_true", help="solve the pose graph afresh and lay the maps by it")
    ap.add_argument("--unknown-starts", action="store_true", help="with --slam: every robot starts at its own origin, no start poses")
    ap.add_argument("--npz", action="store_true", help="also save the map and what made it as <run>_map.npz")
    a = ap.parse_args()
    if a.unknown_starts and not a.slam:
        ap.error("--unknown-starts requires --slam")
    for capture in a.captures:
        for path in replay_one(capture, a):
            print("wrote", path)


if __name__ == "__main__":
    main()
