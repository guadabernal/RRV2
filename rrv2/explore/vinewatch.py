"""The vine's LEDs, placed while the robots run: rrv2/sensing/locate.py in a process of its own.

Placing is numpy work that would hold up the packets and the wheel commands if it shared their process, so every
ToF frame is passed on to another one, and every UPDATE_S (or UPDATE_SHARE times what the last answer took, so a
slow computer answers less often and nothing queues up) a copy of the maps. It answers with the LEDs placed, what
each place rests on, and what the vine does to the map: the cells its tube covers, and those that hold only what was
seen through it, which World lays over the shared map until the next answer. The log the map is made from is not
touched, so a chain that moves takes nothing with it.

When two robots' maps are not joined yet and both have observed the same two LEDs, where those put one map on the
other goes to the pose graph as a place to look (slam.Backend.proposed); the returns still have to bear it out.

If the other process dies or falls behind, the run goes on without it: `status` says so, and the map is as the
robots made it.
"""
from __future__ import annotations

import math
import multiprocessing as mp
import queue
import threading
import time

import numpy as np

from rrv2.link.fleet import TOF
from rrv2.sensing import beacons, locate

UPDATE_SHARE = 4.0      # the maps are asked about again no sooner than this many times what the last answer took
BACKLOG = 600           # frames waiting (20 s of one robot's): the other process has fallen behind, and frames are dropped
SILENT_S = 30.0         # no answer for this long: it has stopped
PLACE_M = 0.005         # a place goes into the capture when it has moved this much, or rests on something else


def work(todo, done):
    """The other process: frames in, places out."""
    locator = number = None
    while True:
        try:
            what, *given = todo.get(timeout=5.0)
        except queue.Empty:
            if not mp.parent_process().is_alive():
                return
            continue
        except KeyboardInterrupt:               # Ctrl-C reaches both: the server says when to end
            continue
        if what == "end":
            return
        if what == "begin":
            number, settings = given
            locator = locate.Locator(beacons.Patterns.of_words(settings.pop("words"), settings.pop("bit_s")), **settings)
        elif what == "frame" and locator is not None:
            locator.frame(*given)
        elif what == "maps" and locator is not None and given[0] == number:
            began, read = time.perf_counter(), len(locator.named)
            try:
                found = locator.update(given[1])
            except Exception as error:          # said, and tried again at the next update
                done.put((number, dict(error=f"{type(error).__name__}: {error}", took_s=time.perf_counter() - began)))
                continue
            done.put((number, dict(maps=[plain(m["name"], f) for m, f in zip(given[1], found)], named=read, frames=locator.frames,
                                   move=proposals(given[1], found), took_s=time.perf_counter() - began, cpu_s=time.process_time())))


def plain(name: str, found: dict) -> dict:
    """A map's answer as plain values."""
    return dict(name=name, leds=[dict(led=led, basis=p.basis, x=round(float(p.xy[0]), 3), y=round(float(p.xy[1]), 3), sigma=round(p.sigma, 3),
                                      cov=[round(float(v), 6) for v in (p.cov[0, 0], p.cov[0, 1], p.cov[1, 1])], stands=p.stands, frames=p.frames)
                                 for led, p in found["places"].items()],
                chains=[np.round(c, 3).tolist() for c in found["chains"]], tube=np.flatnonzero(found["tube"]), let_go=np.flatnonzero(found["let_go"]),
                behind=found["behind"])


def proposals(maps: list, found: list) -> dict:
    """Robot -> where its own map lies on the first, by the LEDs both have observed."""
    moves = {m["name"]: locate.lay(f["places"], found[0]["places"]) for m, f in zip(maps[1:], found[1:])}
    return {rid: tuple(round(v, 2) for v in move) for rid, move in moves.items() if move is not None}


