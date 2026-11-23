"""Replay one run several ways, to compare how each lays the robots' maps in the shared frame.

    python dust/analysis/experiments.py dust/data/runs/<run>.jsonl.gz [--only graph,graph_unknown] [--jobs N]

Every experiment feeds the same packets of the run's last mission, in the same order, through
replay.py's replay(), up to where the mission ended. They differ in how each robot's map is laid in
the shared frame, and from what start poses (EXPERIMENTS below):
  recorded           as the mission laid them (a run from before 9163819: where each robot was put down)
  rigid              by the earlier rigid fit, worked out afresh every ALIGN_S (replay.py --align)
  rigid_wrong_start  the same, with the last robot's start entered WRONG_START off
  graph              by the pose graph, solved afresh every ALIGN_S and once more at the end (replay.py --slam)
  graph_wrong_start  the same, with the last robot's start entered WRONG_START off
  graph_unknown      by the pose graph, from no start poses at all (replay.py --slam --unknown-starts)
They run side by side, one process each: about 2.5 minutes in all for the 99 s run 11_19_1924.

Written to dust/figures/experiments/<run>/ (--out moves the folder):
  <experiment>.png   its shared map with the robots' paths, as replay.py draws it
  <experiment>.npz   the map, paths and metrics that all.png and metrics.csv are made from, so --only
                     reruns some experiments and keeps the others' results
  all.png            every experiment's map side by side, on the same axes
  metrics.csv        one row per experiment:
    code                          the code that replayed it (git describe)
    joined                        1 if every robot's map ended on the one shared map
    occupied/suspect/free_cells   in the shared map
    cells_per_1000_points         1 cm cells the obstacle points on the shared map fill, per 1000 points:
                                  the lower, the sharper (a wall drawn twice fills more)
    replay_s                      how long the replay took, and of that
    fit_max_s, fit_total_s        its longest fit of the maps to each other, and all of them. Live, the
                                  mission waits on each. Side by side these run slower than alone.
  and per robot, in columns starting with its id:
    start_x_m, start_y_m, start_deg   where its start ended up in the shared frame
    heading_fix_deg               how far its map's correction turned over the run: heading drift taken out
    corrections                   how many the pose graph laid over the run
    sigma_mm, sigma_deg           how sure the pose graph is of where it ended: from noise assumed, not measured
    return_median_mm, return_p90_mm   its returns as it turns on its start mark at the end (its last look
                                  after the robots were sent home) against those of the opening spin: clean
                                  returns from within FIX_NEAR_M, each against the nearest seen from about
                                  the same side. How far its map drifted over the whole run.
    agree_median_mm, agree_p90_mm things seen again 10 s or more later (replay.agreement)
    on_others_pct, in_others_free_pct its marks lying on the other robots' seen from the same side, and deep
                                  in what they hold free (replay.against)
  Blank: does not apply (no pose graph, no fits) or the robot's map was never joined to the others'.
All of these say how well the maps agree with themselves and each other, not how right they are: nothing
in the maze was measured. And a replay drives the robots as they drove: live, other maps would have sent
them elsewhere, and with the pose graph they wait until their maps are joined.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import csv
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time

import matplotlib
matplotlib.use("Agg")
import numpy as np  # noqa: E402
from scipy.spatial import cKDTree  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import replay  # noqa: E402
from rrv2.link.capture import load  # noqa: E402
from rrv2.sensing import align as fitting  # noqa: E402
from rrv2.sensing.cloud import HIT  # noqa: E402
from rrv2.sensing.mapper import FIX_NEAR_M, shared_states  # noqa: E402
from rrv2.sensing.mapping import FREE, OCC, SUSPECT, UNKNOWN, MapConfig  # noqa: E402

WRONG_START = (0.25, 0.25, 25.0)    # how far the last robot's start is entered off in the *_wrong_start experiments: m, m, degrees
EXPERIMENTS = {     # name: (what it is, settings for replay.replay(), the start poses: as entered, one wrong, or none)
    "recorded":          ("as the mission laid the maps", {}, "entered"),
    "rigid":             ("the earlier rigid fit", {"afresh": True}, "entered"),
    "rigid_wrong_start": ("the rigid fit, a start entered wrong", {"afresh": True}, "wrong"),
    "graph":             ("the pose graph", {"slam": True}, "entered"),
    "graph_wrong_start": ("the pose graph, a start entered wrong", {"slam": True}, "wrong"),
    "graph_unknown":     ("the pose graph, no start poses", {"slam": True, "placement": "unknown"}, "unknown"),
}
METHODS = {"afresh": "rigid fit", "slam": "pose graph"}


# ---- one experiment, in its own process ----
def run(capture: Path, name: str, out: Path) -> str:
    """Replay the run's last mission as experiment `name`, draw its map and save what it measured."""
    _, settings, starts = EXPERIMENTS[name]
    piece = replay.until_done(replay.missions(list(load(capture)))[-1])
    poses = dict(piece[0].get("start_poses") or {})
    if starts == "wrong" and poses:
        rid = max(poses)
        x, y, turn = poses[rid]
        poses[rid] = (x + WRONG_START[0], y + WRONG_START[1], turn + math.radians(WRONG_START[2]))
    solves, began = [], time.perf_counter()
    mappers = replay.replay(piece, MapConfig(size_m=8.0, keep_hits=True), to_end=False, starts=poses or None,
                            solves=solves, **settings)
    took = time.perf_counter() - began
    replay.draw_map(mappers, out / f"{name}.png")
    first = mappers[min(mappers)]
    row = {"experiment": name, "method": next((METHODS[k] for k in settings if k in METHODS), "recorded"),
           "starts": (f"{max(poses)[:4]} entered {100 * WRONG_START[0]:+.0f} cm, {100 * WRONG_START[1]:+.0f} cm, "
                      f"{WRONG_START[2]:+.0f} deg off" if starts == "wrong" else starts),
           "code": code()}
    row.update(measure(mappers, piece, solves, took))
    np.savez_compressed(out / f"{name}.npz", states=shared_states(mappers)[0], cell_m=first.live.cfg.cell_m,
                        origin=first.live.origin, metrics=json.dumps(row),
                        robots=json.dumps([[rid, m.component == first.component] for rid, m in mappers.items()]),
                        **{f"path_{rid}": np.array(m.live.shared_path()) if m.live.path else np.zeros((1, 2))
                           for rid, m in mappers.items()})
    return f"{name}: replayed in {took:.0f} s"


