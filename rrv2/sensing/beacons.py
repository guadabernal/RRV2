"""Reading IR beacons that share no clock with the robot: which LED a light is, from the light alone.

The LEDs of a vine are driven by one controller, so they keep time with each other, but not with the robot:
in the field the two are separate systems. What they share is fixed in advance: the code book (what each LED
flashes, over and over, and how long a bit lasts). Each LED repeats its own word, and the words are chosen so
that no turn of one is near any turn of another (rrv2/emitters/schemes.py `words`: a cyclically permutable
code, Gilbert 1963, as CoBe and the UVDAR markers use). So a stretch of any LED's light one word long, begun
anywhere, is that LED's and nobody else's: there is no start mark to wait for and no silence between words.

Three steps (shape/beacons.md has the reading behind them and the trials):

Curves   A lit zone starts a light curve at the bearing, in the world, that it looks along. From then every
         frame adds what is seen along that bearing, lit or dark, while the robot turns and moves: the robot's
         own heading says which zone looks that way now. A zone alone cannot hold a beacon through its dark
         bits, and loses it when the robot turns.
decode   The curve is held against every LED's pattern at every shift in time (a bank of matched filters: the
         correlation of the curve with the share of each frame the LED would be lit). It is given an LED's
         identity only when it follows that LED's pattern well, better than any other LED's by a margin, over
         at least a word and two bits; otherwise it is refused, and the robot keeps listening. A steady light,
         or one frame of the robot's own ToF light off something shiny, follows no pattern.
clock    A curve once read says where the emitter's clock stands, for every LED of the vine (they keep time
         together). With that, a later curve needs only a few bits to be told from the others: `read` holds
         the shift it last found and reads short curves against it. `clock` gives the shift over a whole run
         (the two clocks drift apart about 0.3 ms a second), from which leds.Timeline.of_reading rebuilds
         the emitter's schedule without the emitter's own record.

A floor that shines gives each LED a second light below it, at the same bearing, flashing the same word
(12_14_1739: four of them, 14 to 20 degrees lower): it reads as the LED and points the same way.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math

import numpy as np
from scipy import ndimage

from rrv2.sensing.ir import BACKGROUND_MS, BROAD_ZONES, NOISE_TIMES
from rrv2.sensing.pointcloud import READ_MS, zone_rays

DETECT = 300.0          # kcps/SPAD over the zone's dim level: lit. Under the 1000 a pulse needs (ir.py): a curve asks for a
                        # pattern before anything is done about it, so a weak light costs nothing
JOIN_DEG = 7.0          # a lit zone this near a curve's bearing is that curve's (a zone is 5.6 degrees)
VIEW_DEG = 4.5          # a bearing this near a zone's centre is in view
DARK_S = 4.0            # a curve ends when nothing has been lit along it for this long, or the longest an LED of the book is dark and a second
OUT_S = 1.5             # ...or when its bearing has been out of every zone's view for this long
MIN_LIT = 3             # lit frames before a curve is worth reading
FIT = 0.8               # the correlation with an LED's pattern that counts as following it
MARGIN = 0.15           # ...and how far the next LED's best must be below it
EXTRA_BITS = 2          # read alone, a curve must span a word and this many bits (two periods of the LED's own, for LEDs that keep different periods)
CLOCK_BITS = 8          # read against a clock already found, this many bits
CLOCK_MARGIN = 0.25     # ...and a wider margin: at 0.15 and 0.2 a curve in 40 was given a neighbour's name, at 0.25 none (shape/beacons.md)
CLOCK_S = 0.1           # ...within this of the shift last found
MIN_CHANGES = 4         # changes between lit and dark a curve read alone must show; 2 against the clock
LISTEN_WORDS = 4        # a light still being watched is read from this many of its last words
STEP_S = 0.02           # the shifts tried, this far apart


def wrap(a):
    return (a + np.pi) % (2 * np.pi) - np.pi


def zone_angles(mount) -> tuple[np.ndarray, np.ndarray]:
    """Each of a sensor's 64 zones: the way it looks in the robot's frame (azimuth, elevation; radians)."""
    v = np.array([ray for ray, _ in zone_rays(mount, 8)])
    return np.arctan2(v[:, 1], v[:, 0]), np.arctan2(v[:, 2], np.hypot(v[:, 0], v[:, 1]))


def dim_level(amb: np.ndarray, hz: float) -> np.ndarray:
    """Each zone's level with nothing lit, from the ambient alone: the dim end of the frames round it."""
    return ndimage.percentile_filter(amb, 15, size=(max(3, int(BACKGROUND_MS / 1000 * hz)) | 1, 1), mode="nearest")


