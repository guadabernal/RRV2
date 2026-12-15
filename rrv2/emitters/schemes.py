"""Ways to flash the IR LEDs: each a list of steps (which LEDs are on, for how long) the Mega plays.

An LED is fully on or fully off, never dimmed: a half-lit LED reads as a dimmer one or a farther one in the
ToF sensors' ambient. The emitter driver (shape/transmitter/mega_emitter) keeps the time; the PC only says
what to play, and the capture records the scheme and every change (rrv2/emitters/link.py).

steady      the LEDs on, and left on. A robot's pulse detector needs a rise, so this is for the bench.
single      one LED on for `on_ms`, off for `off_ms`, over and over.
sequence    one LED at a time, in the order given: on `on_ms`, all dark `off_ms`, `flashes` times over, then
            the next. Which LED is lit is known only from the emitter's own clock, which a robot does not
            share: for checking the chain, and for analysis with the emitter's record.
together    all of them on for `on_ms`, off for `off_ms`, in step. Nothing in the light says which is which.
codes       every LED repeats its own 15-bit frame, all in step, `bit_ms` a bit: sync 111, 0, a 10-bit payload
            of even parity with no 111 in it, 0 (what the Uno sketches of 2026-11-23 sent, and run 12_14_1739).
            Five of its fifteen bits say nothing of which LED it is, and a frame is 7.5 s at 500 ms a bit:
            kept to hold `words` against. With `frames` and `pause_ms`, that many frames and then all dark for
            the pause.
words       every LED repeats its own word, all in step, `bit_ms` a bit, with no start mark and no pause. No turn
            of one word is near a turn of another (`words`), so any stretch of an LED's light a word long says
            which LED it is, to a robot that shares no clock with the emitter (rrv2/sensing/beacons.py; the
            reading and trials behind it: shape/beacons.md). `book`: how many words the book holds, at least
            the LEDs the vine has (0: as many as the highest LED picked); LED n flashes word n. `bits`: the
            words' length (0: WORD_BITS, 13: a book of 6 is then 3 bits apart at every turn, one of 32 is 2).

`build` makes a scheme from its name, the LEDs and the timings; `repeat` 0 plays it until told otherwise.
"""
from __future__ import annotations

import functools

MAX_LEDS = 32               # the driver's mask is 32 bits
MAX_STEPS = 400             # what the driver holds (mega_emitter.ino)
MIN_MS = 100                # one ToF frame: nothing shorter can be seen whole
FRAME_BITS, PAYLOAD_BITS = 15, 10
NAMES = ("steady", "single", "sequence", "together", "codes", "words")
DEFAULTS = dict(on_ms=1000, off_ms=1000, flashes=1, bit_ms=500, frames=0, pause_ms=0, repeat=0, bits=0, book=0)
WORD_BIT_MS = 300           # three ToF frames: two fall wholly inside every bit wherever the frames lie against the bits, and a
                            # dark bit leaves two frames with clean ranges in the zones the LED lights (shape/beacons.md)
WORD_BITS = 13              # 3.9 s a word: a book of 6 is 3 bits apart at every turn, one of 32 is 2. Replayed on the paths of
                            # 2026-12-14, no LED misnamed in 481 readings (shape/analysis/schemes_trial.py)
WORD_LIMITS = (8, 16)       # the lengths a book can be asked in
WORD_LIT, WORD_DARK = 3, 2  # the most bits running lit (a steady light is no word) and dark (0.6 s: the bearing is not lost)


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


def _turns(word: int, bits: int) -> list[int]:
    full = (1 << bits) - 1
    return [((word << k) | (word >> (bits - k))) & full for k in range(bits)]


@functools.lru_cache(maxsize=None)
def _necklaces(bits: int) -> tuple:
    """Every word of `bits` bits that may be flashed, one of each set of turns: at least half lit, no more than
    WORD_LIT lit or WORD_DARK dark bits running (round the word's end too). Each with how far it is from its own
    turns; the farthest first."""
    out = []
    for word in range(1, 1 << bits):
        if 2 * bin(word).count("1") < bits:
            continue
        turns = _turns(word, bits)
        if min(turns) != word:
            continue
        twice = format(word, f"0{bits}b") * 2
        if "1" * (WORD_LIT + 1) in twice or "0" * (WORD_DARK + 1) in twice:
            continue
        out.append((min(bin(word ^ t).count("1") for t in turns[1:]), word))
    return tuple(sorted(out, key=lambda pair: (-pair[0], pair[1])))


