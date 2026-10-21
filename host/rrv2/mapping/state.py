"""Mapping-owned live map, trajectory and latest ToF observations.

Composition supplies pose reads and encoder-anchor presence explicitly. No map
operation receives the legacy Session facade or writes estimator/control state.
Bound sessions admit work to a spawned map owner. Explicit offline methods retain
the synchronous algorithm for offline tools and deterministic checks.
"""
from collections import deque
from dataclasses import asdict, dataclass, field
import hashlib
import hmac
import json
import math
import secrets
import weakref

from rrv2.protocol.types import Code, Error, Ok, freeze_json

from .live_map import LiveMap, MapConfig
from .geometry import geometry_from_snapshot
from .runtime import RuntimeMapping


WORK_BYTES = 65536


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


@dataclass(frozen=True, slots=True)
class MappingWork:
    """Bounded immutable owner-issued bytes; no map, grid, Session or callback."""
    payload: bytes

    def __post_init__(self):
        if type(self.payload) is not bytes or not 0 < len(self.payload) <= WORK_BYTES:
            raise ValueError("invalid mapping work bytes")


@dataclass
class MappingState(RuntimeMapping):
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

    def receive_feature_offline(self, sample, estimate):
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
        from .time_frames import PoseHistory
        runtime_history = PoseHistory()
        def commit():
            self._frames = None
            self._history = None
            self._typed_generation = None
            self._observations = observations
            self._alignment_lost = False
            self._retired_epoch = floor
            if hasattr(self, '_slots'):
                self._fence += 1
                self._history_active = self._history_dirty = False
                if self._runtime_generation is not None:
                    self._runtime_epoch_floor = max(self._runtime_epoch_floor, self._runtime_generation[2])
                self._runtime_generation = None
                self._runtime_latest.clear()
                self._runtime_history = runtime_history
                self._legacy_poses.clear()
                self._revision = None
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
        if changed and not hasattr(self, '_slots'):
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
            if hasattr(self, '_slots'):
                from .submaps import geometry_value
                self._geometry = geometry_value(geometry)
                self.map = None
        return commit

    def bind_config(self, snapshot):
        self.prepare_config(snapshot)()

    @property
    def config_snapshot(self):
        return getattr(self, '_config_snapshot', None)

    def initialize(self, calibrated):
        if not hasattr(self, '_slots') and not getattr(self, '_configured_mode', False) and calibrated:
            self.map = LiveMap(MapConfig())  # compatibility only: labelled legacy-unverified

    def _enabled(self, calibrated):
        if getattr(self, '_configured_mode', False):
            return self.config_snapshot is not None and self.config_snapshot.readiness == 'active'
        return calibrated

    def carry_from(self, previous: "MappingState"):
        if hasattr(self, '_slots'):
            return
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
        if hasattr(self, '_slots'):
            self.prepare_reset(calibrated)()
            return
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
        if hasattr(self, '_slots'):
            clear_typed = self._prepare_typed_clear()
            tofs, tof_at = {}, {}
            def commit_runtime():
                clear_typed()
                self.map = None
                self.trajectory.clear()
                self.tofs, self.tof_at, self.tof = tofs, tof_at, None
                self.last_tof_at = 0
            return commit_runtime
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

    def _work_context(self):
        # Keep one current context, never a per-work ledger or retained frame.
        current = self.map
        settings = _canonical(asdict(current.cfg)) if current else b""
        objects = (current, current.geometry if current else None, self.config_snapshot,
                   current.grid if current else None)
        refs = tuple(weakref.ref(value) if value is not None else None for value in objects)
        context = (refs, settings, (current.n, current.origin) if current else ())
        previous = getattr(self, '_deferred_context', None)
        same = (previous is not None and all(
                    (old is None and new is None) or (old is not None and new is not None and old() is new)
                    for old, new in zip(previous[0], objects)) and context[1:] == previous[1:])
        if not same:
            generation = getattr(self, '_deferred_generation', 0)
            if generation >= 2**64-1:
                raise ValueError("mapping generation exhausted")
            self._deferred_generation = generation+1
            self._deferred_context = context
        return self._deferred_generation

    def admit_frame(self, data, uptime_ms, now, anchored):
        """Publish valid latest/safety observation now; capture bounded optional work.

        Missing alignment still admits latest telemetry, but returns NOT_READY.
        Local bracket provenance is not calibrated/world/host-age proof.
        """
        try:
            if (type(data) is not dict or type(anchored) is not bool
                    or type(uptime_ms) is not int or not 0 <= uptime_ms < 2**32
                    or type(now) not in (int, float) or not math.isfinite(now)
                    or not 0 <= now*1e9 < 2**64):
                return Error(Code.INVALID)
            slot = data.get('sensor')
            at = data.get('esp_millis', uptime_ms)
            dist, status = data.get('dist'), data.get('status')
            if (type(slot) is not int or slot not in (0, 1, 2)
                    or type(at) is not int or not 0 <= at < 2**32
                    or type(dist) not in (list, tuple) or len(dist) not in (16, 64)
                    or type(status) not in (list, tuple) or len(status) != len(dist)):
                return Error(Code.INVALID)
            # Match decoded signed-i16 distance/u8 status arrays, including bad
            # measurements. Booleans/strings/ragged target counts are not data.
            targets = len(dist[0]) if type(dist[0]) in (list, tuple) else 0
            if not 1 <= targets <= 4:
                return Error(Code.INVALID)
            for name, lower, upper in (('dist', -32768, 32767), ('status', 0, 255),
                                       ('sig', 0, 2**32-1), ('sigma', 0, 65535), ('refl', 0, 255)):
                if name not in data:
                    continue
                zones = data[name]
                if (type(zones) not in (list, tuple) or len(zones) != len(dist)
                        or any(type(zone) not in (list, tuple) or len(zone) != targets
                               or any(type(v) is not int or not lower <= v <= upper for v in zone)
                               for zone in zones)):
                    return Error(Code.INVALID)
            for name, upper in (('amb', 2**32-1), ('spads', 2**32-1), ('ntgt', 255)):
                if name in data and (type(data[name]) not in (list, tuple) or len(data[name]) != len(dist)
                        or any(type(v) is not int or not 0 <= v <= upper for v in data[name])):
                    return Error(Code.INVALID)
            for name, expected in (('resolution', len(dist)), ('targets_per_zone', targets)):
                if name in data and (type(data[name]) is not int or data[name] != expected):
                    return Error(Code.INVALID)
            # Bounded canonical copy rejects arbitrary objects/nonfinite/deep input
            # before safety/latest mutation; individual invalid zones remain data.
            freeze_json(data, max_bytes=60000)
            detached = json.loads(_canonical(data))
            if self.map and self.map.geometry:
                geometry = next((g for g in self.map.geometry.sensors if g.slot == slot), None)
                if geometry is None or geometry.rows**2 != len(dist):
                    return Error(Code.INVALID)
            if now < self.tof_at.get(slot, 0):
                return Error(Code.STALE)
            self.tofs[slot] = detached
            self.tof_at[slot] = now
            if slot == 0:
                self.tof = detached
            self.last_tof_at = max(self.last_tof_at, now)
            if self.map is None:
                return Ok(None)
            alignment = self.map.capture_alignment(at) if anchored else None
            if alignment is None:
                return Error(Code.NOT_READY)
            generation = self._work_context()
            ordinal = getattr(self, '_work_ordinal', 0)
            if ordinal >= 2**64-1:
                return Error(Code.FULL)
            if not hasattr(self, '_work_key'):
                self._work_key = secrets.token_bytes(32)  # bounded local work integrity, no wire identity
            body = dict(version=1, generation=generation, ordinal=ordinal+1,
                        frame=detached, uptime_ms=uptime_ms, received_ns=int(now*1e9),
                        acquired_ms=at, pose=alignment[0], steady=alignment[1])
            encoded = _canonical(body)
            payload = _canonical(dict(body=body, seal=hmac.digest(self._work_key, encoded, 'sha256').hex()))
            work = MappingWork(payload)
            self._work_ordinal = ordinal+1
            return Ok(work)
        except (ValueError, TypeError, OverflowError, RecursionError):
            return Error(Code.INVALID)

    def apply_frame(self, work):
        """Consume once, in increasing admission order, without changing latest state."""
        if type(work) is not MappingWork:
            return Error(Code.INVALID)
        try:
            envelope = json.loads(work.payload)
            if type(envelope) is not dict or set(envelope) != {'body', 'seal'}:
                return Error(Code.INVALID)
            body = envelope['body']
            if (type(body) is not dict or set(body) != {'version', 'generation', 'ordinal', 'frame',
                    'uptime_ms', 'received_ns', 'acquired_ms', 'pose', 'steady'}
                    or type(envelope['seal']) is not str or len(envelope['seal']) != 64
                    or _canonical(envelope) != work.payload or not hasattr(self, '_work_key')
                    or not hmac.compare_digest(envelope['seal'], hmac.digest(self._work_key, _canonical(body), 'sha256').hex())):
                return Error(Code.INVALID)
            if (body['generation'] != self._work_context() or self.map is None
                    or body['ordinal'] <= getattr(self, '_work_applied', 0)):
                return Error(Code.STALE)
            # Seal proves the captured shape/pose/time and owner; only this scalar
            # high-water mark is retained. Dropped/unapplied work consumes no ledger.
            self._work_applied = body['ordinal']
            self.map.add_captured_frame(body['frame'], tuple(body['pose']),
                                       body['acquired_ms'], body['steady'])
            return Ok(None)
        except (ValueError, TypeError, OverflowError, RecursionError, KeyError):
            return Error(Code.INVALID)

    def receive_frame(self, data, uptime_ms, now, anchored):
        self.tofs[data["sensor"]] = data
        if self.map and anchored:
            self.map.add_frame(data, uptime_ms)
        self.tof_at[data["sensor"]] = now
        if data["sensor"] == 0:
            self.tof = data
        self.last_tof_at = now
