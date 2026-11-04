"""Robot test page. Plug the PC into the router, power the robots, then:

    python test/run.py            and open http://127.0.0.1:8000
    python test/run.py --sim 2    the same page with pretend robots, no hardware

Standard library only. The page is served to this PC only; see test/README.md.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path
import socket
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "main" / "host"))
sys.path.insert(0, str(HERE))
import api  # noqa: E402
from fleet import PORT, ROOT, Fleet  # noqa: E402


def serve(fleet: Fleet, port: int):
    page = (HERE / "index.html").read_bytes()

    class Handler(api.Handler):
        def get(self, path, query):
            if path == "/":
                self.reply(page, "text/html; charset=utf-8")
            else:
                super().get(path, query)

    Handler.fleet = fleet
    return api.server(Handler, port)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8000, help="web page port")
    ap.add_argument("--robot-port", type=int, default=PORT, help="port the robots dial")
    ap.add_argument("--sim", type=int, default=0, metavar="N", help="start N pretend robots (1-4)")
    ap.add_argument("--record", action="store_true", help="also write a capture to data/")
    a = ap.parse_args()
    capture = ROOT / "data" / f"fleet_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.jsonl" if a.record else None
    fleet = Fleet(a.robot_port, capture=capture)
    if a.sim:
        from analysis.profiles import PROFILES
        from fake_robot import FakeRobot
        for chip_id, profile in list(PROFILES.items())[:a.sim]:
            FakeRobot(chip_id, fleet.port, tof_mount_deg=list(profile.tof_mount_deg.values()), imu=profile.has_imu,
                      swap_sides=profile.swap_sides)
    addresses = sorted({info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)})
    print(f"robots dial port {fleet.port} on one of: {', '.join(addresses)}")
    print(f"open http://127.0.0.1:{a.port}", flush=True)
    server = serve(fleet, a.port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        fleet.close()


if __name__ == "__main__":
    main()
