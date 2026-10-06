#!/usr/bin/env python3
"""LAN fleet server, capture recorder and waypoint controller (1–4 robots).

Run `python host/fleet_server.py --demo` for the native live GUI with two
simulated TCP robots, or see docs/control/persistent-client-api.md for physical robots.
"""
from rrv2.runtime.server import (
    FleetServer, Session, Recorder, ROOT, DEMO_TOKEN, Profile, ExploreConfig,
    config_for, load_profiles, Explorer, sector_ranges_mm, OP_NAMES,
    LiveMap, MapConfig, counts_per_second, to_channels, to_chassis,
    Odometry, yaw_from_quat, Waypoint, guide, wheel_speeds,
)
from rrv2.runtime.launcher import run, main


if __name__ == "__main__":
    raise SystemExit(main())
