"""IR LEDs flashed on a logged schedule: which LED each lit ToF zone is, and where every LED sits in the map.

The emitters of the vine experiment are LEDs fixed along a tube that lies in the space, switched fully on and
off by an Arduino the PC drives, and the PC logs every change into the capture (`emitter` records). A robot
maps the space meanwhile. Afterwards (shape/analysis/vine.py) this says, for each LED, where it is:

- `Timeline`: when each LED was on, from the capture, and the share of any stretch of time it was on.
- `read_sensors`, `measure_lag`, `light`: every ToF frame's ambient, timed by the PC's clock (a robot's clock is
  matched to it by the packet that took least time to arrive; one lag for the run, the shift that makes the
  ambient agree best with the schedule, takes up what is left), each zone's rise over its dark level, and the
  zones lit. With the schedule known a zone's dark level is its level in the frames taken with every LED off,
  just before and after; where there are none near (LEDs on all the time), the dim end of its last seconds.
- `locate`: schedule-matched back-projection. Each frame is laid on the map at the robot's pose for it, and
  every map cell its sensor could see (inside its 45 degrees, not behind an occupied cell) is given evidence
  for each LED: the LED on and the cell's direction lit counts for it, the LED on and that direction dark
  counts strongly against, lit with the LED off counts mildly against (another LED may be that way: the more
  often it is lit with the LED off, the less "lit with the LED on" counts). Only the bearing is used: an 8x8
  frame is taken as 8 directions across. A lit zone's own range, when it has one, adds to the cell it ranges
  to (the LED is on the thing the zone sees) and takes most of the evidence from the cells behind it (the map
  may not hold that thing: a 5 cm tube is mapped only from near). Cells on or beside an obstacle, or ranged to
  this way, are preferred to cells in open space, and no LED is where a robot has driven. The best cell is
  the LED's place, the spread of the evidence round it its uncertainty. LEDs that blink in unison share one
  map of evidence with several peaks, taken one at a time: each explains the lit directions that cross it.
  A place's light goes to one LED: LEDs that send codes share much of their schedules, so an LED keeps a
  peak only if its schedule matches what was seen there better than any other LED's, and the frames that
  tell it from each other LED are mostly for it; else it was not seen.
- `fit_chain`: the LEDs sit on one smooth tube, a known distance apart along it. One chain is fitted through
  the estimates (each weighed by its uncertainty), with the neighbours the right distance apart, bending
  little, and lying on occupied cells; an LED that was never seen gets its place from the chain.
  `assign_in_order` names the peaks of LEDs that blink in unison by their order along the chain.
- `read_codes`, `blind_check`: for LEDs that send codes, the code read from a lit zone with no use of the
  schedule's timing (rrv2/sensing/ir.py `read_frames`, for any codes and bit time), against the schedule.
- `detect`, `pulse_table`: what freezing for IR would have seen (ir.py `PulseDetector`), each pulse marked
  as in step with an LED coming on or not: the ones that are not are the robot's own ToF light off something
  close, or an LED coming into view.

A dark direction says the LED is not there only if the LED could be seen from there. An LED on a tube shines
to one side, so darkness counts fully from the directions the cell was also seen lit from, and little from
the others; and less with range, as a far LED is faint. Needs numpy and scipy; nothing here draws.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from itertools import combinations
import math

import numpy as np
from scipy import ndimage, optimize, sparse

from rrv2.link.fleet import IMU, TOF
from rrv2.sensing.ir import BACKGROUND_MS, BROAD_ZONES, FRAMES, BIT_S, MIN_RISE, NOISE_TIMES, PulseDetector
from rrv2.sensing.mapping import OCC, SUSPECT
from rrv2.sensing.pointcloud import DEFAULT_HZ, FOV_DEG, MIN_MM, READ_MS, WEIGHTS, capture_ms, zone_rays

LIT_RISE = 400.0            # kcps/SPAD over a zone's dark level: lit. Lower than freezing for IR asks (ir.py MIN_RISE): a rise
                            # that is not an LED does not follow the schedule, and is outvoted
LOCAL_SHARE = 0.25          # ...and at least this share of the brightest zone within two of it: an LED's blob, not its glow
DARK_GAP_S = 1.5            # a frame's dark level comes from the all-dark frames this near in time
LAG_MOST_S, LAG_STEP_S = 0.3, 0.01      # the lag is looked for this far either way, this finely
LAG_WINDOW_S = 3.0          # ...in stretches this long, in each of which a zone sees one LED or none
LAG_TIE = 0.9               # a lag that fits this well against the best is as good as it
LAG_FIT = 0.8               # a stretch says what the lag is if its zone follows an LED's on-times with this correlation
LATE_S = 0.05               # slack on "in step": a pulse is timed to a frame, no better
TURNING_RADS = 0.1          # gyro above this: the robot was turning
TOWARD_DEG, TOWARD_M = 9.0, 0.04    # a pulse's zone looks at an LED if the LED's place is within this of the zone's direction
                            # (a zone and a half), or this far to its side: up close a place good to 2 cm is many degrees off

MAX_RANGE_M = 1.5           # a cell farther from the sensor than this gets no evidence
SUBRAYS = 6                 # rays cast per direction (an eighth of the view): under a cell apart at MAX_RANGE_M
SAME_M, SAME_RAD = 0.005, math.radians(0.5)     # frames taken this near each other share one casting of rays
THROUGH_M = 0.03            # evidence reaches this far into what is occupied: the LED is on its surface, the map a cell or two thick
SECTORS = 8                 # the directions a cell is seen from, in eighths of a turn
W_HIT, W_MISS = 1.0, 2.0    # a frame with the LED on and the cell's direction lit, and one with it on and the direction dark
DETECT, BASE = 0.9, 0.03    # lit with the LED off: another light is that way, and "lit with the LED on" says less. A hit counts
                            # log(DETECT / b) / log(DETECT / BASE) of W_HIT, b the share of the LED's off frames that direction was lit in:
                            # all of it up to BASE, a third at b = 0.3, nothing from DETECT (lit whatever the LED does)
BASE_FRAMES = 5             # ...b starting from BASE, as if on this many frames
MISS_BESIDE, MISS_ELSEWHERE = 0.5, 0.25 # darkness from the eighth beside one it was seen lit from, and from any other
MISS_NEAR_M, MISS_FAR_M = 0.4, 0.9      # darkness counts fully up to the first range, not at all from the second
PRIOR_OPEN = 0.3            # a cell in open space, against one on or beside an obstacle
DRIVEN_M = 0.03             # no LED within this of where a robot's centre has been: the robots drive round the vine, not over it
SMOOTH_CELLS = 0.7          # the evidence is blurred this much: a pose is good to a cell or so
W_RANGE = 1.0               # a lit zone's own range, when it has one, says how far along its direction the LED is
RANGE_FRAMES = 3            # ...read from the frames this many either side, the robot standing as it stood (the zone often has none while lit)
RANGE_CELLS = 1.2           # ...and good to about this many cells
RANGED = 3.0                # this many such ranges on a cell: something is there, whatever the map says
BEHIND_M, BEHIND_SHARE = 0.06, 0.10     # a cell this much farther than the lit zone's range, and this share of the range more,
BEHIND = 0.1                # ...is behind what the zone sees: lit counts this little for it
LATE_HIT = 0.3              # lit with the LED on only through the frame before: a zone that shows a change a frame late, or
                            # another LED. It counts this much of a hit
SECOND_SHARE = 0.1          # LEDs in unison: a further peak counts down to this share of the best
APART_M = 0.06              # ...and no nearer to another than this
MIN_FRAMES = 3              # an LED seen in fewer frames than this, or with less evidence than this many frames give, was not seen
KEEP_MATCH, KEEP_LEAD = 0.35, 0.5       # a place's light goes to one LED: an LED keeps a peak only if its schedule matches what was
                            # seen there this well and better than any other's (`locate`), and if, of the frames that tell
                            # it from any other LED, more than this share are for it. On the captures tried the LED that is
                            # there has 0.60 to 1 of them, and one that is not 0 to 0.19
TRIES = 3                   # an LED whose best peak is another LED's light looks at this many more
NEAR_S, REACH = 2.0, 1.2    # a place seen dark counts only as it was seen lit: within this long of a lit frame, from the same
                            # eighth of a turn, no more than this times as far
SIGMA_FLOOR_M = 0.015       # no estimate is surer than this: the cell, and the pose

SPACING_SIGMA_M = 0.01      # how well the distance between neighbours along the vine is known
BEND_SIGMA_PER_M = 4.0      # how much the vine turns per metre, radians: a 5 cm tube bends no tighter than 25 cm or so
ON_MAP_SIGMA_M = 0.04       # how near occupied cells the vine's centreline lies, beyond its own radius
ON_MAP_MOST_M = 0.10        # ...farther than this from any, the map says nothing
TIE_M = 0.02                # orders along the vine that fit the spacing within this (RMS) of the best are as good as it
FOREVER_S = 1e7


# ---- the schedule ----
class Timeline:
    """Which LEDs were on when, by the PC's clock. `changes`: (time, LEDs on from then) in any order."""

    def __init__(self, changes, leds=(), schemes=(), notes=()):
        changes = sorted(((float(t), frozenset(on)) for t, on in changes), key=lambda c: c[0])
        self.leds = sorted(set(leds) | {k for _, on in changes for k in on})
        self.t = np.array([t for t, _ in changes])
        self.on = np.array([[k in on for k in self.leds] for _, on in changes], bool).reshape(len(changes), len(self.leds))
        self.schemes, self.notes = list(schemes), list(notes)       # (time, scheme) as recorded; the bookkeeping records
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
    def burst_codes(cls, start: float, bursts, frames=FRAMES, bit_s: float = BIT_S, repeats: int = 4, stretch: float = 1.0013) -> "Timeline":
        """shape/transmitter/burst_codes as it ran on 2026-11-23, for captures with no emitter records: every LED
        sends its frame `repeats` times from each of `bursts` (seconds after `start`), then all are dark. The
        Uno's seconds are `stretch` of the PC's (shape/data/notes.md: frames of 7.51 s, not 7.5)."""
        changes, bit = [(start, [])], bit_s * stretch
        for burst in bursts:
            for i in range(repeats * len(frames[0])):
                changes.append((start + burst + i * bit, [k for k, f in enumerate(frames) if f[i % len(f)] == "1"]))
            changes.append((start + burst + repeats * len(frames[0]) * bit, []))
        scheme = dict(name="codes", params=dict(bit_ms=1000 * bit), leds=list(range(len(frames))), repeat=repeats,
                      cycle_ms=1000 * bit * len(frames[0]), codes={str(k): f for k, f in enumerate(frames)})
        return cls(changes, range(len(frames)), [(start, scheme)], [(start, "assumed", {})])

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

    def on_fraction(self, led, t0, t1):
        """The share of t0..t1 (numbers or arrays) LED `led` was on."""
        out = self.fractions(t0, t1)[:, self.leds.index(led)]
        return out if np.ndim(t0) or np.ndim(t1) else float(out[0])

    def rises(self) -> tuple[np.ndarray, np.ndarray]:
        """(times, LEDs): every time an LED came on."""
        if len(self.t) < 2:
            return np.zeros(0), np.zeros(0, int)
        rows, cols = np.nonzero(self.on[1:] & ~self.on[:-1])
        return self.t[1:][rows], np.array(self.leds, int)[cols]

    def unison(self) -> list[list]:
        """The LEDs in groups that were always on together: the schedule cannot tell one of a group from another."""
        groups = defaultdict(list)
        for j, led in enumerate(self.leds):
            groups[self.on[:, j].tobytes()].append(led)
        return sorted(groups.values())

    def scheme_at(self, t: float) -> dict | None:
        """The scheme running at time `t`: the last one recorded by then (or the first, before any)."""
        earlier = [s for at, s in self.schemes if at <= t]
        return earlier[-1] if earlier else self.schemes[0][1] if self.schemes else None


