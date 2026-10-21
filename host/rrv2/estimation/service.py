"""Owner-loop estimator. No motion authority, synchronization or survey origin.

Typed acquisition microseconds never come from header uptime. The explicit legacy
adapter extends serialization millis with half-range ordering, but its estimates
remain uncertain. Retention is 128 observations / 64 KiB payload, 64 source epochs
and 128 consumed reset barriers; exhaustion never silently reuses an identity.
"""
from collections import OrderedDict
from dataclasses import asdict
import inspect
import json
import math
import uuid

import fleet_protocol as wire
from rrv2.config.snapshot import check_snapshot
from rrv2.protocol.features import Estimate, Record, Sample
from rrv2.protocol.types import Code, Error, Identity, LegacyIdentity, Ok, Pose2, ResetBarrier, Velocity
from .odometry import count_delta, wrap, yaw_from_quat

_next_epoch = 0
_namespace = None


def allocate_epoch():
    global _next_epoch, _namespace
    if _next_epoch == 2**64-1:
        raise OverflowError('odometry epoch exhausted')
    if _namespace is None:
        _namespace = uuid.uuid4().hex
    _next_epoch += 1
    return _next_epoch


def frame_names(robot, epoch):
    key = f'{robot:012x}'
    return dict(world='world', map=f'map/{key}', odom=f'odom/{key}/{epoch}', base=f'base/{key}')


def observation_record(sample, estimate, event, details, *, structured=False):
    payload = dict(source_namespace=_namespace, namespace_scope='host-process; capture continuity unproven',
                   frames=frame_names(sample.stamp.identity.robot_id, estimate.odom_epoch),
                   pose=asdict(estimate.pose), status=estimate.status, **details)
    if structured:
        from rrv2.storage.codec import encode
        from rrv2.mapping.values import StructuredRecord
        return StructuredRecord(Record(sample.stamp.identity, sample.stamp, event,
            encode(payload), sample.stamp.revision, estimate.odom_epoch))
    return Record(sample.stamp.identity, sample.stamp, event,
                  json.dumps(payload, sort_keys=True, separators=(',', ':'), allow_nan=False).encode(),
                  sample.stamp.revision, estimate.odom_epoch)


