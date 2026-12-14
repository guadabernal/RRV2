"""LED verification: leave it running, and every time the Mega is plugged in it blinks the IR LED boards, until Ctrl-C.

    python rrv2/emitters/verify_led.py [port] [--led 0 1 ...] [--ms 1000 250 ...]

It waits for the Mega (any USB serial port that answers as mega_emitter, or the port given), blinks LEDs 0 to 7
with the rates alternating along the chain (even LEDs 1 s on and 1 s off, odd ones a quarter second, so
neighbours differ; --led and --ms set others), and when the Mega is unplugged waits for it again: plug in each
LED board, or chain, in turn. A phone
camera shows the 940 nm LED as a faint purple dot (the front camera often better); the Mega's own LED (pin 13)
blinks with it. Ctrl-C puts the LEDs out.
"""
from __future__ import annotations

import argparse
import math
from pathlib import Path
import sys
import time

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from rrv2.emitters import schemes
from rrv2.emitters.link import MEGA_IDS, Emitter, EmitterError

SLOW_MS, FAST_MS = 1000, 250            # by default even LEDs slow, odd LEDs fast


def usb_ports() -> list[str]:
    """USB serial ports there are now, the ones with a Mega's USB ID first."""
    from serial.tools import list_ports
    found = [p for p in list_ports.comports() if p.vid is not None]
    return [p.device for p in sorted(found, key=lambda p: (p.vid, p.pid) not in MEGA_IDS)]


def blinks(leds: list[int], half_ms: list[int]) -> dict:
    """Each LED on for its half_ms and off for as long, all at once: one cycle of the steps that does it."""
    cycle = math.lcm(*(2 * h for h in half_ms))
    edges = sorted({t for h in half_ms for t in range(0, cycle, h)} | {cycle})
    steps = []
    for t0, t1 in zip(edges, edges[1:]):
        mask = sum(1 << led for led, h in zip(leds, half_ms) if (t0 // h) % 2 == 0)
        if steps and steps[-1][0] == mask:
            steps[-1][1] += t1 - t0
        else:
            steps.append([mask, t1 - t0])
    if len(steps) > schemes.MAX_STEPS:
        raise SystemExit(f"{len(steps)} steps, and the driver holds {schemes.MAX_STEPS}: rates that divide each other")
    return dict(name="verify", leds=leds, steps=steps, repeat=0, cycle_ms=cycle)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("port", nargs="?", help="the Mega's serial port (default: any USB port that answers)")
    ap.add_argument("--led", type=int, nargs="+", default=list(range(8)), help="which LEDs on the chain, from 0 (default 0 to 7)")
    ap.add_argument("--ms", type=int, nargs="+", help="each LED's time on (and off), ms (default 1000 for even LEDs, 250 for odd)")
    a = ap.parse_args()
    half = a.ms or [FAST_MS if led % 2 else SLOW_MS for led in a.led]
    if len(half) != len(a.led):
        raise SystemExit("give --ms for each LED")
    scheme = blinks(a.led, half)
    rates = ", ".join(f"LED {led} {h} ms" for led, h in zip(a.led, half))
    emitter, refused = Emitter(log=False), set()      # ports that did not answer as the emitter, while they stay
    print("waiting for the Mega. Ctrl-C to stop.", flush=True)
    try:
        while True:
            there = usb_ports() if a.port is None else ([a.port] if Path(a.port).exists() else [])
            refused &= set(there)
            port = next((p for p in there if p not in refused), None)
            if port is None:
                time.sleep(0.5)
                continue
            try:
                emitter.connect(port)
                if emitter.leds <= max(a.led):
                    emitter.setup({"kind": "ws", "count": max(a.led) + 1})
                emitter.play(scheme, "LED verification")
            except EmitterError as error:
                print(f"{port}: {error}", flush=True)
                refused.add(port)
                continue
            print(f"{emitter.firmware} on {port}, {emitter.leds} LEDs wired: blinking {rates} on and off", flush=True)
            while emitter.serial is not None:
                time.sleep(0.5)
            print("unplugged: waiting for the next board", flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        emitter.close()
        print("stopped, LEDs dark", flush=True)


if __name__ == "__main__":
    main()
