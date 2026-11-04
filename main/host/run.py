"""Run the fleet without the test page: record to data/ and map live.

    python main/host/run.py --record --map

The live map calls the same code as analysis/replay.py, so it needs numpy.
Maps are rewritten as data/map_<chip id>.png every few seconds.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import time

from fleet import PORT, ROOT, Fleet

MAP_EVERY_S = 5


def capture_path():
    return ROOT / "data" / f"fleet_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.jsonl"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--record", action="store_true", help="write a capture to data/")
    ap.add_argument("--map", action="store_true", help="build a map of each robot while it runs")
    a = ap.parse_args()
    mappers = {}
    on_packet = None
    if a.map:
        from analysis.replay import Mapper

        def on_packet(robot, kind, data, uptime_ms):
            if robot.id not in mappers:
                mappers[robot.id] = Mapper(robot.id)
            mappers[robot.id].feed(kind, data, uptime_ms)

    fleet = Fleet(a.port, capture=capture_path() if a.record else None, on_packet=on_packet)
    print(f"listening for robots on port {fleet.port}", flush=True)
    try:
        while True:
            time.sleep(MAP_EVERY_S)
            for robot_id, mapper in list(mappers.items()):
                (ROOT / "data" / f"map_{robot_id}.png").write_bytes(mapper.live.render_png())
    except KeyboardInterrupt:
        pass
    finally:
        fleet.close()


if __name__ == "__main__":
    main()
