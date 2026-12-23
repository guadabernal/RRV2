"""The vine's body: which of a run's returns are vine and which are wall, the line the vine lies along, and where it ends.

    python shape/analysis/body.py <run> [--pose own|video] [--until S] [--leds-every 60] [--out shape/figures/vine/<run>]

Every ToF return says what it came off by how much light came back (rrv2/sensing/vinebody.py): the walls return like matt
surfaces, the vine a fifth of that, and from inside the tube along its middle, not from its skin. So the cells are sorted
by their returns' votes (vine, wall, or not told), the vine is the largest patch of vine cells, its centreline is the ridge
of the votes, and where the ridge ends is the vine's tip. All of it is worked out again every EVERY_S of the run from what had
been seen by then and nothing later, so the tip is followed as the vine grows. A wall drawn in the wrong place by a pose that
jumped is still a wall: nothing here asks whether a thing is new.

The LEDs are read as `vine.py` reads them (rrv2/sensing/beacons.py, leds.py) and placed from their bearings alone, a stand that
disagrees with the rest outvoted (vinebody.py `triangulate`). They lie on the tube's skin: how far they are from the centreline
says which side of the vine was seen and about how wide the tube is, which the ranges do not. At the end they are placed from
the whole run; as the run went (every --leds-every seconds, leds_over_time in the csv) from the frames up to then alone, read
afresh.

--pose own (default) takes the robot's own pose, as the run replayed has it (the run folder's replay.npz, or a replay).
--pose video takes the robot's place from the overhead track (overhead.py track) and its heading from the gyro, with the
gyro's drift taken out by the way the track moves: what the body looks like with nothing lost to the wheels. It needs the
run's track, and its frame is the arena picture's, metres.

For a run filmed from above the vine is held against the video's: the centreline against the vine's axis and the ridge's end
against its tip (data/truth/<run>.json `vine`, as growth.py), the vine cells that lie off the vine, the LEDs against their
boards. With the robot's own pose the map is laid on the arena as a whole, by one turn and one shift.

Writes, in figures/vine/<run>/ (named body_video... with --pose video): body.csv (every EVERY_S: the vine cells, the line's
length and tip, and against the video), body_line.csv (the centreline at the end), body_leds.csv, body.png (the map by what
it is made of, with the vine's line and the LEDs) and body_growth.png. Needs numpy, scipy and matplotlib.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
import json
import math
from pathlib import Path
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1]), str(HERE.parents[1] / "dust" / "analysis"), str(HERE)]
from rrv2.figures import COLUMN_IN, MUTED, TOL_MUTED, styled  # noqa: E402
from rrv2.sensing import vinebody  # noqa: E402

FIGURES = HERE.parent / "figures" / "vine"
CELL_M = 0.02
EVERY_S = 10.0
ROOM_M = 1.3                # the grid reaches this far past where the robot went
TILT_DEG = 4.0              # frames of a robot tilted more than this are left out, as the map leaves them (rrv2/sensing/mapper.py)
THROUGH_SHORT_M = 0.06      # a ray says nothing of its last 6 cm
OFF_M, AHEAD_M = 0.04, 0.06     # a vine cell this far outside the vine's true outline, or past its tip, is off the vine
SEEN_RAYS, SEEN_LEAST = 20, 0.3     # a patch whose cells let under this share of their rays through (in the middle) may be a dark wall, not a vine
LED_ARC, LED_SIGMA_M = math.radians(20), 0.04   # an LED is placed when stands that agree see it over this angle, to this well
VINE, WALL, OTHER, FREE, UNKNOWN = range(5)
COLORS = {VINE: TOL_MUTED["green"], WALL: "#000000", OTHER: TOL_MUTED["sand"], FREE: "#ebebeb", UNKNOWN: "#666666"}
NAMES = {VINE: "Vine", WALL: "Wall", OTHER: "Not told", FREE: "Free", UNKNOWN: "Unknown"}
LINE, PLACED, MEASURED, PATH = TOL_MUTED["cyan"], TOL_MUTED["rose"], TOL_MUTED["indigo"], "#2a78d6"


# ---- the run ----
def frames(piece: list, robot: str) -> dict:
    """Every 8 x 8 ToF frame of `robot`: sensor (N,), ms (N,) the robot's uptime its pose belongs to, dist (N, 64) each zone's
    strongest usable target, mm (nan: none), refl (N, 64) that target's reflectance."""
    from rrv2.link.fleet import TOF
    from rrv2.sensing.pointcloud import MIN_MM, WEIGHTS, capture_ms
    sensor, ms, dist, refl = [], [], [], []
    for r in piece:
        if r.get("event") != "rx" or r.get("kind") != TOF or r["robot_id"] != robot or len(r["data"]["dist"]) != 64:
            continue
        d = r["data"]
        depth, code, light = (np.asarray(d[k], float).reshape(64, -1) for k in ("dist", "status", "refl"))
        usable = np.isin(code, tuple(WEIGHTS)) & (depth >= MIN_MM)
        first = usable.argmax(axis=1)
        sensor.append(d["sensor"])
        ms.append(capture_ms(d))
        dist.append(np.where(usable.any(axis=1), depth[np.arange(64), first], np.nan))
        refl.append(light[np.arange(64), first])
    return dict(sensor=np.array(sensor), ms=np.array(ms), dist=np.array(dist), refl=np.array(refl))