class VineWatch:
    def __init__(self, world, sink=None):
        """`sink`: takes a capture record's fields (Fleet.write)."""
        self.world, self.sink = world, sink or (lambda **record: None)
        self.lock = threading.Lock()
        self.context = mp.get_context("spawn")
        self.todo = self.done = self.process = None
        self.number, self.running, self.shown = 0, False, False
        self._forget()

    def _forget(self):
        self.found, self.error, self.took_s, self.dropped = None, "", 0.0, 0
        self.asked = self.answered = self.ask_at = 0.0
        self.written = {}

    def open(self):
        """Start the other process, so that it is up by the first Start."""
        if self.process is None or not self.process.is_alive():
            self.todo, self.done = self.context.Queue(), self.context.Queue()
            self.process = self.context.Process(target=work, args=(self.todo, self.done), daemon=True, name="vine")
            self.process.start()

    def close(self):
        self.stop()
        process, self.process = self.process, None
        if process is None:
            return
        if process.is_alive():
            self.todo.put(("end",))
            process.join(2.0)
            if process.is_alive():
                process.terminate()
        self.todo.cancel_join_thread()      # what it had not read yet must not hold up the server's own end

    def start(self, patterns: beacons.Patterns, layout: dict | None = None):
        """A run has begun, and these are the LEDs' words. `layout`: the vine's, as the page keeps it: the LEDs'
        order and spacing along it and the tube's width are used, and never a measured place."""
        if patterns.words is None:
            return
        self.open()
        settings = dict(words=patterns.words, bit_s=patterns.bit_s)
        leds = [d for d in (layout or {}).get("leds", []) if d.get("channel") in patterns.leds]
        if leds and all(d.get("s_m") is not None for d in leds):
            leds.sort(key=lambda d: d["s_m"])
            settings.update(order=[d["channel"] for d in leds], spacing=[b["s_m"] - a["s_m"] for a, b in zip(leds, leds[1:])])
        if (layout or {}).get("diameter_m"):
            settings.update(tube_m=float(layout["diameter_m"]))
        if self.world.widths:
            settings.update(clear_m=max(self.world.widths.values()))
        with self.lock:
            self._forget()
            self.number, self.running, self.shown = self.number + 1, True, True
            self.answered = time.monotonic()
            number = self.number
        self.todo.put(("begin", number, settings))
        threading.Thread(target=self._loop, args=(number,), daemon=True).start()

    def stop(self):
        """The run is over: what was found stays on the page, and nothing more is worked out."""
        with self.lock:
            self.running = False

    def clear(self):
        """The maps are cleared, or a new run begins: what was found is forgotten."""
        with self.lock:
            self._forget()
            self.number, self.running, self.shown = self.number + 1, False, False

    def feed(self, robot, kind: int, data: dict):
        """Fleet's on_packet, after World.feed, on the robot's link thread."""
        if kind != TOF or not self.running:
            return
        frame = self.world.framed(robot.id, data)
        if frame is None:
            return
        try:
            behind = self.todo.qsize() > BACKLOG
        except NotImplementedError:     # macOS does not count a queue: the maps' answers say whether it keeps up
            behind = self.asked > self.answered and time.monotonic() - self.asked > SILENT_S
        if behind:
            self.dropped += 1
            return
        self.todo.put(("frame", *frame))

    def _loop(self, number: int):
        process = self.process
        while self.running and self.number == number:
            now = time.monotonic()
            if self.asked <= self.answered and now >= self.ask_at:
                maps = self.world.views()
                if maps:
                    self.asked = now
                    self.todo.put(("maps", number, maps))
            try:
                which, answer = self.done.get(timeout=0.2)
            except queue.Empty:
                if not process.is_alive() or (self.asked > self.answered and now - self.asked > SILENT_S):
                    self.error = "placing the LEDs has stopped; the run goes on without it"
                    if not process.is_alive():
                        break
                continue
            if which != number:
                continue
            self.answered = time.monotonic()
            self.took_s = answer["took_s"]
            self.ask_at = max(self.asked + locate.UPDATE_S, self.answered + UPDATE_SHARE * self.took_s)
            self.error = answer.get("error", "")
            if "maps" in answer:
                self.take(answer)

    def take(self, answer: dict):
        first = answer["maps"][0]
        self.world.lay_vine(first["tube"], first["let_go"], answer["move"])
        self.found = answer
        fresh = {}
        for m in answer["maps"]:
            for p in m["leds"]:
                key, was = (m["name"], p["led"]), self.written.get((m["name"], p["led"]))
                if was is None or was["basis"] != p["basis"] or math.hypot(p["x"] - was["x"], p["y"] - was["y"]) >= PLACE_M:
                    self.written[key] = p
                    fresh.setdefault(m["name"], []).append(p)
        if fresh:
            self.sink(event="leds", maps=fresh, behind=first["behind"], let_go=len(first["let_go"]), tube=len(first["tube"]), took_s=round(answer["took_s"], 3),
                      **(dict(move=answer["move"]) if answer["move"] else {}))

    def status(self) -> dict | None:
        """For the page: the LEDs on the shared map, the chain, and how the other process is doing. None when no run has read any."""
        if not self.shown:
            return None
        found = self.found
        first = found["maps"][0] if found else {}
        return dict(leds=first.get("leds", []), chains=first.get("chains", []), read=found["named"] if found else 0, let_go=len(first.get("let_go", ())),
                    own={m["name"]: m["leds"] for m in found["maps"][1:]} if found else {},
                    took_ms=round(1000 * self.took_s), dropped=self.dropped, error=self.error, running=self.running)