class Estimator:
    def __init__(self, config, *, validate_reset=None):
        check_snapshot(config)
        if config is None or validate_reset is not None and not callable(validate_reset):
            raise ValueError('configuration and optional synchronous proof required')
        self.config = config
        self.validate_reset = validate_reset
        self.epoch = allocate_epoch()
        self.pose = Pose2(0., 0., 0.)
        self._snapshot = None
        self._identity = None
        self._sources = set()
        self._latest = {}
        self._retained = OrderedDict()
        self.retained_bytes = 0
        self._anchor = None
        self._imu = None
        self._variance = 0.
        self._unknown_motion = False  # local relative origin is known; world alignment is not
        self._consumed = set()
        self._busy = False
        self._sink = None
        self.record_result = Ok(None)

    def bind_record_sink(self, write):
        if self._sink is not None or not callable(write):
            raise ValueError('record sink already bound or invalid')
        self._sink = write

    def snapshot(self):
        return self._snapshot

    def observe(self, sample):
        if self._busy:
            return Error(Code.BUSY)
        if type(sample) is not Sample or sample.kind not in ('state', 'imu'):
            return Error(Code.UNSUPPORTED)
        try:
            sample.__post_init__(); sample.stamp.__post_init__()
            data = (wire.unpack_state if sample.kind == 'state' else wire.unpack_imu)(sample.payload)
            if sample.kind == 'imu':
                q = data['quat']
                if not all(math.isfinite(v) for v in (*q, *data['gyro_rads'], *data['accel_ms2'])) or not .9 < sum(v*v for v in q) < 1.1:
                    return Error(Code.INVALID)
        except (ValueError, TypeError, AttributeError):
            return Error(Code.INVALID)
        stamp, identity = sample.stamp, sample.stamp.identity
        if identity.robot_id != self.config.robot_id:
            return Error(Code.STALE)
        if self.config.readiness != 'active':
            return Error(Code.NOT_READY)
        if stamp.revision != self.config.revision:
            return Error(Code.STALE)
        typed = type(identity) is Identity
        if typed and stamp.acquired_us is None:
            return Error(Code.NOT_READY)
        source_changed = self._identity != identity
        if source_changed and identity in self._sources:
            return Error(Code.STALE)
        if source_changed and len(self._sources) >= 64:
            return Error(Code.FULL)
        # Original Stamp is preserved; changing reception/serialization does not
        # turn a retransmitted acquisition into a different physical observation.
        key = (identity, stamp.stream, stamp.acquisition_id if typed else stamp.serialized_ms)
        fingerprint = (sample.payload, stamp.acquired_us, stamp.revision)
        if key in self._retained:
            old, result = self._retained[key]
            return result if old == fingerprint else Error(Code.INVALID)
        previous = None if source_changed else self._latest.get(stamp.stream)
        tick = stamp.acquired_us if typed else stamp.serialized_ms * 1000
        missing = None
        if previous:
            old_id, old_tick, old_raw = previous
            if typed:
                if stamp.acquisition_id <= old_id or tick <= old_tick:
                    return Error(Code.STALE)
                # STATE identities are shared with internal native captures.
                # Only explicit loss or physical/time discontinuity proves a gap.
                if sample.kind != 'state' and stamp.acquisition_id > old_id+1:
                    missing = [old_id+1, stamp.acquisition_id-1]
            else:
                delta = (stamp.serialized_ms-old_raw) & 0xffffffff
                if not 0 < delta < 2**31:
                    return Error(Code.STALE)
                tick = old_tick + delta*1000
        if source_changed:
            # A new connection/boot is a different local origin, even if runtime
            # carried a legacy Odometry object based on serialization uptime.
            if self._identity is not None:
                try:
                    epoch = allocate_epoch()
                except OverflowError:
                    return Error(Code.FULL)
                self.epoch = epoch
            if self._identity is not None:
                self.pose = Pose2(0., 0., 0.)
                self._variance = 0.
                self._unknown_motion = False
            self._sources.add(identity)
            self._identity = identity
            self._snapshot = self._anchor = self._imu = None
            self._latest.clear()
        self._latest[stamp.stream] = (stamp.acquisition_id, tick, stamp.serialized_ms)
        reason = 'connection-origin' if source_changed else None
        drive = self.config.resolved['calibration']['drive']
        velocity = Velocity(0., 0.)
        status = 'uncertain'
        if sample.kind == 'imu':
            self._imu = (tick, yaw_from_quat(*data['quat']))
            if self._snapshot is None:
                result = Error(Code.NOT_READY)
                self._retain(key, fingerprint, result)
                return result
            estimate = Estimate(stamp, self.epoch, self.pose, self._snapshot.velocity,
                                self._snapshot.covariance, 'uncertain')
        else:
            left, right = data['encoder_left'], data['encoder_right']
            if drive['swap_sides']:
                left, right = right, left
            imu = self._imu if self._imu and 0 <= tick-self._imu[0] <= 120000 else None
            current = (tick, left, right, imu)
            if self._anchor:
                old_tick, old_left, old_right, old_imu = self._anchor
                dt = (tick-old_tick)/1e6
                dl = count_delta(left, old_left)*drive['left']['encoder_sign']*math.pi*drive['left']['diameter_m']/drive['left']['counts_per_rev']
                dr = count_delta(right, old_right)*drive['right']['encoder_sign']*math.pi*drive['right']['diameter_m']/drive['right']['counts_per_rev']
                if dt <= 0:
                    return Error(Code.STALE)
                if dt > .5 or missing or max(abs(dl), abs(dr)) > drive['wheel_speed_at_full_pwm_mps']*dt*2+.005:
                    status, reason = 'gap', 'interval' if dt > .5 else 'acquisition-loss' if missing else 'encoder-jump'
                    self._variance = min(1e6, self._variance + max(1., dt))
                    self._unknown_motion = True
                else:
                    distance, turn = (dl+dr)/2, (dr-dl)/drive['track_width_m']
                    if imu and old_imu and 0 < imu[0]-old_imu[0] <= 120000:
                        turn = drive['imu_yaw_sign']*wrap(imu[1]-old_imu[1])
                    else:
                        reason = 'imu-gap'
                        self._variance = min(1e6, self._variance + .001)
                    scale = math.sin(turn/2)/(turn/2) if abs(turn)>1e-8 else 1.
                    heading = self.pose.yaw_rad
                    self.pose = Pose2(self.pose.x_m+distance*scale*math.cos(heading+turn/2),
                                      self.pose.y_m+distance*scale*math.sin(heading+turn/2), wrap(heading+turn))
                    velocity = Velocity(distance/dt, turn/dt)
                    self._variance = min(1e6, self._variance + abs(distance)*.01 + abs(turn)*.01)
                    status = 'uncertain' if self._unknown_motion or not typed or reason else 'ready'
            self._anchor = current
            estimate = Estimate(stamp, self.epoch, self.pose, velocity,
                                (self._variance, 0., 0., 0., self._variance, 0., 0., 0., self._variance), status)
            self._snapshot = estimate
        result = Ok(estimate)
        dropped = self._retain(key, fingerprint, result)
        if self._sink:
            record = observation_record(sample, estimate, 'estimate', dict(reason=reason,
                unknown_motion=self._unknown_motion, world_alignment='unknown', acquisition_loss=missing, retention_loss=dropped,
                time_domain='device-acquisition-us' if typed else 'legacy-serialization-ms; acquisition unknown',
                extended_time_us=tick, velocity=asdict(estimate.velocity), covariance=estimate.covariance),
                structured=getattr(self._sink, 'structured_record', False))
            try:
                written = self._sink(record)
                self.record_result = written if type(written) in (Ok, Error) else Error(Code.FAILED)
            except Exception:
                self.record_result = Error(Code.FAILED)
        return result

    def _retain(self, key, fingerprint, result):
        self._retained[key] = fingerprint, result
        self.retained_bytes += len(fingerprint[0])
        dropped = []
        while len(self._retained)>128 or self.retained_bytes>65536:
            old_key, (old, _) = self._retained.popitem(last=False)
            self.retained_bytes -= len(old[0])
            dropped.append(dict(identity=asdict(old_key[0]), stream=old_key[1], first=old_key[2], last=old_key[2]))
        return dropped

    def prepare_origin(self):
        replacement = Estimator(self.config, validate_reset=self.validate_reset)
        replacement._identity = self._identity
        replacement._sources = self._sources.copy()
        replacement._latest = self._latest.copy()
        replacement._consumed = self._consumed.copy()
        replacement._sink = self._sink
        return replacement

    def _reset(self, barrier, origin, config):
        if self._busy:
            return Error(Code.BUSY)
        if type(barrier) is not ResetBarrier or type(origin) is not Pose2:
            return Error(Code.INVALID)
        if barrier.old_revision != self.config.revision or barrier.id in self._consumed:
            return Error(Code.STALE)
        if len(self._consumed) >= 128:
            return Error(Code.FULL)
        if self.validate_reset is None:
            return Error(Code.NOT_READY)
        try:
            barrier.__post_init__(); origin.__post_init__()
            check_snapshot(config, self.config.robot_id)
            prepared = Estimator(config, validate_reset=self.validate_reset)
            prepared.pose = origin
            prepared._unknown_motion = False
            prepared._consumed = self._consumed | {barrier.id}
            prepared._sink = self._sink
            # Reset removes motion anchors, not the boot's replay high-water marks.
            prepared._identity = self._identity
            prepared._sources = self._sources.copy()
            prepared._latest = self._latest.copy()
        except Exception:
            return Error(Code.INVALID)
        self._busy = True
        try:
            proof = self.validate_reset(barrier)
            if inspect.iscoroutine(proof):
                proof.close()
            if type(proof) is not Ok or proof.value is not None:
                return proof if type(proof) is Error else Error(Code.FAILED)
            self.__dict__ = prepared.__dict__
            return Ok(None)
        except Exception:
            return Error(Code.FAILED)
        finally:
            self._busy = False

    def reset(self, barrier, origin):
        return self._reset(barrier, origin, self.config)

    def activate(self, config, barrier):
        return self._reset(barrier, Pose2(0., 0., 0.), config)


def create_estimator(config, *, validate_reset=None):
    return Estimator(config, validate_reset=validate_reset)
