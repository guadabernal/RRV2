"""Mapping-owned live map, trajectory and latest ToF observations.

Composition supplies pose reads and encoder-anchor presence explicitly. No map
operation receives the legacy Session facade or writes estimator/control state.
All work remains synchronous, including frame integration and rendering.
"""
from collections import deque
from dataclasses import dataclass, field

from .live_map import LiveMap, MapConfig


@dataclass
class MappingState:
    map: LiveMap | None = None
    trajectory: deque = field(default_factory=lambda: deque(maxlen=300))
    last_tof_at: float = 0
    tofs: dict = field(default_factory=dict)
    tof_at: dict = field(default_factory=dict)
    tof: dict | None = None

    def receive_feature(self, sample, estimate):
        """Inert typed input; config prepare remains pure/non-failing commit only."""
        from rrv2.protocol.types import Code, Error
        return Error(Code.UNSUPPORTED)

    def prepare_config(self, snapshot):
        # Pure preflight; commit must remain a non-failing pointer swap, no effects.
        from rrv2.config.snapshot import check_snapshot
        check_snapshot(snapshot)
        return lambda: setattr(self, '_config_snapshot', snapshot)

    def bind_config(self, snapshot):
        self.prepare_config(snapshot)()

    @property
    def config_snapshot(self):
        return getattr(self, '_config_snapshot', None)

    def initialize(self, calibrated):
        if calibrated:
            self.map = LiveMap(MapConfig())

    def carry_from(self, previous: "MappingState"):
        # Reconnect carries map/path identity, not the old latest ToF buffers.
        self.map, self.trajectory = previous.map, previous.trajectory

    def reset(self, calibrated):
        self.trajectory.clear()
        self.map = LiveMap(MapConfig()) if calibrated else None

    def observe_pose(self, uptime_ms, calibrated, encoders, pose):
        if calibrated and encoders and self.map:
            self.map.add_pose(uptime_ms, pose.x_m, pose.y_m, pose.heading_rad)

    def record_position(self, x_m, y_m):
        self.trajectory.append((x_m, y_m))

    def receive_frame(self, data, uptime_ms, now, anchored):
        self.tofs[data["sensor"]] = data
        if self.map and anchored:
            self.map.add_frame(data, uptime_ms)
        self.tof_at[data["sensor"]] = now
        if data["sensor"] == 0:
            self.tof = data
        self.last_tof_at = now