def own_pose(run: str, piece: list, out: Path, clock: float, start: float) -> tuple:
    """(seconds after Start, poses (N, 3)) as the run replayed has them."""
    import vine
    kept = out / "replay.npz"
    if kept.exists():
        _, trails, _ = vine.kept(kept)
    else:
        grid, trails, paths = vine.scene(piece, False)
        out.mkdir(parents=True, exist_ok=True)
        vine.keep(kept, grid, trails, paths)
    trail = trails[min(trails)]
    return clock + trail.ms / 1000 - start, np.column_stack([trail.xyh[:, :2], np.unwrap(trail.xyh[:, 2])])


def video_pose(d: dict, hz: float = 20.0, smooth_s: float = 0.7) -> tuple:
    """(seconds after Start, poses (N, 3)) in the arena picture's frame, metres: the place from the overhead track, smoothed over
    `smooth_s` and carried by the wheels over any gap in it; the heading from the gyro, plus what the track's own direction of
    travel says the gyro has drifted by (its middle over 80 s, every 20 s). `d`: wheels.py `load`."""
    from scipy.signal import savgol_filter
    truth = d["truth"]
    t = np.arange(0.0, min(d["ts"][-1], truth.t[-1]), 1 / hz)
    wheels, yaw = np.interp(t, d["ts"], (d["left"] + d["right"]) / 2), np.interp(t, d["ti"], d["yaw"])
    after = np.searchsorted(truth.t, t).clip(1, len(truth.t) - 1)
    gap = np.minimum(np.abs(t - truth.t[after - 1]), np.abs(truth.t[after] - t)) > 0.3
    x, y = (savgol_filter(np.interp(t, truth.t, truth.xy[:, k]), int(round(smooth_s * hz)) | 1, 2) for k in (0, 1))
    step = int(hz)
    went, turned = np.column_stack([x[step:] - x[:-step], y[step:] - y[:-step]]), wheels[step:] - wheels[:-step]
    use = (np.hypot(*went.T) > 0.035) & (np.abs(turned) > 0.03) & ~gap[step:] & ~gap[:-step] & (np.abs(yaw[step:] - yaw[:-step]) < math.radians(25))
    off = np.arctan2(went[:, 1], went[:, 0]) + np.where(turned < 0, np.pi, 0.0) - (yaw[step:] + yaw[:-step]) / 2
    off = off[use][0] + (off - off[use][0] + np.pi) % (2 * np.pi) - np.pi
    when = (t[step:] + t[:-step]) / 2
    knots = np.arange(when[use][0], when[use][-1] + 20, 20.0)
    middle = np.array([np.median(off[use][np.abs(when[use] - k) <= 40]) if (np.abs(when[use] - k) <= 40).sum() >= 10 else np.nan for k in knots])
    heading = yaw + np.interp(t, knots[np.isfinite(middle)], middle[np.isfinite(middle)])
    edges = np.flatnonzero(np.diff(np.concatenate([[0], gap.astype(int), [0]])))
    for a, b in zip(edges[::2], edges[1::2]):       # over a gap: by the wheels along the heading, closed at its far end
        a0, b0 = max(a - 1, 0), min(b, len(t) - 1)
        moved = np.diff(wheels[a0:b0 + 1])
        fx, fy = x[a0] + np.cumsum(moved * np.cos(heading[a0 + 1:b0 + 1])), y[a0] + np.cumsum(moved * np.sin(heading[a0 + 1:b0 + 1]))
        share = np.linspace(0, 1, b0 - a0 + 1)[1:] if not gap[b0] else 0.0
        x[a0 + 1:b0 + 1], y[a0 + 1:b0 + 1] = fx + share * (x[b0] - fx[-1]), fy + share * (y[b0] - fy[-1])
    return t, np.column_stack([x, y, heading])


