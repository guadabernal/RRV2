"""What a robot does about an IR emitter it sees: turn to put it in the middle of its view, watch it, and carry on.

Every ToF frame goes through a pulse detector (rrv2/sensing/ir.py), one per robot, session and sensor, which
says how far each zone's ambient is over its own background, and whether most of the sensor changed at once (a
change of the room's light, which is not an emitter).

track: a pulse starts a track, and from then every frame with lit zones says where the brightest of them is:
which way to turn so that it falls on the forward sensor's axis (runner.py turns the robot, watches for a
while and carries on). The way is kept as a heading by the IMU, so it stands while the LED is dark between
flashes and while the map is corrected.

A pulse counts only when the light lasts: lit along the same bearing in two frames running (rrv2/sensing/beacons.py
holds each light on its bearing as the robot turns). A robot's own ToF light off a close shiny surface (metal
extrusions; six times in 11_23_1938, and the false track of 12_14_1721) is one frame long, and every bit an
LED sends is two frames or more. Nothing here knows when the emitter switches: the robot and the LEDs share no clock.

With the LEDs' code book (`configure(patterns=...)`: what each LED flashes, the one thing the robot is told of them)
every light is also read as it is watched: `sight` says which LED it is once that can be said, or that it follows
no LED's pattern, and `named` lists the LEDs read so far with the bearings they were read along. A track then ends
as soon as its LED has a name, and a light with no pattern is left.
"""
from __future__ import annotations

import math
import threading
import time

import numpy as np

from rrv2.link.fleet import TOF
from rrv2.sensing import beacons
from rrv2.sensing.ir import MIN_RISE, PulseDetector
from rrv2.sensing.odometry import wrap
from rrv2.sensing.pointcloud import DEFAULT_HZ, FOV_DEG, rotation

READ_EVERY = 4          # a light being watched is read again every this many frames
READ_FROM = 12          # ...once it has this many
MODES = ("off", "track")
STEP = math.radians(FOV_DEG / 8)


def bearing(mount, rise) -> tuple[float, int]:
    """(which way the brightest light is, counter-clockwise from the robot's front, radians; its zone), from
    one sensor's rise over background in each of its 64 zones: the centroid of the 3 x 3 zones round the
    brightest."""
    grid = np.asarray(rise, float).reshape(8, 8)
    r, c = np.unravel_index(int(np.argmax(grid)), grid.shape)
    rows, cols = np.arange(max(0, r - 1), min(8, r + 2)), np.arange(max(0, c - 1), min(8, c + 2))
    w = grid[np.ix_(rows, cols)]
    w = np.where(w > 0.05 * grid[r, c], w, 0.0)
    left = float((w * (rows[:, None] - 3.5)).sum() / w.sum()) * STEP
    up = float((w * (3.5 - cols[None, :])).sum() / w.sum()) * STEP
    R, s = rotation(mount), (1.0, math.tan(left), math.tan(up))
    return math.atan2(sum(R[1][k] * s[k] for k in range(3)), sum(R[0][k] * s[k] for k in range(3))), int(8 * r + c)


