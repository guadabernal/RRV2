from dataclasses import dataclass
import math
import json
import time

import fleet_protocol as wire
from rrv2.navigation.planning_values import OriginScope, FootprintPolicy
from rrv2.protocol import navigation as n
from rrv2.protocol.features import Sample
from rrv2.protocol.types import Code, Error, Ok, Pose2, Stamp


@dataclass(frozen=True, slots=True)
class Binding:
    peer: object
    origin: object
    source: OriginScope
    configuration: object
    runtime: object
    policy: object
    operation_current: object = None

    @property
    def identity(self):
        return self.peer.source.identity

    def current_source(self):
        return (self.peer.current() and self.peer.open and self.peer.origin is self.origin
                and self.peer.session.config_snapshot is self.configuration)

    def current(self):
        return ((self.operation_current is None or self.operation_current())
                and self.current_source() and self.runtime.policy is self.policy and self.policy is not None
                and time.monotonic_ns() < self.policy.expires_ns)

    def public(self):
        return dict(runtime=self.peer.source.runtime, connection_generation=str(self.source.connection_generation),
            host_origin_generation=str(self.source.host_origin_generation), host_odom_epoch=str(self.source.host_odom_epoch),
            native_reset_epoch=str(self.source.native_reset_epoch), robot_id=str(self.identity.robot_id),
            boot_id=str(self.identity.boot_id), session_id=str(self.identity.session_id),
            configuration_hash=self.configuration.revision.active_hash.hex())


