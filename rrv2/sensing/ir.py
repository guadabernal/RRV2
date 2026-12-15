"""IR emitters in the ambient IR every ToF frame carries: when a zone's ambient rises sharply over its own background.

PulseDetector follows one ToF sensor of one robot session, frame by frame, and says how far each zone's
ambient is over its background, which zones count as lit, and whether most of the sensor changed at once (the
room's light, not an emitter). rrv2/explore/irhold.py runs it live. Which LED a light is, is read from the
light's pattern over time (rrv2/sensing/beacons.py).

A sensor does not read its zones at the same moment: of the zones one pulse lights, some show it a ToF frame
(100 ms) after the others, the same zones most times (11_16_1749, and the runs of 2026-11-23). A pulse is
timed no better than that.
"""
from __future__ import annotations

from collections import deque
import math

import numpy as np

MIN_RISE = 1000.0           # kcps/SPAD over the zone's background: at 850 a robot's own ToF light off a wall 6 to 10 cm
                            # away set it off (8 times in 11_23_1914 and 11_23_1938); at 1300 nothing but the emitter did
NOISE_TIMES = 6.0           # ...and at least this many times the zone's dark noise
STAY_ON = 0.35              # a lit zone stays lit down to this share of the rise
WARMUP_FRAMES = 5           # frames before anything counts: the background is not known yet
BACKGROUND_MS = 6000        # the background is the dim end of each zone's last frames, this far back
BROAD_ZONES = 32            # more zones than this lit: the light changed, not an emitter


class PulseDetector:
    """One (robot session, ToF sensor). `feed` takes every raw frame, including ones with no valid range."""

    def __init__(self, min_rise: float = MIN_RISE):
        if not (math.isfinite(min_rise) and min_rise > 0):
            raise ValueError("the IR rise must be positive")
        self.min_rise = float(min_rise)
        self.on = np.zeros(64, bool)
        self.recent: deque = deque()        # (device ms, ambient) of the last BACKGROUND_MS
        self.baseline = None
        self.last_ms = self.last_raw = self.last_seq = None
        self.frames = 0

    def feed(self, frame: dict) -> dict | None:
        """What this frame shows: `ms` (device time, unwrapped), `on` (64 zones lit), `edges` (the zones that
        came on in it), `rise` (each zone's ambient over its background) and `broad` (most of the sensor lit).
        None for a frame that cannot be used: malformed, a repeat, or out of order."""
        try:
            values = np.asarray(frame["amb"], dtype=float)
            raw, seq = int(frame["esp_millis"]) & 0xffffffff, int(frame["seq"]) & 0xffffffff
        except (KeyError, TypeError, ValueError, OverflowError):
            return None
        if values.shape != (64,) or not np.isfinite(values).all() or (values < 0).any():
            return None
        if self.last_ms is None:
            now = float(raw)
        else:
            dseq, dt = (seq - self.last_seq) & 0xffffffff, (raw - self.last_raw) & 0xffffffff
            if dseq == 0 or dt == 0 or dseq >= 0x80000000 or dt >= 0x80000000:
                return None
            now = self.last_ms + dt
        self.last_ms, self.last_raw, self.last_seq = now, raw, seq
        self.frames += 1

        # The background follows each zone's dim frames, never its bright ones.
        self.recent.append((now, values))
        while now - self.recent[0][0] > BACKGROUND_MS:
            self.recent.popleft()
        hist = np.stack([v for _, v in self.recent])
        low = np.quantile(hist, .15, axis=0)
        self.baseline = low if self.baseline is None else np.where(low < self.baseline, low, .98 * self.baseline + .02 * low)
        dim = np.where(hist <= np.median(hist, axis=0), hist, np.nan)
        noise = np.maximum(1., 1.4826 * np.nanmedian(np.abs(dim - low), axis=0))
        threshold = np.maximum(self.min_rise, NOISE_TIMES * noise)
        rise = np.maximum(values - self.baseline, 0.)
        ready = self.frames >= WARMUP_FRAMES
        on = ready & (rise >= threshold * np.where(self.on, STAY_ON, 1.0))
        edges = np.flatnonzero(on & ~self.on)
        self.on = on
        glow = ready & ((rise >= np.maximum(self.min_rise * STAY_ON, 2.5 * noise)) | on)     # pulse tails and half-lit frames too
        return dict(ms=now, on=on, edges=[int(z) for z in edges], rise=rise, broad=bool(glow.sum() > BROAD_ZONES))