class Patterns:
    """The code book: LED -> what it flashes, over and over (its period, and when in it the LED is lit). Every
    LED's period starts at the emitter's nought."""

    def __init__(self, leds: dict, name: str = "", words: dict | None = None, bit_s: float | None = None, read_s: float | None = None):
        self.name, self.words, self.bit_s, self.leds = name, words, bit_s, {}
        self.read_s = read_s        # how long a curve read alone must span, when it is not a period and two bits (LEDs lit only part of the cycle)
        for led, (period, spans) in leds.items():
            edges = np.array(sorted({0.0, float(period)} | {float(v) for span in spans for v in span}))
            middle = (edges[:-1] + edges[1:]) / 2
            on = np.array([any(a <= m < b for a, b in spans) for m in middle], bool)
            self.leds[led] = (float(period), edges, np.concatenate([[0.0], np.cumsum(on * np.diff(edges))]), sorted(spans))

    @classmethod
    def of_words(cls, words: dict, bit_s: float, name: str = "") -> "Patterns":
        """LED -> its word as text ("0010011101"), sent a bit every `bit_s`, over and over."""
        leds = {}
        for led, word in words.items():
            spans, i = [], 0
            while i < len(word):
                j = i
                while j < len(word) and word[j] == "1":
                    j += 1
                if j > i:
                    spans.append((i * bit_s, j * bit_s))
                i = max(j, i + 1)
            leds[led] = (len(word) * bit_s, spans)
        return cls(leds, name, {led: str(word) for led, word in words.items()}, float(bit_s))

    @classmethod
    def of_scheme(cls, scheme: dict) -> "Patterns":
        """From a scheme as rrv2/emitters/schemes.py builds it (and a capture records it): its code book, not its timing."""
        if scheme.get("codes") and scheme.get("params", {}).get("bit_ms") and not scheme["params"].get("pause_ms"):
            return cls.of_words({int(led): word for led, word in scheme["codes"].items()}, scheme["params"]["bit_ms"] / 1000, scheme["name"])
        spans, at = {int(led): [] for led in scheme["leds"]}, 0.0
        for mask, ms in scheme["steps"]:
            for led in spans:
                if mask >> led & 1:
                    if spans[led] and abs(spans[led][-1][1] - at) < 1e-9:
                        spans[led][-1] = (spans[led][-1][0], at + ms / 1000)
                    else:
                        spans[led].append((at, at + ms / 1000))
            at += ms / 1000
        return cls({led: (at, s) for led, s in spans.items()}, scheme.get("name", ""))

    @property
    def period(self) -> float:
        return max(p[0] for p in self.leds.values())

    @property
    def in_step(self) -> bool:
        """Every LED has the same period: one shift in time places them all."""
        return len({round(p[0], 6) for p in self.leds.values()}) == 1

    @property
    def readable(self) -> bool:
        """Some LED's light can be told from the others' with no clock: not so when all flash alike in turn."""
        shapes = {}
        for led, (period, _, _, spans) in self.leds.items():
            first = spans[0][0] if spans else 0.0
            shapes.setdefault((round(period, 6), tuple((round(a - first, 6), round(b - first, 6)) for a, b in spans)), []).append(led)
        return any(len(v) == 1 for v in shapes.values())

    def lit(self, led, t) -> np.ndarray:
        period, edges, total, _ = self.leds[led]
        t = np.asarray(t, float)
        return np.floor(t / period) * total[-1] + np.interp(np.mod(t, period), edges, total)

    def share(self, led, t0, t1) -> np.ndarray:
        """The share of t0..t1 (the emitter's time) the LED is lit."""
        return (self.lit(led, t1) - self.lit(led, t0)) / np.maximum(np.asarray(t1, float) - np.asarray(t0, float), 1e-9)

    def longest_dark(self, led) -> float:
        period, _, _, spans = self.leds[led]
        if not spans:
            return period
        return max(spans[(i + 1) % len(spans)][0] + (period if i == len(spans) - 1 else 0.0) - spans[i][1] for i in range(len(spans)))

    def dark_s(self) -> float:
        """How long a curve waits in the dark before it ends."""
        return min(max(self.longest_dark(led) for led in self.leds) + 1.0, DARK_S)

    def changes(self, shift_at, t0: float, t1: float) -> list[tuple[float, list]]:
        """(time, LEDs lit from then) over t0..t1 by the robot's clock, the emitter's nought at `shift_at(t)`."""
        out = []
        for led, (period, _, _, spans) in self.leds.items():
            first = math.floor((t0 - shift_at(t0)) / period) - 1
            for n in range(first, math.ceil((t1 - shift_at(t1)) / period) + 2):
                for a, b in spans:
                    for at, lit in ((n * period + a, True), (n * period + b, False)):
                        t = at + shift_at(t0)
                        for _ in range(3):                  # the shift is a slow line in time: settle on the moment it holds at
                            t = at + shift_at(t)
                        if t0 - period <= t <= t1 + period:
                            out.append((t, led, lit))
        out.sort()
        lit, changes = set(), [(t0 - self.period, [])]
        for t, led, on in out:
            (lit.add if on else lit.discard)(led)
            if changes and abs(changes[-1][0] - t) < 1e-6:
                changes[-1] = (t, sorted(lit))
            else:
                changes.append((t, sorted(lit)))
        return changes


