"""Ways to flash the IR LEDs: each a list of steps (which LEDs are on, for how long) the Mega plays.

An LED is fully on or fully off, never dimmed: a half-lit LED reads as a dimmer one or a farther one in the
ToF sensors' ambient. The emitter driver (shape/transmitter/mega_emitter) keeps the time; the PC only says
what to play, and the capture records the scheme and every change (rrv2/emitters/link.py).

steady      the LEDs on, and left on. A robot's pulse detector needs a rise, so this is for the bench.
single      one LED on for `on_ms`, off for `off_ms`, over and over.
sequence    one LED at a time, in the order given: on `on_ms`, all dark `off_ms`, `flashes` times over, then
            the next. Which LED a robot sees is known from when it sees it.
together    all of them on for `on_ms`, off for `off_ms`, in step. Nothing in the light says which is which.
codes       every LED repeats its own 15-bit frame, all in step, `bit_ms` a bit: sync 111, 0, a 10-bit payload
            of even parity with no 111 in it, 0 (as shape/transmitter/burst_codes, whose five frames are the
            first five here; rrv2/sensing/ir.py `read_frames` reads them with no schedule). With `frames` and
            `pause_ms`, that many frames and then all dark for the pause, as burst_codes did.
binary      short codes: all on once, then one flash for each bit of the LED's number (counted from 1, most
            significant first), lit in the LEDs that have that bit. Five flashes tell 15 LEDs apart, but only
            with the schedule: there is no sync to find in the light.

`build` makes a scheme from its name, the LEDs and the timings; `repeat` 0 plays it until told otherwise.
"""
from __future__ import annotations

MAX_LEDS = 32               # the driver's mask is 32 bits
MAX_STEPS = 400             # what the driver holds (mega_emitter.ino)
MIN_MS = 100                # one ToF frame: nothing shorter can be seen whole
FRAME_BITS, PAYLOAD_BITS = 15, 10
NAMES = ("steady", "single", "sequence", "together", "codes", "binary")
DEFAULTS = dict(on_ms=1000, off_ms=1000, flashes=1, bit_ms=500, frames=0, pause_ms=0, repeat=0)


def payloads(count: int, min_distance: int = 3) -> list[int]:
    """The first `count` payloads as the transmitter sketches choose them: no 111, even parity, each at
    least `min_distance` bits from the others (which, with the parity, makes it 4). Only 19 payloads are that
    far apart: the ones after them are 2 bits from the nearest, so a misread bit in one of those is seen
    but not put right."""
    chosen = []
    for apart in (min_distance, 2):
        for p in range(1, 1 << PAYLOAD_BITS):
            if len(chosen) == count:
                return chosen
            if "111" in f"{p:0{PAYLOAD_BITS}b}" or bin(p).count("1") % 2 or p in chosen:
                continue
            if all(bin(p ^ q).count("1") >= apart for q in chosen):
                chosen.append(p)
    if len(chosen) < count:
        raise ValueError(f"only {len(chosen)} codes of {PAYLOAD_BITS} bits")
    return chosen


def frames(count: int) -> list[str]:
    """LED n's 15-bit frame, as text, for the first `count` LEDs."""
    return [f"1110{p:0{PAYLOAD_BITS}b}0" for p in payloads(count)]


def mask_of(leds) -> int:
    return sum(1 << led for led in set(leds))


