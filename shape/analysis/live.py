"""A recorded run played back through the live code, at the speed it ran: what the page would have shown of the
vine's LEDs, and whether this computer keeps up.

    python shape/analysis/live.py <capture.jsonl[.gz]> [--speed 1] [--book words,leds=6,bit_ms=300] [--robots 1] [--for S]

Every packet goes in when its robot sent it, by the robot's own clock (the PC that recorded the run may have been
behind itself, and stamped packets late and in bursts: it says by how much), into the code the server runs (rrv2/explore/world.py, irhold.py and
vinewatch.py with its own process), while the pose graph is solved, the plan's copy of the map is taken twice a
second and the page's pictures are drawn once a second, as in a mission; the path planning itself is not run.
--robots N feeds each packet to N robots, for the load of a team. It prints the LEDs as they are placed, then how
late packets were dealt with and how much of a processor core the server's process and the one that places the LEDs used. Run it on the
computer the experiments will be run from, plugged in and on battery. Nothing is written.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys
import threading
import time
import types

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1]), str(HERE.parents[1] / "dust" / "analysis"), str(HERE)]
from rrv2.explore.graphwork import GraphWorker  # noqa: E402
from rrv2.explore.irhold import IrHold  # noqa: E402
from rrv2.explore.vinewatch import VineWatch  # noqa: E402
from rrv2.explore.world import World  # noqa: E402
from rrv2.link.capture import load  # noqa: E402
from rrv2.link.fleet import TOF  # noqa: E402
from rrv2.robots.profiles import profile_for  # noqa: E402
import vine  # noqa: E402

LATE_MS = 250.0         # nearly every packet must be dealt with sooner than this: a robot's guard goes by what it saw in the last second


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("capture", type=Path)
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--book", help="the code book, when the capture has none")
    ap.add_argument("--robots", type=int, default=1, help="feed the run to this many robots at once")
    ap.add_argument("--for", dest="most", type=float, default=1e9, metavar="S", help="only the first S seconds of the run")
    a = ap.parse_args()
    sys.setswitchinterval(0.001)        # as web/server.py
    records = list(load(a.capture))
    piece = vine.missions(records)[-1]
    start, t0 = piece[0], piece[0]["host_time"]
    patterns, told = vine.book(records, start, a.book)
    if patterns is None or patterns.words is None:
        raise SystemExit(f"the LEDs of this run cannot be read from the light ({told})")
    packets = [r for r in records if t0 - 5 <= r.get("host_time", 0.0)]
    ahead = {}              # robot -> the PC's clock less the robot's: the least any packet has shown
    for r in packets:
        if r.get("event") == "rx":
            ahead[r["robot_id"], r["session_id"]] = min(ahead.get((r["robot_id"], r["session_id"]), 1e18), r["host_time"] - r["uptime_ms"] / 1000)
    packets = [dict(r, stamped=r["host_time"], host_time=ahead[r["robot_id"], r["session_id"]] + r["uptime_ms"] / 1000) for r in piece if r.get("event") == "rx"]
    packets = [r for r in sorted(packets, key=lambda r: r["host_time"]) if r["robot_id"] in start["start_poses"] and 0 <= r["host_time"] - t0 <= a.most]
    ids = [(rid, f"{int(rid, 16) + n:012x}" if n else rid) for rid in start["start_poses"] for n in range(a.robots)]
    robots = {new: types.SimpleNamespace(id=new, session=0, profile=profile_for(rid)) for rid, new in ids}
    copies = {rid: [robots[new] for was, new in ids if was == rid] for rid in start["start_poses"]}

    graph = GraphWorker()
    graph.open()
    world, ir, found = World(graph=graph), IrHold(), []
    watch = VineWatch(world, lambda **record: found.append(record))
    watch.open()
    ir.heading = world.odometry_heading
    world.begin({new: start["start_poses"][rid] for rid, new in ids}, placement=start.get("placement", "approximate"))
    for rid, new in ids:
        world.maps[new].profile = robots[new].profile
    ir.configure("track", patterns=patterns)
    watch.start(patterns)
    going, solves = [True], []

    def mission():
        while going[0]:
            if world.align():
                solves.append(graph.took_s)
            world.snapshot()
            time.sleep(0.5)

    def page():
        while going[0]:
            snap = world.snapshot()
            if snap is not None:
                for name in (None, *robots):
                    world.png(name, snap.extent)
            time.sleep(1.0)

    threads = [threading.Thread(target=work, daemon=True) for work in (mission, page)]
    for t in threads:
        t.start()
    late, shown, cpu0, began, took = [], 0, time.process_time(), time.perf_counter(), []
    for r in packets:
        due = began + (r["host_time"] - t0) / a.speed
        wait = due - time.perf_counter()
        if wait > 0:
            time.sleep(wait)
        for robot in copies[r["robot_id"]]:
            world.feed(robot, r["kind"], r["data"], r["uptime_ms"], r["host_time"])
            watch.feed(robot, r["kind"], r["data"])
            ir.feed(robot, r["kind"], r["data"])
        late.append(1000 * (time.perf_counter() - max(due, began)))
        if watch.found and (not took or watch.found["cpu_s"] != took[-1][1]):
            took.append((watch.found["took_s"], watch.found["cpu_s"]))
        while shown < len(found):
            for p in found[shown]["maps"].get("shared", []):
                if p["basis"] != "unsettled":
                    print(f"  {r['host_time'] - t0:6.1f} s  LED {p['led']} {p['basis']} at ({p['x']:+.3f}, {p['y']:+.3f}) m +-{100 * p['sigma']:.1f} cm, {p['stands']} stands")
            shown += 1
    lasted, cpu = time.perf_counter() - began, time.process_time() - cpu0
    going[0] = False
    for t in threads:
        t.join(5.0)
    state = watch.status()
    watch.close()
    graph.close()
    late = np.array(late)
    ran = (packets[-1]["host_time"] - t0) / a.speed
    print(f"{a.capture.name}: {ran:.0f} s played in {lasted:.0f} s, {len(ids)} robot(s), {len(packets) * a.robots} packets ({sum(r['kind'] == TOF for r in packets) * a.robots} ToF frames)")
    then = 1000 * np.array([r["stamped"] - r["host_time"] for r in packets])
    print(f"when this run was recorded: packets came in {np.median(then):.0f} ms after they were sent in the middle, 99% within {np.percentile(then, 99):.0f} ms, the latest {then.max():.0f} ms")
    print(f"packets dealt with: {np.median(late):.1f} ms after they were due in the middle, 99% within {np.percentile(late, 99):.0f} ms, the latest {late.max():.0f} ms; "
          f"{100 * (late > LATE_MS).mean():.2f}% over {LATE_MS:.0f} ms")
    print(f"the server's process: {100 * cpu / lasted:.0f}% of a core" + (f"; the pose graph, in a process of its own, {len(solves)} solves, {1000 * np.median(solves):.0f} ms in the middle, {1000 * max(solves):.0f} at most" if solves else ""))
    if took:
        print(f"placing the LEDs: {100 * took[-1][1] / lasted:.0f}% of another core; an answer takes {1000 * np.percentile([t for t, _ in took], 90):.0f} ms or less nine times in ten, {1000 * max(t for t, _ in took):.0f} at most; "
              f"{state['dropped']} frames dropped; {state['read']} lights read" + (f"; {state['error']}" if state["error"] else ""))
    behind = lasted > 1.02 * ran + 1 or (late > LATE_MS).mean() > 0.01 or state["dropped"]
    print("this computer keeps up" if not behind else "this computer does NOT keep up")


if __name__ == "__main__":
    main()
