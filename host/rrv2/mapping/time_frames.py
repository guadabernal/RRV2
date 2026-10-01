"""Bounded acquisition-time pose history and explicit parent-from-child frames.

Never extrapolates or bridges a gap. Unknown world_from_map is represented by
None, not an identity survey alignment. All transforms are detached values.
"""
from collections import deque
from dataclasses import dataclass
import math

from rrv2.protocol.features import Estimate
from rrv2.protocol.types import Identity, Pose2
from rrv2.estimation.odometry import wrap
from rrv2.estimation.service import frame_names


@dataclass(frozen=True)
class FrameSnapshot:
    world: str
    map: str
    odom: str
    base: str
    world_from_map: None
    map_from_odom: Pose2
    odom_from_base: Pose2
    base_from_sensors: tuple


class PoseHistory:
    """At most 128 fixed-size Estimate values; max interpolation span 250 ms."""
    def __init__(self):
        self.values = deque(maxlen=128)
        self.dropped = None
        self.generation = None

    def add(self, estimate):
        if type(estimate) is not Estimate or type(estimate.stamp.identity) is not Identity or estimate.stamp.acquired_us is None:
            return False
        generation = (estimate.stamp.identity, estimate.stamp.revision, estimate.odom_epoch)
        if generation != self.generation or estimate.status == 'gap':
            self.values.clear()
            self.generation = generation
        if self.values and estimate.stamp.acquisition_id <= self.values[-1].stamp.acquisition_id:
            return False
        if self.values and estimate.stamp.acquired_us <= self.values[-1].stamp.acquired_us:
            return False
        self.dropped = None
        if len(self.values) == self.values.maxlen:
            old = self.values[0]
            self.dropped = (old.stamp.acquisition_id, old.stamp.acquisition_id)
        self.values.append(estimate)
        return True

    def at(self, stamp):
        if (not self.values or stamp.acquired_us is None
                or (stamp.identity, stamp.revision) != self.generation[:2]):
            return None
        t = stamp.acquired_us
        if t < self.values[0].stamp.acquired_us or t > self.values[-1].stamp.acquired_us:
            return None
        for current in self.values:
            if current.stamp.acquired_us == t:
                return current.pose if current.status != 'gap' else None
        for left, right in zip(self.values, list(self.values)[1:]):
            start, end = left.stamp.acquired_us, right.stamp.acquired_us
            if start < t < end:
                if end-start > 250000 or left.status == 'gap' or right.status == 'gap':
                    return None
                f = (t-start)/(end-start)
                return Pose2(left.pose.x_m+f*(right.pose.x_m-left.pose.x_m),
                             left.pose.y_m+f*(right.pose.y_m-left.pose.y_m),
                             wrap(left.pose.yaw_rad+f*wrap(right.pose.yaw_rad-left.pose.yaw_rad)))
        return None


def frames(estimate, correction, geometry):
    names = frame_names(estimate.stamp.identity.robot_id, estimate.odom_epoch)
    sensors = tuple((f"sensor/{estimate.stamp.identity.robot_id:012x}/{s.sensor_id}",
                     s.origin, s.rotation) for s in geometry.sensors)
    return FrameSnapshot(**names, world_from_map=None, map_from_odom=Pose2(*correction),
                         odom_from_base=estimate.pose, base_from_sensors=sensors)