def build(name: str, leds, **params) -> dict:
    """The scheme as the capture records it and the link plays it: `name`, `params`, `leds`, `steps`
    ([mask, ms] each), `repeat`, `cycle_ms`, and for codes and binary `codes` (LED -> its bits as text).
    A ValueError says what is wrong with what was asked."""
    if name not in NAMES:
        raise ValueError(f"the scheme is one of {', '.join(NAMES)}")
    leds = [int(led) for led in leds]
    if not leds or len(set(leds)) != len(leds) or min(leds) < 0 or max(leds) >= MAX_LEDS:
        raise ValueError(f"pick LEDs, each once, numbered 0 to {MAX_LEDS - 1}")
    unknown = set(params) - set(DEFAULTS)
    if unknown:
        raise ValueError(f"not a setting: {', '.join(sorted(unknown))}")
    p = {key: int(params.get(key, default) or 0) for key, default in DEFAULTS.items()}
    used = {"steady": (), "single": ("on_ms", "off_ms"), "sequence": ("on_ms", "off_ms", "flashes"), "together": ("on_ms", "off_ms"),
            "codes": ("bit_ms", "frames", "pause_ms"), "binary": ("on_ms", "off_ms")}[name]
    for key in used:
        if key in ("on_ms", "off_ms", "bit_ms") and p[key] < MIN_MS:
            raise ValueError(f"{key} must be at least {MIN_MS} ms: a ToF frame takes that long")
    if p["repeat"] < 0 or p["frames"] < 0 or p["pause_ms"] < 0:
        raise ValueError("repeat, frames and pause_ms cannot be negative")
    if p["flashes"] < 1:
        raise ValueError("flashes must be at least 1")
    every, codes = mask_of(leds), None
    if name == "steady":
        steps = [[every, 1000]]
    elif name == "single":
        if len(leds) != 1:
            raise ValueError("single flashes one LED: pick one")
        steps = [[every, p["on_ms"]], [0, p["off_ms"]]]
    elif name == "sequence":
        steps = [step for led in leds for _ in range(p["flashes"]) for step in ([1 << led, p["on_ms"]], [0, p["off_ms"]])]
    elif name == "together":
        steps = [[every, p["on_ms"]], [0, p["off_ms"]]]
    elif name == "codes":
        words = frames(max(leds) + 1)       # LED n keeps frame n whichever LEDs are picked
        codes = {str(led): words[led] for led in leds}
        frame = [[mask_of(led for led in leds if words[led][bit] == "1"), p["bit_ms"]] for bit in range(FRAME_BITS)]
        steps = frame * max(1, p["frames"]) + ([[0, p["pause_ms"]]] if p["pause_ms"] else [])
    else:
        width = (max(leds) + 1).bit_length()
        codes = {str(led): "1" + f"{led + 1:0{width}b}" for led in leds}
        steps = [step for bit in range(width + 1)
                 for step in ([mask_of(led for led in leds if codes[str(led)][bit] == "1"), p["on_ms"]], [0, p["off_ms"]])]
    if len(steps) > MAX_STEPS:
        raise ValueError(f"{len(steps)} steps, and the driver holds {MAX_STEPS}: fewer flashes or frames, or fewer LEDs")
    scheme = dict(name=name, params={key: p[key] for key in (*used, "repeat")}, leds=leds, steps=steps,
                  repeat=p["repeat"], cycle_ms=sum(ms for _, ms in steps))
    if codes:
        scheme["codes"] = codes
    return scheme


def dark_s(scheme: dict) -> float:
    """The longest an LED of a playing scheme stays dark between two of its flashes, in seconds (the wait for
    its turn, or the pause between bursts, counts). A robot watching an LED waits a little longer than this,
    within limits, before it takes the LED to be gone."""
    longest = 0
    for led in scheme["leds"]:
        gap, lit = 0, [bool(mask >> led & 1) for mask, _ in scheme["steps"]]
        if not any(lit) or all(lit):
            continue
        first = lit.index(True)         # from its first flash, round the cycle
        for i in range(first, first + len(lit) + 1):
            on, ms = lit[i % len(lit)], scheme["steps"][i % len(lit)][1]
            gap = 0 if on else gap + ms
            longest = max(longest, gap)
    return longest / 1000


def describe(scheme: dict) -> str:
    """One line for the page and the log."""
    p, n = scheme["params"], len(scheme["leds"])
    what = {"steady": "on", "single": f"LED {scheme['leds'][0]} on {p.get('on_ms')} ms, off {p.get('off_ms')} ms",
            "sequence": f"{n} LEDs one at a time, on {p.get('on_ms')} ms, dark {p.get('off_ms')} ms"
                        + (f", {p.get('flashes')} flashes each" if (p.get("flashes") or 1) > 1 else ""),
            "together": f"{n} LEDs in step, on {p.get('on_ms')} ms, off {p.get('off_ms')} ms",
            "codes": f"{n} LEDs, 15-bit frames at {p.get('bit_ms')} ms a bit"
                     + (f", {p.get('frames') or 1} then dark {p.get('pause_ms')} ms" if p.get("pause_ms") else ""),
            "binary": f"{n} LEDs, short codes, on {p.get('on_ms')} ms, off {p.get('off_ms')} ms"}[scheme["name"]]
    turns = "until stopped" if not scheme["repeat"] else f"{scheme['repeat']} time{'s' if scheme['repeat'] != 1 else ''}"
    return f"{scheme['name']}: {what}; a cycle is {scheme['cycle_ms'] / 1000:g} s, {turns}"