@functools.lru_cache(maxsize=None)
def words(count: int, bits: int = 0, apart: int = 0) -> tuple:
    """A book of `count` words of `bits` bits (0: WORD_BITS), as text: each as many bits from every turn of every
    other, and from its own turns, as a greedy search finds (a cyclically permutable code: Gilbert 1963), or at
    least `apart` when that is asked. The search is the same wherever it runs, so the emitter and the robot hold
    the same book from `count` and `bits` alone."""
    bits = bits or WORD_BITS
    if not 1 <= count <= MAX_LEDS:
        raise ValueError(f"a book of 1 to {MAX_LEDS} words")
    if not WORD_LIMITS[0] <= bits <= WORD_LIMITS[1]:
        raise ValueError(f"words of {WORD_LIMITS[0]} to {WORD_LIMITS[1]} bits")
    pool = _necklaces(bits)
    for least in ([apart] if apart else range(bits // 2, 0, -1)):
        chosen = []
        for own, word in pool:
            if own < least:
                break
            if all(min(bin(word ^ t).count("1") for t in _turns(other, bits)) >= least for other in chosen):
                chosen.append(word)
                if len(chosen) == count:
                    return tuple(format(w, f"0{bits}b") for w in chosen)
    raise ValueError(f"no book of {count} words of {bits} bits" + (f" {apart} bits apart" if apart else ""))


def apart(book) -> int:
    """The least number of bits two words of a book differ in at any turn, or a word from its own turns."""
    n, values = len(book[0]), [int(w, 2) for w in book]
    return min([bin(a ^ t).count("1") for i, a in enumerate(values) for b in values[i + 1:] for t in _turns(b, n)]
               + [bin(a ^ t).count("1") for a in values for t in _turns(a, n)[1:]])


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
            "codes": ("bit_ms", "frames", "pause_ms"), "words": ("bit_ms", "bits", "book")}[name]
    if name == "words" and not params.get("bit_ms"):
        p["bit_ms"] = WORD_BIT_MS
    for key in used:
        if key in ("on_ms", "off_ms", "bit_ms") and p[key] < MIN_MS:
            raise ValueError(f"{key} must be at least {MIN_MS} ms: a ToF frame takes that long")
    if min(p["repeat"], p["frames"], p["pause_ms"], p["bits"], p["book"]) < 0:
        raise ValueError("repeat, frames, pause_ms, bits and book cannot be negative")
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
        sent = frames(max(leds) + 1)        # LED n keeps frame n whichever LEDs are picked
        codes = {str(led): sent[led] for led in leds}
        frame = [[mask_of(led for led in leds if sent[led][bit] == "1"), p["bit_ms"]] for bit in range(FRAME_BITS)]
        steps = frame * max(1, p["frames"]) + ([[0, p["pause_ms"]]] if p["pause_ms"] else [])
    else:
        if p["book"] and p["book"] <= max(leds):
            raise ValueError(f"a book of {p['book']} words has no word for LED {max(leds)}")
        book = words(p["book"] or max(leds) + 1, p["bits"])
        p["book"], p["bits"] = len(book), len(book[0])
        codes = {str(led): book[led] for led in leds}
        steps = [[mask_of(led for led in leds if book[led][bit] == "1"), p["bit_ms"]] for bit in range(len(book[0]))]
    if len(steps) > MAX_STEPS:
        raise ValueError(f"{len(steps)} steps, and the driver holds {MAX_STEPS}: fewer flashes or frames, or fewer LEDs")
    scheme = dict(name=name, params={key: p[key] for key in (*used, "repeat")}, leds=leds, steps=steps,
                  repeat=p["repeat"], cycle_ms=sum(ms for _, ms in steps))
    if codes:
        scheme["codes"] = codes
    return scheme


def book_of(scheme: dict) -> dict:
    """The code book of a `words` or `codes` scheme: every LED of the book -> its word, as text, whichever LEDs the
    scheme lights. It is what a robot is told of the LEDs (with the bit time): fixed in advance, with no timing in it."""
    if scheme["name"] == "words":
        return {str(led): word for led, word in enumerate(words(scheme["params"]["book"], scheme["params"]["bits"]))}
    if scheme["name"] == "codes":
        return dict(scheme["codes"])
    raise ValueError("only words and codes have a code book")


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
            "words": f"{n} LEDs, {p.get('bits')}-bit words of a book of {p.get('book')}, {p.get('bit_ms')} ms a bit"}[scheme["name"]]
    turns = "until stopped" if not scheme["repeat"] else f"{scheme['repeat']} time{'s' if scheme['repeat'] != 1 else ''}"
    return f"{scheme['name']}: {what}; a cycle is {scheme['cycle_ms'] / 1000:g} s, {turns}"
