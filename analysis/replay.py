"""Build a 2-D occupancy map from one capture in data/.

    python analysis/replay.py data/fleet_20260923T191627Z_ef4fe5a2.jsonl

Every ToF zone becomes a ray from the odometry pose interpolated at the frame's
capture time; floor zones and floor-consistent returns are dropped; hits and free
space accumulate log-odds; scan matching against the map corrects odometry drift
(--no-match shows the raw odometry map). Outputs, next to the capture unless --out
is given: <name>_map.png (occupancy with the path), <name>_hits.png (raw hit points)
and <name>_map.npz (grid, extent, path). Needs numpy and matplotlib.
"""
from __future__ import annotations

import argparse
from dataclasses import replace
import json
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from analysis.mapping import LiveMap, MapConfig  # noqa: E402
from analysis.odometry import Odometry, yaw_from_quat  # noqa: E402
from analysis.profiles import profile_for  # noqa: E402

STATE, TOF, IMU = 2, 3, 7
IMU_FRESH_MS = 200


class Mapper:
    """One robot's odometry and map, fed one packet at a time. main/host runs this live."""

    def __init__(self, robot_id: str, cfg: MapConfig | None = None):
        profile = profile_for(robot_id)
        self.odometry = Odometry(profile)
        self.live = LiveMap(replace(cfg or MapConfig(), sensor_mount_deg=profile.tof_mount_deg))
        self.yaw = self.yaw_ms = None

    def feed(self, kind: int, data: dict, uptime_ms: int, pose: dict | None = None):
        """`pose` is the odometry stored in captures from the old host; newer captures compute it here."""
        if kind == IMU:
            self.yaw, self.yaw_ms = yaw_from_quat(*data["quat"]), uptime_ms
        elif kind == STATE:
            if pose is None:
                fresh = self.yaw_ms is not None and (uptime_ms - self.yaw_ms) & 0xFFFFFFFF < IMU_FRESH_MS
                self.odometry.update(data["encoder_left"], data["encoder_right"], self.yaw if fresh else None)
                p = self.odometry.pose
                pose = dict(x_m=p.x_m, y_m=p.y_m, heading_rad=p.heading_rad)
            self.live.add_pose(uptime_ms, pose["x_m"], pose["y_m"], pose["heading_rad"])
        elif kind == TOF:
            self.live.add_frame(data, uptime_ms)


def replay(records, cfg: MapConfig | None = None, robot: str | None = None) -> LiveMap:
    """Rebuild the map of one robot from capture records (dicts, in file order)."""
    records = [r for r in records if r.get("event") == "rx"]
    robot = robot or next((r["robot_id"] for r in records), "")
    mapper = Mapper(robot, cfg)
    for r in records:
        if r["robot_id"] == robot:
            mapper.feed(r["kind"], r["data"], r["uptime_ms"], r.get("pose"))
    mapper.live._integrate_pending()
    return mapper.live


