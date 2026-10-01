"""Mission-owned mutable state; transport and estimation are separate owners."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import time

from rrv2.config import ExploreConfig
from rrv2.navigation import Waypoint
from .exploration import Explorer


@dataclass
class ControlState:
    localization_fault: bool = False
    localization_token: object = None  # first gap installs a unique captured fence
    acquisition_mission: bool | None = None
    motion_preflight: bool = False
    acknowledgment_fault: bool = False  # generation-local latch; late legacy ACK has no effects
    last_drive_at: float = 0
    goal: Waypoint | None = None
    explorer: Explorer | None = None
    resume_explore: ExploreConfig | None = None   # exploration to restart once this reconnected session is ready
    resume_sensors: bool = False   # the previous session had the sensors running: ask again once welcomed
    explore_faulted: ExploreConfig | None = None   # an exploration ended by a link fault: resume it if the robot is right back
    status: str = "handshake"
    last_command: str = ""
    speed_mode: bool = False     # firmware accepted this profile's CONFIG; guide with DRIVE_SPEED
    sensors_on: bool = False     # the robot has been asked to run its sensors (idle otherwise)
    sensors_control: bool = True # firmware understands SENSORS (older builds stream whenever connected)
    last_change: list = field(default_factory=lambda: [time.monotonic()] * 2)
    controller: asyncio.Task | None = None
