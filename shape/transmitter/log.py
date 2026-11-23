"""Runs the emitter on the Uno (transmitter.ino, LED on pin 9) from the Shape tab's trials, and logs every switch
on this PC's clock for shape/analysis/stand.py.

    python shape/transmitter/log.py [PORT] [--server http://127.0.0.1:8000] [--dark 1.5]

PORT is the Uno's serial port (COM5, say); left out, the one Arduino plugged in. Start the server with
--record shape first. When a trial opens on the Shape tab, this waits --dark seconds, so the decoder starts
from dark frames, then has the Uno pulse the trial's period and slot: on for one slot every P slots. When the
trial ends it stops the Uno. The Uno prints its micros() and the LED's level at every switch and every 200 ms
between; each switch goes to <run>_transmitter.csv beside the capture in shape/data/runs/, where stand.py finds
it, on this PC's clock: the last two minutes of lines give the Uno clock's rate against when they arrived (least
squares) and its offset (the line that arrived soonest). Needs pyserial. Ctrl+C stops the emitter and quits.
"""
from __future__ import annotations

import argparse
from collections import deque
import csv
import json
from pathlib import Path
import threading
import time
import urllib.error
import urllib.request

import serial
from serial.tools import list_ports

ROOT = Path(__file__).resolve().parents[2]
ARDUINO_VIDS = (0x2341, 0x2A03)
COLUMNS = ["host_time_s", "level", "trial", "period_slots", "slot_ms", "uno_us", "arrived_s"]
CLOCK_S = 120.0         # lines the Uno's clock is fitted over


def find_port() -> str:
    ports = list(list_ports.comports())
    found = [p.device for p in ports if p.vid in ARDUINO_VIDS] or [p.device for p in ports]
    if len(found) != 1:
        raise SystemExit("name the Uno's port; serial ports here: " + (", ".join(p.device for p in ports) or "none"))
    return found[0]


class Uno:
    """The serial link: commands out; in, every line as (uno seconds, level, arrival time) for the clock, and the
    lines where the level changed as switches."""

    def __init__(self, port: str):
        self.link = serial.serial_for_url(port, baudrate=115200, timeout=0.1)
        time.sleep(2.0)                 # opening the port resets the Uno
        self.link.reset_input_buffer()
        self.lock, self.recent, self.switches = threading.Lock(), deque(), []
        self.last_us, self.wraps, self.level = None, 0, None
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        while True:
            try:
                raw = self.link.readline()
            except serial.SerialException:
                return
            arrived = time.time()
            try:
                us, level = (int(v) for v in raw.split())
            except ValueError:
                continue
            if self.last_us is not None and us < self.last_us:
                self.wraps += 1         # micros() wraps every 71.6 minutes
            self.last_us = us
            line = ((us + self.wraps * 2 ** 32) / 1e6, level, arrived)
            with self.lock:
                self.recent.append(line)
                while arrived - self.recent[0][2] > CLOCK_S:
                    self.recent.popleft()
                if level != self.level:
                    self.switches.append(line)
                self.level = level

    def send(self, period: int, slot_ms: float):
        self.link.write(f"{period} {round(slot_ms)}\n".encode())

    def take(self) -> list:
        with self.lock:
            switches, self.switches = self.switches, []
        return switches

    def clock(self) -> tuple[float, float, float]:
        """(rate, offset, spread): PC time = offset + rate * Uno time, and how much later than the soonest line the
        latest one arrived."""
        with self.lock:
            lines = list(self.recent)
        uno, pc = [u for u, _, _ in lines], [a for _, _, a in lines]
        rate = 1.0
        if len(lines) >= 10 and max(uno) - min(uno) > 5:
            mu, mp = sum(uno) / len(uno), sum(pc) / len(pc)
            rate = sum((u - mu) * (p - mp) for u, p in zip(uno, pc)) / sum((u - mu) ** 2 for u in uno)
        late = [p - rate * u for u, p in zip(uno, pc)]
        return rate, min(late), max(late) - min(late)


def status(server: str) -> dict | None:
    try:
        with urllib.request.urlopen(server + "/api/trial", timeout=2) as r:
            return json.load(r)
    except (urllib.error.URLError, OSError, ValueError):
        return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("port", nargs="?", help="the Uno's serial port (default: the one Arduino plugged in)")
    ap.add_argument("--server", default="http://127.0.0.1:8000", help="the website")
    ap.add_argument("--dark", type=float, default=1.5, help="seconds dark at the start of each trial")
    a = ap.parse_args()
    port = a.port or find_port()
    uno = Uno(port)
    uno.send(0, 0)
    print(f"Uno on {port}; waiting for trials at {a.server}", flush=True)
    trial, opened, pulsing, path, warned = None, 0.0, False, None, None

    def close_trial():
        nonlocal trial, pulsing
        uno.send(0, 0)
        time.sleep(0.3)                 # the last switch, to off
        lines = uno.take()
        if lines and path:
            rate, offset, late = uno.clock()
            times = [offset + rate * u for u, _, _ in lines]
            new = not path.exists()
            with path.open("a", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                if new:
                    w.writerow(COLUMNS)
                for t, (u, level, arrived) in zip(times, lines):
                    w.writerow([f"{t:.4f}", level, trial["trial"], trial["period_slots"], trial["slot_ms"],
                                round(u * 1e6), f"{arrived:.4f}"])
            print(f"trial {trial['trial']}: {len(lines)} switches logged; Uno clock rate {rate:.5f}, "
                  f"lines up to {1000 * late:.0f} ms late", flush=True)
        trial, pulsing = None, False

    try:
        while True:
            s = status(a.server)
            if s is None or not s.get("recording"):
                why = "no answer from the server" if s is None else "the server is not recording to shape (--record shape)"
                if why != warned:
                    print(why, flush=True)
                    warned = why
                if trial:
                    close_trial()
                time.sleep(0.5)
                continue
            warned = None
            path = ROOT / (s["recording"].split(".")[0] + "_transmitter.csv")
            open_ = s.get("open")
            if trial and (not open_ or open_["trial"] != trial["trial"]):
                close_trial()
            if open_ and not trial:
                trial, opened, pulsing = open_, time.monotonic(), False
                uno.take()
                print(f"trial {trial['trial']} open: P{trial['period_slots']} at {trial['slot_ms']:g} ms, "
                      f"pulsing in {a.dark:g} s", flush=True)
            if trial and not pulsing and time.monotonic() - opened >= a.dark:
                uno.send(trial["period_slots"], trial["slot_ms"])
                pulsing = True
            time.sleep(0.1)
    except KeyboardInterrupt:
        pass
    finally:
        if trial:
            close_trial()
        uno.send(0, 0)
        time.sleep(0.2)
        uno.link.close()


if __name__ == "__main__":
    main()
