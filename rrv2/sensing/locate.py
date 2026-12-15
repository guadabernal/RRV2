"""Where a vine's LEDs are, as a run goes on: each place given only from what has been seen by then.

A `Locator` takes every ToF frame as it arrives, with the pose the robot's own map had for it, and whenever it
is asked (`update`) says what the frames so far show. It never looks ahead, so a run replayed through it gives at
every moment what it gave live (shape/analysis/vine.py writes that as history.csv). The steps are those of
rrv2/sensing/leds.py, done a block at a time:

  - each light is held on its bearing and read by the LEDs' code book (beacons.py). Until one has been read there
    is no clock, and nothing is placed
  - the frames are cut into blocks where the robot moved. A block that is over is unmixed once, and again only if
    the clock read from the light has since moved by CLOCK_MOVED_S; the one under way is unmixed at every update
  - what each block showed is kept in the robot's own map and laid by the pose graph's corrections as they stand,
    so the LEDs move with the map
  - the LEDs are placed on the map as it is now, with what each place rests on (leds.Place.basis): observed,
    derived (between two observed), or unsettled, which is not a place
  - between neighbours that are placed the chain is the vine: which returns came from behind it, which cells
    nothing else holds, and which cells the tube covers

`Schedule` of the emitter's own record can be given instead of a code book, for schemes that cannot be read from
the light; a robot in the field does not have one.
"""
from __future__ import annotations

import math

import numpy as np
from scipy import spatial

from rrv2.sensing import beacons, leds
from rrv2.sensing.ir import PulseDetector
from rrv2.sensing.pointcloud import DEFAULT_HZ, capture_ms
from rrv2.sensing.team import robot_states, shared_states

UPDATE_S = 2.0                      # how often a run asks for the places
READ_FROM, READ_EVERY = 12, 4       # a light is read once it has this many frames, and again every this many until it is
BEFORE, AFTER = 60, 15              # frames either side of a block that its zones' dark levels may come from
CLOCK_MOVED_S = 0.02                # a block is unmixed again when the clock has moved this much since
KEPT_M, KEPT_RAD = 0.02, math.radians(2.0)     # a frame counts toward what lies behind the vine when the robot has moved this much since the last
LAY_APART_M = 0.2                   # two maps are laid on each other by LEDs at least this far apart
CHAIN_MOVED_M = 0.01                # the earlier frames are gone through again when the chain, or the trail, has moved this much


def framed(mapper, data: dict) -> tuple | None:
    """What `Locator.frame` takes for a decoded ToF frame, once `mapper` (mapper.py) has been fed it: the pose is the one
    the map laid the frame by. None for a frame with no pose yet, or from a tilted robot."""
    mount = mapper.profile.tof_mounts.get(data["sensor"])
    if mount is None or data["resolution"] != 64 or mapper.tilted or mapper.clock is None:
        return None
    ms = capture_ms(data)
    at = mapper.live.odom_at(ms)
    if at is None:
        return None
    return (mapper.id, data["sensor"], mount, mapper.clock + data["esp_millis"] / 1000, ms, float(data.get("ranging_hz") or DEFAULT_HZ),
            data["amb"], leds.nearest(data), mapper.live.in_map(*at))


def views(mappers: dict, states=None) -> list[dict]:
    """What `Locator.update` takes: every map the team has as it is now. The map the robots share comes first
    (`states`, if worked out already), and then one for each robot not on it yet, in a frame of its own."""
    first = mappers[min(mappers)]
    grid = lambda states: leds.Grid(states, first.live.origin, first.live.origin, first.live.cfg.cell_m)      # noqa: E731
    laid_by = lambda m: m.live.corrections if len(m.live.corrections) or m.live.anchor is None else np.array([[0.0, *m.live.anchor]])      # noqa: E731
    out = [dict(name="shared", grid=grid(shared_states(mappers)[0] if states is None else states), robots={rid: laid_by(m) for rid, m in mappers.items() if m.component == first.component})]
    for rid, m in mappers.items():
        if m.component != first.component:
            out.append(dict(name=rid, grid=grid(robot_states(m)[0]), robots={rid: laid_by(m)}))
    return out