def code() -> str:
    try:
        return subprocess.run(["git", "describe", "--always", "--dirty"], cwd=Path(__file__).parent,
                              capture_output=True, text=True).stdout.strip() or "unknown"
    except OSError:
        return "unknown"


# ---- what each experiment measures ----
def measure(mappers: dict, piece: list[dict], solves: list[float], took: float) -> dict:
    """The row of metrics.csv for one experiment (the columns are in the module docstring)."""
    first = mappers[min(mappers)]
    on_first = {rid: m.component == first.component for rid, m in mappers.items()}
    states = shared_states(mappers)[0]
    points = np.vstack([replay.obstacle_points(m.live) for rid, m in mappers.items() if on_first[rid]])
    row = {"joined": int(all(on_first.values())),
           "occupied_cells": int((states == OCC).sum()), "suspect_cells": int((states == SUSPECT).sum()),
           "free_cells": int((states == FREE).sum()),
           "cells_per_1000_points": rounded(replay.sharpness(points), 1),
           "replay_s": rounded(took, 1), "fit_max_s": rounded(max(solves, default=None), 2),
           "fit_total_s": rounded(sum(solves) if solves else None, 1)}
    for rid, m in mappers.items():
        live, joined, who = m.live, on_first[rid], rid[:4]
        x, y, turn = live.shared(live.start, ms=0) if joined else (None, None, None)
        heading_fix = math.degrees(live.transform_at()[2] - live.transform_at(0)[2]) if joined else None
        sigma = live.covariance_at() if joined and len(live.corrections) else None
        opening, back = windows(piece, rid)
        drift = gap(near_marks(live, *back), near_marks(live, *opening)) if joined and opening and back else None
        seen = replay.agreement(replay.obstacle_points(live)) if live.hits else None
        others = replay.against(m, mappers)
        row.update({
            f"{who}_start_x_m": rounded(x, 4), f"{who}_start_y_m": rounded(y, 4),
            f"{who}_start_deg": rounded(turn and math.degrees(turn), 2),
            f"{who}_heading_fix_deg": rounded(heading_fix, 2),
            f"{who}_corrections": len(live.corrections) if len(live.corrections) else None,
            f"{who}_sigma_mm": rounded(sigma is not None and 1000 * math.sqrt(max(sigma[0, 0], sigma[1, 1])), 1),
            f"{who}_sigma_deg": rounded(sigma is not None and math.degrees(math.sqrt(sigma[2, 2])), 2),
            f"{who}_return_median_mm": rounded(drift and 1000 * drift[0], 1),
            f"{who}_return_p90_mm": rounded(drift and 1000 * drift[1], 1),
            f"{who}_agree_median_mm": rounded(seen and 1000 * seen[0], 1),
            f"{who}_agree_p90_mm": rounded(seen and 1000 * seen[1], 1),
            f"{who}_on_others_pct": rounded(others and 100 * others[0], 1),
            f"{who}_in_others_free_pct": rounded(others and 100 * others[1], 2),
        })
    return row