class NavigationRuntime:
    def __init__(self, server, policy):
        self.server, self.policy = server, policy

    def capture(self, robot):
        if self.policy is None or time.monotonic_ns() >= self.policy.expires_ns:
            return Error(Code.NOT_READY)
        s = self.server.sessions.get(wire.robot_key(robot))
        peer = self.server.lifecycle.peer(s) if s is not None else None
        if peer is None or not peer.current() or not peer.open or peer.origin is None:
            return Error(Code.NOT_READY)
        required = (1 << 6) | (1 << 7)
        if self.server.transport.negotiated_features(s) & required != required:
            return Error(Code.UNSUPPORTED)
        origin = peer.origin
        if s.config_snapshot is None or origin.native.revision != s.config_snapshot.revision:
            return Error(Code.NOT_READY)
        source = OriginScope(bytes.fromhex(peer.source.runtime), peer.source.generation,
            origin.host_origin_generation, origin.host_odom_epoch, origin.native.epoch, origin.native.revision)
        return Ok(Binding(peer, origin, source, s.config_snapshot, self, self.policy))

    def navigation_busy(self, binding):
        return self.server.control.navigation_busy(binding.identity, binding.peer.session.control)

    def estimate(self, binding):
        if not binding.current():
            return Error(Code.STALE)
        estimate = binding.origin.estimator.snapshot()
        if estimate is None or estimate.status != 'ready':
            return Error(Code.NOT_READY)
        age = binding.peer.acquisition_age_ns(estimate.stamp, time.monotonic_ns())
        budget = min(350, binding.configuration.resolved['policy']['motion']['state_freshness_ms']) * 1_000_000
        if type(age) is Error:
            return age
        return Ok(estimate) if age.value <= budget else Error(Code.STALE)

    def footprint(self, binding):
        config = binding.configuration
        nav = config.resolved['policy'].get('navigation')
        if (config.readiness != 'active' or nav is None or nav['evidence']['status'] != 'validated'
                or nav['braking_mps2'] <= 0 or config.resolved['calibration']['evidence']['status'] != 'validated'):
            return Error(Code.NOT_READY)
        motion = config.resolved['policy']['motion']
        speed = motion['max_speed_mps']
        stopping = speed * speed / (2 * nav['braking_mps2']) + speed * nav['response_us'] / 1e6
        relative = nav['position_error'][0] + nav['position_error'][1] * .35 + nav['position_error'][2] * nav['travel_m'] + nav['wire_error'][0]
        return Ok(FootprintPolicy(config.resolved['calibration']['footprint']['radius_m'],
            relative, motion['stop_margin_m'], stopping, config.revision.active_hash))

    def planning(self, binding):
        owner = self.server.shared_maps
        if not binding.current() or owner is None:
            return Error(Code.NOT_READY)
        result = owner.planning_capture(wire.robot_key(binding.identity.robot_id), self.policy, time.monotonic_ns())
        if type(result) is Error:
            return result
        certificate = self.certificate(binding, owner.published)
        if certificate is None:
            return Error(Code.NOT_READY)
        return Ok((result.value, owner.published, certificate))

    def certificate(self, binding, revision):
        if self.policy is None:
            return None
        frame = f'odom/{binding.peer.session.mapping._source}/{binding.source.host_odom_epoch}'
        return next((c for c in self.policy.certificates(revision.workspace, revision.digest, time.monotonic_ns())
                     if c.source_frame == frame and c.target_frame == revision.frame
                     and c.source.kind == 'live' and c.source.identity == binding.identity
                     and c.source.origin == binding.source), None)

    def map_current(self, revision):
        owner = self.server.shared_maps
        return (owner is not None and owner.published is revision and not owner.closed
                and self.policy is not None and time.monotonic_ns() < self.policy.expires_ns
                and owner._revision_current(revision))

    def transform(self, certificate, pose):
        c, s = math.cos(certificate.pose.yaw_rad), math.sin(certificate.pose.yaw_rad)
        return Pose2(certificate.pose.x_m + c * pose.x_m - s * pose.y_m,
            certificate.pose.y_m + s * pose.x_m + c * pose.y_m, math.atan2(math.sin(certificate.pose.yaw_rad + pose.yaw_rad),
                       math.cos(certificate.pose.yaw_rad + pose.yaw_rad)))

    def mapped_pose(self, binding, plan, estimate):
        from rrv2.api.navigation import MappedPose, NavigationContext
        captured, revision, certificate = plan
        stamp = estimate.stamp
        now = time.monotonic_ns()
        if stamp.received_ns is None or stamp.received_ns > now:
            return Error(Code.NOT_READY)
        age = binding.peer.acquisition_age_ns(stamp, now)
        if type(age) is Error:
            return age
        timing = binding.peer.timing
        if timing.policy is None or not timing.anchors:
            return Error(Code.NOT_READY)
        budget = min(350, binding.configuration.resolved['policy']['motion']['state_freshness_ms']) * 1_000_000
        deadline = min(now + budget - age.value, binding.policy.expires_ns,
                       min(a.received_ns + timing.policy.horizon_ns for a in timing.anchors
                           if now - a.received_ns <= timing.policy.horizon_ns))
        if deadline <= now:
            return Error(Code.STALE)
        pose = self.transform(certificate, estimate.pose)
        context = NavigationContext(json.dumps(binding.public(), sort_keys=True).encode(),
            binding.source.revision, captured.identity.workspace, captured.identity.selection,
            captured.identity.revision, revision.digest, captured.query.frame, captured.identity.manifest,
            captured.identity.transforms, certificate.digest, binding.policy.digest, stamp, pose, deadline)
        if (not binding.current() or not self.map_current(revision)
                or self.certificate(binding, revision) is not certificate
                or binding.origin.estimator.snapshot() is not estimate):
            return Error(Code.STALE)
        return Ok(MappedPose(context, now, age.value, now - stamp.received_ns, deadline))

    def coverage(self, binding, envelope, revision, certificate, now_ns):
        if not binding.current() or not self.map_current(revision) or self.policy is None:
            return Error(Code.STALE)
        policy = self.policy.coverage(binding.identity.robot_id, binding.source.revision, now_ns)
        return binding.peer.session.mapping.current_coverage(envelope, certificate, policy,
            binding.peer.timing, binding.source, now_ns)

    async def send(self, binding, request, assigned):
        cancelling = (request.kind, request.subtype) == (15, 4)
        if not (binding.current_source() if cancelling else binding.current()):
            return Error(Code.STALE)
        return await self.server._feature_sender(binding.identity)(request, assigned=assigned)

    async def associate_anchor(self, binding, event):
        if not binding.current() or type(event.body) is not n.Anchored or event.received_ns is None:
            return Error(Code.STALE)
        body = event.body
        if (body.revision != binding.source.revision or body.native_reset != binding.source.native_reset_epoch
                or body.host_origin != binding.source.host_origin_generation or body.host_odom != binding.source.host_odom_epoch):
            return Error(Code.STALE)
        stamp = Stamp(binding.identity, 'state', body.state_id, body.acquired_us,
            body.serialized_ms, event.received_ns, None, None, body.revision, body.native_reset)
        previous = binding.origin.estimator.snapshot()
        if previous is not None and (previous.stamp.acquisition_id >= body.state_id
                                    or previous.stamp.acquired_us >= body.acquired_us):
            return Error(Code.STALE)
        sample = Sample(stamp, 0, 'state', body.state_body)
        result = await self.server._receive_feature(binding.peer.session, sample)
        if type(result) is Error or not binding.current():
            return result if type(result) is Error else Error(Code.STALE)
        estimate = binding.origin.estimator.snapshot()
        if estimate is None or estimate.stamp is not stamp:
            return Error(Code.STALE)
        return self.estimate(binding)
