#!/usr/bin/env python3
"""LAN fleet server, capture recorder and waypoint controller (1–16 robots).

Run `python host/fleet_server.py --demo` for the native live GUI with two
simulated TCP robots, or see docs/control/persistent-client-api.md for physical robots.
"""
from __future__ import annotations

import argparse
import asyncio
from dataclasses import asdict
import json
import os
from pathlib import Path
import re
import time

from rrv2.config import load_profiles
from rrv2.runtime.paths import ROOT, DEMO_TOKEN
from rrv2.runtime.server import FleetServer
from rrv2.protocol.negotiation import PolicyOptions


_TELEOP_FEATURES = sum(1 << bit for bit in (0, 1, 2, 3, 5, 8, 9, 10, 11))


def _protocol_options(args):
    mode = getattr(args, "protocol", "legacy")
    if type(mode) is not str or mode not in ("legacy", "prefer-v2", "require-v2"):
        raise ValueError("protocol must be legacy, prefer-v2 or require-v2")
    if mode == "legacy":
        return None
    if args.demo:
        raise ValueError("--demo supports only --protocol legacy")
    # Requiring v2 requires the exchange, not every optional feature or readiness.
    supported = _TELEOP_FEATURES
    if getattr(args, 'navigation_evidence', None) is not None:
        supported |= (1 << 6) | (1 << 7)
    return PolicyOptions(mode.replace("-", "_"), supported=supported, required=0)


async def run(args, publish=None, ready=None, shutdown=None):
    options = _protocol_options(args)
    from rrv2.simulation.robot import SimRobot, demo_profiles
    profiles = demo_profiles(args.robots) if args.demo else load_profiles(args.config)
    extra = {} if options is None else {"protocol_options": options}
    extra["capture_quota_bytes"] = getattr(args, "capture_quota_mib", 1024) * 1024**2
    if getattr(args, 'navigation_evidence', None) is not None:
        extra['navigation_evidence'] = args.navigation_evidence
    if getattr(args, 'navigation_workspace', None) is not None:
        from .navigation_supervisor import workspace_read
        extra['shared_workspace'] = workspace_read(args.navigation_workspace)
    server = FleetServer(DEMO_TOKEN if args.demo else args.token, profiles, args.capture_dir, args.max_robots, **extra)
    tasks = []
    result = 0
    web = None
    supervisor = None
    try:
        await server.start(args.bind or ("127.0.0.1" if args.demo else "0.0.0.0"), args.port)
        if getattr(args, 'navigation_socket', None) is not None:
            from .navigation_supervisor import LocalControl
            supervisor = LocalControl(server, args.navigation_socket)
            await supervisor.start()
        if ready:
            ready(server)
        print(f"Fleet listening on {server.address}; capture: {server.recorder.path}", flush=True)
        if getattr(args, "web", None):
            from rrv2.clients.web.server import WebServer
            web = WebServer(server, args.bind or "0.0.0.0", args.web)
            await web.start()
            print(f"Live map page at {web.address}", flush=True)
        keep_sensors = getattr(args, "sensors", False)
        if args.demo:
            for key, profile in profiles.items():
                simulator = SimRobot(int(key, 16), profile, DEMO_TOKEN, tof=key == next(iter(profiles)))
                tasks.append(asyncio.create_task(simulator.run("127.0.0.1", server.port)))
        started = time.monotonic()
        test_started = False
        while shutdown is None or not shutdown.is_set():
            await asyncio.sleep(.1)
            if publish:
                publish(server.snapshot())
            if keep_sensors:
                await server.sensors(None, True)
            if args.test_forward:
                connected = [s for s in server.sessions.values() if s.ready and s.state]
                if not test_started and len(connected) == args.robots:
                    await server.forward([s.key for s in connected])
                    test_started = True
                if test_started and all(s.goal and s.goal.status == "reached" for s in connected) and len(connected) == args.robots:
                    print(json.dumps({s.key: dict(status=s.goal.status, error_m=s.goal.error(s.odom.pose),
                                                   pose=asdict(s.odom.pose)) for s in connected}, indent=2), flush=True)
                    break
                if any(s.goal and s.goal.status == "fault" for s in server.sessions.values()) or time.monotonic() - started > 25:
                    print("Waypoint rehearsal failed; inspect the capture.", flush=True)
                    result = 1
                    break
    finally:
        if supervisor is not None:
            await supervisor.close()
        if web:
            await web.close()
        await server.close()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="connect simulated robots over real loopback TCP")
    parser.add_argument("--robots", type=int, choices=range(1, 17), default=2, help="demo robot count")
    parser.add_argument("--max-robots", type=int, choices=range(1, 17), default=4)
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--protocol", choices=("legacy", "prefer-v2", "require-v2"), default="legacy",
                        help="explicit protocol mode; v2 features are optional and never grant motion")
    parser.add_argument("--test-forward", action="store_true", help="automated 0.5 m test; requires --demo --headless")
    parser.add_argument("--bind")
    parser.add_argument("--port", type=int, default=7447)
    parser.add_argument("--config", type=Path)
    parser.add_argument('--navigation-evidence', type=Path,
                        help='validated host navigation calibration file; grants no motion by itself')
    parser.add_argument('--navigation-workspace', type=Path)
    parser.add_argument('--navigation-socket', type=Path)
    parser.add_argument("--token", default=os.getenv("RRV2_FLEET_TOKEN", ""), help="prefer the RRV2_FLEET_TOKEN environment variable")
    parser.add_argument("--capture-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--capture-quota-mib", type=int, default=1024,
                        help="capture quota including chunks, SQLite and temporary files")
    parser.add_argument("--web", type=int, help="serve the live map page (map, camera, Explore/Stop) on this HTTP port")
    parser.add_argument("--sensors", action="store_true", help="keep every robot's sensors running while connected (default: idle until Start/forward)")
    args = parser.parse_args()
    try:
        _protocol_options(args)
    except ValueError as exc:
        parser.error(str(exc))
    if args.test_forward and not (args.demo and args.headless):
        parser.error("--test-forward requires --demo --headless")
    if args.demo and args.robots > args.max_robots:
        parser.error("--robots exceeds --max-robots")
    if not 0 <= args.port <= 65535:
        parser.error("port must be 0–65535")
    if not args.demo and not re.fullmatch(r"[0-9a-fA-F]{32}", args.token):
        parser.error("set RRV2_FLEET_TOKEN to match include/robot_local.h")
    try:
        if args.headless:
            return asyncio.run(run(args))
        from rrv2.clients.dashboard.tk_dashboard import launch
        return launch(args)
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError) as exc:
        parser.exit(1, f"fleet: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