def laid(poses: np.ndarray, ms: np.ndarray, knots) -> np.ndarray:
    """Poses (N, 3) of a robot's own map, at its uptimes `ms`, in the frame the team shares: `knots` (K, 4) are its
    map's corrections (uptime, x, y, turn), between the two either side of each pose."""
    knots = np.asarray(knots, float).reshape(-1, 4)
    if not len(knots) or not len(poses):
        return np.asarray(poses, float)
    ax, ay, turn = (np.interp(ms, knots[:, 0], v) for v in (knots[:, 1], knots[:, 2], np.unwrap(knots[:, 3])))
    c, s = np.cos(turn), np.sin(turn)
    return np.column_stack([c * poses[:, 0] - s * poses[:, 1] + ax, s * poses[:, 0] + c * poses[:, 1] + ay, poses[:, 2] + turn])


class Track:
    """One sensor of one robot: its frames, its light curves, and what its blocks showed."""

    def __init__(self, robot: str, index: int, mount, hz: float, dark_s: float):
        self.robot, self.index, self.mount, self.hz = robot, index, mount, hz
        self.t, self.ms, self.amb, self.near, self.pose = [], [], [], [], []
        self.detector, self.curves = PulseDetector(), beacons.Curves(*beacons.zone_angles(mount), dark_s)
        self.blocks = []            # [lo, hi, the clock it was unmixed by (None: not yet), its sightings]
        self.cut = 0                # frames before this are in `blocks`
        self.kept, self.counted = [], 0     # the frames that count toward the corridor, and how many of them have been

    def part(self, lo: int, hi: int) -> leds.Sensor:
        s = leds.Sensor(self.robot, self.index, self.mount, self.hz, np.array(self.t[lo:hi]), np.array(self.ms[lo:hi]),
                        np.array(self.amb[lo:hi], float).reshape(-1, 64), np.array(self.near[lo:hi], float).reshape(-1, 64))
        s.pose = np.array(self.pose[lo:hi], float).reshape(-1, 3)
        return s

    def close(self):
        """Cut off the blocks that are over: up to the last time the robot moved, if the dark frames after it are in too."""
        lo, start = self.cut, self.cut
        for i in range(self.cut + 1, len(self.t)):
            moved = (abs(self.pose[i][0] - self.pose[start][0]) > leds.STILL_M or abs(self.pose[i][1] - self.pose[start][1]) > leds.STILL_M
                     or abs(self.pose[i][2] - self.pose[start][2]) > leds.STILL_RAD or self.t[i] - self.t[i - 1] >= 0.35 or i - start >= leds.STRETCH_FRAMES[1])
            if moved:
                start = i
                if self.t[-1] - self.t[i] >= leds.DARK_GAP_S + 0.2:
                    lo = i
        if lo > self.cut:
            self.blocks.append([self.cut, lo, None, []])
            self.cut = lo