class Curves:
    """A sensor's light curves, built a frame at a time (`add`), each held on its bearing in the world."""

    def __init__(self, az: np.ndarray, el: np.ndarray, dark_s: float = DARK_S, out_s: float = OUT_S):
        self.az, self.el, self.dark_s, self.out_s = np.asarray(az, float), np.asarray(el, float), dark_s, out_s
        self.live, self.done, self.frames = [], [], 0

    def add(self, t: float, rise: np.ndarray, lit: np.ndarray, heading: float, broad: bool = False) -> list[dict]:
        """One frame: `rise` (64) over the dim level, `lit` (64) the zones that count as lit, the robot's heading.
        Returns the curves that ended with it."""
        i, self.frames = self.frames, self.frames + 1
        toward = heading + self.az
        grid = np.where(lit, rise, -np.inf).reshape(8, 8)
        peaks = [] if broad else [int(z) for z in np.flatnonzero((grid >= ndimage.maximum_filter(grid, size=3, mode="constant", cval=-np.inf)).reshape(64) & lit)]
        peaks.sort(key=lambda z: -rise[z])
        taken = set()
        for z in peaks:
            best, near = None, math.radians(JOIN_DEG)
            for c in self.live:
                d = math.hypot(wrap(toward[z] - c["bearing"]), self.el[z] - c["up"])
                if id(c) not in taken and d < near:
                    best, near = c, d
            if best is None:
                best = dict(i=[], t=[], y=[], lit=[], az=[], el=[], zone=[], bearing=toward[z], up=self.el[z], last_lit=t, last_in=t)
                self.live.append(best)
            taken.add(id(best))
            best.update(bearing=float(toward[z]), up=float(self.el[z]), last_lit=t, last_in=t)
            for key, value in (("i", i), ("t", t), ("y", float(rise[z])), ("lit", True), ("az", float(toward[z])), ("el", float(self.el[z])), ("zone", z)):
                best[key].append(value)
        ended, live = [], []
        for c in self.live:
            if id(c) not in taken:
                off = np.hypot(wrap(toward - c["bearing"]), self.el - c["up"])
                z = int(np.argmin(off))
                inside = bool(off[z] <= math.radians(VIEW_DEG)) and not broad
                for key, value in (("i", i), ("t", t), ("y", float(rise[z]) if inside else math.nan), ("lit", False), ("az", c["bearing"]), ("el", c["up"]),
                                   ("zone", z if inside else -1)):
                    c[key].append(value)
                if inside:
                    c["last_in"] = t
            (ended if t - c["last_lit"] > self.dark_s or t - c["last_in"] > self.out_s else live).append(c)
        self.live = live
        self.done += ended
        return ended

    def finish(self) -> list[dict]:
        self.done, self.live = self.done + self.live, []
        return self.done