def rounded(value, digits: int):
    """`value` rounded, or None for a value that is missing (None or False)."""
    return None if value is None or value is False else round(float(value), digits)


def windows(piece: list[dict], rid: str):
    """(opening, return), each (from, to) in host seconds or None: the mission's opening spin, and the
    robot's last look after the robots were sent home, which it takes turning on its start mark."""
    phases = {}
    for r in piece:
        if r.get("event") == "mission" and "phase" in r and "runner" not in r:
            phases.setdefault(r["phase"], r["host_time"])
    looks = [r["host_time"] for r in piece if r.get("event") == "mission" and r.get("runner") == rid
             and r.get("state") == "look" and r["host_time"] >= phases.get("home", math.inf)]
    opening = (piece[0]["host_time"], phases["explore"]) if "explore" in phases else None
    return opening, (looks[-1], piece[-1]["host_time"]) if looks else None


def near_marks(live, t0: float, t1: float) -> np.ndarray:
    """The clean returns from within FIX_NEAR_M of frames taken between host times t0 and t1, laid in the
    shared frame and thinned: (x, y, the direction they were seen from)."""
    out = []
    for entry in live.log:
        if entry[0] != "frame" or not t0 <= entry[4] <= t1:
            continue
        _, pose, cloud, keep, _ = entry
        clean = (cloud.kind[keep] == HIT) & ~cloud.doubt[keep]
        if cloud.slant is not None:
            clean &= ~cloud.slant[keep]
        points = cloud.points[keep][clean]
        points = points[np.linalg.norm(points[:, :2] - cloud.origin[:2], axis=1) <= FIX_NEAR_M]
        if len(points):
            pose = live.shared(pose, cloud.t_ms)
            xy, eye = live.to_world(points, pose), live.to_world(cloud.origin[None], pose)[0]
            out.append(np.column_stack([xy, np.arctan2(xy[:, 1] - eye[1], xy[:, 0] - eye[0])]))
    return fitting.thin(np.vstack(out)) if out else np.zeros((0, 3))


def gap(late: np.ndarray, early: np.ndarray):
    """How far each late mark lies from the nearest early one seen from the same side or one either side of
    it: (median m, 90th percentile m), or None with nothing to compare."""
    if not len(late) or not len(early):
        return None
    sides_late, sides_early = fitting.sides(late[:, 2]), fitting.sides(early[:, 2])
    d = np.full(len(late), np.inf)
    for k in range(fitting.SIDES):
        near = early[np.isin(sides_early, ((k - 1) % fitting.SIDES, k, (k + 1) % fitting.SIDES)), :2]
        if len(near) and (sides_late == k).any():
            d[sides_late == k] = cKDTree(near).query(late[sides_late == k, :2])[0]
    d = d[np.isfinite(d)]
    return (float(np.median(d)), float(np.percentile(d, 90))) if len(d) else None


# ---- all of them together ----
def saved(out: Path) -> list[tuple[str, dict]]:
    """Every experiment saved in `out`, in the order of EXPERIMENTS."""
    found = []
    for name in EXPERIMENTS:
        if (out / f"{name}.npz").exists():
            with np.load(out / f"{name}.npz") as z:
                found.append((name, {key: z[key] for key in z.files}))
    return found


def write_csv(results: list[tuple[str, dict]], path: Path):
    rows = [json.loads(str(r["metrics"])) for _, r in results]
    columns = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, columns)
        writer.writeheader()
        writer.writerows(rows)


