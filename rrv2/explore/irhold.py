"""What a robot does about an IR emitter it sees: stand still (freeze), or turn to put it in the middle of its view (track).

Every ToF frame goes through a pulse detector (rrv2/sensing/ir.py), one per robot, session and sensor. A
pulse is a rising edge at least `min_rise` (kcps/SPAD) above the zone's background, in a few zones rather
than most of the sensor (a broad change of light).

freeze: each pulse starts a hold, or keeps one going; the hold ends once QUIET_S pass without one (runner.py
stands the robot still meanwhile). On 11_23_1843 (ccac exploring) walls going by raised the ambient gradually,
up to about 700, while sharp blocks of 3000 to 39000 came and went within a frame; on 11_16_1749 and
11_16_1842_2 (68b6 still, LED tests) a rise of 1000 held through each test and let go 10 s after its last pulse.

track: a pulse starts a track, and from then every frame with lit zones says where the brightest of them is:
which way to turn so that it falls on the forward sensor's axis (runner.py turns the robot, watches for a
while and carries on). The way is kept as a heading by the IMU, so it stands while the LED is dark between
flashes and while the map is corrected.

With `gate`, and the emitter driver playing a scheme (rrv2/emitters/link.py), a pulse counts only if an LED was
switched on in the GATE_S before the frame that shows it arrived. A robot's own ToF light off a close shiny
surface (metal extrusions; the six false freezes of 11_23_1938) rises when the robot turns, not when an LED
does, so it is not in step. An LED that was already lit when it came into view is passed over until its next
flash, which is why the gate is only for schemes that flash. Once a track is under way every lit zone counts.
"""
from __future__ import annotations

import math
import threading
import time

import numpy as np

from rrv2.link.fleet import TOF
from rrv2.sensing.ir import MIN_RISE, PulseDetector
from rrv2.sensing.odometry import wrap
from rrv2.sensing.pointcloud import FOV_DEG, rotation

QUIET_S = 10.0          # freeze: no pulse for this long, and the transmission has ended
GATE_S = 0.45           # a frame arrives up to this long after the LED it shows came on: 0.1 s of ranging, a zone a frame late
                        # (shape/data/notes.md), the packet's trip, and the PC's own delays
MODES = ("off", "freeze", "track")
STEP = math.radians(FOV_DEG / 8)


def bearing(mount, rise) -> tuple[float, int]:
    """(which way the brightest light is, counter-clockwise from the robot's front, radians; its zone), from
    one sensor's rise over background in each of its 64 zones: the centroid of the 3 x 3 zones round the
    brightest, as shape/analysis/stand.py `geometric` takes a footprint's."""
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
        self.mode, self.min_rise, self.gate = "off", MIN_RISE, False
        self.emitter = None         # rrv2/emitters/link.py Emitter, for the gate: set by the server
        self.heading = None         # robot id -> its heading by the IMU now (World.odometry_heading): set by the mission
        self.decoders = {}          # (robot id, session, sensor) -> PulseDetector
        self.last = {}              # robot id -> (monotonic time of its last pulse, sensor, zones)
        self.sights = {}            # robot id -> the latest frame with lit zones (`sight`)
        self.passed = {}            # robot id -> pulses the gate passed over

    @property
    def enabled(self) -> bool:
        return self.mode != "off"

    def configure(self, mode="off", min_rise: float = MIN_RISE, gate: bool = False):
        """At each start; the decoders begin afresh. `mode`: off, freeze or track (True and False still mean
        freeze and off)."""
        mode = {True: "freeze", False: "off"}.get(mode, mode)
        if mode not in MODES:
            raise ValueError(f"what to do about IR is one of {', '.join(MODES)}")
        if not min_rise > 0:
            raise ValueError("the IR rise must be positive")
        with self.lock:
            self.mode, self.min_rise, self.gate = mode, float(min_rise), bool(gate)
            self.decoders, self.last, self.sights, self.passed = {}, {}, {}, {}

    def gated(self) -> bool:
        """The gate is asked for and there is a flashing scheme to be in step with."""
        return bool(self.gate and self.emitter is not None and self.emitter.flashing())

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
            if not out or out["broad"]:
                return
            now = time.monotonic()
            if out["edges"]:
                if self.gated() and not self.emitter.rose_within(GATE_S):
                    self.passed[robot.id] = self.passed.get(robot.id, 0) + 1
                else:
                    self.last[robot.id] = (now, data.get("sensor"), out["edges"])
            mount = robot.profile.tof_mounts.get(data.get("sensor"))
            if self.mode == "track" and mount is not None and out["on"].any():
                lit = np.where(out["on"], out["rise"], 0.0)
                peak = float(lit.max())
                old = self.sights.get(robot.id)
                # Several sensors can see it in one round of frames: the one that sees it brightest says where it is.
                if old is None or now - old["at"] > 0.15 or peak >= old["peak"]:
                    way, zone = bearing(mount, lit)
                    heading = self.heading(robot.id) if self.heading else None
                    self.sights[robot.id] = dict(at=now, sensor=data.get("sensor"), zone=zone, bearing=way, peak=peak,
                                                 target=None if heading is None else wrap(heading + way))

    def last_pulse(self, robot_id: str) -> float | None:
        """Monotonic time of the robot's last pulse."""
        with self.lock:
            last = self.last.get(robot_id)
        return last and last[0]

    def holding(self, robot_id: str, now: float) -> tuple | None:
        """Freeze: (seconds since the last pulse, sensor, zones) while the robot should stand and look, else None."""
        with self.lock:
            last = self.last.get(robot_id) if self.mode == "freeze" else None
        if last is None or now - last[0] >= QUIET_S:
            return None
        return now - last[0], last[1], last[2]

    def sight(self, robot_id: str) -> dict | None:
        """Track: the latest frame that showed something lit: `at` (monotonic), `sensor`, `zone`, `bearing` (from
        the robot's front, radians), `peak` (kcps/SPAD over background) and `target`, the heading by the IMU
        that puts it straight ahead."""
        with self.lock:
            return self.sights.get(robot_id) if self.mode == "track" else None

    def status(self, robot_id: str) -> dict:
        with self.lock:
            return dict(passed=self.passed.get(robot_id, 0))