def level(d: dict) -> tuple:
    """(seconds after Start, whether the robot was tilted then): frames of a tilted robot are not where its mounts say."""
    rest = np.median(d["up"][:max(50, len(d["up"]) // 100)], axis=0)
    rest /= np.linalg.norm(rest)
    tilted = np.degrees(np.arccos(np.clip(d["up"] @ rest, -1, 1))) > TILT_DEG
    return d["ti"], np.convolve(tilted, np.ones(31), "same") > 0


def returns(f: dict, profile, t: np.ndarray, pose_t: np.ndarray, poses: np.ndarray, tilt: tuple, until: float) -> dict:
    """Every return of the frames `f` (taken at `t`, seconds after Start) as a place in the pose's frame, with what it votes for:
    flat arrays t, x, y, z, ox, oy, oz (the sensor), vine, wall, thing (a return off something a robot would touch)."""
    from rrv2.sensing.cloud import OBSTACLE_MIN_Z
    from rrv2.sensing.pointcloud import ZONE_SPREAD, zone_rays
    keep = (t >= pose_t[0]) & (t <= min(until, pose_t[-1])) & ~(np.interp(t, tilt[0], tilt[1].astype(float)) > 0)
    f, t = {k: v[keep] for k, v in f.items()}, t[keep]
    n = len(t)
    body, eye, reach = np.full((n, 64, 3), np.nan), np.zeros((n, 3)), np.full((n, 64), np.nan)
    for index, mount in profile.tof_mounts.items():
        m = f["sensor"] == int(index)
        o, v = np.array([mount.x_m, mount.y_m, mount.z_m]), np.array([ray for ray, _ in zone_rays(mount, 8)])
        depth = f["dist"][m] / 1000
        body[m], eye[m], reach[m] = o + depth[:, :, None] * v, o, depth * np.linalg.norm(v, axis=1)
    with np.errstate(invalid="ignore"):
        thing = np.isfinite(reach) & (body[..., 2] > OBSTACLE_MIN_Z) & (body[..., 2] - reach * ZONE_SPREAD / 2 > OBSTACLE_MIN_Z)
    square, step = vinebody.flat(body[..., :2] - eye[:, None, :2], thing)
    vine, wall = vinebody.votes(f["refl"], square, step, thing, body[..., 2], reach)
    at = np.column_stack([np.interp(t, pose_t, poses[:, k]) for k in range(3)])
    c, s = np.cos(at[:, 2])[:, None], np.sin(at[:, 2])[:, None]
    some = np.isfinite(reach)
    rows = np.nonzero(some)[0]
    world = lambda p: (at[:, :1] + c * p[..., 0] - s * p[..., 1], at[:, 1:2] + s * p[..., 0] + c * p[..., 1])      # noqa: E731
    x, y = world(body)
    ox, oy = world(eye[:, None, :])
    return dict(t=t[rows], x=x[some], y=y[some], z=body[..., 2][some], ox=ox[rows, 0], oy=oy[rows, 0], oz=eye[rows, 2], reach=reach[some],
                vine=vine[some], wall=wall[some], thing=thing[some])


class Cells:
    """A grid over where the robot went, and the votes on it over the run."""

    def __init__(self, poses: np.ndarray, until: float):
        self.x0, self.y0 = float(poses[:, 0].min() - ROOM_M), float(poses[:, 1].min() - ROOM_M)
        self.nx = int(math.ceil((poses[:, 0].max() + ROOM_M - self.x0) / CELL_M))
        self.ny = int(math.ceil((poses[:, 1].max() + ROOM_M - self.y0) / CELL_M))
        self.slices = int(math.ceil(until / EVERY_S))

    def of(self, x, y) -> tuple:
        ix, iy = np.floor((x - self.x0) / CELL_M).astype(int), np.floor((y - self.y0) / CELL_M).astype(int)
        return iy, ix, (ix >= 0) & (ix < self.nx) & (iy >= 0) & (iy < self.ny)

    def place(self, iy, ix) -> np.ndarray:
        return np.column_stack([self.x0 + (np.asarray(ix) + 0.5) * CELL_M, self.y0 + (np.asarray(iy) + 0.5) * CELL_M])

    @property
    def extent(self) -> tuple:
        return self.x0, self.x0 + self.nx * CELL_M, self.y0, self.y0 + self.ny * CELL_M

    def over_time(self, r: dict, which: np.ndarray) -> np.ndarray:
        """(slices, ny, nx): the returns `which` on each cell, up to the end of each slice of EVERY_S."""
        out = np.zeros((self.slices, self.ny, self.nx), np.float32)
        iy, ix, ok = self.of(r["x"][which], r["y"][which])
        np.add.at(out, (np.clip((r["t"][which][ok] / EVERY_S).astype(int), 0, self.slices - 1), iy[ok], ix[ok]), 1)
        return np.cumsum(out, axis=0)

    def through(self, r: dict, over_time: bool = False) -> np.ndarray:
        """(ny, nx): the rays that went through each cell at the height of a robot's body, on their way to a return farther on;
        with `over_time`, (slices, ny, nx): up to the end of each slice of EVERY_S."""
        out, step = np.zeros((self.slices if over_time else 1, self.ny, self.nx), np.float32), CELL_M / 2
        use = np.flatnonzero(r["z"] > -0.05)
        for a in range(0, len(use), 200000):
            i = use[a:a + 200000]
            d = np.column_stack([r["x"][i] - r["ox"][i], r["y"][i] - r["oy"][i], r["z"][i] - r["oz"][i]])
            far = np.linalg.norm(d, axis=1)
            n = np.maximum(0, np.floor((far - THROUGH_SHORT_M - 0.03) / step)).astype(int)
            ray = np.repeat(np.arange(len(i)), n)
            share = (0.03 + (np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n)) * step) / far[ray]
            z = r["oz"][i][ray] + share * d[ray, 2]
            iy, ix, ok = self.of(r["ox"][i][ray] + share * d[ray, 0], r["oy"][i][ray] + share * d[ray, 1])
            ok &= (z >= 0.02) & (z < 0.12)
            key = np.unique((ray[ok].astype(np.int64) * self.ny + iy[ok]) * self.nx + ix[ok])
            when = np.clip((r["t"][i][key // (self.ny * self.nx)] / EVERY_S).astype(int), 0, self.slices - 1) if over_time else 0
            np.add.at(out.reshape(len(out), -1), (when, key % (self.ny * self.nx)), 1)
        return np.cumsum(out, axis=0) if over_time else out[0]


def material(cells: Cells, vine: np.ndarray, wall: np.ndarray, things: np.ndarray, through: np.ndarray) -> tuple:
    """((ny, nx) VINE / WALL / OTHER / FREE / UNKNOWN, the vine's cells): what each cell is made of, by its returns' votes."""
    mask, _ = vinebody.vine_mask(vine, wall, CELL_M)
    out = np.full(vine.shape, UNKNOWN, np.uint8)
    out[through >= 3] = FREE
    out[(things >= 8) & (things >= through / 6)] = OTHER
    out[(wall >= vinebody.VINE_VOTES) & (wall >= vine)] = WALL
    out[mask] = VINE
    return out, mask


def seen_through(which: np.ndarray, votes: np.ndarray, things: np.ndarray, through: np.ndarray) -> np.ndarray:
    """For the cells `which`: of the rays that reached each since it first had VINE_VOTES of `votes` (all three (slices, ny, nx), up to
    the end of each slice), the share that went on through it; only cells 20 rays or more reached. The vine is seen through, a wall
    is not, whatever it returns."""
    iy, ix = np.nonzero(which)
    first = (votes[:, iy, ix] >= vinebody.VINE_VOTES).argmax(axis=0)
    on, by = through[-1, iy, ix] - through[first, iy, ix], things[-1, iy, ix] - things[first, iy, ix]
    return (on / np.maximum(on + by, 1))[on + by >= SEEN_RAYS]


# ---- the LEDs ----
def stands(piece: list, robot: str, clock: float, start: float, until: float, pose_t: np.ndarray, poses: np.ndarray) -> tuple:
    """(LED -> its stands (leds.py `Stand`), how many light curves were named) from the frames up to `until` s after Start alone."""
    import vine
    from rrv2.robots.profiles import profile_for
    from rrv2.sensing import beacons, leds
    patterns, _ = vine.book(piece, piece[0] if piece[0].get("event") == "mission" else {}, None)
    if patterns is None or not patterns.readable:
        return {}, 0
    trail = leds.Trail((pose_t + start - clock) * 1000, poses)
    sensors = leds.posed(leds.read_sensors(piece, {robot: profile_for(robot)}, start, start + until), {robot: trail})
    if not sensors:
        return {}, 0
    reading = beacons.read(sensors, patterns)
    timeline = leds.Timeline.of_reading(reading, start, start + until) if reading is not None else None
    if timeline is None:
        return {}, 0
    leds.light(sensors, timeline, 0.0)
    return leds.stands([o for s in sensors for o in leds.sightings(s, timeline)]), len(reading.named)


def placed(seen: dict) -> dict:
    """LED -> dict(xy, cov, sigma, stands, agree, arc) for every LED its bearings place (vinebody.py `triangulate`)."""
    out = {}
    for led, mine in sorted(seen.items()):
        if len(mine) < 2:
            continue
        az = np.array([s.az for s in mine])
        xy, cov, agree = vinebody.triangulate(np.array([s.eye for s in mine]), az)
        arc = max((abs(float((a - b + np.pi) % (2 * np.pi) - np.pi)) for a in az[agree] for b in az[agree]), default=0.0)
        sigma = math.sqrt(float(np.linalg.eigvalsh(cov)[-1]))
        if agree.sum() >= 2 and arc >= LED_ARC and sigma <= LED_SIGMA_M:
            out[led] = dict(xy=xy, cov=cov, sigma=sigma, stands=len(mine), agree=int(agree.sum()), arc=arc)
    return out


def _placed_by(job: tuple) -> tuple:
    run, pose, until = job
    setup = load(run, pose, until, light=True)
    seen, named = stands(setup["piece"], setup["robot"], setup["clock"], setup["start"], until, setup["pose_t"], setup["poses"])
    return until, {led: p["xy"].tolist() for led, p in placed(seen).items()}, named


# ---- against the video ----
class Laid:
    """The pose's frame on the arena picture, and the vine and the LEDs as the video has them."""

    def __init__(self, run: str, pose: str, pose_t: np.ndarray, poses: np.ndarray):
        from overhead import Overhead
        self.video = Overhead(run)
        self.scale = self.video.scale
        self.fit = self.video.fit(pose_t, poses) if pose == "own" else None
        vine = self.video.info.get("vine")
        self.vine = None
        if vine:
            p0, p1 = (np.array(p, float) for p in vine["axis_px"])
            u = (p1 - p0) / np.linalg.norm(p1 - p0)
            knots = np.array(vine["tip"], float)
            self.vine = dict(p0=p0, u=u, v=np.array([-u[1], u[0]]), across=np.array(vine["across_px"], float), first=float(vine["from_px"]),
                             tip=lambda when: np.interp(when, knots[:, 0], knots[:, 1]))

    def to_px(self, xy: np.ndarray) -> np.ndarray:
        xy = np.atleast_2d(xy)
        if self.fit is None:
            return np.column_stack([xy[:, 0], -xy[:, 1]]) * self.scale
        return (np.column_stack([xy, np.ones(len(xy))]) @ self.fit.to_arena().T)[:, :2]

    def to_map(self, px: np.ndarray) -> np.ndarray:
        px = np.atleast_2d(np.asarray(px, float))
        return np.column_stack([px[:, 0], -px[:, 1]]) / self.scale if self.fit is None else self.fit.to_map(px)

    def along(self, xy: np.ndarray) -> tuple:
        """Places in the pose's frame against the vine's true axis: (along it, across it, toward the side the robot drove on), pixels."""
        px = self.to_px(xy) - self.vine["p0"]
        return px @ self.vine["u"], px @ self.vine["v"]

    def outline(self, when: float) -> np.ndarray:
        """(5, 2) the vine's outline at `when`, in the pose's frame."""
        v, tip = self.vine, float(self.vine["tip"](when))
        corners = [(v["first"], v["across"][0]), (tip, v["across"][0]), (tip, v["across"][1]), (v["first"], v["across"][1]), (v["first"], v["across"][0])]
        return self.to_map(np.array([v["p0"] + s * v["u"] + c * v["v"] for s, c in corners]))

    def leds(self, when: float) -> np.ndarray:
        return self.to_map(self.video.leds_at(when))


# ---- the whole of it ----
def load(run: str, pose: str, until: float | None, light: bool = False) -> dict:
    """The run's records and its pose; with `light`, no more than the LEDs' reading needs."""
    import wheels
    from overhead import ends
    from rrv2.robots.profiles import profile_for
    piece, start, lasted = ends(run)
    rx = [r for r in piece if r.get("event") == "rx"]
    robot = rx[0]["robot_id"]
    clock = min(r["host_time"] - r["uptime_ms"] / 1000 for r in rx if r["robot_id"] == robot)
    d = wheels.load(run)
    if pose == "video":
        if d["truth"] is None:
            raise SystemExit(f"{run} has no overhead track (overhead.py track): --pose video needs one")
        pose_t, poses = video_pose(d)
    else:
        pose_t, poses = own_pose(run, piece, FIGURES / run, clock, start)
    until = min(until or lasted, lasted, pose_t[-1])
    out = dict(run=run, piece=piece, start=start, clock=clock, robot=robot, profile=profile_for(robot), pose_t=pose_t, poses=poses, until=until, motion=d)
    if not light:
        f = frames(piece, robot)
        out["returns"] = returns(f, out["profile"], clock + f["ms"] / 1000 - start, pose_t, poses, level(d), until)
    return out


def follow(setup: dict, laid: Laid | None, leds: dict | None = None) -> dict:
    """The vine every EVERY_S: its cells, its line and its tip, from what had been seen by then. Which end of the line is the
    tip: the one the LEDs' numbers rise toward (`leds`: LED -> its place, two or more), else the one found last, since a vine
    grows at its tip."""
    r, until = setup["returns"], setup["until"]
    here = setup["poses"][setup["pose_t"] <= until]
    cells = Cells(here, until)
    vine, wall = cells.over_time(r, r["vine"]), cells.over_time(r, r["wall"])
    lines = {}
    for k in range(cells.slices):
        line = vinebody.centreline(vine[k], wall[k], cells.x0, cells.y0, CELL_M)
        if line is not None:
            lines[k] = line
    out = dict(cells=cells, vine=vine, wall=wall, lines=lines, rows=[], line=None)
    if not lines:
        return out
    last, first = lines[max(lines)], lines[min(lines)]
    if leds and len(leds) >= 2:
        numbers = sorted(leds)
        if np.polyfit(numbers, vinebody.on_line(last, np.array([leds[k]["xy"] for k in numbers]))[0], 1)[0] < 0:
            last = last[::-1]
    elif vinebody.on_line(last, first[len(first) // 2][None])[0][0] > (len(last) - 1) * vinebody.STEP_M / 2:
        last = last[::-1]
    out["line"] = last
    for k in range(cells.slices):
        when = min((k + 1) * EVERY_S, until)
        mask, _ = vinebody.vine_mask(vine[k], wall[k], CELL_M)
        row = dict(t_s=round(when, 1), vine_cells=int(mask.sum()), length_cm=None, tip_x_m=None, tip_y_m=None)
        line = lines.get(k)
        if line is not None:
            ends_at = vinebody.on_line(last, line[[0, -1]])[0]
            line = line if ends_at[0] <= ends_at[1] else line[::-1]
            lines[k] = line
            row.update(length_cm=round(100 * (len(line) - 1) * vinebody.STEP_M, 1), tip_x_m=round(float(line[-1, 0]), 4), tip_y_m=round(float(line[-1, 1]), 4))
        if laid is not None and laid.vine is not None:
            v, cm = laid.vine, 100 / laid.scale
            tip = float(v["tip"](when))
            row.update(tip_true_cm=round(tip * cm, 1), tip_cm=None, tip_error_cm=None, across_rms_cm=None, off_vine_cells=0)
            if mask.any():
                s, c = laid.along(cells.place(*np.nonzero(mask)))
                off = (c < v["across"][0] - OFF_M * laid.scale) | (c > v["across"][1] + OFF_M * laid.scale) | (s > tip + AHEAD_M * laid.scale)
                row["off_vine_cells"] = int(off.sum())
            if line is not None:
                s, c = laid.along(line)
                if s[0] > s[-1]:
                    s, c = s[::-1], c[::-1]
                inside = (s > v["first"]) & (s < tip)
                row.update(tip_cm=round(float(s.max()) * cm, 1), tip_error_cm=round(float(s.max() - tip) * cm, 1))
                if inside.any():
                    row["across_rms_cm"] = round(float(np.sqrt(np.mean((c[inside] - v["across"].mean()) ** 2))) * cm, 1)
        out["rows"].append(row)
    return out


@styled
def draw_map(setup: dict, found: dict, what: np.ndarray, leds_at_end: dict, laid: Laid | None, png: Path):
    """The map by what each cell's returns are made of, the vine's centreline, and the LEDs where their bearings put them."""
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    from matplotlib.patheffects import withStroke
    import replay as dust
    cells = found["cells"]
    rows, cols = np.nonzero(what != UNKNOWN)
    pad = int(0.16 / CELL_M)
    r0, r1, c0, c1 = max(0, rows.min() - pad), min(cells.ny, rows.max() + pad + 1), max(0, cols.min() - pad), min(cells.nx, cols.max() + pad + 1)
    extent = (cells.x0 + c0 * CELL_M, cells.x0 + c1 * CELL_M, cells.y0 + r0 * CELL_M, cells.y0 + r1 * CELL_M)
    picture = np.zeros((r1 - r0, c1 - c0, 3))
    for state, color in COLORS.items():
        picture[what[r0:r1, c0:c1] == state] = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    fig, ax = dust.plan_view(extent, beside=1.3)
    ax.imshow(picture, origin="lower", extent=extent, interpolation="nearest")
    ax.grid(False)
    path = setup["poses"][setup["pose_t"] <= setup["until"]][::10, :2]
    ax.plot(*path.T, color=PATH, linewidth=0.5)
    handles = [Patch(facecolor=COLORS[k], edgecolor="#9a9a9a", linewidth=0.5, label=NAMES[k]) for k in (VINE, WALL, OTHER, FREE, UNKNOWN)]
    handles.append(Line2D([], [], color=PATH, linewidth=0.5, label="Robot 1"))
    if found["line"] is not None:
        ax.plot(*found["line"].T, color=LINE, linewidth=1.1)
        ax.plot(*found["line"][-1], "o", color=LINE, markersize=3, markeredgecolor="white", markeredgewidth=0.4)
        handles.append(Line2D([], [], color=LINE, linewidth=1.1, marker="o", markersize=3, markevery=[1], label="Centreline, tip"))
    if laid is not None and laid.vine is not None:
        ax.plot(*laid.outline(setup["until"]).T, color=MEASURED, linewidth=0.6, linestyle=(0, (3, 1.5)))
        handles.append(Line2D([], [], color=MEASURED, linewidth=0.6, linestyle=(0, (3, 1.5)), label="Vine, video"))
    if laid is not None:
        true = laid.leds(setup["until"])
        true = true[np.isfinite(true[:, 0])]
        if len(true):
            ax.plot(*true.T, "+", color=MEASURED, markersize=4, markeredgewidth=0.7)
            handles.append(Line2D([], [], color=MEASURED, marker="+", linestyle="", markersize=4, markeredgewidth=0.7, label="LED, video"))
    for led, p in leds_at_end.items():
        ax.plot(*p["xy"], "o", color=PLACED, markersize=2.6, markeredgewidth=0)
        ax.annotate(str(led), p["xy"], xytext=(2.5, 2.5), textcoords="offset points", fontsize=6, color=PLACED, path_effects=[withStroke(linewidth=1.2, foreground="white")])
    if leds_at_end:
        handles.append(Line2D([], [], color=PLACED, marker="o", linestyle="", markersize=2.6, markeredgewidth=0, label="LED, by bearings"))
    dust.beside_legend(ax, handles)
    fig.savefig(png)
    plt.close(fig)


@styled
def draw_growth(found: dict, laid: Laid | None, png: Path):
    """(a) the vine's tip along its true axis, by the video and by the ridge's end (or the line's length, with no video); (b) the
    vine's cells, on the vine and off it; (c) the centreline's distance from the vine's axis."""
    import matplotlib.pyplot as plt
    rows = found["rows"]
    t = np.array([r["t_s"] for r in rows])
    get = lambda key: np.array([r.get(key) if r.get(key) is not None else np.nan for r in rows], float)      # noqa: E731
    scored = laid is not None and laid.vine is not None
    fig, axes = plt.subplots(3 if scored else 2, 1, figsize=(COLUMN_IN, 4.6 if scored else 3.2), layout="constrained", sharex=True)
    if scored:
        axes[0].plot(t, get("tip_true_cm"), color=MEASURED, label="Video")
        axes[0].plot(t, get("tip_cm"), color=PLACED, linewidth=0.8, label="Ridge's end")
        axes[0].set_ylabel("Vine tip (cm)")
        axes[0].legend(loc="lower right")
        axes[1].plot(t, get("vine_cells") - get("off_vine_cells"), color=TOL_MUTED["green"], label="On the vine")
        axes[1].plot(t, get("off_vine_cells"), color=TOL_MUTED["wine"], label="Elsewhere")
        axes[1].legend(loc="upper left", bbox_to_anchor=(0.09, 1.0))
        axes[2].plot(t, get("across_rms_cm"), color=MEASURED, linewidth=0.8)
        axes[2].set_ylabel("Off the axis (cm)")
        axes[2].set_ylim(0, None)
    else:
        axes[0].plot(t, get("length_cm"), color=PLACED)
        axes[0].set_ylabel("Centreline (cm)")
        axes[1].plot(t, get("vine_cells"), color=TOL_MUTED["green"])
    axes[1].set_ylabel("Vine cells")
    axes[-1].set_xlabel("Time (s)")
    for ax, letter in zip(axes, "abc"):
        ax.text(0.015, 0.95, f"({letter})", transform=ax.transAxes, ha="left", va="top", fontweight="bold")
    fig.savefig(png)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run")
    ap.add_argument("--pose", choices=("own", "video"), default="own")
    ap.add_argument("--until", type=float, help="use the run up to this many seconds after Start (a robot lifted out at the end)")
    ap.add_argument("--leds-every", type=float, default=0.0, help="also place the LEDs from the frames up to every this many seconds alone (0: only at the end)")
    ap.add_argument("--no-leds", action="store_true")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    from overhead import Overhead
    from vine import write_csv
    out = a.out or FIGURES / a.run
    out.mkdir(parents=True, exist_ok=True)
    name = "body" if a.pose == "own" else "body_video"
    setup = load(a.run, a.pose, a.until)
    until, r = setup["until"], setup["returns"]
    laid = Laid(a.run, a.pose, setup["pose_t"], setup["poses"]) if Overhead.exists(a.run) else None
    print(f"== {a.run}: {until:.0f} s, the pose " + ("the robot's own" if a.pose == "own" else "from the overhead video (place) and the gyro (heading)")
          + f"; {int(r['thing'].sum())} returns off things, {int(r['vine'].sum())} vote vine and {int(r['wall'].sum())} wall")
    seen, named = ({}, 0) if a.no_leds else stands(setup["piece"], setup["robot"], setup["clock"], setup["start"], until, setup["pose_t"], setup["poses"])
    leds_at_end = placed(seen)
    found = follow(setup, laid, leds_at_end)
    cells = found["cells"]
    things, through = cells.over_time(r, r["thing"] & (r["z"] < 0.12)), cells.through(r, over_time=True)
    what, mask = material(cells, found["vine"][-1], found["wall"][-1], things[-1], through[-1])
    counts = np.bincount(what.ravel(), minlength=5)
    print(f"cells: {counts[VINE]} vine, {counts[WALL]} wall, {counts[OTHER]} of something not told, {counts[FREE]} free")
    walls = (found["wall"][-1] >= 30) & (found["wall"][-1] > 5 * found["vine"][-1])
    shares = [seen_through(sel, votes, things, through) for sel, votes in ((mask, found["vine"]), (walls, found["wall"]))]
    if len(shares[0]) and len(shares[1]):
        print(f"seen through: of the rays that reached a vine cell since it was found, {100 * np.median(shares[0]):.0f}% went on through it (the middle cell); a wall cell, {100 * np.median(shares[1]):.0f}%"
              + ("" if np.median(shares[0]) >= SEEN_LEAST else ": the patch is not seen through, and may be a dark wall and no vine"))
    line = found["line"]
    if line is None:
        print("no vine found: no patch of vine cells of size")
    else:
        first = next(row for row in found["rows"] if row["length_cm"] is not None)
        print(f"the vine: first found at {first['t_s']:.0f} s ({first['length_cm']:.0f} cm of it); at the end its centreline is {(len(line) - 1) * vinebody.STEP_M * 100:.0f} cm long")
        write_csv(out / f"{name}_line.csv", [dict(s_m=round(i * vinebody.STEP_M, 3), x_m=round(float(x), 4), y_m=round(float(y), 4)) for i, (x, y) in enumerate(line)])
    scored = [row for row in found["rows"] if row.get("tip_error_cm") is not None]
    if scored:
        tip, across, off = (np.array([row[k] for row in scored if row[k] is not None], float) for k in ("tip_error_cm", "across_rms_cm", "off_vine_cells"))
        print(f"against the video: the ridge's end from the true tip, cm: {np.median(tip):+.1f} in the middle, {np.percentile(tip, 10):+.1f} to {np.percentile(tip, 90):+.1f} (10th to 90th percentile); "
              f"the centreline from the axis {np.median(across):.1f} cm rms in the middle, {scored[-1]['across_rms_cm']} at the end; vine cells off the vine: {int(off.max())} at most, {int(off[-1])} at the end")
    rows = []
    if not a.no_leds:
        true = laid.leds(until) if laid is not None else None
        print(f"LEDs: {named} light curves named; " + (", ".join(f"LED {led}: {len(mine)} stands" for led, mine in sorted(seen.items())) or "none seen"))
        for led, p in leds_at_end.items():
            row = dict(led=led, x_m=round(float(p["xy"][0]), 4), y_m=round(float(p["xy"][1]), 4), sigma_m=round(p["sigma"], 4), stands=p["stands"], agree=p["agree"],
                       arc_deg=round(math.degrees(p["arc"])), along_m=None, off_line_m=None, error_m=None)
            if line is not None:
                s, c = vinebody.on_line(line, p["xy"][None])
                row.update(along_m=round(float(s[0]), 3), off_line_m=round(float(c[0]), 3))
            if true is not None and led < len(true) and np.isfinite(true[led, 0]):
                row["error_m"] = round(math.hypot(*(p["xy"] - true[led])), 4)
            rows.append(row)
            print(f"  LED {led}: {p['agree']} of {p['stands']} stands agree over {math.degrees(p['arc']):.0f} degrees"
                  + (f"; {100 * row['along_m']:.0f} cm along the centreline, {100 * abs(row['off_line_m']):.1f} cm to its {'left' if row['off_line_m'] > 0 else 'right'}" if row["along_m"] is not None else "")
                  + (f"; {100 * row['error_m']:.1f} cm from the video's" if row["error_m"] is not None else ""))
        if rows:
            write_csv(out / f"{name}_leds.csv", rows)
            side = [row["off_line_m"] for row in rows if row["off_line_m"] is not None]
            if len(side) >= 2:
                print(f"  the LEDs lie {100 * abs(float(np.median(side))):.1f} cm (middle) to the {'left' if np.median(side) > 0 else 'right'} of the centreline, base to tip: the tube's skin on that side")
        if a.leds_every > 0:
            jobs = [(a.run, a.pose, float(t)) for t in np.arange(a.leds_every, until, a.leds_every)]
            with ProcessPoolExecutor(min(8, len(jobs))) as pool:
                over = dict((t, (at, named)) for t, at, named in pool.map(_placed_by, jobs))
            for row in found["rows"]:
                at = next((over[t][0] for t in sorted(over, reverse=True) if t <= row["t_s"]), {})
                row["leds_over_time"] = json.dumps({str(led): [round(v, 4) for v in xy] for led, xy in at.items()})
            print("  placed from the frames up to then alone: " + "; ".join(f"{t:.0f} s: {sorted(over[t][0]) or 'none'}" for t in sorted(over)))
    write_csv(out / f"{name}.csv", found["rows"])
    draw_map(setup, found, what, leds_at_end, laid, out / f"{name}.png")
    draw_growth(found, laid, out / f"{name}_growth.png")
    print(f"wrote {out / name}.csv, .png, _growth.png" + (", _line.csv" if line is not None else "") + (", _leds.csv" if rows else ""))


if __name__ == "__main__":
    main()