@dataclass
class Layout:
    """The vine as the capture (or a file) describes it: its LEDs in order from the base, each `id`, `channel`
    (the LED's number in the emitter records), `s_m` along the vine, `side`, `height_m`, and `xy` if measured."""
    leds: list
    name: str = ""
    material: str = "fabric"
    diameter_m: float = 0.05
    path: np.ndarray | None = None
    note: str = ""

    @classmethod
    def of(cls, layout: dict | None, channels=()) -> "Layout":
        """`layout` as a `vine` record holds it; None: nothing is known but the channels the emitter drove."""
        if not layout or not layout.get("leds"):
            return cls([dict(id=k, channel=k, s_m=None, side=None, height_m=None, xy=None) for k in channels], name="none")
        leds = [dict(id=d.get("id", d.get("channel")), channel=d.get("channel", d.get("id")), s_m=d.get("s_m"), side=d.get("side"),
                     height_m=d.get("height_m"), xy=d.get("xy")) for d in layout["leds"]]
        if all(d["s_m"] is not None for d in leds):
            leds.sort(key=lambda d: d["s_m"])
        path = np.array(layout["path"], float) if layout.get("path") else None
        return cls(leds, layout.get("name", ""), layout.get("material") or "fabric", float(layout.get("diameter_m") or 0.05),
                   path, layout.get("note", ""))

    @property
    def spaced(self) -> bool:
        return len(self.leds) > 1 and all(d["s_m"] is not None for d in self.leds)

    def offsets(self) -> np.ndarray:
        """How far each LED sits to the left of the vine's centreline, looking from its base to its tip."""
        return np.array([{"left": 0.5, "right": -0.5}.get(d["side"], 0.0) * self.diameter_m for d in self.leds])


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

    @property
    def extent(self) -> tuple:
        h, w = self.states.shape
        return self.x0, self.x0 + w * self.cell, self.y0, self.y0 + h * self.cell


