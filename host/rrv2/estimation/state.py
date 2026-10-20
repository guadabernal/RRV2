"""Owned telemetry and estimation state, fed by composition at legacy read points."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import math

from .odometry import Odometry, count_delta, yaw_from_quat
from rrv2.protocol.types import Code, Error, Ok

# Explicit characterization marker: configured typed estimates are implemented.
ESTIMATION_LIFECYCLE_VERSION = 1


@dataclass
class EstimationState:
    odom: Odometry
    last_state_at: float = 0
    state: dict = field(default_factory=dict)
    imu: dict | None = None
    imu_yaw: float | None = None
    imu_gap_s: float = 1.0       # smoothed interval between IMU packets; the heading is fused only at full rate
    yaw_rate: float = 0.0        # chassis turn rate from consecutive IMU yaws, rad/s, left positive (0 without a fresh IMU)
    last_imu_at: float = 0
    imu_count: int = 0
    samples: deque = field(default_factory=lambda: deque(maxlen=40))

    @property
    def legacy_motion_unknown(self):
        return getattr(self, '_legacy_unknown', False)

    def inherit_legacy_gap(self, unknown):
        if type(unknown) is not bool:
            raise ValueError('invalid legacy quality')
        if unknown:
            self._legacy_unknown = True
            self._legacy_restore_pending = False

    def observe_legacy_state(self, profile, encoders, data, uptime_ms, now):
        # Validate before any anchor/quality mutation; direct Odometry stays strict.
        if (type(uptime_ms) is not int or not 0 <= uptime_ms < 2**32
                or type(now) not in (int, float) or not math.isfinite(now) or now < 0
                or any(type(data.get(k)) is not int or not -2**31 <= data[k] < 2**31
                       for k in ('encoder_left', 'encoder_right', 'pwm_left', 'pwm_right'))):
            return Error(Code.INVALID)
        left, right = data['encoder_left'], data['encoder_right']
        if not profile.calibrated or not encoders:
            return Error(Code.NOT_READY) if self.legacy_motion_unknown else Ok(None)
        previous = self.odom.previous
        old_ms = previous[2] if previous is not None else getattr(self, '_legacy_uptime', None)
        delta = None if old_ms is None else (uptime_ms - old_ms) & 0xffffffff
        if delta is not None and not 0 < delta < 2**31:
            return Error(Code.INVALID)
        if previous is not None and profile.calibrated and encoders:
            dl = count_delta(left, previous[0]) * math.pi * profile.wheel_diameter_left_m / profile.counts_per_rev_left
            dr = count_delta(right, previous[1]) * math.pi * profile.wheel_diameter_right_m / profile.counts_per_rev_right
            if max(abs(dl), abs(dr)) > profile.wheel_speed_at_full_pwm_mps * delta / 1000 * 2 + .005:
                return Error(Code.INVALID)
        gap = previous is not None and delta > 2000
        restoring = getattr(self, '_legacy_restore_pending', False)
        if profile.calibrated and encoders:
            if gap or self.legacy_motion_unknown and not restoring:
                self.odom.previous = (left, right, uptime_ms)
                self.odom.previous_yaw = None
                self._legacy_unknown = True
            else:
                # A reset prepares a fresh Odometry: this is a real first anchor,
                # not integration of displacement or yaw across the missing span.
                self.update_odometry(profile, encoders, data, uptime_ms, now)
                if restoring:
                    self._legacy_unknown = False
                    self._legacy_restore_pending = False
        self._legacy_uptime = uptime_ms
        return Error(Code.NOT_READY) if self.legacy_motion_unknown else Ok(None)

    def prepare_legacy_reset(self, profile):
        replacement = Odometry(profile)
        unknown = self.legacy_motion_unknown
        def commit():
            self.odom = replacement
            self._legacy_unknown = unknown
            self._legacy_restore_pending = unknown
            if not unknown:
                self._legacy_uptime = None
        return commit

    def bind_record_sink(self, write):
        if getattr(self, '_record_sink', None) is not None or not callable(write):
            raise ValueError('record sink already bound or invalid')
        self._record_sink = write
        if getattr(self, '_estimator', None) is not None:
            self._estimator.bind_record_sink(write)

    def receive_feature(self, sample):
        from rrv2.protocol.types import Code, Error
        estimator = getattr(self, '_estimator', None)
        if estimator is None:
            return Error(Code.UNSUPPORTED)
        return estimator.observe(sample)

    def snapshot_estimate(self):
        estimator = getattr(self, '_estimator', None)
        return estimator.snapshot() if estimator is not None else None

    def prepare_origin(self):
        current = getattr(self, '_estimator', None)
        if current is None:
            raise ValueError('configured estimator unavailable')
        replacement = current.prepare_origin()
        def commit():
            self._estimator = replacement
        return replacement, commit

    def prepare_config(self, snapshot):
        # Prepare allocation before composition publishes any owner pointers.
        from rrv2.config.snapshot import check_snapshot
        from .service import create_estimator
        check_snapshot(snapshot)
        current = getattr(self, '_estimator', None)
        replacement = current if snapshot is self.config_snapshot else (
            create_estimator(snapshot) if snapshot is not None else None)
        sink = getattr(self, '_record_sink', None)
        if replacement is not None and replacement is not current and sink is not None:
            replacement.bind_record_sink(sink)
        def commit():
            self._config_snapshot = snapshot
            self._estimator = replacement
        return commit

    def bind_config(self, snapshot):
        self.prepare_config(snapshot)()

    @property
    def config_snapshot(self):
        return getattr(self, '_config_snapshot', None)

    def update_odometry(self, profile, encoders, data, uptime_ms, now):
        if profile.calibrated and encoders:
            # Fuse the gyro heading only from a running stream (BNO085 100 Hz, WT901 ~30 Hz over Wi-Fi):
            # the 4 Hz idle keep-alive lags too much to steer on.
            fresh = self.imu_yaw is not None and now - self.last_imu_at < .25 and self.imu_gap_s < .12
            self.odom.update(data["encoder_left"], data["encoder_right"], uptime_ms, self.imu_yaw if fresh else None)

    def record_arrival(self, now):
        self.last_state_at = now
        self.samples.append(now)

    def receive_imu(self, profile, data, now):
        self.imu = data
        prev_yaw, prev_at = self.imu_yaw, self.last_imu_at
        self.imu_yaw = yaw_from_quat(*data["quat"])
        if self.last_imu_at:
            self.imu_gap_s = .8 * self.imu_gap_s + .2 * min(1.0, now - self.last_imu_at)
            dt = now - prev_at
            if prev_yaw is not None and .005 < dt < .3:
                rate = profile.imu_yaw_sign * math.atan2(math.sin(self.imu_yaw - prev_yaw), math.cos(self.imu_yaw - prev_yaw)) / dt
                self.yaw_rate = .6 * self.yaw_rate + .4 * rate
        self.last_imu_at = now
        self.imu_count += 1
