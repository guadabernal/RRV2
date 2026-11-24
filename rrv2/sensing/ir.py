"""IR emitters in the ambient IR every ToF frame carries: when one pulses, in which zones, and which LED it is.

PulseDetector follows one ToF sensor of one robot session, frame by frame, and says when a zone's ambient
rises sharply over its own background: an emitter coming on. Freezing for IR (rrv2/explore/irhold.py) runs
it live; shape/analysis/freezes.py runs it again over a capture, on the same frames in the same order.

read_frames finds the emitters' 15-bit frames (shape/transmitter/) in what a detector saw and says which LED
sent each. On 11_23_1938 and 11_23_2138, against a red LED in the phone video switching with the IR LEDs, the
zone that saw an emitter matched one LED's frame on 98 to 100% of its ToF frames and any other on 75 to 83%.

A sensor does not read its zones at the same moment: of the zones one pulse lights, some show it a ToF frame
(100 ms) after the others, the same zones most times (11_16_1749, and the freezes of 2026-11-23). A pulse is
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

# The emitters' frames (shape/transmitter/continuous_codes and burst_codes): sync 111, 0, a 10-bit payload of
# even parity with no 111 in it, 0; payloads at least 4 bits apart. LED n is on pin n + 2.
FRAMES = ("111000000000110", "111000000011000", "111000001100000", "111000010101010", "111000010110100")
BIT_S = 0.5
SYNC_S = (1.2, 1.9)         # only the sync is lit this long (1.5 s); a payload's 11 is lit 1.0 s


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


def read_frames(t, on) -> list[dict]:
    """The emitters' frames in what one sensor saw: `t` (N) seconds, `on` (N, 64) each zone lit (PulseDetector).

    A sync is a lit stretch as long as SYNC_S in the zones that came on at its start, or the ones touching them.
    From its start the 15 bits are read BIT_S apart, each from the samples in its middle, and matched to FRAMES.
    Each: `start` (s), `known` (when the whole frame is in), `word` (? for a bit with no sample), `led` (None
    unless the word is within one bit of a frame, two bits nearer it than any other, at most two bits unread),
    `errors`, `zones`."""
    t, on = np.asarray(t, float), np.asarray(on, bool)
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
            if j < len(t) and SYNC_S[0] <= t[j - 1] - t[i] + step <= SYNC_S[1]:
                start = 0.5 * ((t[i] - step / 2) + (t[j] - step / 2 - 3 * BIT_S))      # from its rise, and from its fall
                word = ""
                for k in range(len(FRAMES[0])):
                    inside = (t >= start + k * BIT_S + 0.1) & (t <= start + (k + 1) * BIT_S - 0.1)
                    word += "?" if not inside.any() else "1" if lit[inside].mean() > 0.5 else "0"
                wrong = [sum(a != b for a, b in zip(word, frame) if a != "?") for frame in FRAMES]
                best = int(np.argmin(wrong))
                sure = wrong[best] <= 1 and word.count("?") <= 2 and sorted(wrong)[1] - wrong[best] >= 2
                found.append(dict(start=float(start), known=float(start + len(word) * BIT_S), word=word,
                                  led=best if sure else None, errors=wrong[best], zones=[int(z) for z in zones]))
                i = j
                continue
        i += 1
    return found
