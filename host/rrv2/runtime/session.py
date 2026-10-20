"""Legacy Session facade; only composition may cross its domain owners."""
from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass, field, InitVar
from functools import wraps
import inspect
import time

from rrv2.registry import TransportSession
from rrv2.config import Profile, ExploreConfig
from rrv2.config import runtime as config_runtime
from rrv2.config.snapshot import check_snapshot
from rrv2.control.exploration import Explorer
from rrv2.control.state import ControlState
from rrv2.estimation import Odometry
from rrv2.estimation.state import EstimationState
from rrv2.mapping.live_map import LiveMap
from rrv2.mapping.state import MappingState
from rrv2.navigation import Waypoint


@dataclass
class Session(TransportSession[Profile]):
    """Legacy constructor/attribute facade over explicit domain owners.

    Declarations retain dataclass introspection and constructor compatibility;
    descriptors below route storage to control/estimation/mapping.
    Domain services receive handles, never this broad compatibility facade.
    """
    odom: Odometry = field(init=False)
    last_state_at: float = 0
    last_tof_at: float = 0
    tofs: dict = field(default_factory=dict)          # sensor index -> latest decoded frame
    tof_at: dict = field(default_factory=dict)        # sensor index -> monotonic time
    last_drive_at: float = 0
    state: dict = field(default_factory=dict)
    tof: dict | None = None
    imu: dict | None = None
    imu_yaw: float | None = None
    imu_gap_s: float = 1.0       # smoothed interval between IMU packets; the heading is fused only at full rate
    yaw_rate: float = 0.0        # chassis turn rate from consecutive IMU yaws, rad/s, left positive (0 without a fresh IMU)
    last_imu_at: float = 0
    imu_count: int = 0
    goal: Waypoint | None = None
    explorer: Explorer | None = None
    resume_explore: ExploreConfig | None = None   # exploration to restart once this reconnected session is ready
    resume_sensors: bool = False   # the previous session had the sensors running: ask again once welcomed
    explore_faulted: ExploreConfig | None = None   # an exploration ended by a link fault: resume it if the robot is right back
    map: LiveMap | None = None
    status: str = "handshake"
    last_command: str = ""
    speed_mode: bool = False     # firmware accepted this profile's CONFIG; guide with DRIVE_SPEED
    sensors_on: bool = False     # the robot has been asked to run its sensors (idle otherwise)
    sensors_control: bool = True # firmware understands SENSORS (older builds stream whenever connected)
    last_change: list = field(default_factory=lambda: [time.monotonic()] * 2)
    trajectory: deque = field(default_factory=lambda: deque(maxlen=300))
    samples: deque = field(default_factory=lambda: deque(maxlen=40))
    controller: asyncio.Task | None = None
    mapping_runtime: InitVar[tuple | None] = None

    def __post_init__(self, mapping_runtime=None):
        if mapping_runtime is not None:
            self.mapping.configure_runtime(*mapping_runtime)
        self.bind_config(config_runtime.snapshot_for(self.profile))
        self.odom = Odometry(self.profile)
        self.mapping.initialize(self.profile.calibrated)

    def bind_config(self, snapshot):
        check_snapshot(snapshot, self.robot_id)
        commits = (self.estimation.prepare_config(snapshot), self.mapping.prepare_config(snapshot))
        for commit in commits:
            commit()
        self._config_snapshot = snapshot

    @property
    def config_snapshot(self):
        return self._config_snapshot


# Preserve the legacy dataclass positional constructor while fields move to owners.
_SESSION_ARGUMENTS = (
    'robot_id', 'session_id', 'writer', 'profile', 'capabilities', 'firmware', 'peer', 'rx_seq',
    'uptime_ms', 'ready', 'connected', 'last_state_at', 'last_tof_at', 'tofs', 'tof_at',
    'last_drive_at', 'tx_seq', 'pending', 'state', 'tof', 'imu', 'imu_yaw', 'imu_gap_s',
    'yaw_rate', 'last_imu_at', 'imu_count', 'goal', 'explorer', 'resume_explore',
    'resume_sensors', 'explore_faulted', 'map', 'status', 'last_command', 'speed_mode',
    'sensors_on', 'sensors_control', 'last_change', 'trajectory', 'samples', 'packets',
    'sequence_gaps', 'controller',
)
_session_init = Session.__init__
_session_signature = inspect.signature(_session_init)


@wraps(_session_init)
def _legacy_session_init(self, *args, **kwargs):
    if len(args) > len(_SESSION_ARGUMENTS):
        raise TypeError("too many positional arguments for Session")
    for name, value in zip(_SESSION_ARGUMENTS, args):
        if name in kwargs:
            raise TypeError(f"Session got multiple values for argument {name!r}")
        kwargs[name] = value
    _session_init(self, **kwargs)


_legacy_session_init.__signature__ = _session_signature.replace(parameters=[
    _session_signature.parameters[name] for name in ("self", *_SESSION_ARGUMENTS)])
Session.__init__ = _legacy_session_init
Session.__match_args__ = _SESSION_ARGUMENTS


# Retain the legacy dataclass surface while each domain stores its own fields.
# Generated __init__ assigns these descriptors in its original order, so lazily
# allocate empty owners rather than running new defaults (notably the clock).
def _domain_attribute(owner, owner_type, name):
    def get(self):
        return getattr(self.__dict__[owner], name)

    def set_value(self, value):
        if owner not in self.__dict__:
            self.__dict__[owner] = owner_type.__new__(owner_type)
        setattr(self.__dict__[owner], name, value)

    return property(get, set_value)


for _owner, _type in (("control", ControlState), ("estimation", EstimationState),
                      ("mapping", MappingState)):
    for _name in _type.__dataclass_fields__:
        setattr(Session, _name, _domain_attribute(_owner, _type, _name))
