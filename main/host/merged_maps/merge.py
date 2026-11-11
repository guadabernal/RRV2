"""One map from several robots' maps.

Each robot maps in its own frame, with the origin where its session began. Put
where each robot started in START_POSES and their maps line up; without it every
map is drawn from the same origin, which only makes sense for robots started from
the same spot. The robots' evidence adds up cell by cell and is judged as one map, so robots
that agree reinforce each other and one robot's clear view settles another's doubt.
"""
from __future__ import annotations

import math

import numpy as np

from analysis.mapping import LiveMap, MapConfig

# chip ID -> (x m, y m, heading rad) of that robot's start in the shared frame
START_POSES: dict[str, tuple[float, float, float]] = {}


def merge(maps: dict[str, LiveMap], start_poses: dict | None = None, cfg: MapConfig | None = None) -> LiveMap:
    """`maps` is chip ID -> LiveMap. Returns a new LiveMap holding them all; render it with render_png()."""
    poses = START_POSES if start_poses is None else start_poses
    merged = LiveMap(cfg or MapConfig())
    cells = merged.origin + (np.arange(merged.n) + 0.5) * merged.cfg.cell_m
    x, y = np.meshgrid(cells, cells)
    for robot_id, live in maps.items():
        tx, ty, heading = poses.get(robot_id, (0.0, 0.0, 0.0))
        c, s = math.cos(heading), math.sin(heading)
        # Read each shared cell from the robot's map, so a rotated map leaves no holes.
        source_x = c * (x - tx) + s * (y - ty)
        source_y = -s * (x - tx) + c * (y - ty)
        ix = np.floor((source_x - live.origin) / live.cfg.cell_m).astype(int)
        iy = np.floor((source_y - live.origin) / live.cfg.cell_m).astype(int)
        inside = (ix >= 0) & (ix < live.n) & (iy >= 0) & (iy < live.n)
        for name in ("hit", "doubt", "passes", "since", "drop", "floor", "floor_since"):
            getattr(merged, name)[..., inside] += getattr(live, name)[..., iy[inside], ix[inside]]
        merged.near[inside] = np.minimum(merged.near[inside], live.near[iy[inside], ix[inside]])
        turn = round(heading / (math.pi / 8)) % 16      # the sides each cell was seen from, turned into the shared frame
        views = live.views[..., iy[inside], ix[inside]]
        merged.views[..., inside] |= (views << turn) | (views >> (16 - turn)) if turn else views
        merged.path.extend((c * px - s * py + tx, s * px + c * py + ty) for px, py in live.path)
    rows, columns = np.nonzero(merged.passes.any(axis=0))
    if rows.size:
        merged.touched = [int(columns.min()), int(rows.min()), int(columns.max()), int(rows.max())]
        merged.pose = (*merged.path[-1], 0.0) if merged.path else merged.pose
    return merged