class Locator:
    def __init__(self, patterns: beacons.Patterns | None = None, order: list | None = None, spacing: list | None = None,
                 tube_m: float | None = None, clear_m: float = 0.04, schedule: leds.Timeline | None = None, lag: float = 0.0):
        """`order`: the LEDs as they lie along the vine (None: by their numbers); `spacing` the distances between
        neighbours; both fixed when the vine was made. `clear_m`: the tube
        is nowhere within this of where a robot's centre has been. `schedule` and `lag`: see the module text."""
        if patterns is None and schedule is None:
            raise ValueError("the LEDs' code book, or a record of when they were on")
        self.patterns, self.schedule, self.lag = patterns, schedule, lag
        self.order = list(order) if order is not None else sorted(patterns.leds if schedule is None else schedule.leds)
        self.spacing, self.tube_m, self.clear_m = spacing, float(tube_m or leds.TUBE_M), clear_m
        self.tracks: dict[tuple, Track] = {}
        self.reading = beacons.Reading(patterns)
        self.clocks = {}            # robot -> the shift its last light read alone gave
        self.named = []             # every light read: dict(t, robot, sensor, led, how, fit)
        self.frames, self.corridors, self.placed = 0, {}, {}

    # ---- frames ----
    def frame(self, robot: str, index: int, mount, t: float, ms: float, hz: float, amb, near, pose):
        """One ToF frame: read out at `t` by the PC's clock; `ms` the robot's uptime of the pose it belongs to, and
        `pose` that pose in the robot's own map; `amb` and `near` (leds.nearest) its 64 zones."""
        track = self.tracks.get((robot, index))
        if track is None:
            track = self.tracks[robot, index] = Track(robot, index, mount, hz, self.patterns.dark_s() if self.patterns else beacons.DARK_S)
        if track.t and (t <= track.t[-1] or ms <= track.ms[-1]):
            return
        i = len(track.t)
        for into, value in ((track.t, float(t)), (track.ms, float(ms)), (track.amb, np.asarray(amb, np.float32)), (track.near, np.asarray(near, np.float32)),
                            (track.pose, tuple(float(v) for v in pose))):
            into.append(value)
        self.frames += 1
        last = track.pose[track.kept[-1]] if track.kept else None
        if last is None or math.hypot(pose[0] - last[0], pose[1] - last[1]) >= KEPT_M or abs(leds.wrap(pose[2] - last[2])) >= KEPT_RAD:
            track.kept.append(i)
        if self.patterns is not None:
            self._read(track, i)

    def _read(self, track: Track, i: int):
        out = track.detector.feed(dict(amb=track.amb[i], esp_millis=int(round(track.ms[i] - track.ms[0])), seq=i))
        if out is None:
            return
        track.curves.add(track.t[i], out["rise"], out["rise"] >= beacons.DETECT, track.pose[i][2], out["broad"])
        track.curves.done.clear()
        for c in track.curves.live:
            n = len(c["lit"])
            if "read" in c or n < READ_FROM or n % READ_EVERY:
                continue
            r = beacons.tell(self.patterns, beacons.recent(c, self.patterns), track.hz, self.clocks.get(track.robot))
            if r["led"] is None:
                continue
            c["read"] = r["led"]
            if r["how"] == "alone" and self.patterns.in_step:
                self.clocks[track.robot] = r["shift"]
                self.reading.shifts.append(((c["t"][0] + c["t"][-1]) / 2, r["shift"]))
            self.named.append(dict(t=c["t"][-1], robot=track.robot, sensor=track.index, bearing=c["bearing"], led=r["led"], how=r["how"], fit=round(r["fit"], 2)))

    # ---- the light of each block ----
    def _unmix(self) -> list[dict]:
        """Every sighting so far, in the robots' own maps."""
        for track in self.tracks.values():
            track.close()
        if self.schedule is not None:
            clock, known = (lambda t: 0.0), self.schedule.known_from
        else:
            clock = beacons.clock(self.reading)
            if clock is None:
                return []
            known = min(t for t, _ in self.reading.shifts) - self.patterns.period
        todo = []
        for track in self.tracks.values():
            n = len(track.t)
            for block in [*track.blocks, [track.cut, n, None, []]]:
                lo, hi, by, _ = block
                if hi <= lo or track.t[hi - 1] < known:
                    continue
                shift = float(clock(track.t[(lo + hi) // 2]))
                if by is None or abs(shift - by) > CLOCK_MOVED_S:
                    todo.append((track, block, shift))
        if todo:
            since, now = min(track.t[max(0, block[0] - BEFORE)] for track, block, _ in todo) - 1.0, max(track.t[-1] for track in self.tracks.values())
            schedule = self.schedule
            if schedule is None:
                since = max(since, known)
                schedule = leds.Timeline([c for c in self.patterns.changes(clock, since, now) if c[0] <= now], self.patterns.leds, source="read from the light")
        under_way = []
        for track, block, shift in todo:
            lo, hi = block[0], block[1]
            a = max(0, lo - BEFORE)
            s = track.part(a, min(len(track.t), hi + AFTER))
            leds.light([s], schedule, self.lag)
            block[2], block[3] = shift, leds.sightings(s, schedule, lo - a, hi - a)
            if lo == track.cut:
                under_way += block[3]
        return [o for track in self.tracks.values() for block in track.blocks for o in block[3]] + under_way

    # ---- the LEDs ----
    def update(self, maps: list[dict]) -> list[dict]:
        """What the frames so far show on each of `maps`: dicts of `grid` (leds.Grid, the map as it is now) and
        `robots` (robot -> its map's corrections (K, 4), for `laid`). Returns, for each, a dict of `places` (LED ->
        leds.Place), `seen` (LED -> its stands), `chains`, `tube` and `let_go` (cells of the grid, bool), `behind`
        (how many returns came from behind the vine) and `rests` (what the placing rests on)."""
        found, out = self._unmix(), []
        for number, m in enumerate(maps):
            grid, robots = m["grid"], m["robots"]
            here = []
            for o in found:
                if o["robot"] in robots:
                    x, y, turn = laid(np.array([[*o["eye"], 0.0]]), np.array([o["ms"]]), robots[o["robot"]])[0]
                    here.append(dict(o, eye=np.array([x, y]), az=o["az"] + turn))
            seen = leds.stands(here)
            trails = {}
            for (robot, _), track in self.tracks.items():
                if robot in robots and robot not in trails:
                    ms = np.array(track.ms)
                    trails[robot] = leds.Trail(ms, laid(np.array(track.pose), ms, robots[robot]))
            name = m.get("name", number)
            places, rests = leds.place(seen, self.order, grid, trails, self.spacing, was=self.placed.get(name, frozenset()))
            self.placed[name] = frozenset(led for led, p in places.items() if p.basis != "unsettled")
            chains = leds.chains(places, self.order)
            corridor = self._corridor(name, grid, robots, chains)
            tube = np.zeros(grid.states.shape, bool)
            eyes = np.array([v.eye for stood in seen.values() for v in stood]).reshape(-1, 2)
            for chain in chains:
                tube |= leds.strip(grid, chain, eyes, self.tube_m)
            if tube.any() and trails:
                rows, cols = np.nonzero(tube)
                driven = np.concatenate([t.xyh[::3, :2] for t in trails.values()])
                over = spatial.cKDTree(driven).query(np.column_stack(grid.centres(rows, cols)), distance_upper_bound=self.clear_m)[0] <= self.clear_m
                tube[rows[over], cols[over]] = False
            let_go = corridor.corrected(grid, tube)[1] if corridor is not None else tube & False
            out.append(dict(places=places, seen=seen, chains=chains, tube=tube, let_go=let_go, trails=trails,
                            behind=corridor.flagged_returns if corridor else 0, rests=rests))
        return out

    def _corridor(self, name, grid, robots, chains) -> leds.Corridor | None:
        """The returns from behind the vine, counted cell by cell: only the new frames', unless the chain or the trails have moved."""
        if not chains:
            self.corridors.pop(name, None)
            return None
        tracks = [(key, track) for key, track in self.tracks.items() if key[0] in robots]
        ends = {rid: laid(np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]] * max(1, len(np.reshape(k, (-1, 4))))),
                          np.repeat(np.reshape(k, (-1, 4))[:, 0] if np.size(k) else [0.0], 2), k) for rid, k in robots.items()}
        was = self.corridors.get(name)
        same = (was is not None and was["origin"] == (grid.x0, grid.y0, grid.states.shape) and len(was["chains"]) == len(chains)
                and all(len(a) == len(b) and np.abs(a - b).max() <= CHAIN_MOVED_M for a, b in zip(was["chains"], chains))
                and was["ends"].keys() == ends.keys()
                and all(np.abs(was["ends"][r][:min(len(was["ends"][r]), len(e))] - e[:min(len(was["ends"][r]), len(e))]).max() <= CHAIN_MOVED_M for r, e in ends.items()))
        if not same:
            was = self.corridors[name] = dict(origin=(grid.x0, grid.y0, grid.states.shape), chains=chains, ends=ends, counted={}, corridor=leds.Corridor(grid, chains, self.tube_m))
        for key, track in tracks:
            fresh = track.kept[was["counted"].get(key, 0):]
            if fresh:
                was["counted"][key] = len(track.kept)
                ms = np.array([track.ms[i] for i in fresh])
                s = leds.Sensor(track.robot, track.index, track.mount, track.hz, np.array([track.t[i] for i in fresh]), ms, None, np.array([track.near[i] for i in fresh], float))
                s.pose = laid(np.array([track.pose[i] for i in fresh]), ms, robots[track.robot])
                was["corridor"].add(grid, s)
        return was["corridor"]