def draw_all(results: list[tuple[str, dict]], png: Path, run_name: str):
    """Every experiment's map in a grid, three across, on the same axes, with how far each robot's
    map drifted over the run and how much of it lies in what the other holds free."""
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch
    boxes = []
    for _, r in results:
        rows, cols = np.nonzero(r["states"] != UNKNOWN)
        c, o = float(r["cell_m"]), float(r["origin"])
        if len(rows):
            boxes.append((o + c * cols.min(), o + c * (cols.max() + 1), o + c * rows.min(), o + c * (rows.max() + 1)))
    x0, x1 = min(b[0] for b in boxes) - 0.1, max(b[1] for b in boxes) + 0.1
    y0, y1 = min(b[2] for b in boxes) - 0.1, max(b[3] for b in boxes) + 0.1
    across = min(3, len(results))
    down = math.ceil(len(results) / across)
    # laid out in inches: each map W wide and to scale, its title and numbers above it
    W, H = 4.2, 4.2 * (y1 - y0) / (x1 - x0)
    left, gap, right, top, head, between, foot = 0.55, 0.4, 0.15, 0.45, 0.75, 0.3, 1.05
    width, height = left + across * W + (across - 1) * gap + right, top + down * (head + H) + (down - 1) * between + foot
    fig = plt.figure(figsize=(width, height))
    robots = []
    for i, (name, r) in enumerate(results):
        across_at, down_at = i % across, i // across
        ax = fig.add_axes(((left + across_at * (W + gap)) / width,
                           (height - top - (down_at + 1) * (head + H) - down_at * between) / height, W / width, H / height))
        c, o, n = float(r["cell_m"]), float(r["origin"]), r["states"].shape[0]
        ax.imshow(replay.picture(r["states"]), origin="lower", extent=(o, o + n * c, o, o + n * c), interpolation="nearest")
        members = json.loads(str(r["robots"]))
        robots = robots if len(robots) >= len(members) else [rid for rid, _ in members]
        for (rid, joined), color in zip(members, replay.ROBOT_COLORS):
            if joined:
                replay.draw_path(ax, r[f"path_{rid}"], color, markersize=6)
        ax.set_xlim(x0, x1); ax.set_ylim(y0, y1); ax.set_aspect("equal")
        ax.tick_params(labelsize=8, labelbottom=down_at == down - 1 or i + across >= len(results), labelleft=across_at == 0)
        row = json.loads(str(r["metrics"]))
        drift, free = [], []
        for rid, joined in members:
            who = rid[:4]
            value = row.get(f"{who}_return_median_mm")
            drift.append(f"{who} " + ("never joined" if not joined else "-" if value is None else f"{value:.0f} mm"))
            value = row.get(f"{who}_in_others_free_pct")
            free.append(f"{who} " + ("-" if value is None else f"{value:.1f}%"))
        ax.text(0, 1 + 0.62 / H, name, transform=ax.transAxes, fontsize=10.5, fontweight="bold", va="bottom")
        ax.text(0, 1 + 0.08 / H, f"{EXPERIMENTS[name][0]}\ndrift: {', '.join(drift)}\nin the other's free: {', '.join(free)}",
                transform=ax.transAxes, fontsize=8.5, color="#3a3a38", va="bottom", linespacing=1.35)
    handles = [Patch(facecolor=color, edgecolor="#9a9a9a", label=replay.STATE_NAMES[state]) for state, color in replay.STATE_COLORS.items()]
    fig.legend(handles=handles + replay.path_handles([rid[:4] for rid in robots]), loc="lower center",
               bbox_to_anchor=(0.5, 0.42 / height), ncol=len(handles) + len(robots) + 2, frameon=False, fontsize=9)
    fig.text(left / width, 0.12 / height, "drift: how far a robot's returns as it turns on its start mark at the end lie from those of its "
             "opening spin (median). in the other's free: the share of its returns deep in what the other robot holds free.\n"
             "Both say how well the maps agree, not how right they are. All of them, per robot, in metrics.csv.",
             fontsize=8, color="#3a3a38", va="bottom", linespacing=1.4)
    fig.text(left / width, 1 - 0.12 / height, f"{run_name}: the same mission, the maps laid {len(results)} ways", fontsize=12, va="top")
    fig.savefig(png, dpi=150); plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("capture", type=Path)
    ap.add_argument("--only", help="comma-separated experiments to run; the others' saved results are kept")
    ap.add_argument("--jobs", type=int, default=os.cpu_count(), help="experiments run at once (default: one per CPU)")
    ap.add_argument("--out", type=Path, help="folder (default: dust/figures/experiments/<run>)")
    a = ap.parse_args()
    names = a.only.split(",") if a.only else list(EXPERIMENTS)
    unknown = [n for n in names if n not in EXPERIMENTS]
    if unknown:
        ap.error(f"no experiment {', '.join(unknown)}: there are {', '.join(EXPERIMENTS)}")
    run_name = replay.run_name(a.capture)
    out = a.out or replay.FIGURES / "experiments" / run_name
    out.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(max_workers=max(1, min(a.jobs, len(names)))) as pool:
        for done in as_completed([pool.submit(run, a.capture, name, out) for name in names]):
            print(done.result(), flush=True)
    results = saved(out)
    write_csv(results, out / "metrics.csv")
    draw_all(results, out / "all.png", run_name)
    for name in names:
        print("wrote", out / f"{name}.png")
    print("wrote", out / "all.png")
    print("wrote", out / "metrics.csv")


if __name__ == "__main__":
    main()