def trimmed(curve: dict) -> dict | None:
    """A curve as arrays, to its last lit frame; None if it was lit too little to read."""
    lit = np.array(curve["lit"], bool)
    if lit.sum() < MIN_LIT:
        return None
    last = int(np.flatnonzero(lit)[-1]) + 1
    return {key: np.array(curve[key][:last]) for key in ("i", "t", "y", "lit", "az", "el", "zone")}


def light_curves(t, amb, heading, az, el, hz: float = 10.0, dark_s: float = DARK_S) -> list[dict]:
    """A sensor's light curves over a whole recording: `t` (N) when each frame was read out, `amb` (N, 64),
    `heading` (N) the robot's, `az`, `el` (64) the zones' directions (`zone_angles`). Each: `i` (frames), `t`,
    `y` (the rise along its bearing; nan while out of view), `lit`, `az` (its bearing in the world), `el`, `zone`."""
    amb = np.asarray(amb, float)
    rise = amb - dim_level(amb, hz)
    noise = np.maximum(1.0, 1.4826 * np.median(np.abs(rise - np.median(rise, axis=0)), axis=0))
    lit = rise >= np.maximum(DETECT, NOISE_TIMES * noise)
    broad = lit.sum(axis=1) > BROAD_ZONES
    curves = Curves(az, el, dark_s)
    for i in range(len(t)):
        curves.add(float(t[i]), rise[i], lit[i], float(heading[i]), bool(broad[i]))
    return [c for c in map(trimmed, curves.finish()) if c is not None]


def soften(y: np.ndarray, hz: float, span_s: float = 2.0) -> np.ndarray:
    """A curve as a share of its lit level nearby, 0 to 1: how bright an LED looks changes as the robot moves."""
    top = ndimage.maximum_filter1d(np.where(np.isfinite(y), y, 0.0), size=max(3, int(span_s * hz)) | 1, mode="nearest")
    return np.clip(np.where(np.isfinite(y), y, 0.0) / np.maximum(0.7 * top, DETECT), 0.0, 1.0)


def decode(patterns: Patterns, curve: dict, hz: float = 10.0, shift: float | None = None) -> dict:
    """Whose light a curve is: `led` (None: refused), `why` it was refused, `fit` (the best LED's correlation),
    `next` (the next LED's), `best`, `shift` (the emitter's nought, by the robot's clock, modulo the LED's
    period), `span` (s) and `changes`. With `shift` (a clock already found) only shifts near it are tried and
    less is asked: a few bits, not a word."""
    end = np.asarray(curve["t"], float) - READ_MS / 1000
    start = end - 1.0 / hz
    seen = np.isfinite(curve["y"])
    out = dict(led=None, why="too short", fit=0.0, next=0.0, best=None, shift=None, span=0.0, changes=0)
    if seen.sum() < 6:
        return out
    y = soften(np.asarray(curve["y"], float), hz)[seen]
    out["span"] = float(end[seen][-1] - start[seen][0])
    out["changes"] = int(np.abs(np.diff((y > 0.5).astype(int))).sum())
    y = y - y.mean()
    spread = y.std()
    if spread < 1e-6:
        out["why"] = "steady"
        return out
    found = {}
    for led, (period, *_) in patterns.leds.items():
        shifts = np.arange(0.0, period, STEP_S) if shift is None else np.arange(shift - CLOCK_S, shift + CLOCK_S + STEP_S / 2, STEP_S)
        p = patterns.share(led, start[seen][None, :] - shifts[:, None], end[seen][None, :] - shifts[:, None])
        p = p - p.mean(axis=1, keepdims=True)
        flat = p.std(axis=1)
        rho = np.where(flat > 0.05, (p * y[None, :]).mean(axis=1) / np.maximum(flat * spread, 1e-9), -1.0)
        j = int(np.argmax(rho))
        found[led] = (float(rho[j]), float(shifts[j] % period))
    order = sorted(found, key=lambda led: -found[led][0])
    best = order[0]
    out.update(best=best, fit=found[best][0], next=found[order[1]][0] if len(order) > 1 else -1.0, shift=found[best][1])
    bit = patterns.bit_s or 0.3
    need = (CLOCK_BITS * bit if shift is not None else patterns.read_s if patterns.read_s
            else patterns.leds[best][0] + EXTRA_BITS * bit if patterns.in_step else 2 * patterns.leds[best][0])
    if out["changes"] < (2 if shift is not None else MIN_CHANGES):
        out["why"] = "too few changes"
    elif out["span"] < need:
        out["why"] = "too short"
    elif out["fit"] < FIT:
        out["why"] = "follows no pattern"
    elif out["fit"] - out["next"] < (MARGIN if shift is None else CLOCK_MARGIN):
        out["why"] = "two LEDs fit"
    else:
        out.update(led=best, why=None)
    return out


