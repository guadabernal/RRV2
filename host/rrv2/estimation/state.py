"""Owned telemetry and estimation state, fed by composition at legacy read points."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import math

from .odometry import Odometry, yaw_from_quat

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