def render(live: LiveMap, out_png: Path, hits_png: Path, title: str):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    x0, x1, y0, y1 = live.extent()
    c, o = live.cfg.cell_m, live.origin
    ix0, ix1, iy0, iy1 = (int(round((v - o) / c)) for v in (x0, x1, y0, y1))
    prob = 1 / (1 + np.exp(-live.grid[iy0:iy1, ix0:ix1]))
    path = np.array(live.path) if live.path else np.zeros((1, 2))
    ratio = (y1 - y0) / max(1e-6, x1 - x0)
    fig, ax = plt.subplots(figsize=(9, 9 * ratio))
    ax.imshow(1 - prob, cmap="gray", origin="lower", extent=(x0, x1, y0, y1), vmin=0, vmax=1, interpolation="nearest")
    ax.plot(path[:, 0], path[:, 1], color="tab:red", linewidth=1.2, label="path (scan-matched)" if live.cfg.match else "odometry path")
    ax.plot(path[0, 0], path[0, 1], "o", color="tab:green", markersize=7, label="start")
    ax.plot(path[-1, 0], path[-1, 1], "s", color="tab:blue", markersize=7, label="end")
    ax.set_xlabel("x (m, robot's initial heading)"); ax.set_ylabel("y (m, left of initial heading)")
    ax.set_title(title); ax.legend(loc="upper right"); ax.set_aspect("equal"); ax.grid(alpha=.15)
    fig.tight_layout(); fig.savefig(out_png, dpi=150); plt.close(fig)
    if live.hits:
        pts = np.array(live.hits)
        fig, ax = plt.subplots(figsize=(9, 9 * ratio))
        ax.scatter(pts[:, 0], pts[:, 1], s=1, color="black", alpha=.25, label="ToF hits")
        ax.plot(path[:, 0], path[:, 1], color="tab:red", linewidth=1.2, label="path")
        ax.plot(path[0, 0], path[0, 1], "o", color="tab:green", markersize=7)
        ax.set_xlim(x0, x1); ax.set_ylim(y0, y1); ax.set_aspect("equal")
        ax.set_title(title + " (raw hit points)"); ax.legend(loc="upper right"); ax.grid(alpha=.15)
        fig.tight_layout(); fig.savefig(hits_png, dpi=150); plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("capture", type=Path)
    ap.add_argument("--robot", help="chip id; default: the first robot in the file")
    ap.add_argument("--out", type=Path, help="output directory (default: next to the capture)")
    ap.add_argument("--cell", type=float, default=0.01, help="cell size in metres")
    ap.add_argument("--size", type=float, default=8.0, help="map size in metres (square, centred on the origin)")
    ap.add_argument("--floor-zones", type=int, default=3)
    ap.add_argument("--max-range", type=float, default=1.2)
    ap.add_argument("--sensor-radius", type=float, default=0.05)
    ap.add_argument("--sensor-height", type=float, default=0.045)
    ap.add_argument("--rows-vertical", action="store_true", help="grid mounted with the 8-zone groups running vertically")
    ap.add_argument("--left-is-low", action="store_true", help="horizontal index increases to the right")
    ap.add_argument("--no-match", action="store_true", help="plain odometry, no scan matching")
    ap.add_argument("--match-window", type=float, default=0.04, help="scan-match search +/- metres")
    ap.add_argument("--match-window-deg", type=float, default=4.0)
    ap.add_argument("--suffix", default="", help="added to the output file names")
    a = ap.parse_args()
    cfg = MapConfig(cell_m=a.cell, size_m=a.size, floor_zones=a.floor_zones, max_range_m=a.max_range,
                    sensor_radius_m=a.sensor_radius, sensor_height_m=a.sensor_height, rows_horizontal=not a.rows_vertical,
                    left_is_high=not a.left_is_low, match=not a.no_match, match_window_m=a.match_window,
                    match_window_deg=a.match_window_deg, keep_hits=True)
    with a.capture.open() as fh:
        records = [json.loads(line) for line in fh]
    live = replay(records, cfg, a.robot)
    if not live.rays:
        raise SystemExit("no usable ToF zones with a pose in this capture")
    out = a.out or a.capture.parent
    out.mkdir(parents=True, exist_ok=True)
    stem = a.capture.stem + a.suffix
    m = live.snapshot()
    title = f"{stem}: {m['frames']} frames, {m['rays']} rays, {m['matches']} matches, {a.cell * 100:.0f} cm cells"
    render(live, out / f"{stem}_map.png", out / f"{stem}_hits.png", title)
    np.savez_compressed(out / f"{stem}_map.npz", grid=live.grid, extent=np.array(live.extent()), cell_m=a.cell,
                        origin=live.origin, path=np.array(live.path))
    e = live.extent()
    print(f"frames {m['frames']}, rays {m['rays']}, scan-match corrections {m['matches']} (rejected {m['rejected']}), "
          f"final correction {m['correction']['x_m']:+.3f} {m['correction']['y_m']:+.3f} m {m['correction']['heading_deg']:+.1f} deg, "
          f"map {e[1] - e[0]:.2f} x {e[3] - e[2]:.2f} m")
    print("wrote", out / f"{stem}_map.png", "and", out / f"{stem}_hits.png", "and", out / f"{stem}_map.npz")


if __name__ == "__main__":
    main()