@dataclass
class Sensor:
    """One ToF sensor of one robot over the run. `light` fills in what follows `near`, `locate` the last two."""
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
    across: np.ndarray = None   # (N, 8) each direction across the view lit; its rise; its brightest lit zone
    across_rise: np.ndarray = None
    across_zone: np.ndarray = None
    pose: np.ndarray = None     # (N, 3) the robot's pose for each frame, in the shared frame
    cast: np.ndarray = None     # (N,) which casting of rays each frame shares (frames from one stand share one)

    def window(self, lag: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
        """When each frame gathered its light, PC time: the ranging period before it was read out, less the lag."""
        end = self.t - READ_MS / 1000 - lag
        return end - 1 / self.hz, end

    def directions(self) -> tuple[np.ndarray, np.ndarray]:
        """Per zone: which eighth of the view it looks along (0 rightmost), and its ray in the robot's frame: the
        point at depth d is the mount + d * ray (pointcloud.py `zone_rays`)."""
        v = np.array([ray for ray, _ in zone_rays(self.mount, 8)])
        az = np.degrees(np.arctan2(v[:, 1], v[:, 0])) - self.mount.yaw_deg
        return np.clip(np.floor((az + FOV_DEG / 2) / (FOV_DEG / 8)), 0, 7).astype(int), v


def tof_frames(records):
    """Every 8x8 ToF frame of a capture in order, with the robot's clock made one run of milliseconds (it wraps
    at 32 bits; repeats and frames out of order are dropped, as PulseDetector drops them) and matched to the
    PC's by the packet that took least time to arrive. Yields (robot, session, sensor, PC time read out, record)."""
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
        near = np.full((len(found), 64), np.nan)
        for i, (_, d) in enumerate(found):
            for zone, (depths, codes) in enumerate(zip(d["dist"], d["status"])):
                if not isinstance(depths, (list, tuple)):
                    depths, codes = [depths], [codes]
                usable = [v for v, code in zip(depths, codes) if code in WEIGHTS and v >= MIN_MM]
                if usable:
                    near[i, zone] = min(usable)
        out.append(Sensor(robot, sensor, profiles[robot].tof_mounts[sensor], float(found[0][1].get("ranging_hz") or DEFAULT_HZ),
                          np.array([t for t, _ in found]), np.array([capture_ms(d) for _, d in found]),
                          np.array([d["amb"] for _, d in found], float), near))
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
    highest (LAG_TIE of it) the one nearest nought is taken (the clocks are already matched; what is left is
    small); and some zones show a change a frame late (ir.py), so a stretch's lag is its earliest zone's.
    The run's lag is the middle one of the stretches that follow the schedule well (LAG_FIT). Returns (lag,
    how many stretches it is the middle of), or (0.0, 0) when nothing lit follows the schedule."""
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
    """Fill in each sensor's `p`, `q`, `rise`, `lit`, `usable` and what each direction across its view shows.

    A zone can show a change a frame after its neighbours (ir.py), so a frame is all-dark only if every LED was
    off through it and the frame before it; `locate` allows for the same."""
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
        which, _ = s.directions()
        s.across, s.across_rise, s.across_zone = (np.zeros((len(s.t), 8), kind) for kind in (bool, float, int))
        for a in range(8):
            zones = np.flatnonzero(which == a)
            shown = np.where(s.lit[:, zones], s.rise[:, zones], -np.inf)
            best = shown.argmax(axis=1)
            s.across[:, a] = s.lit[:, zones].any(axis=1)
            s.across_rise[:, a] = np.where(s.across[:, a], shown.max(axis=1), 0.0)
            s.across_zone[:, a] = zones[best]


# ---- where each LED is ----
@dataclass
class Estimate:
    """One LED's place from the schedule and the map alone (before the chain). `leds`: the LEDs it may be:
    one, or every LED of a group in unison until `assign_in_order` says which."""
    leds: list
    xy: np.ndarray
    cov: np.ndarray             # (2, 2) m2
    score: float                # the evidence at its place, in frames
    frames: int                 # frames that showed it lit while it was on
    viewpoints: int             # ...from this many places 10 cm apart
    spread_deg: float           # ...over this wide an arc round it
    height_m: float             # where the lit zones' elevation puts it above the floor: a check, not used
    rise: float                 # its mean rise in those frames, kcps/SPAD
    on_obstacle: bool           # its cell is occupied or suspect, or touches one that is
    seen_t: np.ndarray          # PC time of each of those frames
    match: float = 1.0          # how well its schedule matches what was seen at its place, 0 to 1 (`locate`)
    rival: object = None        # the LED not in unison with it whose schedule matches next best there, and how well
    rival_match: float = 0.0
    kept: bool = True           # False: the light at this place is another LED's, or follows this one's schedule too poorly
    closest: object = None      # the LED it is hardest to tell from there, and the share of the frames that tell the two
    lead: float = 1.0           # apart that are for this one

    @property
    def sigma(self) -> float:
        return float(math.sqrt(np.linalg.eigvalsh(self.cov).max()))


def _cast(sensors, trails, grid: Grid, through_m: float):
    """Which cells each frame's sensor could see, in each direction across its view. Returns (rows, columns,
    share, dark, far, views), an entry per cell seen in a direction: its row (cell x 8 sectors + the sector it
    is seen from), its column (cast x 8 directions + the direction), the share of the cell seen in that
    direction, the same times how much darkness there would count at that range, and its range; and each
    cast's eye (x, y, z). Sets every sensor's `cast` (the cast of each of its frames) and `pose`."""
    blocked = np.isin(grid.states, (OCC, SUSPECT)).reshape(-1)
    h, w = grid.states.shape
    step = grid.cell / 2
    rho = (np.arange(int(MAX_RANGE_M / step)) + 0.5) * step
    rel = np.radians((np.arange(8 * SUBRAYS) + 0.5) * FOV_DEG / (8 * SUBRAYS) - FOV_DEG / 2)
    deep, chunk = max(1, round(through_m / step)), max(1, int(3e6 / (len(rel) * len(rho))))
    rows, cols, share, dark, reach, views = [], [], [], [], [], []
    for s in sensors:
        pose = s.pose = trails[s.robot].at(s.ms)
        key = np.round(pose / np.array([SAME_M, SAME_M, SAME_RAD])).astype(np.int64)
        _, first, s.cast = np.unique(key, axis=0, return_index=True, return_inverse=True)
        s.cast = s.cast.reshape(-1) + len(views)
        at = pose[first]
        c, sn = np.cos(at[:, 2]), np.sin(at[:, 2])
        eye = np.column_stack([at[:, 0] + c * s.mount.x_m - sn * s.mount.y_m, at[:, 1] + sn * s.mount.x_m + c * s.mount.y_m])
        for lo in range(0, len(at), chunk):
            e = eye[lo:lo + chunk]
            angle = at[lo:lo + chunk, 2, None] + math.radians(s.mount.yaw_deg) + rel[None]
            ix = np.floor((e[:, 0, None, None] + np.cos(angle)[..., None] * rho - grid.x0) / grid.cell).astype(np.int64)
            iy = np.floor((e[:, 1, None, None] + np.sin(angle)[..., None] * rho - grid.y0) / grid.cell).astype(np.int64)
            inside = (ix >= 0) & (ix < w) & (iy >= 0) & (iy < h)
            cell = np.where(inside, iy * w + ix, 0)
            wall = blocked[cell] & inside
            stop = np.where(wall.any(axis=2), wall.argmax(axis=2), len(rho)) + deep
            ok = inside & (np.arange(len(rho)) <= stop[..., None])
            column = (len(views) + lo + np.arange(len(e)))[:, None, None] * 8 + (np.arange(len(rel)) // SUBRAYS)[None, :, None]
            found, count = np.unique((column * (h * w) + cell)[ok], return_counts=True)
            column, cell = found // (h * w), found % (h * w)
            _, pair = np.unique((column // 8) * (h * w) + cell, return_inverse=True)        # a cell astride two directions is shared
            part = count / np.bincount(pair, weights=count)[pair]
            cx, cy = grid.centres(cell // w, cell % w)
            ex, ey = e[column // 8 - len(views) - lo].T
            far = np.hypot(cx - ex, cy - ey)
            sector = np.floor(np.arctan2(ey - cy, ex - cx) / (2 * math.pi / SECTORS)).astype(np.int64) % SECTORS
            rows.append(cell * SECTORS + sector), cols.append(column), share.append(part), reach.append(far)
            dark.append(part * np.clip((MISS_FAR_M - far) / (MISS_FAR_M - MISS_NEAR_M), 0, 1))
        views.extend(np.column_stack([eye, np.full(len(eye), s.mount.z_m)]))
    return (*(np.concatenate(v) for v in (rows, cols, share, dark, reach)), np.array(views))


def _peak(score, evidence, grid: Grid):
    """The best cell of `score`: (iy, ix, xy, cov, score), or None when nothing is for it. Its place is the centre
    of the cells round it; its uncertainty the spread of the evidence joined to it above half its height (the
    upper half of a bell holds a quarter of its variance), no less than SIGMA_FLOOR_M."""
    iy, ix = np.unravel_index(int(np.argmax(score)), score.shape)
    top = score[iy, ix]
    if not top > 0:
        return None
    yy, xx = np.mgrid[:score.shape[0], :score.shape[1]]
    near = (slice(max(0, iy - 2), iy + 3), slice(max(0, ix - 2), ix + 3))
    weight = np.clip(score[near] - 0.5 * top, 0, None)
    x, y = grid.centres((weight * yy[near]).sum() / weight.sum(), (weight * xx[near]).sum() / weight.sum())
    marks, _ = ndimage.label(evidence >= 0.5 * evidence[iy, ix])
    joined = marks == marks[iy, ix]
    weight = evidence[joined] - 0.5 * evidence[iy, ix]
    gx, gy = grid.centres(yy[joined], xx[joined])
    d = np.stack([gx - x, gy - y])
    cov = 4 * (weight * d) @ d.T / max(weight.sum(), 1e-9) + np.eye(2) * SIGMA_FLOOR_M ** 2
    return int(iy), int(ix), np.array([float(x), float(y)]), cov, float(top)


def _ranges(sensors, grid: Grid):
    """Where the lit zones' own ranges put what they see. Returns (V, tan, reach): V (cells, frames x 8 directions)
    marks, for each frame's lit direction, the cell its brightest zone ranges to; tan (frames, 8) the tangent of
    those zones' elevation; reach (frames, 8) their range along the floor, nan where there is none. A zone lit by an LED often has no range, so the zone's range is the middle one of the frames
    RANGE_FRAMES either side during which the robot stood as it stands."""
    h, w = grid.states.shape
    rows, cols, tans, reaches, first = [], [], [], [], 0
    for s in sensors:
        _, v = s.directions()
        n, flat = len(s.t), np.hypot(v[:, 0], v[:, 1])
        tans.append((v[:, 2] / flat)[s.across_zone])
        f, a = np.nonzero(s.across)
        zone = s.across_zone[f, a]
        near = np.full((2 * RANGE_FRAMES + 1, len(f)), np.nan)
        for i, d in enumerate(range(-RANGE_FRAMES, RANGE_FRAMES + 1)):
            g = np.clip(f + d, 0, n - 1)
            same = (np.abs(s.pose[g] - s.pose[f]) <= np.array([4 * SAME_M, 4 * SAME_M, 4 * SAME_RAD])).all(axis=1)
            near[i] = np.where(same, s.near[g, zone], np.nan)
        got = np.isfinite(near).any(axis=0)
        f, a, zone, far = f[got], a[got], zone[got], np.nanmedian(near[:, got], axis=0) / 1000
        c, sn = np.cos(s.pose[f, 2]), np.sin(s.pose[f, 2])
        bx, by = s.mount.x_m + far * v[zone, 0], s.mount.y_m + far * v[zone, 1]
        ix = np.floor((s.pose[f, 0] + c * bx - sn * by - grid.x0) / grid.cell).astype(int)
        iy = np.floor((s.pose[f, 1] + sn * bx + c * by - grid.y0) / grid.cell).astype(int)
        ok = (ix >= 0) & (ix < w) & (iy >= 0) & (iy < h) & (far * flat[zone] <= MAX_RANGE_M)
        reaches.append(np.full((n, 8), np.nan))
        reaches[-1][f, a] = far * flat[zone]
        rows.append((iy * w + ix)[ok]), cols.append((first + f[ok]) * 8 + a[ok])
        first += n
    rows, cols = np.concatenate(rows), np.concatenate(cols)
    return sparse.csr_matrix((np.ones(len(rows)), (rows, cols)), shape=(h * w, first * 8)), np.concatenate(tans), np.concatenate(reaches)


def locate(sensors: list[Sensor], trails: dict, grid: Grid, timeline: Timeline, through_m: float = THROUGH_M,
           apart_m: float = APART_M):
    """Schedule-matched back-projection (the module text). `sensors` after `light`; `trails`: robot ID -> Trail.
    Returns (estimates, maps, refused): the Estimates, per group of LEDs in unison (LEDs, score map, evidence
    map), the maps (rows y, columns x) on `grid`, and the peaks that were refused, as Estimates with `kept` False.

    A group of several LEDs has as many peaks. They are taken one at a time, best first: a peak explains the
    lit directions that pass over it, and the next is looked for in what is left (so the ridge a peak throws
    along its line of sight is not taken for another LED), no nearer than `apart_m` to one already taken.

    A place's light goes to one LED. LEDs that send codes share much of their schedules (the sync, and bits of
    the payload), so a place another LED lights follows an unseen LED's schedule most of the time, and is the
    best its evidence has. So at each peak every LED's schedule is held against what was seen there, frame by
    frame. `match` is, of the frames in which the place was lit or the LED was on and the place dark, the share
    in which it was lit with the LED on; dark with the LED on counts W_MISS times, and only where the place
    was seen as it was when lit (NEAR_S, REACH). Frames with the place dark and the LED off say nothing and
    are left out: there are many for any LED. Other lights on the same line of sight lower every LED's match
    alike, and LEDs whose codes are close match nearly as well as each other, so the LED is also held head to
    head against every LED not in unison with it, on the frames that tell the two apart (one surely on, the
    other surely off): `lead` is the share of those that are for it (the place lit when only it is on, dark
    when only the other is), against the LED it leads least. An LED keeps the peak only if its match is
    KEEP_MATCH or more and the best of any LED's, and its lead KEEP_LEAD or more; otherwise the peak is
    refused, and it looks at up to TRIES more."""
    rows, columns, share, dark, far, views = _cast(sensors, trails, grid, through_m)
    V, tan, reach = _ranges(sensors, grid)
    bell = lambda votes: ndimage.gaussian_filter(votes.reshape(grid.states.shape), RANGE_CELLS) * 2 * math.pi * RANGE_CELLS ** 2   # noqa: E731
    h, w = grid.states.shape
    yy, xx = np.mgrid[:h, :w]
    cast = np.concatenate([s.cast for s in sensors])
    frames = len(cast)
    gather = sparse.csr_matrix((np.ones(frames), (cast, np.arange(frames))), shape=(len(views), frames))
    over = lambda matrix, each: (matrix @ (gather @ each).reshape(-1)).reshape(-1, SECTORS)     # noqa: E731  (frames, 8) -> (cells, sectors)
    # A: what each cast's directions see; B: where darkness counts; H: where lit counts, little behind what the lit zones range to.
    ranged_to = np.isfinite(reach)
    known = (gather @ ranged_to.astype(float)).reshape(-1)
    limit = (gather @ np.where(ranged_to, reach, 0.0)).reshape(-1) / np.maximum(known, 1e-9)
    limit = np.where(known > 0, limit * (1 + BEHIND_SHARE) + BEHIND_M, np.inf)
    shape = (h * w * SECTORS, len(views) * 8)
    A, B, H = (sparse.csr_matrix((v, (rows, columns)), shape=shape) for v in (share, dark, share * np.where(far > limit[columns], BEHIND, 1.0)))
    usable = np.concatenate([s.usable for s in sensors])
    lit = np.concatenate([s.across for s in sensors])
    beside = lit | np.roll(lit, 1, axis=1) | np.roll(lit, -1, axis=1)
    beside[:, 0] &= lit[:, 0] | lit[:, 1]                   # the view does not wrap round
    beside[:, 7] &= lit[:, 7] | lit[:, 6]
    p, q = np.concatenate([s.p for s in sensors]), np.concatenate([s.q for s in sensors])
    when = np.concatenate([s.t for s in sensors])
    rise = np.concatenate([s.across_rise for s in sensors])
    surface = ndimage.binary_dilation(np.isin(grid.states, (OCC, SUSPECT)), np.ones((3, 3), bool))
    driven = np.zeros((h, w), bool)
    for trail in trails.values():
        ix, iy = (np.floor((trail.xyh[:, k] - start) / grid.cell).astype(int) for k, start in ((0, grid.x0), (1, grid.y0)))
        inside = (ix >= 0) & (ix < w) & (iy >= 0) & (iy < h)
        driven[iy[inside], ix[inside]] = True
    driven = ndimage.distance_transform_edt(~driven) * grid.cell <= DRIVEN_M if driven.any() else driven
    estimates, maps, refused = [], [], []
    for group in timeline.unison():
        j = timeline.leds.index(group[0])
        either, both = np.maximum(p[:, j], q[:, j]), np.minimum(p[:, j], q[:, j])
        hit, off, miss = (usable * np.clip(v, 0, 1) for v in (2 * np.maximum(p[:, j], LATE_HIT * q[:, j]), 1 - 2 * either, 2 * both - 1))
        O, Q, M = over(A, lit * off[:, None]), over(A, ~lit * off[:, None]), over(B, ~beside * miss[:, None])
        # Darkness counts little from far, as a far LED is faint; but a direction of a cast that showed the LED's light
        # at other times would show it now: there darkness counts whatever the range.
        shown_at_times = (gather @ (lit * hit[:, None])).reshape(-1) > 0.5
        M += ((A - B) @ ((gather @ (~beside * miss[:, None])).reshape(-1) * shown_at_times)).reshape(-1, SECTORS)
        worth = np.clip(np.log(DETECT * (O + Q + BASE_FRAMES) / (O + BASE * BASE_FRAMES)) / math.log(DETECT / BASE), 0, 1)
        sure = lit & (hit >= 0.5)[:, None]
        left, taken, best, kept = np.ones(lit.shape, bool), np.zeros((h, w), bool), None, 0      # the lit directions no peak has explained yet
        for _ in range(len(group) + TRIES):
            if kept == len(group):
                break
            shows = lit * left * hit[:, None]
            P = over(H, shows)
            from_here = P > 0.5
            from_beside = from_here | np.roll(from_here, 1, axis=1) | np.roll(from_here, -1, axis=1)
            counts = np.where(from_here, 1.0, np.where(from_beside, MISS_BESIDE, MISS_ELSEWHERE))
            evidence = (W_HIT * (worth * P).sum(axis=1) - W_MISS * (counts * M).sum(axis=1)).reshape(h, w)
            hits_worth = ((worth * P).sum(axis=1) / np.maximum(P.sum(axis=1), 1e-9)).reshape(h, w)      # of the cell's hits, all directions
            ranged = bell(V @ shows.reshape(-1))
            evidence = ndimage.gaussian_filter(evidence, SMOOTH_CELLS) + W_RANGE * W_HIT * hits_worth * ranged
            there = surface | ndimage.binary_dilation(ranged >= RANGED, np.ones((3, 3), bool))
            score = np.where(evidence > 0, evidence * np.where(driven, 0.0, np.where(there, 1.0, PRIOR_OPEN)), evidence)
            if len(maps) == 0 or maps[-1][0] != group:
                maps.append((group, score, evidence))
            peak = _peak(np.where(taken, -np.inf, score), evidence, grid)
            if peak is None or (best is not None and peak[4] < SECOND_SHARE * best):
                break
            iy, ix, xy, cov, top = peak
            n, n_tan, n_rise = ((gather @ v).reshape(-1) for v in (sure & left, (sure & left) * tan, (sure & left) * rise))
            cells = [(y * w + x) * SECTORS + k for y in range(max(0, iy - 1), min(h, iy + 2))
                     for x in range(max(0, ix - 1), min(w, ix + 2)) for k in range(SECTORS)]
            through = np.asarray(A[cells].sum(axis=0)).reshape(-1) > 0
            columns = np.flatnonzero(through & (n > 0))
            explained = through[cast[:, None] * 8 + np.arange(8)] & lit
            shown = (explained & sure & left).any(axis=1)
            left &= ~explained
            taken |= (yy - iy) ** 2 + (xx - ix) ** 2 <= (apart_m / grid.cell) ** 2
            if n[columns].sum() < MIN_FRAMES or top < MIN_FRAMES:
                continue
            # What was seen at the place, frame by frame, against every LED's schedule.
            ahead = through[cast[:, None] * 8 + np.arange(8)]
            to = views[cast, :2] - xy
            sector, reach = np.floor(np.arctan2(to[:, 1], to[:, 0]) / (2 * math.pi / SECTORS)).astype(int) % SECTORS, np.hypot(*to.T)
            is_lit = usable & (ahead & lit).any(axis=1)
            most = np.zeros(SECTORS)
            np.maximum.at(most, sector[is_lit], reach[is_lit])
            lit_at = np.sort(when[is_lit])
            after = np.clip(np.searchsorted(lit_at, when), 0, max(len(lit_at) - 1, 0))
            apart = np.minimum(np.abs(when - lit_at[after]), np.abs(when - lit_at[np.maximum(after - 1, 0)])) if len(lit_at) else np.full(frames, np.inf)
            is_dark = usable & ahead.any(axis=1) & ~(ahead & beside).any(axis=1) & (reach <= REACH * most[sector]) & (apart <= NEAR_S)
            on, off = np.minimum(p, q) >= 0.8, np.maximum(p, q) <= 0.2             # (frames, LEDs): surely on, surely off
            lit_on = (is_lit[:, None] & (np.maximum(p, q) >= 0.5)).sum(axis=0)
            match = lit_on / np.maximum(lit_on + (is_lit[:, None] & off).sum(axis=0) + W_MISS * (is_dark[:, None] & on).sum(axis=0), 1e-9)
            # Head to head with every other LED, on the frames that tell the two apart: one surely on, the other surely off.
            mine, theirs = (on[:, j:j + 1] & off), (off[:, j:j + 1] & on)
            for_it = (is_lit[:, None] & mine).sum(axis=0) + (is_dark[:, None] & theirs).sum(axis=0)
            for_other = (is_dark[:, None] & mine).sum(axis=0) + (is_lit[:, None] & theirs).sum(axis=0)
            lead = np.where(for_it + for_other >= MIN_FRAMES, for_it / np.maximum(for_it + for_other, 1), np.nan)
            others = [k for k, led in enumerate(timeline.leds) if led not in group]
            told = [k for k in others if np.isfinite(lead[k])]
            rival = min(told, key=lambda k: lead[k]) if told else None
            runner = max(others, key=lambda k: match[k]) if others else None
            keep = bool(match[j] >= KEEP_MATCH and (rival is None or lead[rival] > KEEP_LEAD) and (runner is None or match[j] > match[runner]))
            kept += keep
            best = top if best is None and keep else best       # the best peak kept: a refused one sets no bar for the next
            eye = views[columns // 8]
            away = np.hypot(eye[:, 0] - xy[0], eye[:, 1] - xy[1])
            bearing = np.sort(np.arctan2(eye[:, 1] - xy[1], eye[:, 0] - xy[0]))
            gaps = np.diff(np.append(bearing, bearing[0] + 2 * math.pi))
            (estimates if keep else refused).append(Estimate(
                list(group), xy, cov, top, int(round(n[columns].sum())), len({(round(x / 0.1), round(y / 0.1)) for x, y, _ in eye}),
                float(np.degrees(2 * math.pi - gaps.max())),
                float(((eye[:, 2] * n[columns] + away * n_tan[columns]).sum()) / n[columns].sum()),
                float(n_rise[columns].sum() / n[columns].sum()), bool(surface[iy, ix]), np.sort(when[shown]),
                float(match[j]), timeline.leds[runner] if runner is not None else None, float(match[runner]) if runner is not None else 0.0,
                keep, timeline.leds[rival] if rival is not None else None, float(lead[rival]) if rival is not None else 1.0))
    return estimates, maps, refused


# ---- the vine ----
def order_along(points: np.ndarray) -> list[int]:
    """The shortest open path through `points`: from each start by nearest neighbour, then uncrossed (2-opt)."""
    n = len(points)
    if n < 3:
        return list(range(n))
    d = np.hypot(*(points[:, None] - points[None]).transpose(2, 0, 1))
    best, least = None, math.inf
    for start in range(n):
        path, left = [start], set(range(n)) - {start}
        while left:
            path.append(min(left, key=lambda k: d[path[-1], k]))
            left.discard(path[-1])
        improved = True
        while improved:
            improved = False
            for i in range(n - 1):
                for k in range(i + 1, n):
                    new = path[:i] + path[i:k + 1][::-1] + path[k + 1:]
                    if sum(d[a, b] for a, b in zip(new, new[1:])) < sum(d[a, b] for a, b in zip(path, path[1:])) - 1e-9:
                        path, improved = new, True
        length = sum(d[a, b] for a, b in zip(path, path[1:]))
        if length < least:
            best, least = path, length
    return best


def assign_in_order(peaks: np.ndarray, layout: Layout) -> tuple[list[int], bool, str]:
    """Which of the layout's LEDs each peak of a group in unison is, from their order along the vine and, when
    the layout gives it, how far apart they are. Returns (the layout LED index of each peak, whether another
    assignment fits as well, a note): with even spacing the vine's two ends cannot be told apart, and the
    layout's measured places, if any, then decide."""
    path, n, m = order_along(peaks), len(layout.leds), len(peaks)
    offsets = layout.offsets()
    s = np.array([d["s_m"] for d in layout.leds], float) if layout.spaced else None
    picks = list(combinations(range(n), m)) if math.comb(n, m) <= 20000 else [tuple(range(k, k + m)) for k in range(n - m + 1)]
    tries = []
    for run in (path, path[::-1]):
        q = peaks[run]
        gaps = np.hypot(*np.diff(q, axis=0).T)
        for pick in picks:
            pick = list(pick)
            misfit = math.sqrt(float(((gaps - np.hypot(np.diff(s[pick]), np.diff(offsets[pick]))) ** 2).mean())) if s is not None and m > 1 else 0.0
            known = [(q[i], layout.leds[k]["xy"]) for i, k in enumerate(pick) if layout.leds[k]["xy"] is not None]
            off = math.sqrt(float(np.mean([np.sum((a - np.array(b)) ** 2) for a, b in known]))) if known else 0.0
            tries.append((misfit, off, run, pick))
    best = min(t[0] for t in tries)
    tied = [t for t in tries if t[0] <= best + TIE_M]
    misfit, off, run, pick = min(tied, key=lambda t: (t[1], t[0]))
    assigned = [0] * m
    for i, k in zip(run, pick):
        assigned[i] = k
    if len(tied) == 1:
        return assigned, False, f"by order and spacing along the vine ({1000 * misfit:.0f} mm RMS off the layout's spacing)"
    if any(d["xy"] is not None for d in layout.leds):
        return assigned, True, (f"{len(tied)} orders along the vine fit the spacing as well; the one nearest the layout's measured "
                                f"places was taken ({1000 * off:.0f} mm RMS from them)")
    return assigned, True, f"{len(tied)} orders along the vine fit as well (its two ends cannot be told apart): the first was taken"