class IrHold:
    def __init__(self):
        self.lock = threading.Lock()
        self.mode, self.min_rise = "off", MIN_RISE
        self.patterns = None        # beacons.Patterns: the LEDs' code book, all the robot knows of them. None: lights are not read
        self.heading = None         # robot id -> its heading by the IMU now (World.odometry_heading): set by the mission
        self.decoders = {}          # (robot id, session, sensor) -> PulseDetector
        self.curves = {}            # (robot id, session, sensor) -> beacons.Curves: each light held on its bearing
        self.last = {}              # robot id -> (monotonic time of its last pulse, sensor, zones)
        self.sights = {}            # robot id -> the latest frame with lit zones (`sight`)
        self.clock = {}             # robot id -> where the emitter's clock stands by the robot's, from the last light read alone
        self.names = {}             # robot id -> the LEDs read: dicts of at, led, how, fit, sensor, bearing (world), up, peak

    def configure(self, mode="off", min_rise: float = MIN_RISE, patterns: beacons.Patterns | None = None):
        """At each start; everything begins afresh. `mode`: off or track. `patterns`: the LEDs' code book, to read the lights by."""
        if mode not in MODES:
            raise ValueError(f"what to do about IR is one of {', '.join(MODES)}")
        if not min_rise > 0:
            raise ValueError("the IR rise must be positive")
        with self.lock:
            self.mode, self.min_rise, self.patterns = mode, float(min_rise), patterns
            self.decoders, self.curves, self.last, self.sights, self.clock, self.names = {}, {}, {}, {}, {}, {}

    def read_s(self) -> float:
        """How long a light must be watched before it can be read alone, seconds; 0 with no code book."""
        p = self.patterns
        return 0.0 if p is None else p.period + (beacons.EXTRA_BITS + 1) * (p.bit_s or 0.3)

    def word_s(self) -> float:
        """How long the LEDs' longest word lasts, and a frame either side, seconds; 0 with no code book."""
        return 0.0 if self.patterns is None else self.patterns.period + 0.2

    def feed(self, robot, kind: int, data: dict):
        """Fleet's on_packet, on the robot's link thread."""
        if kind != TOF or self.mode == "off":
            return
        with self.lock:
            key = (robot.id, robot.session, data.get("sensor"))
            decoder = self.decoders.get(key)
            if decoder is None:
                decoder = self.decoders[key] = PulseDetector(self.min_rise)
            out = decoder.feed(data)
            mount = robot.profile.tof_mounts.get(data.get("sensor"))
            if not out or mount is None:
                return
            now = time.monotonic()
            heading = self.heading(robot.id) if self.heading else None
            curves = self.curves.get(key)
            if curves is None:
                curves = self.curves[key] = beacons.Curves(*beacons.zone_angles(mount), self.patterns.dark_s() if self.patterns else beacons.DARK_S)
            hz = float(data.get("ranging_hz") or DEFAULT_HZ)
            curves.add(out["ms"] / 1000, out["rise"], out["rise"] >= beacons.DETECT, heading or 0.0, out["broad"])
            curves.done.clear()
            for c in curves.live:
                n = len(c["lit"])
                if n >= 2 and c["lit"][-1] and c["lit"][-2] and (n == 2 or not c["lit"][-3]) and max(c["y"][-2:]) >= self.min_rise:
                    self.last[robot.id] = (now, data.get("sensor"), [z for z in c["zone"][-2:]])        # it has lasted: a pulse
                if self.patterns is not None and "read" not in c and n >= READ_FROM and n % READ_EVERY == 0:
                    self._read(robot.id, data.get("sensor"), c, hz, now)
            if out["broad"]:
                return
            if self.mode == "track" and out["on"].any():
                lit = np.where(out["on"], out["rise"], 0.0)
                peak = float(lit.max())
                old = self.sights.get(robot.id)
                # Several sensors can see it in one round of frames: the one that sees it brightest says where it is.
                if old is None or now - old["at"] > 0.15 or peak >= old["peak"]:
                    way, zone = bearing(mount, lit)
                    target = None if heading is None else wrap(heading + way)
                    curve = None if target is None else min(curves.live, key=lambda c: abs(wrap(c["bearing"] - target)), default=None)
                    if curve is not None and abs(wrap(curve["bearing"] - target)) > math.radians(beacons.JOIN_DEG):
                        curve = None
                    self.sights[robot.id] = dict(at=now, sensor=data.get("sensor"), zone=zone, bearing=way, peak=peak, target=target,
                                                 led=curve and curve.get("read", {}).get("led"), verdict=curve and curve.get("verdict"),
                                                 curve_s=curve["t"][-1] - curve["t"][0] if curve else 0.0)

    def _read(self, robot_id: str, sensor, c: dict, hz: float, now: float):
        """Whose light a curve is, if that can be said yet (with the lock held)."""
        r = beacons.tell(self.patterns, beacons.recent(c, self.patterns), hz, self.clock.get(robot_id))
        how = r["how"]
        c["verdict"] = r["why"]
        if r["led"] is None:
            return
        if how == "alone" and self.patterns.in_step:
            self.clock[robot_id] = r["shift"]
        c["read"] = dict(led=r["led"], how=how, fit=round(r["fit"], 2))
        self.names.setdefault(robot_id, []).append(dict(at=now, led=r["led"], how=how, fit=round(r["fit"], 2), sensor=sensor, bearing=c["bearing"],
                                                        up=c["up"], peak=max(y for y, lit in zip(c["y"], c["lit"]) if lit)))

    def last_pulse(self, robot_id: str) -> float | None:
        """Monotonic time of the robot's last pulse."""
        with self.lock:
            last = self.last.get(robot_id)
        return last and last[0]

    def sight(self, robot_id: str) -> dict | None:
        """Track: the latest frame that showed something lit: `at` (monotonic), `sensor`, `zone`, `bearing` (from
        the robot's front, radians), `peak` (kcps/SPAD over background), `target`, the heading by the IMU that
        puts it straight ahead, and of the light along it `led` (once read), `verdict` (why it is not read yet:
        beacons.decode's `why`) and `curve_s` (how long it has been followed)."""
        with self.lock:
            return self.sights.get(robot_id) if self.mode == "track" else None

    def named(self, robot_id: str) -> list:
        """The LEDs this robot has read, in the order it read them."""
        with self.lock:
            return list(self.names.get(robot_id, []))
