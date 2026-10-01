"""Mapping-owned live map, trajectory and latest ToF observations.

Composition supplies pose reads and encoder-anchor presence explicitly. No map
operation receives the legacy Session facade or writes estimator/control state.
All work remains synchronous, including frame integration and rendering.
"""
from collections import deque
from dataclasses import dataclass, field

from .live_map import LiveMap, MapConfig
from .geometry import geometry_from_snapshot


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
        # Prepare complete geometry/map before publication; commit only swaps pointers.
        from rrv2.config.snapshot import check_snapshot
        check_snapshot(snapshot)
        configured = snapshot is not None or getattr(self, '_configured_mode', False)
        geometry = geometry_from_snapshot(snapshot) if snapshot is not None else None
        replacement = self.map
        trajectory = self.trajectory
        if configured and snapshot is not self.config_snapshot:
            replacement = (LiveMap(MapConfig(), geometry=geometry)
                           if snapshot is not None and snapshot.readiness == 'active' else None)
            trajectory = deque(maxlen=300)
        def commit():
            self._config_snapshot = snapshot
            self._configured_mode = configured
            self.map = replacement
            self.trajectory = trajectory
        return commit

    def bind_config(self, snapshot):
        self.prepare_config(snapshot)()

    @property
    def config_snapshot(self):
        return getattr(self, '_config_snapshot', None)

    def initialize(self, calibrated):
        if not getattr(self, '_configured_mode', False) and calibrated:
            self.map = LiveMap(MapConfig())  # compatibility only: labelled legacy-unverified

    def _enabled(self, calibrated):
        if getattr(self, '_configured_mode', False):
            return self.config_snapshot is not None and self.config_snapshot.readiness == 'active'
        return calibrated

    def carry_from(self, previous: "MappingState"):
        # Carry only an identically configured map, never legacy geometry under a new hash.
        current, old = self.config_snapshot, previous.config_snapshot
        configured = getattr(self, '_configured_mode', False)
        old_configured = getattr(previous, '_configured_mode', False)
        compatible = (not configured and not old_configured or
                      configured and old_configured and current is not None and old is not None
                      and current.robot_id == old.robot_id and current.revision == old.revision
                      and current.readiness == old.readiness == 'active')
        if compatible:
            self.map, self.trajectory = previous.map, previous.trajectory

    def reset(self, calibrated):
        self.trajectory.clear()
        if getattr(self, '_configured_mode', False):
            self.map = (LiveMap(MapConfig(), geometry=geometry_from_snapshot(self.config_snapshot))
                        if self._enabled(calibrated) else None)
        else:
            self.map = LiveMap(MapConfig()) if calibrated else None

    def observe_pose(self, uptime_ms, calibrated, encoders, pose):
        if self._enabled(calibrated) and encoders and self.map:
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