def fit_chain(found: dict, layout: Layout, grid: Grid | None = None) -> dict | None:
    """One smooth chain through the LEDs. `found`: layout LED index -> (xy, cov) for the LEDs seen. The unknowns
    are the vine's centreline at every LED of the layout; each LED sits half a diameter to its side. Least
    squares on: each estimate (weighed by its covariance), the distance between neighbours (the layout's
    `s_m`, when given), how much the chain turns from one LED to the next, and how far the centreline is from
    the nearest occupied cell. Returns `centre` and `leds` (N, 2), `sigma` (N,: from the fit's curvature; an
    LED the chain alone places is as unsure as the chain is loose there) and `seen`, or None with under two
    LEDs seen, when nothing says which way the vine runs."""
    n, seen = len(layout.leds), sorted(found)
    if len(seen) < 2 or n < 2:
        return None
    offsets = layout.offsets()
    s = np.array([d["s_m"] for d in layout.leds], float) if layout.spaced else None
    along = s if s is not None else np.arange(n, dtype=float)
    mean = np.array([found[i][0] for i in seen])
    roots = [np.linalg.cholesky(np.linalg.inv(found[i][1])).T for i in seen]
    # To start: the estimates, and the LEDs not seen on the lines through their neighbours'.
    start = np.column_stack([np.interp(along, along[seen], mean[:, j]) for j in range(2)])
    for edge, inner, outside in ((seen[0], seen[1], range(seen[0])), (seen[-1], seen[-2], range(seen[-1] + 1, n))):
        way = (found[edge][0] - found[inner][0]) / max(np.linalg.norm(found[edge][0] - found[inner][0]), 1e-9)
        scale = 1.0 if s is not None else np.linalg.norm(found[edge][0] - found[inner][0]) / abs(edge - inner)
        for i in outside:
            start[i] = found[edge][0] + way * abs(along[i] - along[edge]) * scale
    gap = np.diff(s) if s is not None else np.maximum(np.hypot(*np.diff(start, axis=0).T), 1e-3)
    field = None
    if grid is not None and np.isin(grid.states, (OCC, SUSPECT)).any():
        field = ndimage.distance_transform_edt(~np.isin(grid.states, (OCC, SUSPECT))) * grid.cell

    def leds_of(centre):
        along_it = np.gradient(centre, axis=0)
        along_it /= np.maximum(np.linalg.norm(along_it, axis=1, keepdims=True), 1e-9)
        return centre + offsets[:, None] * np.stack([-along_it[:, 1], along_it[:, 0]], axis=1)

    def residuals(v):
        centre = v.reshape(n, 2)
        leds = leds_of(centre)
        out = [root @ (leds[i] - m) for i, m, root in zip(seen, mean, roots)]
        step = np.diff(centre, axis=0)
        length = np.maximum(np.linalg.norm(step, axis=1), 1e-9)
        if s is not None:
            out.append((length - gap) / SPACING_SIGMA_M)
        if n > 2:
            turn = np.diff(step / length[:, None], axis=0)
            out.append((turn / (BEND_SIGMA_PER_M * 0.5 * (gap[:-1] + gap[1:]))[:, None]).reshape(-1))
        if field is not None:
            off = ndimage.map_coordinates(field, [(centre[:, 1] - grid.y0) / grid.cell - 0.5, (centre[:, 0] - grid.x0) / grid.cell - 0.5],
                                          order=1, mode="nearest")
            out.append(np.clip(off - layout.diameter_m / 2 - grid.cell, 0, ON_MAP_MOST_M) / ON_MAP_SIGMA_M)
        return np.concatenate(out)

    fit = optimize.least_squares(residuals, start.reshape(-1), loss="soft_l1", f_scale=2.0)
    centre = fit.x.reshape(n, 2)
    spread = np.linalg.inv(fit.jac.T @ fit.jac + np.eye(2 * n))      # a direction nothing holds: unsure by a metre
    sigma = np.array([math.sqrt(np.linalg.eigvalsh(spread[2 * i:2 * i + 2, 2 * i:2 * i + 2]).max()) for i in range(n)])
    return dict(centre=centre, leds=leds_of(centre), sigma=sigma, seen=np.isin(np.arange(n), seen), cost=float(fit.cost))


