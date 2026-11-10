"""Rebuild the map of a capture in data/, exactly as it was built live.

    python analysis/replay.py data/explore_20261110T044619Z.jsonl.gz

The live mission (explore/) and this replay feed the same Mapper the same packets in the same
order, so the map here is the map the mission planned on, as long as analysis/profiles.py has
not changed since (the capture records each robot's calibration version; a change is reported).
A capture from explore/ holds one mission per Start: the last one is replayed unless --mission
picks another. Every robot starts at the start pose the mission recorded, and the shared map is
the sum of the robots' maps. Captures without a mission (test/run.py --record) are replayed
whole, with every robot at the origin.

Outputs, next to the capture unless --out is given: <name>_map.png (the shared map with each
robot's path), <name>_hits.png (raw hit points) and <name>_map.npz (the grid, its extent, and per
robot the path and the `observations`: which frames went into the map and the pose each was
placed at). Needs numpy and matplotlib.
"""
from __future__ import annotations

import argparse
import gzip
import json
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from analysis.cloud import clouds_from_packet  # noqa: E402
from analysis.mapping import LiveMap, MapConfig  # noqa: E402
from analysis.odometry import Odometry, yaw_from_quat  # noqa: E402
from analysis.profiles import profile_for  # noqa: E402

STATE, TOF, IMU = 2, 3, 7
IMU_FRESH_MS = 200
OTHER_MARGIN_M = 0.03   # points this close to another robot are that robot, not a wall


class Mapper:
    """One robot's odometry and map, fed one packet at a time: the only way packets become a map."""

    def __init__(self, robot_id: str, cfg: MapConfig | None = None, start=(0.0, 0.0, 0.0)):
        self.id, self.profile = robot_id, profile_for(robot_id)
        self.odometry = Odometry(self.profile)
        self.live = LiveMap(cfg, start)
        self.yaw = self.yaw_ms = None

    def feed(self, kind: int, data: dict, uptime_ms: int, others=()):
        """`others` are ((x, y, heading), radius) of the other robots in this map's frame."""
        live = self.live
        if kind == IMU:
            self.yaw, self.yaw_ms = yaw_from_quat(*data["quat"]), uptime_ms
        elif kind == STATE:
            fresh = self.yaw_ms is not None and (uptime_ms - self.yaw_ms) & 0xFFFFFFFF < IMU_FRESH_MS
            self.odometry.update(data["encoder_left"], data["encoder_right"], self.yaw if fresh else None)
            p = self.odometry.pose
            live.add_pose(uptime_ms, p.x_m, p.y_m, p.heading_rad)
            live.clear_disc(live.pose[0], live.pose[1], self.profile.footprint_radius_m)
        elif kind == TOF:
            for cloud in clouds_from_packet(self.profile, kind, data, live.cfg.max_range_m, self.id):
                keep = None
                if others and len(cloud.hits_xy):
                    world = live.to_world(cloud.hits_xy)
                    keep = np.ones(len(world), bool)
                    for (x, y, _), radius in others:
                        keep &= np.hypot(world[:, 0] - x, world[:, 1] - y) > radius + OTHER_MARGIN_M
                live.add_cloud(cloud, keep)


def feed(mappers: dict[str, Mapper], robot_id: str, kind: int, data: dict, uptime_ms: int):
    """One packet into its robot's map, the robots sharing a frame. explore/world.py and replay() both call this."""
    mapper = mappers.get(robot_id)
    if mapper is not None:
        others = [(m.live.pose, m.profile.footprint_radius_m) for rid, m in mappers.items() if rid != robot_id]
        mapper.feed(kind, data, uptime_ms, others if kind == TOF else ())


def shared_grid(mappers: dict[str, Mapper]) -> np.ndarray:
    """The shared map: the robots' log-odds added up."""
    return np.clip(sum(m.live.grid for m in mappers.values()), -8, 8)


def load(path: Path):
    """The records of a capture, .jsonl or .jsonl.gz, in file order."""
    with (gzip.open(path, "rt", encoding="utf-8") if path.suffix == ".gz" else path.open(encoding="utf-8")) as fh:
        for line in fh:
            if line.strip():
                yield json.loads(line)


def missions(records) -> list[list[dict]]:
    """Split a capture at each mission start. Without one, the whole capture is one piece."""
    pieces, head = [], []
    for r in records:
        if r.get("event") == "mission" and r.get("phase") == "spin":
            pieces.append([r])
        elif pieces:
            pieces[-1].append(r)
        else:
            head.append(r)
    return pieces or [head]


def replay(records, cfg: MapConfig | None = None) -> dict[str, Mapper]:
    """Rebuild every robot's map from the records of one mission (or of a capture without one)."""
    records = list(records)
    start = records[0] if records and records[0].get("event") == "mission" else {}
    poses = start.get("start_poses") or {r["robot_id"]: (0.0, 0.0, 0.0) for r in records if r.get("event") == "rx"}
    mappers = {rid: Mapper(rid, cfg, pose) for rid, pose in poses.items()}
    for r in records:
        if r.get("event") == "rx":
            feed(mappers, r["robot_id"], r["kind"], r["data"], r["uptime_ms"])
        elif r.get("event") == "mission" and r.get("look") in mappers:
            mappers[r["look"]].live.look()      # the robot stopped to look here (explore/runner.py)
    for mapper in mappers.values():
        mapper.live._integrate_pending()
    return mappers


