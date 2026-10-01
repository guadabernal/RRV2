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

    def bind_record_sink(self, write):
        if getattr(self, '_record_sink', None) is not None or not callable(write):
            raise ValueError('record sink already bound or invalid')
        self._record_sink = write

    def frame_snapshot(self):
        return getattr(self, '_frames', None)

    def receive_feature(self, sample, estimate):
        from dataclasses import asdict
        import fleet_protocol as wire
        from rrv2.protocol.features import Sample, Estimate
        from rrv2.protocol.types import Code, Error, Identity, Ok
        from rrv2.estimation.service import observation_record
        from .time_frames import PoseHistory, frames
        if type(sample) is not Sample or sample.kind not in ('state', 'tof'):
            return Error(Code.UNSUPPORTED)
        config = self.config_snapshot
        if config is None:
            return Error(Code.UNSUPPORTED)
        if config.readiness != 'active' or type(estimate) is not Estimate:
            return Error(Code.NOT_READY)
        stamp = sample.stamp
        if (type(stamp.identity) is not Identity or stamp.identity != estimate.stamp.identity
                or stamp.revision != config.revision or stamp.revision != estimate.stamp.revision
                or stamp.identity.robot_id != config.robot_id):
            return Error(Code.STALE)
        if stamp.acquired_us is None:
            return Error(Code.NOT_READY)
        generation = (stamp.identity, config.revision, estimate.odom_epoch)
        if estimate.odom_epoch <= getattr(self, '_retired_epoch', 0):
            return Error(Code.STALE)
        old_generation = getattr(self, '_typed_generation', None)
        if old_generation is not None and generation != old_generation and estimate.odom_epoch <= old_generation[2]:
            return Error(Code.STALE)
        if getattr(self, '_typed_generation', None) != generation:
            # Never adopt the legacy reconnect map, even with matching uptime.
            self.map = LiveMap(MapConfig(), geometry=geometry_from_snapshot(config))
            self.trajectory = deque(maxlen=300)
            self._history = PoseHistory()
            self._typed_generation = generation
            self._observations = {}
            self._alignment_lost = False
        key = stamp.stream
        previous = self._observations.get(key)
        if previous:
            if stamp.acquisition_id == previous.stamp.acquisition_id:
                return Ok(None) if (sample.payload, stamp.acquired_us, stamp.revision) == (previous.payload, previous.stamp.acquired_us, previous.stamp.revision) else Error(Code.INVALID)
            if stamp.acquisition_id < previous.stamp.acquisition_id:
                return Error(Code.STALE)
        if sample.kind == 'state':
            if estimate.stamp != stamp or not self._history.add(estimate):
                return Error(Code.STALE)
            self._alignment_lost |= estimate.status == 'gap'
            self.map.add_pose(stamp.acquired_us/1000, estimate.pose.x_m,
                              estimate.pose.y_m, estimate.pose.yaw_rad)
            self.record_position(estimate.pose.x_m, estimate.pose.y_m)
            pose = estimate.pose
        else:
            if self._alignment_lost:
                return Error(Code.NOT_READY)
            pose = self._history.at(stamp)
            if pose is None:
                return Error(Code.NOT_READY)
            try:
                frame = wire.unpack_tof(sample.payload)
                points = self.map.geometry.project(frame)
            except (ValueError, TypeError, AttributeError):
                return Error(Code.INVALID)
            # Acquisition metadata is authoritative, never frame/header millis.
            self.map.add_projected_frame(sample.sensor_id, points,
                                         (pose.x_m, pose.y_m, pose.yaw_rad), stamp.acquired_us/1000)
        self._observations[key] = sample  # max STATE + three ToF payloads, <=16 KiB
        self._frames = frames(estimate, self.map.corr, self.map.geometry)
        sink = getattr(self, '_record_sink', None)
        if sink is not None:
            record = observation_record(sample, estimate, 'mapping', dict(
                transforms=asdict(self._frames), measurement_pose=asdict(pose),
                pose_retention_loss=self._history.dropped, unknown_motion=self._alignment_lost, world_alignment='unknown'))
            try:
                result = sink(record)
                self.record_result = result if type(result) in (Ok, Error) else Error(Code.FAILED)
            except Exception:
                self.record_result = Error(Code.FAILED)
        return Ok(None)

    def _prepare_typed_clear(self):
        # Allocate before any publication/reset mutation. Keep only a bounded
        # high-water mark so a retired origin cannot be resurrected by replay.
        generation = getattr(self, '_typed_generation', None)
        floor = max(getattr(self, '_retired_epoch', 0), generation[2] if generation else 0)
        observations = {}
        def commit():
            self._frames = None
            self._history = None
            self._typed_generation = None
            self._observations = observations
            self._alignment_lost = False
            self._retired_epoch = floor
        return commit

    def prepare_config(self, snapshot):
        # Prepare complete geometry/map before publication; commit only swaps pointers.
        from rrv2.config.snapshot import check_snapshot
        check_snapshot(snapshot)
        configured = snapshot is not None or getattr(self, '_configured_mode', False)
        geometry = geometry_from_snapshot(snapshot) if snapshot is not None else None
        replacement = self.map
        trajectory = self.trajectory
        changed = configured and snapshot is not self.config_snapshot
        clear_typed = self._prepare_typed_clear() if changed else None
        if changed:
            replacement = (LiveMap(MapConfig(), geometry=geometry)
                           if snapshot is not None and snapshot.readiness == 'active' else None)
            trajectory = deque(maxlen=300)
        def commit():
            self._config_snapshot = snapshot
            self._configured_mode = configured
            self.map = replacement
            self.trajectory = trajectory
            if clear_typed is not None:
                clear_typed()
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
        if getattr(self, '_configured_mode', False):
            replacement = (LiveMap(MapConfig(), geometry=geometry_from_snapshot(self.config_snapshot))
                           if self._enabled(calibrated) else None)
        else:
            replacement = LiveMap(MapConfig()) if calibrated else None
        clear_typed = self._prepare_typed_clear()
        # Preserve legacy successful in-place clearing, but never clear before
        # geometry/allocation preflight can fail.
        self.trajectory.clear()
        self.map = replacement
        clear_typed()

    def prepare_reset(self, calibrated):
        if getattr(self, '_configured_mode', False):
            replacement = (LiveMap(MapConfig(), geometry=geometry_from_snapshot(self.config_snapshot))
                           if self._enabled(calibrated) else None)
        else:
            replacement = LiveMap(MapConfig()) if calibrated else None
        trajectory = deque(maxlen=300)
        tofs, tof_at = {}, {}
        clear_typed = self._prepare_typed_clear()
        def commit():
            self.map, self.trajectory = replacement, trajectory
            self.tofs, self.tof_at, self.tof = tofs, tof_at, None
            self.last_tof_at = 0
            clear_typed()
        return commit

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