def recent(curve: dict, patterns: Patterns) -> dict:
    """The last LISTEN_WORDS periods of a curve: what a light being watched is read from, however long it has been followed."""
    n = max(0, int(np.searchsorted(curve["t"], curve["t"][-1] - LISTEN_WORDS * patterns.period)))
    return curve if n == 0 else {key: curve[key][n:] for key in ("t", "y")}


def tell(patterns: Patterns, curve: dict, hz: float = 10.0, shift: float | None = None) -> dict:
    """`decode` read alone and, if that names nobody, against the clock at `shift` (None: none found yet). `how`:
    "alone", "clock", or None."""
    r = decode(patterns, curve, hz)
    if r["led"] is not None:
        return dict(r, how="alone")
    if shift is not None and patterns.in_step:
        again = decode(patterns, curve, hz, shift)
        if again["led"] is not None:
            return dict(again, how="clock")
    return dict(r, how=None)


@dataclass
class Reading:
    """What `read` found: `curves` (each with `sensor`, `robot`, and its decoding under `read`: led, why, fit, next,
    shift, how ("alone", "clock" or None)) and `shifts` ((time, shift) of each curve read alone)."""
    patterns: Patterns
    curves: list = field(default_factory=list)
    shifts: list = field(default_factory=list)

    @property
    def named(self) -> list:
        return [c for c in self.curves if c["read"]["led"] is not None]


def read(sensors, patterns: Patterns) -> Reading:
    """Every light curve of `sensors` (rrv2/sensing/leds.py Sensor, with `pose` filled: the robot's pose at each
    frame) and whose it is. Curves are taken in the order they began; one read alone sets the clock for the
    curves after it that could not be."""
    out = Reading(patterns)
    for s in sensors:
        az, el = zone_angles(s.mount)
        for c in light_curves(s.t, s.amb, s.pose[:, 2], az, el, s.hz, patterns.dark_s()):
            c.update(sensor=s.index, robot=s.robot, hz=s.hz)
            out.curves.append(c)
    out.curves.sort(key=lambda c: c["t"][0])
    clock = {}                                  # robot -> the shift it last found
    for c in out.curves:
        r = tell(patterns, c, c["hz"], clock.get(c["robot"]))
        if r["how"] == "alone" and patterns.in_step:
            clock[c["robot"]] = r["shift"]
            out.shifts.append((float(c["t"][0] + c["t"][-1]) / 2, r["shift"]))
        c["read"] = r
    return out


def clock(reading: Reading):
    """The emitter's nought by the robot's clock over the run: a function of time, the line through the shifts
    of the curves read alone (unwrapped round the period; the middle slope of all pairs far enough apart, so a
    bad reading does not turn it). None if nothing was read."""
    if not reading.shifts or not reading.patterns.in_step:
        return None
    period = reading.patterns.period
    t, s = (np.array(v, float) for v in zip(*sorted(reading.shifts)))
    s = np.unwrap(s * 2 * np.pi / period) * period / (2 * np.pi)
    pairs = [(s[j] - s[i]) / (t[j] - t[i]) for i in range(len(t)) for j in range(i + 1, len(t)) if t[j] - t[i] > 20.0]
    slope = float(np.median(pairs)) if pairs else 0.0
    at = float(np.median(s - slope * t))
    return lambda when: at + slope * np.asarray(when, float)
