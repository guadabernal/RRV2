"""Freezing for IR: a robot that sees an emitter pulse stands still and looks until the transmission ends.

Every ToF frame goes through a pulse detector (rrv2/sensing/ir.py), one per robot, session and sensor. A
pulse is a rising edge at least `min_rise` (kcps/SPAD) above the zone's background, in a few zones rather
than most of the sensor (a broad change of light). Each pulse starts a hold, or keeps one
going; the hold ends once QUIET_S pass without one (runner.py stands the robot still meanwhile).

On 11_23_1843 (ccac exploring) walls going by raised the ambient gradually, up to about 700, while sharp
blocks of 3000 to 39000 came and went within a frame; on 11_16_1749 and 11_16_1842_2 (68b6 still, LED
tests) a rise of 1000 held through each test and let go 10 s after its last pulse.
"""
from __future__ import annotations

import threading
import time

from rrv2.link.fleet import TOF
from rrv2.sensing.ir import MIN_RISE, PulseDetector

QUIET_S = 10.0          # no pulse for this long: the transmission has ended


class IrHold:
    def __init__(self):
        self.lock = threading.Lock()
        self.enabled, self.min_rise = False, MIN_RISE
        self.decoders = {}          # (robot id, session, sensor) -> PulseDetector
        self.last = {}              # robot id -> (monotonic time of its last pulse, sensor, zones)

    def configure(self, enabled: bool, min_rise: float = MIN_RISE):
        """At each start; the decoders begin afresh."""
        if not min_rise > 0:
            raise ValueError("the IR rise must be positive")
        with self.lock:
            self.enabled, self.min_rise = bool(enabled), float(min_rise)
            self.decoders, self.last = {}, {}

    def feed(self, robot, kind: int, data: dict):
        """Fleet's on_packet, on the robot's link thread."""
        if kind != TOF or not self.enabled:
            return
        with self.lock:
            key = (robot.id, robot.session, data.get("sensor"))
            decoder = self.decoders.get(key)
            if decoder is None:
                decoder = self.decoders[key] = PulseDetector(self.min_rise)
            out = decoder.feed(data)
            if out and out["edges"] and not out["broad"]:
                self.last[robot.id] = (time.monotonic(), data.get("sensor"), out["edges"])

    def last_pulse(self, robot_id: str) -> float | None:
        """Monotonic time of the robot's last pulse."""
        with self.lock:
            last = self.last.get(robot_id)
        return last and last[0]

    def holding(self, robot_id: str, now: float) -> tuple | None:
        """(seconds since the last pulse, sensor, zones) while the robot should stand and look, else None."""
        with self.lock:
            last = self.last.get(robot_id) if self.enabled else None
        if last is None or now - last[0] >= QUIET_S:
            return None
        return now - last[0], last[1], last[2]