def lay(theirs: dict, ours: dict) -> tuple | None:
    """The move (x, y, turn) that lays one map on another by the LEDs both have observed (`places` of `Locator.update`):
    two at least, LAY_APART_M apart, that fit to within what each is known to. None when there are too few, or they do not fit."""
    both = [led for led in theirs if led in ours and theirs[led].basis == ours[led].basis == "observed"]
    if len(both) < 2:
        return None
    a, b = np.array([theirs[led].xy for led in both]), np.array([ours[led].xy for led in both])
    sure = np.array([1 / (theirs[led].sigma ** 2 + ours[led].sigma ** 2) for led in both])
    if np.hypot(*(a[:, None] - a[None]).T).max() < LAY_APART_M:
        return None
    ca, cb = (np.average(v, axis=0, weights=sure) for v in (a, b))
    da, db = a - ca, b - cb
    turn = math.atan2(float((sure * (da[:, 0] * db[:, 1] - da[:, 1] * db[:, 0])).sum()), float((sure * (da * db).sum(axis=1)).sum()))
    c, s = math.cos(turn), math.sin(turn)
    off = db - da @ np.array([[c, s], [-s, c]])
    if (np.hypot(*off.T) * np.sqrt(sure)).max() > 2.5:
        return None
    return float(cb[0] - c * ca[0] + s * ca[1]), float(cb[1] - s * ca[0] - c * ca[1]), turn
