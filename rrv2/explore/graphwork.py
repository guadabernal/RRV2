"""The pose graph, solved in a process of its own.

A solve (rrv2/sensing/slam.py) and making the maps again by it take seconds on a long run, all of it work that
would keep the packets and the wheel commands waiting if it shared their process: at 0.5 s without a ToF frame a
robot stops. So the other process keeps a copy of every robot's log, is sent what has been added since it was last
asked, and sends back the corrections and the maps made by them. The mission asks, carries on, and takes the answer
when it is there (World.align).

If the other process dies, World goes back to solving for itself, as a replay does.
"""
from __future__ import annotations

import multiprocessing as mp
import queue
import time

from rrv2.sensing.team import slam_make, slam_snapshot, slam_solve, team

WAIT_S = 60.0           # the last solve of a run is waited for this long


def work(todo, done):
    """The other process: logs in, corrections and maps out."""
    mappers = {}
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
            mappers = team(*given)
            continue
        number, fresh, proposed, finalize = given
        for rid, (entries, latest_ms) in fresh.items():
            live = mappers[rid].live
            live.log += entries
            live.poses.append((latest_ms, 0.0, 0.0, 0.0))       # only its time is used
        next(iter(mappers.values())).slam.proposed = proposed
        began, solution, made, error = time.perf_counter(), {}, None, ""
        try:
            solution = slam_solve(slam_snapshot(mappers, finalize=finalize)) or {}
            if solution.get("geometry_changed"):
                made = slam_make(mappers, solution)
        except Exception as problem:            # the maps stay as they are laid, and the next solve tries again
            solution, error = {}, f"{type(problem).__name__}: {problem}"
        done.put((number, solution, made, time.perf_counter() - began, error))


class GraphWorker:
    def __init__(self):
        self.context = mp.get_context("spawn")
        self.process = self.todo = self.done = None
        self.number, self.waiting, self.sent = 0, False, {}
        self.took_s, self.error = 0.0, ""

    @property
    def alive(self) -> bool:
        return self.process is not None and self.process.is_alive()

    def open(self):
        if not self.alive:
            self.todo, self.done = self.context.Queue(), self.context.Queue()
            self.process = self.context.Process(target=work, args=(self.todo, self.done), daemon=True, name="graph")
            self.process.start()

    def close(self):
        process, self.process = self.process, None
        if process is None:
            return
        if process.is_alive():
            self.todo.put(("end",))
            process.join(2.0)
            if process.is_alive():
                process.terminate()
        self.todo.cancel_join_thread()

    def begin(self, start_poses: dict, cfg, placement: str):
        """A run begins: the maps start afresh, and an answer still on its way is not for it."""
        self.open()
        self.number, self.waiting, self.sent = self.number + 1, False, dict.fromkeys(start_poses, 0)
        self.todo.put(("begin", start_poses, cfg, placement))

    def fresh(self, mappers: dict) -> dict:
        """Under the map lock: what each robot's log has had added since the last `ask`."""
        out = {rid: (m.live.log[self.sent[rid]:], m.live.poses[-1][0] if m.live.poses else 0.0) for rid, m in mappers.items()}
        self.sent = {rid: len(m.live.log) for rid, m in mappers.items()}
        return out

    def ask(self, fresh: dict, proposed: dict, finalize: bool):
        self.waiting = True
        self.todo.put(("solve", self.number, fresh, proposed, finalize))

    def answer(self, wait_s: float = 0.0) -> tuple | None:
        """(corrections, maps made by them) if the answer is there, or comes within `wait_s`."""
        until = time.monotonic() + wait_s
        while self.waiting:
            try:
                number, solution, made, took_s, error = self.done.get(timeout=max(0.001, min(0.5, until - time.monotonic())))
            except queue.Empty:
                if time.monotonic() >= until or not self.alive:
                    return None
                continue
            if number == self.number:
                self.waiting, self.took_s, self.error = False, took_s, error
                return solution, made
        return None