# ---- the codes, read blind ----
def read_codes(t, on, codes: dict, bit_s: float) -> list[dict]:
    """ir.py's `read_frames` for any codes: the LEDs' codes in what one sensor saw, with no use of when the
    schedule says they were sent. `t` (N) seconds, `on` (N, 64) each zone lit (PulseDetector), `codes`
    LED -> its bits, sent over and over, `bit_s` a bit. A lit stretch as long as a code's longest run of ones,
    in the zones that came on at its start or the ones touching them, places that code; its bits are read from
    there, each from the samples in its middle. Each: `start`, `known` (when the whole code is in), `word`,
    `led` (None unless the word is within one bit of a code, two bits nearer it than any other, at most two
    bits unread), `errors`, `zones`."""
    t, on = np.asarray(t, float), np.asarray(on, bool)
    runs = {}       # LED -> (where its longest run of ones starts, how long it is)
    for led, code in codes.items():
        doubled = code + code
        length = max(len(run) for run in doubled.split("0")) if "0" in code else len(code)
        runs[led] = (doubled.find("1" * length) % len(code), min(length, len(code)))
    found, lit_any, i = [], on.any(axis=1), 1
    while i < len(t):
        if lit_any[i] and not lit_any[i - 1]:
            zones = np.flatnonzero(on[i])
            near = sorted({8 * r + c for z in zones for r in range(z // 8 - 1, z // 8 + 2) for c in range(z % 8 - 1, z % 8 + 2)
                           if 0 <= r < 8 and 0 <= c < 8})
            lit = on[:, near].any(axis=1)
            j = i
            while j < len(t) and lit[j]:
                j += 1
            step = float(np.median(np.diff(t[max(0, i - 20):i + 1]))) if i > 1 else 0.1
            lasted = t[j - 1] - t[i] + step
            best = None
            for at, length, bits in sorted({(*runs[led], len(code)) for led, code in codes.items()} if j < len(t) else ()):
                if not -0.6 * bit_s <= lasted - length * bit_s <= 0.8 * bit_s:      # as ir.py's SYNC_S is to its 1.5 s
                    continue
                start = 0.5 * ((t[i] - step / 2) + (t[j] - step / 2 - length * bit_s)) - at * bit_s      # from its rise, and from its fall
                word = ""
                for k in range(bits):
                    inside = (t >= start + (k + 0.2) * bit_s) & (t <= start + (k + 0.8) * bit_s)
                    word += "?" if not inside.any() else "1" if lit[inside].mean() > 0.5 else "0"
                wrong = sorted((sum(a != b for a, b in zip(word, code) if a != "?"), led) for led, code in codes.items() if len(code) == bits)
                if best is None or wrong[0][0] < best[0][0][0]:
                    best = (wrong, start, word)
            if best is not None:
                wrong, start, word = best
                sure = wrong[0][0] <= 1 and word.count("?") <= 2 and (len(wrong) < 2 or wrong[1][0] - wrong[0][0] >= 2)
                found.append(dict(start=float(start), known=float(start + len(word) * bit_s), word=word,
                                  led=wrong[0][1] if sure else None, errors=wrong[0][0], zones=[int(z) for z in zones]))
                i = j
                continue
        i += 1
    return found


def detect(records, min_rise: float = MIN_RISE, since: float = -math.inf, until: float = math.inf) -> dict:
    """Every sensor's frames through a PulseDetector, as freezing for IR runs them. Returns (robot, sensor) ->
    dict(t, on (N, 64), hz, pulses): `pulses` the frames in which zones came on, each (index into t, zones, each
    zone's rise, every zone's range in mm or nan, broad)."""
    detectors, seen = {}, {}
    for robot, session, sensor, t, r in tof_frames(records):
        if not since - 5 <= t <= until:         # the detector's background needs a few seconds before the run
            continue
        out = detectors.setdefault((robot, session, sensor), PulseDetector(min_rise)).feed(r["data"])
        if out is None:
            continue
        s = seen.setdefault((robot, sensor), dict(t=[], on=[], ms=[], pulses=[], hz=float(r["data"].get("ranging_hz") or DEFAULT_HZ)))
        s["t"].append(t), s["on"].append(out["on"]), s["ms"].append(capture_ms(r["data"]))
        if out["edges"] and t >= since:
            d = r["data"]
            first = lambda v: v[0] if isinstance(v, (list, tuple)) else v  # noqa: E731
            near = np.array([first(v) if first(c) in WEIGHTS and first(v) >= MIN_MM else np.nan for v, c in zip(d["dist"], d["status"])], float)
            s["pulses"].append((len(s["t"]) - 1, out["edges"], out["rise"][out["edges"]], near, out["broad"]))
    return {key: dict(s, t=np.array(s["t"]), on=np.array(s["on"])) for key, s in seen.items()}


def blind_check(seen: dict, timeline: Timeline, lag: float, since: float) -> list[dict]:
    """Every code read blind (`read_codes`, on what `detect` saw) beside the LED the schedule says those zones
    were following: the LED whose on-times the zones' lit frames match best, over the code's length. Each:
    `t`, `robot`, `sensor`, `word`, `blind` (LED or None), `schedule` (LED), `match` (the share of frames that
    agree with it) and `next` (with the next best LED)."""
    scheme = next((s for _, s in reversed(timeline.schemes) if s.get("codes") and s.get("name") == "codes"), None)
    if scheme is None:          # "binary" has codes too, but a dark gap after every flash and no sync: not to be read blind
        return []
    codes = {int(k): v for k, v in scheme["codes"].items()}
    bit_s = float(scheme.get("params", {}).get("bit_ms") or scheme["cycle_ms"] / len(next(iter(codes.values())))) / 1000
    out = []
    for (robot, sensor), s in sorted(seen.items()):
        for c in read_codes(s["t"], s["on"], codes, bit_s):
            if c["known"] < since:
                continue
            near = sorted({8 * r + col for z in c["zones"] for r in range(z // 8 - 1, z // 8 + 2) for col in range(z % 8 - 1, z % 8 + 2)
                           if 0 <= r < 8 and 0 <= col < 8})
            inside = (s["t"] >= c["start"]) & (s["t"] <= c["known"])
            end = s["t"][inside] - READ_MS / 1000 - lag
            p = timeline.fractions(end - 1 / s["hz"], end)
            lit = s["on"][inside][:, near].any(axis=1)
            clear = (p < 0.2) | (p > 0.8)                   # a frame half lit says nothing
            match = ((lit[:, None] == (p > 0.5)) & clear).sum(axis=0) / np.maximum(clear.sum(axis=0), 1)
            order = np.argsort(-match)
            out.append(dict(t=c["start"], robot=robot, sensor=sensor, word=c["word"], blind=c["led"], errors=c["errors"],
                            schedule=timeline.leds[order[0]], match=float(match[order[0]]),
                            next=float(match[order[1]]) if len(order) > 1 else 0.0))
    return out


# ---- reflections ----
def pulse_table(seen: dict, records, timeline: Timeline, lag: float, until: float = math.inf, profiles: dict | None = None,
                trails: dict | None = None, places: dict | None = None) -> list[dict]:
    """Every pulse `detect` found, against the schedule. `step`: "in step" (an LED came on within the frame
    that showed it or the one before, LATE_S either way), "led on" (not in step, but some LED was on), "all
    dark" (no LED was on: not an LED), or "unknown" (before the emitter's first record). A pulse that is not in
    step with an LED on is either an LED coming into view or crossing zones as the robot moves, or not an LED:
    `toward` is the LED (of `places`: LED -> xy, with `trails` for the robot's pose) that was on and where the
    zone looked (within TOWARD_DEG of it, or TOWARD_M to its side), or None. With the range in the zone that rose most and the nearest
    range of the zones that do not look down at the floor (`profiles`: robot ID -> Profile; the robot's own
    ToF light off something close is the known cause of false pulses), and whether the robot was turning."""
    gyro = defaultdict(list)
    for r in records:
        if r.get("event") == "rx" and r.get("kind") == IMU:
            gyro[r["robot_id"]].append((r["host_time"], float(np.linalg.norm(r["data"]["gyro_rads"]))))
    gyro = {robot: np.array(rows) for robot, rows in gyro.items()}
    came_on, which = timeline.rises()
    rows = []
    for (robot, sensor), s in sorted(seen.items()):
        mount = profiles[robot].tof_mounts.get(sensor) if profiles and robot in profiles else None
        rays = np.array([ray for ray, _ in zone_rays(mount, 8)]) if mount is not None else None
        for index, zones, rise, near, broad in s["pulses"]:
            t = s["t"][index]
            if t > until:
                continue
            end = t - READ_MS / 1000 - lag
            start = end - 1 / s["hz"]
            fits = np.flatnonzero((came_on >= start - 1 / s["hz"] - LATE_S) & (came_on <= end + LATE_S))
            on = timeline.fractions(start - 1 / s["hz"], end)[0] if timeline.leds else np.zeros(0)
            step = ("unknown" if start < timeline.known_from else "in step" if len(fits) else "led on" if (on > 0).any() else "all dark")
            top = int(np.argmax(rise))
            level = near if rays is None else np.where(rays[:, 2] >= -0.02, near, np.nan)
            rate = float(np.interp(t, gyro[robot][:, 0], gyro[robot][:, 1])) if robot in gyro else math.nan
            toward = None
            if rays is not None and trails and places and robot in trails and step != "unknown":
                x, y, heading = trails[robot].at([s["ms"][index]])[0]
                eye = (x + math.cos(heading) * mount.x_m - math.sin(heading) * mount.y_m, y + math.sin(heading) * mount.x_m + math.cos(heading) * mount.y_m)
                looks = heading + math.atan2(rays[zones[top], 1], rays[zones[top], 0])
                off = {led: (abs(math.remainder(math.atan2(xy[1] - eye[1], xy[0] - eye[0]) - looks, 2 * math.pi)), math.hypot(xy[0] - eye[0], xy[1] - eye[1]))
                       for led, xy in places.items() if led in timeline.leds and on[timeline.leds.index(led)] > 0}
                off = {led: angle for led, (angle, far) in off.items()
                       if angle <= math.radians(TOWARD_DEG) or (angle < math.pi / 2 and far * math.sin(angle) <= TOWARD_M)}
                toward = min(off, key=off.get) if off else None
            rows.append(dict(t=float(t), robot=robot, sensor=sensor, zone=int(zones[top]), zones=len(zones), rise=float(rise[top]),
                             range_mm=float(near[zones[top]]), nearest_mm=float(np.nanmin(level)) if np.isfinite(level).any() else math.nan,
                             gyro_rads=rate, turning=bool(rate > TURNING_RADS), broad=bool(broad), step=step, toward=toward,
                             leds_came_on=sorted({int(k) for k in which[fits]}),
                             after_s=float(end - came_on[fits].max()) if len(fits) else math.nan))
    return sorted(rows, key=lambda r: r["t"])


def pulse_summary(rows: list[dict], timeline: Timeline, since: float, until: float, hz: float = DEFAULT_HZ) -> dict:
    """The false-pulse rates of a `pulse_table`, with and without asking a pulse to be in step with the schedule.
    Without the gate every pulse counts as an emitter. Those in step are LEDs coming on; of the rest, the ones
    `toward` a lit LED are an LED too (`in_view`), and the others are false (`false`: with every LED dark, or
    an LED on but none that way). With the gate only a false pulse that falls in step by chance gets through:
    `chance` of those are to be expected, from how often false pulses came and the share of the run that lies
    within a gate (`gate_share`)."""
    known = [r for r in rows if r["step"] != "unknown"]
    count = {step: sum(r["step"] == step for r in known) for step in ("in step", "led on", "all dark")}
    in_view = sum(r["step"] == "led on" and r["toward"] is not None for r in known)
    since = max(since, timeline.known_from)
    came_on, _ = timeline.rises()
    gates = came_on[(came_on >= since) & (came_on <= until)]
    gate = 2 / hz + 2 * LATE_S
    covered = float(np.minimum(np.diff(np.append(gates, until)), gate).sum()) if len(gates) else 0.0
    false = count["led on"] - in_view + count["all dark"]
    seconds = max(until - since, 1e-9)
    return dict(pulses=len(known), unknown=len(rows) - len(known), **{k.replace(" ", "_"): v for k, v in count.items()},
                in_view=in_view, false=false, seconds=seconds, gate_share=covered / seconds,
                false_per_min=60 * false / max(seconds - covered, 1e-9), chance=false / max(seconds - covered, 1e-9) * covered)
