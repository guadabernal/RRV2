"""IR LEDs along a vine: where each one sits in the map, and what the vine does to the ranges behind it.

The LEDs are fixed along a tube that lies in the space, flashed by one controller; a robot that shares no clock
with it maps the space meanwhile. Afterwards (shape/analysis/vine.py) this says where every LED is:

- `Timeline`: which LEDs were on when. `Timeline.of_reading` rebuilds it from the light itself: the curves
  rrv2/sensing/beacons.py read give the emitter's clock, and the code book the rest. `Timeline.of` takes it from
  the emitter's own record in the capture instead, which a robot in the field does not have: that is for
  checking the reading, and for schemes that cannot be read from the light (one LED at a time, all alike).
- `read_sensors`, `measure_lag`, `light`: every ToF frame's ambient, timed by the PC's clock, the share of
  each frame every LED was on, each zone's rise over its dark level, and the zones lit.
- `stands`: what the light says of each LED's direction. Where the robot stands still, every zone's ambient
  over the stretch is unmixed: fitted with all the LEDs' on-times at once, none negative, so LEDs that share
  on-times are told apart and a rise of 80 kcps/SPAD is enough (a single frame needs 400). A frame in which one
  LED alone was on adds its lit zones. The sightings from one place by one sensor make one stand, however many
  frames it has: they repeat to 0.1 to 0.3 degrees, and what is wrong with them (the robot's heading) is wrong
  with all of them alike. A stand gives a bearing, how bright the LED was, and the lit zone's own range.
- `place`: all the LEDs at once, as a chain. Each LED's evidence over a lattice of places near something mapped
  is kept whole: its stands' bearings; its range from its brightness (the rise falls as the square of the
  distance: 12_14_1725, 12_14_1731_2 and 12_14_1739 give rise x d^2 of 77 to 117 kcps/SPAD m^2); the lit zone's
  own range only as "not nearer than" (through a clear skin the zone ranges to what is behind: at 38% of the
  stands of those runs it read over 1.3 times the LED's distance); and nearness to what the map holds.
  Neighbours along the vine are a known distance apart (the layout's, or about SPACING_M), which is summed
  through exactly along the chain. An LED no stand saw is placed only between two that were seen and placed; one
  beyond the first or last seen is not placed, and neither is one whose belief spreads too wide (`Place.basis`).
- `behind_chain`, `Corridor`: the chain shows where the vine is. A ToF zone asked for one target returns the
  strongest, and through a clear skin that is often the wall behind (shape/data/notes.md): a return whose ray
  crosses the chain below the tube's top and lies more than the tube's width beyond it is from behind the
  vine. `Corridor.corrected` gives the map with those returns' cells let go and the tube's strip occupied.

Needs numpy and scipy; nothing here draws.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import math

import numpy as np
from scipy import ndimage, optimize, signal, spatial

from rrv2.link.fleet import TOF
from rrv2.sensing import beacons
from rrv2.sensing.ir import BACKGROUND_MS, BROAD_ZONES, NOISE_TIMES
from rrv2.sensing.mapping import FREE, OCC, SUSPECT, UNKNOWN
from rrv2.sensing.pointcloud import DEFAULT_HZ, MIN_MM, READ_MS, WEIGHTS, capture_ms, zone_rays

LIT_RISE = 400.0            # kcps/SPAD over a zone's dark level: lit, in one frame
LOCAL_SHARE = 0.25          # ...and at least this share of the brightest zone within two of it: an LED's blob, not its glow
DARK_GAP_S = 1.5            # a frame's dark level comes from the all-dark frames this near in time
LAG_MOST_S, LAG_STEP_S = 0.3, 0.01      # the lag is looked for this far either way, this finely
LAG_WINDOW_S = 3.0          # ...in stretches this long, in each of which a zone sees one LED or none
LAG_TIE = 0.9               # a lag that fits this well against the best is as good as it
LAG_FIT = 0.8               # a stretch says what the lag is if its zone follows an LED's on-times with this correlation
MIN_FRAMES = 3              # a stand of fewer frames than this is not one
FOREVER_S = 1e7

STILL_M, STILL_RAD = 0.02, math.radians(2.0)    # a stretch: the robot within this of where it stood at its start
STRETCH_FRAMES = (15, 120)  # ...for at least this many frames, cut at this many
UNMIX_RISE, UNMIX_NOISE = 80.0, 5.0     # an LED's share of a zone's light over a stretch counts from this many kcps/SPAD, and this
UNMIX_LEFT = 15.0           # many times what the fit leaves unexplained (taken as at least this, kcps/SPAD)
UNMIX_KNOWN = 30.0          # a stretch whose LEDs' on-times are too alike to tell apart (the fit's condition number over this) says nothing
UNMIX_LEDS, UNMIX_FOLLOWS = 8, 0.5      # more LEDs than this are not fitted all at once (a book of 30 words has more LEDs than a word has
                            # bits): only those some zone follows this well, by the correlation with their on-times
SPOILT_RISE = 100.0         # a zone's range is not read from a frame its ambient is this far over its dark level in, or the frame after:
                            # an LED's light costs the zone its range (usable 99% of frames under 30 kcps/SPAD added, 86% at 100 to 300,
                            # 54% at 300 to 1000, 60% in the frame after; shape/beacons.md). A stand's range comes from the frames between
STAND_S = 45.0              # sightings this long apart are two stands, wherever from: the LED may have moved between them
STAND_M, STAND_RAD = 0.03, math.radians(4.0)    # sightings by one sensor from within this, this near in bearing, are one stand
SIGMA_AZ = math.radians(2.5)        # a stand's bearing: the robot's heading (2 to 4 degrees off, by the videos of 2026-12-14 and 15), and where on the tube the light shows
SIGMA_SPOT_M = 0.015        # ...and from how far the spot that shines is from the LED itself, which is an angle of its own from near
GLOW, GLOW_S = 10.0, 3.0    # a sighting this many times fainter than another sensor's of the same LED within this long is its glow, not its light
SIGMA_RANGE_M = 0.04        # the lit zone's own range, when it is the LED's surface
BEHIND, NEARER = 0.35, 0.03 # ...but it may be something behind the LED this readily, and something nearer than it hardly ever
BRIGHT_K = 100.0            # rise x distance^2, kcps/SPAD m^2: 104, 77 and 117 on the runs of 2026-12-14, each from the other two
SIGMA_BRIGHT = 0.35         # ...as a range, good to this in the logarithm: a factor of 1.4
BRIGHT_STANDS, BRIGHT_LEDS, BRIGHT_ARC = 8, 3, math.radians(60)    # a run sets its own constant from this many stands of this many LEDs,
                            # each seen over this wide an angle: one LED is brighter than another (12_14_1731_2's two such LEDs give 124)
SIGMA_MAP_M = 0.03          # an LED sits on something the map holds, to about this
HUBER = 2.0                 # a miss beyond this many sigma counts in proportion, not by its square
LATTICE_M = 0.015           # the places tried, this far apart
NEAR_MAP_M = 0.05           # ...within this of an occupied or suspect cell
DRIVEN_M = 0.03             # ...and not within this of where a robot's centre has been
SPACING_M, SPACING_SIGMA_M = 0.15, 0.025    # neighbours along the vine, when no layout says: about this far apart
LAYOUT_SIGMA_M = 0.015      # ...and how well a layout's spacing is taken to hold
SIGMA_FLOOR_M = 0.015       # no place is surer than this: the lattice, and the pose
SETTLED_M = 0.06            # an LED is placed when its belief spreads no more than this (one standard deviation, the long way)...
MOVED_COST, MOVED_EACH, MOVED_M, MOVED_FIT = 12.0, 2.5, 0.04, 3.0    # LEDs have moved when two places each, this far apart, fit their stands this much better than one (`since_moved`)
KEEP = 1.25                 # ...one placed before stays so up to this many times that, or it would come and go
FIT_MOST = 3.0              # ...and its stands' bearings miss its place by no more than this many SIGMA_AZ, by the middle one of them

TUBE_M = 0.12               # the tube's width and height when no layout says (the runs of 2026-12-14: 12 cm by its ranges)
DIRECT = 4                  # returns that reached a cell past no vine, this many, hold it whatever else was seen through the vine
BEHIND_M = 0.04             # a return this much farther beyond the chain than the tube is wide is from behind the vine
BAND_M = (0.02, 0.092)      # the heights a return counts as an obstacle at (rrv2/sensing/mapping.py: above the floor's bin, below a robot's top)


def wrap(a):
    return (np.asarray(a) + np.pi) % (2 * np.pi) - np.pi


# ---- the schedule ----
class Timeline:
    """Which LEDs were on when, by the PC's clock. `changes`: (time, LEDs on from then) in any order. `source`
    says where it came from: "read from the light" or "the emitter's record"."""

    def __init__(self, changes, leds=(), schemes=(), notes=(), source: str = "the emitter's record"):
        changes = sorted(((float(t), frozenset(on)) for t, on in changes), key=lambda c: c[0])
        self.leds = sorted(set(leds) | {k for _, on in changes for k in on})
        self.t = np.array([t for t, _ in changes])
        self.on = np.array([[k in on for k in self.leds] for _, on in changes], bool).reshape(len(changes), len(self.leds))
        self.schemes, self.notes, self.source = list(schemes), list(notes), source
        if len(self.t):
            self._t = np.append(self.t, self.t[-1] + FOREVER_S)
            self._lit = np.vstack([np.zeros(len(self.leds)), np.cumsum(self.on * np.diff(self._t)[:, None], axis=0)])

    @classmethod
    def of(cls, records) -> "Timeline":
        """From a capture's `emitter` records: a `state` says what is on from its own time (the moment the outputs
        changed), a `snapshot` what was on when the capture opened."""
        changes, schemes, notes, leds = [], [], [], set()
        for r in records:
            if r.get("event") != "emitter":
                continue
            action = r.get("action")
            if action in ("state", "snapshot"):
                changes.append((r["host_time"], r.get("on") or []))
            if action in ("scheme", "snapshot") and r.get("scheme"):
                schemes.append((r["host_time"], r["scheme"]))
                leds |= set(r["scheme"].get("leds") or [])
            if action not in ("state", "scheme"):
                notes.append((r["host_time"], action, {k: v for k, v in r.items() if k in ("offset_s", "rtt_ms", "running", "leds")}))
        return cls(changes, leds, schemes, notes)

    @classmethod
    def of_reading(cls, reading: beacons.Reading, t0: float, t1: float) -> "Timeline | None":
        """From the light alone: the code book laid along the emitter's clock as the curves read give it
        (beacons.clock), from the first curve read to `t1`. None if no curve was read."""
        shift_at = beacons.clock(reading)
        if shift_at is None:
            return None
        since = max(t0, min(t for t, _ in reading.shifts) - reading.patterns.period)
        changes = [c for c in reading.patterns.changes(shift_at, since, t1) if c[0] <= t1]
        return cls(changes, reading.patterns.leds, source="read from the light")

    @property
    def known_from(self) -> float:
        return float(self.t[0]) if len(self.t) else math.inf

    def fractions(self, t0, t1) -> np.ndarray:
        """(N, LEDs): the share of each stretch t0..t1 every LED was on. Before the first record nothing is known: 0."""
        t0, t1 = np.atleast_1d(np.asarray(t0, float)), np.atleast_1d(np.asarray(t1, float))
        if not len(self.t) or not self.leds:
            return np.zeros((len(t0), len(self.leds)))
        lit = np.stack([np.interp(t1, self._t, self._lit[:, j]) - np.interp(t0, self._t, self._lit[:, j])
                        for j in range(len(self.leds))], axis=1)
        return lit / np.maximum(t1 - t0, 1e-9)[:, None]

    def rises(self) -> tuple[np.ndarray, np.ndarray]:
        """(times, LEDs): every time an LED came on."""
        if len(self.t) < 2:
            return np.zeros(0), np.zeros(0, int)
        rows, cols = np.nonzero(self.on[1:] & ~self.on[:-1])
        return self.t[1:][rows], np.array(self.leds, int)[cols]

    def scheme_at(self, t: float) -> dict | None:
        """The scheme running at time `t`: the last one recorded by then (or the first, before any)."""
        earlier = [s for at, s in self.schemes if at <= t]
        return earlier[-1] if earlier else self.schemes[0][1] if self.schemes else None

    def apart(self, other: "Timeline", t0: float, t1: float) -> np.ndarray:
        """How far each of this timeline's rises between t0 and t1 is from the same LED's nearest rise in `other`, seconds."""
        mine, whose = self.rises()
        theirs, their = other.rises()
        out = []
        for led in self.leds:
            a, b = mine[(whose == led) & (mine >= t0) & (mine <= t1)], np.sort(theirs[their == led])
            if len(a) and len(b):
                i = np.clip(np.searchsorted(b, a), 1, len(b) - 1)
                out.append(np.where(np.abs(b[i] - a) < np.abs(b[i - 1] - a), b[i] - a, b[i - 1] - a))
        return np.concatenate(out) if out else np.zeros(0)


@dataclass
class Layout:
    """The vine as the capture (or a file) describes it: its LEDs in order from the base, each `id`, `channel`
    (the LED's number at the emitter), `s_m` along the vine, `side`, `height_m`, and `xy` if measured."""
    leds: list
    name: str = ""
    material: str = "fabric"
    diameter_m: float = TUBE_M
    path: np.ndarray | None = None
    note: str = ""

    @classmethod
    def of(cls, layout: dict | None, channels=()) -> "Layout":
        """`layout` as a `vine` record holds it; None: nothing is known but the LEDs' numbers, taken to run along the vine."""
        if not layout or not layout.get("leds"):
            return cls([dict(id=k, channel=k, s_m=None, side=None, height_m=None, xy=None) for k in channels], name="none")
        leds = [dict(id=d.get("id", d.get("channel")), channel=d.get("channel", d.get("id")), s_m=d.get("s_m"), side=d.get("side"),
                     height_m=d.get("height_m"), xy=d.get("xy")) for d in layout["leds"]]
        if all(d["s_m"] is not None for d in leds):
            leds.sort(key=lambda d: d["s_m"])
        path = np.array(layout["path"], float) if layout.get("path") else None
        return cls(leds, layout.get("name", ""), layout.get("material") or "fabric", float(layout.get("diameter_m") or TUBE_M),
                   path, layout.get("note", ""))

    @property
    def spaced(self) -> bool:
        return len(self.leds) > 1 and all(d["s_m"] is not None for d in self.leds)

    @property
    def spacing(self) -> list | None:
        """The distances between neighbours along the vine, when the layout gives them."""
        return [float(b["s_m"] - a["s_m"]) for a, b in zip(self.leds, self.leds[1:])] if self.spaced else None


# ---- frames ----
@dataclass
class Trail:
    """A robot's pose over the run in the frame the team shares: `ms` robot uptime, `xyh` (N, 3)."""
    ms: np.ndarray
    xyh: np.ndarray

    @classmethod
    def of(cls, mapper) -> "Trail":
        """From a replayed Mapper (made with keep_hits): every odometry pose, laid by the correction for its moment."""
        live = mapper.live
        track = np.array(live.track, float).reshape(-1, 4)
        ms, heading = track[:, 0], np.unwrap(track[:, 3])
        tx, ty, th = live.start
        x, y = math.cos(th) * track[:, 1] - math.sin(th) * track[:, 2] + tx, math.sin(th) * track[:, 1] + math.cos(th) * track[:, 2] + ty
        knots = live.corrections
        if len(knots):
            ax, ay, turn = (np.interp(ms, knots[:, 0], v) for v in (knots[:, 1], knots[:, 2], np.unwrap(knots[:, 3])))
        else:
            ax, ay, turn = live.anchor or (0.0, 0.0, 0.0)
        c, s = np.cos(turn), np.sin(turn)
        return cls(ms, np.column_stack([c * x - s * y + ax, s * x + c * y + ay, heading + th + turn]))

    def at(self, ms) -> np.ndarray:
        return np.column_stack([np.interp(ms, self.ms, self.xyh[:, j]) for j in range(3)])


@dataclass
class Grid:
    """The occupancy map the LEDs are looked for on: `states` (rows up y, columns along x) from (x0, y0)."""
    states: np.ndarray
    x0: float
    y0: float
    cell: float

    def centres(self, iy, ix):
        return self.x0 + (np.asarray(ix) + 0.5) * self.cell, self.y0 + (np.asarray(iy) + 0.5) * self.cell

    def cells(self, x, y):
        """(row, column, inside) of the cells points fall in."""
        ix, iy = np.floor((np.asarray(x) - self.x0) / self.cell).astype(int), np.floor((np.asarray(y) - self.y0) / self.cell).astype(int)
        h, w = self.states.shape
        return iy, ix, (ix >= 0) & (ix < w) & (iy >= 0) & (iy < h)

    @property
    def extent(self) -> tuple:
        h, w = self.states.shape
        return self.x0, self.x0 + w * self.cell, self.y0, self.y0 + h * self.cell


@dataclass
class Sensor:
    """One ToF sensor of one robot over the run. `light` fills in what follows `near`; `pose` comes from `posed`."""
    robot: str
    index: int
    mount: object
    hz: float
    t: np.ndarray               # (N,) PC time each frame was read out
    ms: np.ndarray              # (N,) robot uptime of the pose each frame belongs to
    amb: np.ndarray             # (N, 64) kcps/SPAD
    near: np.ndarray            # (N, 64) each zone's range, mm; nan: none usable
    p: np.ndarray = None        # (N, LEDs) the share of the frame each LED was on, and of the frame before it
    q: np.ndarray = None
    rise: np.ndarray = None     # (N, 64) over the zone's dark level
    lit: np.ndarray = None      # (N, 64)
    usable: np.ndarray = None   # (N,) the schedule is known and the light did not change all over
    scheduled: np.ndarray = None    # (N,) the dark level came from all-dark frames near in time
    pose: np.ndarray = None     # (N, 3) the robot's pose for each frame, in the shared frame

    def window(self, lag: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
        """When each frame gathered its light, PC time: the ranging period before it was read out, less the lag."""
        end = self.t - READ_MS / 1000 - lag
        return end - 1 / self.hz, end

    def rays(self) -> np.ndarray:
        """(64, 3): each zone's ray in the robot's frame: the point at depth d is the mount + d * ray."""
        return np.array([ray for ray, _ in zone_rays(self.mount, 8)])

    def eyes(self) -> np.ndarray:
        """(N, 2): where the sensor was at each frame."""
        c, s = np.cos(self.pose[:, 2]), np.sin(self.pose[:, 2])
        return np.column_stack([self.pose[:, 0] + c * self.mount.x_m - s * self.mount.y_m, self.pose[:, 1] + s * self.mount.x_m + c * self.mount.y_m])


def tof_frames(records):
    """Every 8x8 ToF frame of a capture in order, with the robot's clock made one run of milliseconds (it wraps
    at 32 bits; repeats and frames out of order are dropped) and matched to the PC's by the packet that took
    least time to arrive. Yields (robot, session, sensor, PC time read out, record)."""
    last, rows, clock = {}, [], {}
    for r in records:
        if r.get("event") != "rx" or r.get("kind") != TOF or r["data"].get("resolution") != 64:
            continue
        key, raw = (r["robot_id"], r["session_id"], r["data"]["sensor"]), int(r["data"]["esp_millis"]) & 0xffffffff
        if key in last:
            dt = (raw - last[key][0]) & 0xffffffff
            if dt == 0 or dt >= 0x80000000:
                continue
            ms = last[key][1] + dt
        else:
            ms = float(raw)
        last[key] = (raw, ms)
        clock[key[:2]] = min(clock.get(key[:2], math.inf), r["host_time"] - ms / 1000)
        rows.append((key, ms, r))
    for key, ms, r in rows:
        yield key[0], key[1], key[2], clock[key[:2]] + ms / 1000, r


def ranges(frame: dict) -> np.ndarray:
    """(64,): each zone's range in a decoded 8x8 ToF frame, mm, as the map takes it (pointcloud.py): its strongest
    usable target's; nan where there is none."""
    depth, code = np.asarray(frame["dist"], float).reshape(64, -1), np.asarray(frame["status"]).reshape(64, -1)
    usable = np.isin(code, tuple(WEIGHTS)) & (depth >= MIN_MM)
    return np.where(usable.any(axis=1), depth[np.arange(64), usable.argmax(axis=1)], np.nan)


def read_sensors(records, profiles: dict, since: float = -math.inf, until: float = math.inf) -> list[Sensor]:
    """The ToF frames of `profiles`' robots (robot ID -> Profile) read out between `since` and `until`, per
    sensor. A robot that restarted keeps the session with most frames."""
    rows = defaultdict(list)
    for robot, session, sensor, t, r in tof_frames(records):
        if robot in profiles and since <= t <= until and sensor in profiles[robot].tof_mounts:
            rows[robot, session, sensor].append((t, r["data"]))
    frames = defaultdict(int)
    for (robot, session, _), found in rows.items():
        frames[robot, session] += len(found)
    out = []
    for (robot, session, sensor), found in sorted(rows.items()):
        if frames[robot, session] < max(n for (other, _), n in frames.items() if other == robot):
            continue
        out.append(Sensor(robot, sensor, profiles[robot].tof_mounts[sensor], float(found[0][1].get("ranging_hz") or DEFAULT_HZ),
                          np.array([t for t, _ in found]), np.array([capture_ms(d) for _, d in found]),
                          np.array([d["amb"] for _, d in found], float), np.array([ranges(d) for _, d in found])))
    return out


def posed(sensors: list[Sensor], trails: dict) -> list[Sensor]:
    """The sensors of robots that have a trail, each frame given its robot's pose."""
    out = [s for s in sensors if s.robot in trails]
    for s in out:
        s.pose = trails[s.robot].at(s.ms)
    return out


def _dim_end(amb: np.ndarray, hz: float) -> np.ndarray:
    """Each zone's dark level with no schedule to go by: the dim end of the frames round it (ir.py's background)."""
    return ndimage.percentile_filter(amb, 15, size=(max(3, int(BACKGROUND_MS / 1000 * hz)) | 1, 1), mode="nearest")


def measure_lag(sensors: list[Sensor], timeline: Timeline, rise: float = LIT_RISE):
    """The one shift (seconds; positive: the ambient shows a change later than the schedule says) that makes the
    ambient agree best with the schedule. Each sensor's frames are taken LAG_WINDOW_S at a time, short enough
    that the view hardly changes. In each, the rise of every bright zone (as a share of its lit level: a frame
    the LED was on for part of shows part of it) is correlated with the share of the frame each LED was on,
    at every lag, and the zone's lag is where the best LED's correlation peaks. Two things mislead: LEDs lit
    one after another look the same a step of the sequence later, so of the peaks nearly as high as the
    highest (LAG_TIE of it) the one nearest nought is taken; and some zones show a change a frame late
    (ir.py), so a stretch's lag is its earliest zone's. The run's lag is the middle one of the stretches that
    follow the schedule well (LAG_FIT). Returns (lag, how many stretches it is the middle of), or (0.0, 0)
    when nothing lit follows the schedule. A schedule read from the light has the lag in it already."""
    lags = np.arange(-LAG_MOST_S, LAG_MOST_S + LAG_STEP_S / 2, LAG_STEP_S)
    found = []
    if not timeline.leds:
        return 0.0, 0
    for s in sensors:
        over = s.amb - _dim_end(s.amb, s.hz)
        shares = np.stack([timeline.fractions(*s.window(lag)) for lag in lags])          # (lags, N, LEDs)
        size = max(8, int(LAG_WINDOW_S * s.hz))
        for lo in range(0, len(s.t) - size + 1, size):
            part, p, earliest = over[lo:lo + size], shares[:, lo:lo + size], None
            if s.t[lo] < timeline.known_from:
                continue
            for zone in np.flatnonzero(part.max(axis=0) >= max(rise, 0.5 * part.max())):
                lit = part[:, zone]
                if not MIN_FRAMES <= (lit >= rise).sum() <= size - MIN_FRAMES:
                    continue
                lit = np.clip(lit / np.median(lit[lit >= rise]), 0, 1)
                match = ((lit - lit.mean())[None, :, None] * (p - p.mean(axis=1, keepdims=True))).mean(axis=1) / np.maximum(p.std(axis=1) * lit.std(), 1e-9)
                fit = match.max(axis=1)
                if fit.max() < LAG_FIT:
                    continue
                tops = [i for i in range(len(lags)) if fit[i] >= LAG_TIE * fit.max() and fit[i] >= fit[max(0, i - 1):i + 2].max()]
                i = min(tops, key=lambda i: abs(lags[i]))
                lag = lags[i]
                if 0 < i < len(lags) - 1 and fit[i - 1] - 2 * fit[i] + fit[i + 1] < 0:      # the top of the parabola through the peak and its neighbours
                    lag += LAG_STEP_S * 0.5 * (fit[i - 1] - fit[i + 1]) / (fit[i - 1] - 2 * fit[i] + fit[i + 1])
                earliest = lag if earliest is None else min(earliest, lag)
            if earliest is not None:
                found.append(earliest)
    return (float(np.median(found)), len(found)) if found else (0.0, 0)


def light(sensors: list[Sensor], timeline: Timeline, lag: float = 0.0, rise: float = LIT_RISE):
    """Fill in each sensor's `p`, `q`, `rise`, `lit`, `usable` and `scheduled`. With the schedule known a zone's
    dark level is its level in the frames taken with every LED off, just before and after; where there are none
    near, the dim end of its last seconds.

    A zone can show a change a frame after its neighbours (ir.py), so a frame is all-dark only if every LED was
    off through it and the frame before it."""
    for s in sensors:
        start, end = s.window(lag)
        s.p, s.q = timeline.fractions(start, end), timeline.fractions(start - 1 / s.hz, start)
        known = start - 1 / s.hz >= timeline.known_from
        dark = known & (np.maximum(s.p, s.q).max(axis=1, initial=0.0) == 0)
        level = _dim_end(s.amb, s.hz)
        index = np.flatnonzero(dark)
        s.scheduled = np.zeros(len(s.t), bool)
        if len(index):
            frames = np.arange(len(s.t))        # the all-dark frame before each frame and the one after it, not itself
            before = np.clip(np.searchsorted(index, frames) - 1, 0, len(index) - 1)
            after = np.clip(np.searchsorted(index, frames, side="right"), 0, len(index) - 1)
            ok = np.stack([(np.abs(s.t[index[side]] - s.t) <= DARK_GAP_S) & (index[side] != frames) for side in (before, after)])
            s.scheduled = ok.any(axis=0)
            both = (ok[0, :, None] * s.amb[index[before]] + ok[1, :, None] * s.amb[index[after]]) / np.maximum(ok.sum(axis=0), 1)[:, None]
            level = np.where(s.scheduled[:, None], both, level)
        s.rise = s.amb - level
        quiet = s.rise[dark] if dark.sum() >= 10 else s.rise
        noise = np.maximum(1.0, 1.4826 * np.median(np.abs(quiet - np.median(quiet, axis=0)), axis=0))
        grid = s.rise.reshape(-1, 8, 8)
        s.lit = ((grid >= np.maximum(rise, NOISE_TIMES * noise).reshape(8, 8))
                 & (grid >= LOCAL_SHARE * ndimage.maximum_filter(grid, size=(1, 5, 5), mode="nearest"))).reshape(-1, 64)
        s.usable = known & (s.lit.sum(axis=1) <= BROAD_ZONES)


def said(timeline: Timeline, curve: dict, hz: float, lag: float = 0.0) -> tuple:
    """(LED, correlation): whose on-times in `timeline` a light curve (beacons.py) follows best; (None, 0.0) if none can be told."""
    end = np.asarray(curve["t"], float) - READ_MS / 1000 - lag
    seen = np.isfinite(curve["y"])
    if seen.sum() < 6 or not timeline.leds:
        return None, 0.0
    y = beacons.soften(np.asarray(curve["y"], float), hz)[seen]
    p = timeline.fractions(end[seen] - 1 / hz, end[seen])
    y, p = y - y.mean(), p - p.mean(axis=0)
    rho = (p * y[:, None]).mean(axis=0) / np.maximum(p.std(axis=0) * y.std(), 1e-9)
    j = int(np.argmax(rho))
    return (timeline.leds[j], float(rho[j])) if rho[j] > 0 else (None, 0.0)


# ---- what the light says of each LED's direction ----
@dataclass
class Stand:
    """One LED seen by one sensor from one place: a bearing, however many frames went into it."""
    led: int
    robot: str
    sensor: int
    eye: np.ndarray             # (2,) where the sensor was
    az: float                   # the LED's bearing in the map, radians
    el: float                   # ...and how far above the sensor's level it shows
    rise: float                 # kcps/SPAD with the LED on for a whole frame
    range_m: float              # the lit zone's own range along the floor, from frames it was dark in; nan: none
    frames: int
    edge: float                 # the share of its sightings at the side of the view: half as sure
    t: float


def _blob(image: np.ndarray, az: np.ndarray, el: np.ndarray, least: float) -> dict | None:
    """The centroid of the light round the brightest zone of an 8x8 picture (64), None if that is under `least`:
    `az` its bearing off the sensor's axis, `el`, `rise`, `zone`, and whether it touches the side of the view."""
    top = int(np.argmax(image))
    if image[top] < least:
        return None
    rows, cols = np.divmod(np.arange(64), 8)
    w = image * ((np.abs(rows - rows[top]) <= 1) & (np.abs(cols - cols[top]) <= 1) & (image >= LOCAL_SHARE * image[top]))
    return dict(az=math.atan(float((w * np.tan(az)).sum() / w.sum())), el=float((w * el).sum() / w.sum()), rise=float(image[top]),
                zone=top, edge=bool(rows[top] in (0, 7)))


def _stretches(s: Sensor, lo: int = 0, n: int | None = None) -> list[tuple]:
    """Runs of a sensor's frames, from `lo` to `n`, with the robot standing as it stood at their start."""
    out, n = [], len(s.t) if n is None else n
    while lo < n:
        hi = lo + 1
        while (hi < n and hi - lo < STRETCH_FRAMES[1] and abs(s.pose[hi, 0] - s.pose[lo, 0]) <= STILL_M and abs(s.pose[hi, 1] - s.pose[lo, 1]) <= STILL_M
               and abs(s.pose[hi, 2] - s.pose[lo, 2]) <= STILL_RAD and s.t[hi] - s.t[hi - 1] < 0.35):
            hi += 1
        if hi - lo >= STRETCH_FRAMES[0]:
            out.append((lo, hi))
        lo = hi
    return out


def _unmix(p: np.ndarray, amb: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """A stretch's light shared among the LEDs: `p` (N, LEDs) the share of each frame every LED was on, `amb`
    (N, 64). Each zone's ambient is fitted with the on-times of all the LEDs that flashed, and a constant, none
    negative. Returns (each LED's part of each zone's light with the LED on, kcps/SPAD (64, LEDs); how well that
    is known (64, LEDs): what the fit leaves, times how far the LED's on-times stand out from the others').
    Nothing if the LEDs' on-times over the stretch cannot be told apart."""
    part, unsure = np.zeros((64, p.shape[1])), np.full((64, p.shape[1]), np.inf)
    flashed = np.flatnonzero((p.max(axis=0) > 0.5) & (p.std(axis=0) > 0.05))
    zones = np.flatnonzero(np.ptp(amb, axis=0) >= UNMIX_RISE)
    told = lambda leds: len(leds) < len(p) and np.linalg.cond(np.column_stack([p[:, leds], np.ones(len(p))])) <= UNMIX_KNOWN      # noqa: E731
    if len(flashed) > UNMIX_LEDS and len(zones):
        y, q = amb[:, zones] - amb[:, zones].mean(axis=0), p[:, flashed] - p[:, flashed].mean(axis=0)
        follows = (q.T @ y) / len(p) / np.maximum(q.std(axis=0)[:, None] * y.std(axis=0)[None, :], 1e-9)
        flashed = flashed[follows.max(axis=1) >= UNMIX_FOLLOWS]
    if not len(flashed) or not len(zones) or not told(flashed):
        return part, unsure
    x = np.column_stack([p[:, flashed], np.ones(len(p))])
    spread = np.sqrt(np.diag(np.linalg.inv(x.T @ x)))[:-1]
    for zone in zones:
        c, miss = optimize.nnls(x, amb[:, zone])
        part[zone, flashed], unsure[zone, flashed] = c[:-1], miss / math.sqrt(max(1, len(p) - x.shape[1])) * spread
    return part, unsure


def sightings(s: Sensor, timeline: Timeline, lo: int = 0, hi: int | None = None) -> list[dict]:
    """Every sighting of an LED by one sensor in its frames `lo` to `hi`: from each stretch it stood through,
    unmixed; and from each frame one LED alone was on in."""
    first, last = lo, len(s.t) if hi is None else hi
    az, el = beacons.zone_angles(s.mount)
    yaw = math.radians(s.mount.yaw_deg)
    az, flat = az - yaw, np.hypot(*s.rays()[:, :2].T)
    eye, out = s.eyes(), []

    clean = s.rise < SPOILT_RISE
    clean[1:] &= clean[:-1].copy()

    def ranged(frames, zone):
        r = s.near[frames, zone][clean[frames, zone]]
        return float(np.nanmedian(r)) / 1000 * float(flat[zone]) if np.isfinite(r).any() else math.nan

    for lo, hi in _stretches(s, first, last):
        if s.t[lo] - 0.2 < timeline.known_from:
            continue
        part, unsure = _unmix(s.p[lo:hi], s.amb[lo:hi])
        for j in np.flatnonzero(part.max(axis=0) > 0):
            b = _blob(np.where(part[:, j] >= UNMIX_NOISE * np.maximum(unsure[:, j], UNMIX_LEFT), part[:, j], 0.0), az, el, UNMIX_RISE)
            if b is not None:
                heading = float(s.pose[lo:hi, 2].mean())
                out.append(dict(led=timeline.leds[j], robot=s.robot, sensor=s.index, t=float(s.t[(lo + hi) // 2]), ms=float(s.ms[(lo + hi) // 2]), eye=eye[lo:hi].mean(axis=0), az=heading + yaw + b["az"], el=b["el"],
                                rise=b["rise"], range_m=ranged(slice(lo, hi), b["zone"]), frames=hi - lo, edge=b["edge"]))
    for j, led in enumerate(timeline.leds):
        others = np.delete(np.maximum(s.p, s.q), j, axis=1).max(axis=1, initial=0.0)
        alone = (s.p[:, j] >= 0.5) & (others <= 0.0) & s.usable & s.lit.any(axis=1)
        for f in first + np.flatnonzero(alone[first:last]):
            b = _blob(np.where(s.lit[f], np.clip(s.rise[f], 0, None), 0.0), az, el, LIT_RISE)
            if b is not None:
                out.append(dict(led=led, robot=s.robot, sensor=s.index, t=float(s.t[f]), ms=float(s.ms[f]), eye=eye[f], az=float(s.pose[f, 2]) + yaw + b["az"], el=b["el"], rise=b["rise"],
                                range_m=ranged(slice(max(0, f - 3), f + 4), b["zone"]), frames=1, edge=b["edge"]))
    return out


def _direct(found: list[dict]) -> list[dict]:
    """The sightings without the stray ones: an LED close to one sensor of a robot lights the rim of the next one's view
    too, GLOW times fainter or more, and the rim is not where the LED is (14 of the 18 sightings over 12 degrees off on
    four runs were of an LED under 20 cm away, most of them this)."""
    best = defaultdict(list)
    for o in found:
        best[o["led"], o["robot"]].append((o["t"], o["rise"]))
    best = {key: np.array(sorted(v)).T for key, v in best.items()}
    out = []
    for o in found:
        t, rise = best[o["led"], o["robot"]]
        a, b = np.searchsorted(t, (o["t"] - GLOW_S, o["t"] + GLOW_S))
        if o["rise"] * GLOW >= rise[a:b].max():
            out.append(o)
    return out


def stands(found: list[dict]) -> dict:
    """LED -> its stands (`Stand`), from what `sightings` found. Sightings by one sensor from within STAND_M and
    STAND_RAD of each other, and none STAND_S after the one before it, are one stand: the middle of their bearings, and of their ranges when a third of them have one."""
    groups, out = defaultdict(list), defaultdict(list)
    for o in sorted(_direct(found), key=lambda o: o["t"]):
        near = groups[o["led"], o["robot"], o["sensor"]]
        for g in near:
            if o["t"] - g[-1]["t"] <= STAND_S and math.hypot(*(g[0]["eye"] - o["eye"])) <= STAND_M and abs(wrap(g[0]["az"] - o["az"])) <= STAND_RAD:
                g.append(o)
                break
        else:
            near.append([o])
    for (led, robot, sensor), near in sorted(groups.items()):
        for g in near:
            frames = sum(o["frames"] for o in g)
            if frames < MIN_FRAMES:
                continue
            ranges = [o["range_m"] for o in g if math.isfinite(o["range_m"])]
            out[led].append(Stand(led, robot, sensor, np.mean([o["eye"] for o in g], axis=0),
                                  g[0]["az"] + float(np.median([wrap(o["az"] - g[0]["az"]) for o in g])), float(np.median([o["el"] for o in g])),
                                  float(np.median([o["rise"] for o in g])), float(np.median(ranges)) if len(ranges) >= max(1, len(g) // 3) else math.nan,
                                  frames, float(np.mean([o["edge"] for o in g])), float(np.median([o["t"] for o in g]))))
    return dict(out)


# ---- where each LED is ----
@dataclass
class Place:
    """Where an LED is, and what that rests on (`basis`):
    observed   stands saw it, and they leave one place for it
    derived    no stand saw it, but stands saw an LED either side of it along the vine, both placed, and what
               lies between them leaves one place for it
    unsettled  neither: what is known leaves it anywhere over more than SETTLED_M, and it is not to be taken as placed"""
    led: int
    xy: np.ndarray
    cov: np.ndarray             # (2, 2) m2
    seen: bool
    stands: int
    frames: int
    arc_deg: float              # the widest angle between two of its stands' bearings
    fit: float                  # how far its stands' bearings miss its place, RMS, in SIGMA_AZ: about 1 when they agree
    rise: float                 # its middle rise over its stands, kcps/SPAD
    basis: str = "unsettled"

    @property
    def sigma(self) -> float:
        return float(math.sqrt(np.linalg.eigvalsh(self.cov).max()))


def _huber(e):
    e = np.abs(e)
    return np.where(e <= HUBER, e * e, HUBER * (2 * e - HUBER))


def _evidence(seen: list, points: np.ndarray, to_map: np.ndarray, bright: float) -> np.ndarray:
    """What an LED's stands, and the map, say against each of `points` (M, 2) being its place: twice the negative logarithm."""
    cost = np.minimum((to_map / SIGMA_MAP_M) ** 2, 9.0)
    for v in seen:
        dx, dy = points[:, 0] - v.eye[0], points[:, 1] - v.eye[1]
        r = np.hypot(dx, dy)
        cost = cost + _huber(wrap(np.arctan2(dy, dx) - v.az) / (np.hypot(SIGMA_AZ, SIGMA_SPOT_M / np.maximum(r, 0.02)) * (2.0 if v.edge > 0.5 else 1.0)))
        cost = cost + _huber(np.log(np.maximum(r, 1e-3) / math.sqrt(bright / v.rise)) / SIGMA_BRIGHT)
        if math.isfinite(v.range_m):
            cost = cost - 2 * np.log(np.exp(-0.5 * ((r - v.range_m) / SIGMA_RANGE_M) ** 2) + np.where(r < v.range_m, BEHIND, NEARER))
    return cost


def lattice(grid: Grid, trails: dict) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The places an LED may be: LATTICE_M apart, within NEAR_MAP_M of an occupied or suspect cell and not where a
    robot has driven. Returns (points (M, 2), each one's distance from such a cell, its row and column in the
    lattice (M, 2)); none on an empty map."""
    rows, cols = np.nonzero(np.isin(grid.states, (OCC, SUSPECT)))
    if not len(rows):
        return np.zeros((0, 2)), np.zeros(0), np.zeros((0, 2), int)
    pad = math.ceil(NEAR_MAP_M / grid.cell) + 1
    r0, c0 = max(0, rows.min() - pad), max(0, cols.min() - pad)
    part = grid.states[r0:rows.max() + pad + 1, c0:cols.max() + pad + 1]
    near = Grid(part, grid.x0 + c0 * grid.cell, grid.y0 + r0 * grid.cell, grid.cell)
    far = ndimage.distance_transform_edt(~np.isin(part, (OCC, SUSPECT))) * grid.cell
    x0, x1, y0, y1 = near.extent
    xs, ys = np.arange(x0 + LATTICE_M / 2, x1, LATTICE_M), np.arange(y0 + LATTICE_M / 2, y1, LATTICE_M)
    to_map = ndimage.map_coordinates(far, np.meshgrid((ys - y0) / grid.cell - 0.5, (xs - x0) / grid.cell - 0.5, indexing="ij"), order=1, mode="nearest")
    at = np.argwhere(to_map <= NEAR_MAP_M)
    points = np.column_stack([xs[at[:, 1]], ys[at[:, 0]]])
    driven = np.concatenate([t.xyh[::10, :2] for t in trails.values()]) if trails else np.zeros((0, 2))
    if len(driven):
        keep = spatial.cKDTree(driven).query(points, distance_upper_bound=DRIVEN_M)[0] > DRIVEN_M
        at, points = at[keep], points[keep]
    return points, to_map[at[:, 0], at[:, 1]], at


def _chain(costs: list, at: np.ndarray, spacing: list, sigma: float) -> list:
    """Each LED's share of belief over the lattice, given every LED's own evidence (`costs`, in the chain's order)
    and the distances between neighbours: summed through exactly, forward and back along the chain. What a place
    for one LED says of its neighbour's is a ring round it, so each step is a convolution of the lattice (`at`:
    the points' rows and columns)."""
    own = [np.exp(-0.5 * (c - c.min())) for c in costs]
    if len(own) == 1:
        return [own[0] / own[0].sum()]
    at = at - at.min(axis=0)
    shape = at.max(axis=0) + 1

    def ring(s):
        half = math.ceil((s + 4.3 * sigma) / LATTICE_M)
        far = LATTICE_M * np.hypot(*np.mgrid[-half:half + 1, -half:half + 1])
        w = np.exp(-0.5 * ((far - s) / sigma) ** 2)
        return np.where(w > 1e-4, w, 0.0)

    def passed(belief, kernel):
        plane = np.zeros(shape)
        plane[at[:, 0], at[:, 1]] = belief
        return np.maximum(signal.oaconvolve(plane, kernel, mode="same")[at[:, 0], at[:, 1]], 0.0)

    links = [ring(s) for s in spacing]
    ahead, back = [own[0] / own[0].sum()], [None] * len(own)
    for k in range(1, len(own)):
        m = own[k] * passed(ahead[-1], links[k - 1])
        ahead.append(m / max(m.sum(), 1e-300))
    back[-1] = np.ones(len(at))
    for k in range(len(own) - 2, -1, -1):
        m = passed(own[k + 1] * back[k + 1], links[k])
        back[k] = m / max(m.sum(), 1e-300)
    out = []
    for a, b in zip(ahead, back):
        m = a * b
        out.append(m / max(m.sum(), 1e-300))
    return out


def since_moved(seen: dict, order: list, points: np.ndarray, to_map: np.ndarray, bright: float) -> tuple[dict, dict]:
    """(`seen` with the stands of an LED from before it last moved left out, LED -> when it moved). Everted skin stays
    where it is, but a vine that steers carries its outer part aside: from some LED on, every LED to the tip moves at
    once. It has when, with the stands of those LEDs from before some moment and from after it placed apart, each LED
    by itself, they fit better than placed together, by MOVED_COST in all (twice the logarithm), less MOVED_EACH for
    every LED given two places. What says so must be two LEDs, or one seen from two places or more both before and
    after; and each part must fit, to MOVED_FIT a stand and two over: one stand that disagrees with the rest is a bad stand, not a move."""
    out, when = {led: sorted(stood, key=lambda v: v.t) for led, stood in seen.items()}, {}
    flat = np.minimum((to_map / SIGMA_MAP_M) ** 2, 9.0)
    cost = {led: np.array([_evidence([v], points, to_map, bright) - flat for v in stood]) for led, stood in out.items()}
    while True:
        times = sorted(v.t for stood in out.values() for v in stood)
        best = (MOVED_COST, None, None)
        for at in (np.array(times[:-1]) + np.array(times[1:])) / 2 if len(times) > 1 else ():
            gain, told, stood_for = 0.0, 0, []
            for led in reversed(order):
                if not out.get(led):
                    continue
                n = sum(v.t < at for v in out[led])
                if 0 < n < len(out[led]):
                    before, after = cost[led][:n].sum(axis=0), cost[led][n:].sum(axis=0)
                    here = float((before + after).min() - before.min() - after.min())
                    fits = before.min() <= MOVED_FIT * (n + 2) and after.min() <= MOVED_FIT * (len(out[led]) - n + 2)
                    apart = math.dist(points[before.argmin()], points[after.argmin()]) >= MOVED_M
                    gain += here - MOVED_EACH
                    told += (2 if min(n, len(out[led]) - n) > 1 else 1) if here > 2 * MOVED_EACH and fits and apart else 0
                    if not fits:
                        break
                stood_for.append(led)
                if told > 1 and gain > best[0]:
                    best = (gain, at, list(stood_for))
        if best[1] is None:
            return out, when
        for led in best[2]:
            n = sum(v.t < best[1] for v in out[led])
            if n < len(out[led]):           # one not seen since keeps what was seen of it before: better than nothing
                if n:
                    when[led] = best[1]
                out[led], cost[led] = out[led][n:], cost[led][n:]


def place(seen: dict, order: list, grid: Grid, trails: dict, spacing: list | None = None, bright: float | None = None, was: frozenset = frozenset()) -> tuple[dict, dict]:
    """The places of the LEDs from the first one seen to the last, along the vine: of one beyond them nothing is
    known, and none is given. `seen`: LED -> its stands; `order`: the LEDs as they lie along the vine; `spacing`:
    the distances between neighbours (None: about SPACING_M each). Returns (LED -> Place, what it rests on:
    `bright` the brightness constant used, `refit` whether the run set it, `spacing`, `points`, and `moved`, the LEDs
    that have moved and when, placed by what was seen of them since: `since_moved`). With `bright`
    None the constant is BRIGHT_K, and the run sets its own from the LEDs its bearings alone place well
    (BRIGHT_LEDS of them seen over BRIGHT_ARC, by BRIGHT_STANDS stands in all), then places them again with it.
    `was`: the LEDs placed the last time, which stay placed up to SETTLED_M times KEEP."""
    gaps = [float(v) for v in spacing] if spacing else [SPACING_M] * (len(order) - 1)
    sigma = LAYOUT_SIGMA_M if spacing else SPACING_SIGMA_M
    rests = dict(bright=bright or BRIGHT_K, refit=False, spacing=gaps, spacing_sigma=sigma, points=0, moved={})
    held = [i for i, led in enumerate(order) if seen.get(led)]
    if not held:
        return {}, rests
    order, between = order[held[0]:held[-1] + 1], gaps[held[0]:held[-1]]
    points, to_map, at = lattice(grid, trails)
    if not len(points):
        return {}, rests
    seen, rests["moved"] = since_moved(seen, order, points, to_map, rests["bright"])
    arcs = {led: max((abs(float(wrap(a.az - b.az))) for a in seen.get(led, []) for b in seen.get(led, [])), default=0.0) for led in order}

    def solve(k):
        beliefs = _chain([_evidence(seen.get(led, []), points, to_map, k) for led in order], at, between, sigma)
        out = {}
        for led, p in zip(order, beliefs):
            mean = (p[:, None] * points).sum(axis=0)
            d = points - mean
            cov = (p[:, None, None] * d[:, :, None] * d[:, None, :]).sum(axis=0) + np.eye(2) * SIGMA_FLOOR_M ** 2
            mine = seen.get(led, [])
            miss = [float(wrap(math.atan2(mean[1] - v.eye[1], mean[0] - v.eye[0]) - v.az)) / math.hypot(SIGMA_AZ, SIGMA_SPOT_M / max(0.02, math.dist(mean, v.eye))) for v in mine]
            out[led] = Place(led, mean, cov, bool(mine), len(mine), sum(v.frames for v in mine), math.degrees(arcs[led]),
                             float(np.sqrt(np.mean(np.square(miss)))) if miss else math.nan, float(np.median([v.rise for v in mine])) if mine else math.nan)
            if p.sum() > 0.5 and out[led].sigma <= SETTLED_M * (KEEP if led in was else 1.0) and (not mine or 1.48 * float(np.median(np.abs(miss))) <= FIT_MOST):
                out[led].basis = "observed" if mine else "derived"
        for i, led in enumerate(order):             # between two LEDs seen, and only as good as they are
            if out[led].basis == "derived":
                ends = [next(out[k] for k in side if out[k].seen) for side in (reversed(order[:i]), order[i + 1:])]
                if any(end.basis != "observed" for end in ends):
                    out[led].basis = "unsettled"
        return out

    places = solve(rests["bright"])
    if bright is None:
        wide = [led for led in order if arcs[led] >= BRIGHT_ARC]
        own = [v.rise * float(np.sum((places[led].xy - v.eye) ** 2)) for led in wide for v in seen[led]]
        if len(own) >= BRIGHT_STANDS and len(wide) >= BRIGHT_LEDS:
            rests.update(bright=float(np.median(own)), refit=True)
            places = solve(rests["bright"])
    rests["points"] = len(points)
    return places, rests


def chains(places: dict, order: list) -> list[np.ndarray]:
    """The vine as far as it is known: the stretches of neighbouring LEDs that are all placed, each a line (N, 2) of two or more."""
    out, run = [], []
    for led in [*order, None]:
        p = places.get(led)
        if p is not None and p.basis != "unsettled":
            run.append(p.xy)
            continue
        if len(run) > 1:
            out.append(np.array(run))
        run = []
    return out


# ---- the vine and the ranges behind it ----
def _off_line(points: np.ndarray, line: np.ndarray) -> np.ndarray:
    """How far each point (M, 2) is from a line of straight pieces."""
    best = np.full(len(points), np.inf)
    for a, b in zip(line, line[1:]):
        e = b - a
        u = np.clip(((points - a) @ e) / (e @ e), 0, 1)
        best = np.minimum(best, np.hypot(*(points - (a + u[:, None] * e)).T))
    return best


def _crossing(start: np.ndarray, end: np.ndarray, line: np.ndarray) -> np.ndarray:
    """For each straight run start -> end (M, 2): how far along it (0 to 1) it first crosses `line`; nan if it does not."""
    first = np.full(len(start), np.nan)
    d = end - start
    for a, b in zip(line, line[1:]):
        e = b - a
        det = d[:, 0] * -e[1] + e[0] * d[:, 1]
        with np.errstate(divide="ignore", invalid="ignore"):
            s = ((a[0] - start[:, 0]) * -e[1] + e[0] * (a[1] - start[:, 1])) / det
            u = (d[:, 0] * (a[1] - start[:, 1]) - d[:, 1] * (a[0] - start[:, 0])) / det
        ok = (np.abs(det) > 1e-12) & (s > 0) & (s <= 1) & (u >= 0) & (u <= 1)
        first = np.where(ok & ~(s >= first), s, first)
    return first


def returns(s: Sensor) -> tuple:
    """A sensor's returns in the map: (where each was taken from (N, 3), where each lies (N, 64, 3); nan with no range)."""
    rays, c, sn = s.rays(), np.cos(s.pose[:, 2]), np.sin(s.pose[:, 2])
    eye = np.column_stack([s.eyes(), np.full(len(s.t), s.mount.z_m)])
    way = np.stack([c[:, None] * rays[None, :, 0] - sn[:, None] * rays[None, :, 1], sn[:, None] * rays[None, :, 0] + c[:, None] * rays[None, :, 1],
                    np.broadcast_to(rays[None, :, 2], (len(s.t), 64))], axis=2)
    return eye, eye[:, None, :] + (s.near / 1000)[:, :, None] * way


def behind_chain(s: Sensor, chain: np.ndarray, tube_m: float = TUBE_M, found: tuple | None = None) -> np.ndarray:
    """(N, 64): a sensor's returns from behind the vine. The vine lies along `chain` (neighbouring LEDs' places in
    their order, and nothing past the last of them). A return is from behind it when its ray crosses the chain
    lower than the tube's top and it lies more than the tube's width and BEHIND_M beyond the chain. `found`: the
    sensor's `returns`, if worked out already."""
    line = np.asarray(chain, float)
    eye, hit = found or returns(s)
    flat = hit[:, :, :2].reshape(-1, 2)
    have = np.flatnonzero(np.isfinite(flat[:, 0]))
    along, beyond = np.full(len(flat), np.nan), np.zeros(len(flat))
    along[have] = _crossing(np.repeat(eye[:, :2], 64, axis=0)[have], flat[have], line)
    across = have[np.isfinite(along[have])]
    beyond[across] = _off_line(flat[across], line)
    height = eye[:, None, 2] + along.reshape(-1, 64) * (hit[:, :, 2] - eye[:, None, 2])
    with np.errstate(invalid="ignore"):
        return (height > 0) & (height < tube_m) & (beyond.reshape(-1, 64) > tube_m + BEHIND_M)


def strip(grid: Grid, chain: np.ndarray, eyes: np.ndarray, tube_m: float = TUBE_M) -> np.ndarray:
    """The cells the tube covers: from the chain `tube_m` to the side away from `eyes` (K, 2), the places its LEDs
    were seen from: an LED is on the side of the tube it is seen from."""
    line = np.asarray(chain, float)
    ends = line[-1] - line[0]
    away = np.array([-ends[1], ends[0]]) / max(np.linalg.norm(ends), 1e-9)
    if len(eyes) and np.median((np.asarray(eyes) - line.mean(axis=0)) @ away) > 0:
        away = -away
    h, w = grid.states.shape
    out, pad = np.zeros((h, w), bool), tube_m + grid.cell
    iy, ix, _ = grid.cells(np.array([line[:, 0].min() - pad, line[:, 0].max() + pad]), np.array([line[:, 1].min() - pad, line[:, 1].max() + pad]))
    rows, cols = np.mgrid[max(0, iy[0]):min(h, iy[1] + 1), max(0, ix[0]):min(w, ix[1] + 1)]
    points = np.column_stack([v.ravel() for v in grid.centres(rows, cols)])
    if len(points):
        side = (points - line[np.argmin(np.hypot(points[:, None, 0] - line[None, :, 0], points[:, None, 1] - line[None, :, 1]), axis=1)]) @ away
        out[rows, cols] = ((_off_line(points, line) <= tube_m) & (side >= -grid.cell)).reshape(rows.shape)
    return out


class Corridor:
    """Which cells hold only what was seen from behind the vine. `add` counts a sensor's returns in the obstacle
    band, cell by cell, and how many of them came from behind one of the `chains`; `corrected` gives the map."""

    def __init__(self, grid: Grid, chains: list, tube_m: float = TUBE_M):
        self.chains, self.tube_m, self.flagged_returns = chains, tube_m, 0
        self.every, self.flagged = np.zeros(grid.states.shape), np.zeros(grid.states.shape)

    def add(self, grid: Grid, s: Sensor) -> np.ndarray:
        """Returns the flags, (N, 64)."""
        found, behind = returns(s), np.zeros(s.near.shape, bool)
        for chain in self.chains:
            behind |= behind_chain(s, chain, self.tube_m, found)
        hit = found[1]
        with np.errstate(invalid="ignore"):
            inside = np.isfinite(hit[:, :, 0]) & (hit[:, :, 2] > BAND_M[0]) & (hit[:, :, 2] < BAND_M[1])
        iy, ix, ok = grid.cells(hit[:, :, 0][inside], hit[:, :, 1][inside])
        np.add.at(self.every, (iy[ok], ix[ok]), 1)
        np.add.at(self.flagged, (iy[ok], ix[ok]), behind[inside][ok])
        self.flagged_returns += int(behind.sum())
        return behind

    def corrected(self, grid: Grid, tube: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """(states, let go): the map with the cells of `tube` (`strip`) occupied, and the occupied or suspect cells
        that were reached mostly through the vine, and otherwise fewer than DIRECT times, let go to unknown: nothing else holds them."""
        states = grid.states.copy()
        let_go = np.isin(states, (OCC, SUSPECT)) & (self.flagged > 0) & (2 * self.flagged >= self.every) & (self.every - self.flagged < DIRECT) & ~tube
        states[let_go] = UNKNOWN
        states[tube] = OCC
        return states, let_go


def census(states: np.ndarray) -> dict:
    """How many cells are in each state."""
    return {name: int((states == code).sum()) for name, code in (("occupied", OCC), ("suspect", SUSPECT), ("free", FREE), ("unknown", UNKNOWN))}