def render(mappers: dict[str, Mapper], out_png: Path, hits_png: Path, title: str):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    lives = [m.live for m in mappers.values()]
    extents = np.array([live.extent() for live in lives if live.touched[2] >= 0] or [lives[0].extent()])
    x0, y0, x1, y1 = extents[:, 0].min(), extents[:, 2].min(), extents[:, 1].max(), extents[:, 3].max()
    c, o = lives[0].cfg.cell_m, lives[0].origin
    ix0, ix1, iy0, iy1 = (int(round((v - o) / c)) for v in (x0, x1, y0, y1))
    prob = 1 / (1 + np.exp(-shared_grid(mappers)[iy0:iy1, ix0:ix1]))
    ratio = (y1 - y0) / max(1e-6, x1 - x0)
    for png, hits in ((out_png, False), (hits_png, True)):
        fig, ax = plt.subplots(figsize=(9, 9 * ratio))
        if hits:
            pts = np.array([p for live in lives for p in live.hits or []] or [(np.nan, np.nan)])
            ax.scatter(pts[:, 0], pts[:, 1], s=1, color="black", alpha=.25)
        else:
            ax.imshow(1 - prob, cmap="gray", origin="lower", extent=(x0, x1, y0, y1), vmin=0, vmax=1, interpolation="nearest")
        for (rid, mapper), color in zip(mappers.items(), ("tab:red", "tab:blue", "tab:green", "tab:orange")):
            path = np.array(mapper.live.path) if mapper.live.path else np.zeros((1, 2))
            ax.plot(path[:, 0], path[:, 1], color=color, linewidth=1.2, label=mapper.profile.name)
            ax.plot(path[0, 0], path[0, 1], "o", color=color, markersize=7)
            ax.plot(path[-1, 0], path[-1, 1], "s", color=color, markersize=7)
        ax.set_xlim(x0, x1); ax.set_ylim(y0, y1); ax.set_aspect("equal"); ax.grid(alpha=.15)
        ax.set_xlabel("x (m)"); ax.set_ylabel("y (m)")
        ax.set_title(title + (" (raw hit points)" if hits else "") + "; circle start, square end")
        ax.legend(loc="upper right")
        fig.tight_layout(); fig.savefig(png, dpi=150); plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("capture", type=Path)
    ap.add_argument("--mission", type=int, help="which Start in the capture, from 1; default: the last")
    ap.add_argument("--out", type=Path, help="output directory (default: next to the capture)")
    ap.add_argument("--no-match", action="store_true", help="plain odometry, no scan matching")
    ap.add_argument("--suffix", default="", help="added to the output file names")
    a = ap.parse_args()
    records = list(load(a.capture))
    pieces = missions(records)
    piece = pieces[(a.mission or len(pieces)) - 1]
    # The live maps are explore/world.py's: 8 m, everything else the defaults.
    mappers = replay(piece, MapConfig(size_m=8.0, match=not a.no_match, keep_hits=True))
    if not any(m.live.rays for m in mappers.values()):
        raise SystemExit("no usable ToF zones with a pose in this capture")
    recorded = {r["robot_id"]: r.get("calibration") for r in records if r.get("event") == "hello"}
    code = next((r["code"] for r in records if r.get("event") == "host"), None)
    if code:
        print(f"recorded by code {code}")
    print(f"mission {pieces.index(piece) + 1} of {len(pieces)}" if piece[0].get("event") == "mission" else "no mission in this capture")
    for rid, m in mappers.items():
        s = m.live.snapshot()
        was = recorded.get(rid)
        print(f"{m.profile.name}: {s['frames']} frames, {s['integrated']} integrated, {s['rays']} rays, {s['drops']} floor-drop points, "
              f"{s['matches']} scan-match corrections ({s['rejected']} rejected), final correction "
              f"{s['correction']['x_m']:+.3f} {s['correction']['y_m']:+.3f} m {s['correction']['heading_deg']:+.1f} deg; calibration "
              f"{m.profile.version}" + ("" if was in (None, m.profile.version) else f", but it ran with {was}: the map differs from the live one"))
    for r in piece:
        if r.get("event") == "mission" and r.get("phase") in ("done", "stopped"):
            print(f"the mission ended {r['phase']}: {r.get('reason', '')}")
    out = a.out or a.capture.parent
    out.mkdir(parents=True, exist_ok=True)
    stem = a.capture.name.split(".")[0] + a.suffix
    render(mappers, out / f"{stem}_map.png", out / f"{stem}_hits.png", stem)
    first = next(iter(mappers.values())).live
    np.savez_compressed(out / f"{stem}_map.npz", grid=shared_grid(mappers), cell_m=first.cfg.cell_m, origin=first.origin,
                        **{f"path_{rid}": np.array(m.live.path) for rid, m in mappers.items()},
                        **{f"observations_{rid}": np.array(m.live.observations) for rid, m in mappers.items()})
    print("wrote", out / f"{stem}_map.png", "and", out / f"{stem}_hits.png", "and", out / f"{stem}_map.npz")


if __name__ == "__main__":
    main()
