import asyncio
from collections import OrderedDict
from dataclasses import dataclass, replace
import hashlib
import math
import time
import uuid

from rrv2.protocol import navigation as n
from rrv2.protocol.navigation_wire import body_digest, encode_request
from rrv2.protocol.types import Code, Error, Ok, Pose2
from rrv2.storage.codec import encode
from .coordination import (Authorization, CentralCoordinator, CoordinatorIdentity, Envelope,
    IntentKey, OccupancyEvidence, ReservationIntent, ReservationSpace)
from .planning_values import SearchRequest
from .search_worker import SearchWorker


@dataclass(frozen=True)
class Retirement:
    reason: str
    code: Code | None
    phase: str = 'held'


@dataclass
class Operation:
    id: bytes
    robot: int
    body: bytes
    binding: object
    phase: str = 'admitted'
    reason: str = 'accepted'
    code: Code | None = None
    task: object = None
    search: object = None
    proposal: object = None
    map_revision: object = None
    certificate: object = None
    key: object = None
    native_link: int = 0
    possible_send: bool = False
    wire_requests: object = None
    index: int = 0
    intent: object = None
    grant: object = None
    coordinator: object = None
    permission_until_ns: int = 0
    native_status: object = None
    retirement: Retirement | None = None
    settlement: object = None

    def public(self):
        return dict(operation_id=self.id.hex(), robot_id=str(self.robot), phase=self.phase,
            reason=self.reason, code=None if self.code is None else self.code.value,
            source=None if self.binding is None else self.binding.public(),
            possible_send=self.possible_send, segment=str(self.index),
            route=None if self.proposal is None else tuple(dict(x_m=p.x_m, y_m=p.y_m, yaw_rad=p.yaw_rad)
                                                         for p in self.proposal.points))


class RuntimeService:
    def __init__(self, ports):
        self.ports = ports
        self.runtime = ports.navigation
        self.operations = OrderedDict()
        self.pending = {}
        self.worker = SearchWorker(self._searched)
        self.coordinator = None
        self.authorizations = {}
        self.closed = False
        self._registered_control = None
        self.owner_id = int.from_bytes(uuid.uuid4().bytes[:8], 'big') or 1

    async def start(self):
        if self.runtime is not None:
            self._registered_control = self.runtime.server.control
            self._registered_control.bind_navigation_suspend(self.retire_control)

    def retire_control(self, control):
        for op in self.operations.values():
            if (op.binding is not None and op.binding.peer.session.control is control
                    and op.phase not in ('completed', 'cancelled', 'failed')):
                self._retire(op, Retirement('manual_takeover', Code.STALE))

    def _retire(self, op, retirement, *, retry=False):
        if op.retirement is not None and op.settlement is not None:
            if not retry or not op.settlement.done():
                return op.settlement
        if op.retirement is None:
            op.retirement = retirement
        if op.search is not None:
            self.worker.cancel(op.search.request_id)
        if op.intent is not None:
            op.coordinator.cancel(op.intent, time.monotonic_ns())
        op.grant = None
        op.permission_until_ns = 0
        self._outcome(op, 'ambiguous' if op.possible_send else 'held',
                      op.retirement.reason, op.retirement.code)
        if op.settlement is None or op.settlement.done():
            op.settlement = asyncio.create_task(self._settle(op))
        return op.settlement

    async def _settle(self, op):
        if op.task is not None and op.task is not asyncio.current_task():
            await asyncio.shield(op.task)
        cancelled = None
        if op.key is not None and op.binding.current_source():
            cancelled = await self._exchange(op, 15, 4, op.key)
        confirmed = (type(cancelled) is Ok and cancelled.value.body.phase is n.Phase.CANCELLED
                     and op.binding.current_source())
        phase = 'ambiguous' if op.possible_send and not confirmed else op.retirement.phase
        return self._outcome(op, phase, op.retirement.reason, op.retirement.code)

    def _outcome(self, op, phase, reason, code=None):
        if op.retirement is not None:
            reason, code = op.retirement.reason, op.retirement.code
            if phase not in ('held', 'ambiguous', 'cancelled'):
                phase = 'ambiguous' if op.possible_send else 'held'
        op.phase, op.reason, op.code = phase, reason, code
        return Ok(op.public())

    def readiness(self, robot):
        if self.closed:
            return Error(Code.CLOSED)
        if self.runtime is None:
            return Error(Code.NOT_READY)
        result = self.runtime.capture(robot)
        if type(result) is Error:
            return result
        binding = result.value
        plan = self.runtime.planning(binding)
        checks = (plan, self.runtime.footprint(binding), self.runtime.estimate(binding))
        failure = (Error(Code.BUSY) if self.runtime.navigation_busy(binding) else
                   next((check for check in checks if type(check) is Error), None))
        mapped = None
        if failure is None:
            mapped = self.runtime.mapped_pose(binding, plan.value, checks[2].value)
            if type(mapped) is Error:
                failure = mapped
        return Ok(dict(source=binding.public(), ready=failure is None,
            reason=None if failure is None else failure.code.value,
            context=None if failure is not None else mapped.value.context.public(),
            mapped_pose=None if failure is not None else mapped.value.public(),
            map=None if type(plan) is Error else dict(workspace=plan.value[0].identity.workspace,
                revision=str(plan.value[0].identity.revision), digest=plan.value[1].digest.hex(),
                frame=plan.value[0].query.frame)))

    def begin(self, robot, operation_id, expected_source, goal, expected_context=None):
        if self.closed:
            return Error(Code.CLOSED)
        body = encode((robot, expected_source, (goal.x_m, goal.y_m, goal.yaw_rad), expected_context))
        old = self.operations.get(operation_id)
        if old is not None:
            return Ok(old.public()) if old.body == body else Error(Code.CONFLICT)
        if len(self.operations) >= 64:
            return Error(Code.FULL)
        if any(op.robot == robot and (op.phase in ('admitted', 'planning', 'waiting', 'tracking', 'ambiguous')
               or op.task is not None and not op.task.done()
               or op.settlement is not None and not op.settlement.done())
               for op in self.operations.values()):
            return Error(Code.BUSY)
        captured = Error(Code.NOT_READY) if self.runtime is None else self.runtime.capture(robot)
        binding = captured.value if type(captured) is Ok else None
        if binding is not None and self.runtime.navigation_busy(binding):
            return Error(Code.BUSY)
        op = Operation(operation_id, robot, body, binding, wire_requests=OrderedDict())
        if binding is not None:
            op.binding = binding = replace(binding, operation_current=lambda: op.retirement is None)
        self.operations[operation_id] = op
        if type(captured) is Error:
            return self._outcome(op, 'held', 'missing_origin', Code.STALE if expected_context is not None else captured.code)
        if binding.public() != expected_source:
            return self._outcome(op, 'held', 'source_replaced', Code.STALE)
        plan = self.runtime.planning(binding)
        footprint = self.runtime.footprint(binding)
        estimate = self.runtime.estimate(binding)
        for value, reason in ((plan, 'missing_map_proof'), (footprint, 'missing_motion_policy'),
                              (estimate, 'missing_pose')):
            if type(value) is Error:
                return self._outcome(op, 'held', reason, Code.STALE if expected_context is not None else value.code)
        if expected_context is not None:
            mapped = self.runtime.mapped_pose(binding, plan.value, estimate.value)
            if type(mapped) is Error or mapped.value.context.public() != expected_context:
                return self._outcome(op, 'held', 'context_replaced', Code.STALE)
        captured, op.map_revision, op.certificate = plan.value
        start = self.runtime.transform(op.certificate, estimate.value.pose)
        request = SearchRequest(uuid.uuid4().bytes, binding.identity, binding.source,
            hashlib.sha256(body + captured.identity.manifest).digest(), captured, start, goal,
            footprint.value, time.monotonic_ns())
        op.search = request
        submitted = self.worker.submit(request)
        if type(submitted) is Error:
            return self._outcome(op, 'failed', 'search_admission', submitted.code)
        return self._outcome(op, 'planning', 'searching')

    def _searched(self, result):
        op = next((o for o in self.operations.values()
                   if o.search is not None and o.search.request_id == result.request_id), None)
        if op is None or op.phase != 'planning':
            return
        if result.code is not None:
            self._outcome(op, 'failed', result.reason, result.code)
        elif not op.binding.current() or not self.runtime.map_current(op.map_revision):
            self._outcome(op, 'held', 'source_replaced', Code.STALE)
        else:
            op.proposal = result.proposal
            op.task = asyncio.create_task(self._execute(op))

    async def _exchange(self, op, kind, subtype, body, request_id=None):
        cancelling = (kind, subtype) == (15, 4)
        current = op.binding.current_source if cancelling else lambda: op.retirement is None and op.binding.current()
        if self.closed and not cancelling or not current():
            return Error(Code.STALE)
        request_id = request_id or uuid.uuid4().bytes
        if request_id in self.pending:
            return Error(Code.BUSY)
        request = n.Request(kind, subtype, n.Header(op.binding.identity, request_id,
                            op.binding.source.runtime_instance, op.native_link), body)
        raw = encode_request(request)
        if len(op.wire_requests) >= 1024 or len(self.pending) >= 32:
            return Error(Code.FULL)
        if request_id in op.wire_requests and op.wire_requests[request_id] != raw:
            return Error(Code.CONFLICT)
        op.wire_requests[request_id] = raw
        future = asyncio.get_running_loop().create_future()
        self.pending[request_id] = (op, request, future)
        def assigned(_):
            if not current() or self.closed and not cancelling:
                return Error(Code.STALE)
            if (kind, subtype) in ((17, 0), (15, 2)):
                refreshed = self._enroll(op.search.captured, op.map_revision)
                if type(refreshed) is Error:
                    return refreshed
                if not self._motion_current(op):
                    return Error(Code.STALE)
                stopped = self._occupancy(op.binding, op.certificate, op.search.footprint,
                                          op.coordinator.space)
                if type(stopped) is Error or not stopped.value.stopped:
                    return Error(Code.NOT_READY)
            if (kind, subtype) not in ((15, 3), (15, 5), (17, 1)):
                op.possible_send = True
            return Ok(None)
        try:
            sent = await self.runtime.send(op.binding, request, assigned)
            if type(sent) is Error:
                return sent
            result = await asyncio.wait_for(asyncio.shield(future), .5)
            if type(result) is Error:
                return result
            if not current() or ((kind, subtype) in ((17, 0), (15, 2))
                                 and not self._motion_current(op)):
                return Error(Code.STALE)
            return Error(result.code) if result.code is not None else Ok(result)
        except TimeoutError:
            return Error(Code.TIMEOUT)
        finally:
            self.pending.pop(request_id, None)
            if not future.done():
                future.cancel()

    async def receive_feature(self, event):
        if type(event) is not n.Event:
            return Error(Code.UNSUPPORTED)
        pending = self.pending.get(event.header.request_id)
        if pending is None:
            return Ok(None)
        op, request, future = pending
        expected = 134 if (request.kind, request.subtype) == (15, 5) else 128 + request.subtype
        current = (op.binding.current_source if (request.kind, request.subtype) == (15, 4)
                   else lambda: op.retirement is None and op.binding.current())
        if (not current() or event.kind != request.kind or event.subtype != expected
                or event.header.identity != request.header.identity
                or event.header.runtime_instance != request.header.runtime_instance
                or request.header.native_link and event.header.native_link != request.header.native_link):
            return Error(Code.STALE)
        if op.key is not None and event.body is not None and hasattr(event.body, 'key'):
            if not event.names_operation(request.header, op.key):
                return Error(Code.STALE)
        if type(event.body) is n.Bound and (event.body.key.operation_id != op.id
                or event.body.native_reset != op.binding.source.native_reset_epoch):
            return Error(Code.STALE)
        if not future.done():
            future.set_result(event)
        return Ok(None)

    async def dispatch_feature(self, request):
        return Error(Code.UNSUPPORTED)

    def _envelope(self, space, points, radius):
        cells = bytearray(space.width * space.height)
        left, right = min(p.x_m for p in points)-radius, max(p.x_m for p in points)+radius
        bottom, top = min(p.y_m for p in points)-radius, max(p.y_m for p in points)+radius
        if (left < space.x0_m or bottom < space.y0_m or
                right > space.x0_m+space.width*space.resolution_m or
                top > space.y0_m+space.height*space.resolution_m):
            raise ValueError('swept footprint outside known region')
        min_x = max(0, math.floor((left-space.x0_m)/space.resolution_m)-1)
        max_x = min(space.width, math.ceil((right-space.x0_m)/space.resolution_m)+1)
        min_y = max(0, math.floor((bottom-space.y0_m)/space.resolution_m)-1)
        max_y = min(space.height, math.ceil((top-space.y0_m)/space.resolution_m)+1)
        if (max_x-min_x)*(max_y-min_y) > 1024:
            raise ValueError('swept footprint exceeds bounded coverage query')
        for row in range(min_y, max_y):
            y = space.y0_m + (row + .5) * space.resolution_m
            for column in range(min_x, max_x):
                x = space.x0_m + (column + .5) * space.resolution_m
                for a, b in zip(points, points[1:] or points):
                    dx, dy = b.x_m - a.x_m, b.y_m - a.y_m
                    length = dx * dx + dy * dy
                    part = 0. if not length else min(1., max(0., ((x-a.x_m)*dx + (y-a.y_m)*dy) / length))
                    if math.hypot(x-a.x_m-part*dx, y-a.y_m-part*dy) <= radius + space.resolution_m / math.sqrt(2):
                        cells[row * space.width + column] = 1
                        break
        return Envelope(space, bytes(cells))

    def _occupancy(self, binding, certificate, footprint, space):
        estimate = self.runtime.estimate(binding)
        if type(estimate) is Error:
            return estimate
        estimate = estimate.value
        sample = binding.peer.session.mapping._runtime_latest.get('state')
        if sample is None or sample.stamp is not estimate.stamp:
            return Error(Code.NOT_READY)
        now = time.monotonic_ns()
        interval = binding.peer.timing.interval(estimate.stamp.acquired_us, now,
            uncertainty_us=estimate.stamp.uncertainty_us or 0, receipt_ns=estimate.stamp.received_ns)
        if type(interval) is Error:
            return interval
        pose = self.runtime.transform(certificate, estimate.pose)
        envelope = self._envelope(space, (pose,), footprint.inflation_m)
        expiry = interval.value[0] + min(350, binding.configuration.resolved['policy']['motion']['state_freshness_ms']) * 1_000_000
        if expiry <= now:
            return Error(Code.STALE)
        proof = hashlib.sha256(encode((binding.public(), estimate.stamp.acquisition_id, envelope.cells))).digest()
        return Ok(OccupancyEvidence(estimate.stamp, envelope, sample.payload[8:10] == bytes(2), interval.value[0], expiry,
                                    proof, binding.source, binding.peer.timing))

    def _coordinated(self, op):
        enrolled = self._enroll(op.search.captured, op.map_revision)
        return Ok(self.authorizations[op.robot]) if type(enrolled) is Ok else enrolled

    def _enroll(self, captured, revision):
        q = captured.query
        space = ReservationSpace(q.frame, captured.identity.transforms, q.width, q.height,
                                 q.x0_m, q.y0_m, q.resolution_m)
        if self.coordinator is None:
            self.coordinator = CentralCoordinator(CoordinatorIdentity(uuid.uuid4().bytes, 1), space)
        if self.coordinator.space != space:
            return Error(Code.STALE)
        for session in self.runtime.server.sessions.values():
            if not session.connected:
                continue
            bound = self.runtime.capture(session.robot_id)
            if type(bound) is Error:
                return bound
            binding = bound.value
            certificate = self.runtime.certificate(binding, revision)
            footprint = self.runtime.footprint(binding)
            if certificate is None or type(footprint) is Error:
                return Error(Code.NOT_READY)
            evidence = self._occupancy(binding, certificate, footprint.value, space)
            if type(evidence) is Error:
                return evidence
            authorization = self.authorizations.get(session.robot_id)
            now = time.monotonic_ns()
            if (authorization is None or authorization.origin != binding.source
                    or authorization.source != binding.identity or authorization.timing is not binding.peer.timing
                    or authorization.coordinator != self.coordinator.identity):
                generation = 1 if authorization is None else authorization.generation + 1
                authorization = Authorization(self.coordinator.identity, binding.identity, binding.source,
                    generation, uuid.uuid4().bytes, binding.peer.timing)
                admitted = self.coordinator.authorize(authorization, evidence.value, ('path',), now)
                if type(admitted) is Error:
                    return admitted
                self.authorizations[session.robot_id] = authorization
            else:
                observed = self.coordinator.observe(authorization, evidence.value, now)
                if type(observed) is Error:
                    return observed
        return Ok(None)

    async def _execute(self, op):
        try:
            admitted = self._coordinated(op)
            if type(admitted) is Error:
                self._outcome(op, 'held', 'missing_occupancy', admitted.code)
                return
            inspected = await self._exchange(op, 15, 5, n.Inspect())
            if type(inspected) is Error:
                self._outcome(op, 'held', 'native_inspection', inspected.code)
                return
            op.native_link = inspected.value.header.native_link
            source = op.binding.source
            bound = await self._exchange(op, 15, 0, n.Bind(op.id, source.revision,
                source.native_reset_epoch, source.host_origin_generation, source.host_odom_epoch,
                inspected.value.body.controller_generation, self.owner_id, source.revision.active_hash,
                self.coordinator.identity.instance, self.coordinator.identity.epoch, n.Mode.PATH))
            if type(bound) is Error:
                self._outcome(op, 'ambiguous' if op.possible_send else 'held', 'native_binding', bound.code)
                return
            op.key = bound.value.body.key
            self._outcome(op, 'tracking', 'bounded_segments')
            motion = op.binding.configuration.resolved['policy']['motion']
            nav = op.binding.configuration.resolved['policy']['navigation']
            step = min(.04, motion['max_speed_mps'] * .25, nav['travel_m'])
            if step <= 0:
                await self._hold(op, 'missing_motion_policy', Code.NOT_READY)
                return
            targets = []
            points = op.proposal.points
            for a, b in zip(points, points[1:] or points):
                count = max(1, math.ceil(math.hypot(b.x_m-a.x_m, b.y_m-a.y_m)/step))
                if len(targets)+count > 64:
                    await self._hold(op, 'segment_limit', Code.FULL)
                    return
                for index in range(1, count+1):
                    part = index/count
                    targets.append(Pose2(a.x_m+(b.x_m-a.x_m)*part, a.y_m+(b.y_m-a.y_m)*part,
                        b.yaw_rad if index == count else math.atan2(b.y_m-a.y_m, b.x_m-a.x_m)))
            for target in targets:
                result = await self._segment(op, bound.value.body, admitted.value, target)
                if type(result) is Error:
                    await self._hold(op, 'segment_refused', result.code)
                    return
            self._outcome(op, 'completed', 'endpoint_stopped')
        except asyncio.CancelledError:
            raise
        except Exception:
            await self._hold(op, 'runtime_failure', Code.FAILED)

    def _coordination_current(self, op, authorization):
        return (op.retirement is None and op.binding.current() and self.runtime.map_current(op.map_revision)
                and op.coordinator is self.coordinator
                and authorization.coordinator == self.coordinator.identity
                and authorization.origin == op.binding.source
                and self.authorizations.get(op.robot) == authorization)

    def _motion_current(self, op):
        if (op.grant is None or not self._coordination_current(op, op.intent.authorization)
                or time.monotonic_ns() >= op.permission_until_ns):
            return False
        status = op.coordinator.status(op.intent, time.monotonic_ns())
        return type(status) is Ok and status.value.phase == 'granted' and status.value.grant == op.grant

    async def _reservation(self, op, authorization, target):
        if op.coordinator is None:
            op.coordinator = self.coordinator
        if not self._coordination_current(op, authorization):
            return Error(Code.STALE)
        refreshed = self._enroll(op.search.captured, op.map_revision)
        if type(refreshed) is Error:
            return refreshed
        estimate = self.runtime.estimate(op.binding)
        if type(estimate) is Error:
            return estimate
        here = self.runtime.transform(op.certificate, estimate.value.pose)
        corridor = self._envelope(op.coordinator.space, (here, target), op.search.footprint.inflation_m)
        stopped = self._occupancy(op.binding, op.certificate, op.search.footprint, op.coordinator.space)
        if type(stopped) is Error:
            return stopped
        if not stopped.value.stopped:
            return Error(Code.NOT_READY)
        now = time.monotonic_ns()
        expires = min(now + 300_000_000, self.runtime.policy.expires_ns)
        op.intent = IntentKey(authorization, uuid.uuid4().bytes)
        op.grant = None
        requested = op.coordinator.request(ReservationIntent(op.intent, op.search.capture_key,
            corridor, stopped.value.envelope, 0, expires, expires, ('path',)), now)
        if type(requested) is Error:
            return requested
        while True:
            if not self._coordination_current(op, authorization):
                return Error(Code.STALE)
            advanced = op.coordinator.advance(time.monotonic_ns())
            if type(advanced) is Error:
                return advanced
            decision = op.coordinator.status(op.intent, time.monotonic_ns())
            if type(decision) is Error:
                return decision
            if decision.value.phase == 'granted':
                op.grant = decision.value.grant
                self._outcome(op, 'tracking', 'bounded_segments')
                return Ok(None)
            if decision.value.phase != 'waiting':
                return Error(Code.NOT_READY, decision.value.reason)
            self._outcome(op, 'waiting', decision.value.reason)
            await asyncio.sleep(.01)
            if not self._coordination_current(op, authorization):
                return Error(Code.STALE)
            refreshed = self._enroll(op.search.captured, op.map_revision)
            if type(refreshed) is Error:
                return refreshed

    async def _segment(self, op, bound, authorization, target):
        reserved = await self._reservation(op, authorization, target)
        if type(reserved) is Error:
            return reserved
        origin = op.binding.source
        anchored = await self._exchange(op, 15, 1, n.Anchor(op.key, origin.revision,
            origin.native_reset_epoch, origin.host_origin_generation, origin.host_odom_epoch))
        if type(anchored) is Error:
            return anchored
        estimate = await self.runtime.associate_anchor(op.binding, anchored.value)
        if type(estimate) is Error:
            return estimate
        if not self._coordination_current(op, authorization):
            return Error(Code.STALE)
        anchor = anchored.value.body
        here = self.runtime.transform(op.certificate, estimate.value.pose)
        footprint = op.search.footprint
        corridor = self._envelope(self.coordinator.space, (here, target), footprint.inflation_m)
        if any(cell and not reserved for cell, reserved in zip(corridor.cells, op.grant.envelope.cells)):
            return Error(Code.NOT_READY)
        now = time.monotonic_ns()
        coverage = self.runtime.coverage(op.binding, corridor, op.map_revision, op.certificate, now)
        if type(coverage) is Error:
            return coverage
        stopped = self._occupancy(op.binding, op.certificate, footprint, self.coordinator.space)
        if type(stopped) is Error:
            return stopped
        if not stopped.value.stopped:
            return Error(Code.NOT_READY)
        observed = self.coordinator.observe(authorization, stopped.value, now)
        if type(observed) is Error:
            return observed
        nav = op.binding.configuration.resolved['policy']['navigation']
        interval = op.binding.peer.timing.interval(anchor.acquired_us, now, receipt_ns=anchored.value.received_ns)
        if type(interval) is Error:
            return interval
        expires = min(op.grant.expires_ns, interval.value[0] + nav['anchor_us'] * 1000,
                      stopped.value.valid_until_ns, coverage.value.valid_until_ns,
                      self.runtime.policy.expires_ns)
        deadline = op.binding.peer.timing.device_deadline_us(expires, now)
        if type(deadline) is Error:
            return deadline
        native_expiry = op.binding.peer.timing.native_expiry_ns(deadline.value, now)
        if type(native_expiry) is Error:
            return native_expiry
        op.permission_until_ns = expires
        if not self._motion_current(op):
            return Error(Code.STALE)
        delta = anchor.pose.yaw - here.yaw_rad
        c, s = math.cos(delta), math.sin(delta)
        dx, dy = target.x_m - here.x_m, target.y_m - here.y_m
        endpoint = n.Pose(float(anchor.pose.x + c*dx - s*dy), float(anchor.pose.y + s*dx + c*dy),
                          float(target.yaw_rad + delta))
        scope = n.Scope(op.id, origin.revision, origin.native_reset_epoch, bound.native_odom,
            bound.sensor_generation, origin.host_origin_generation, origin.host_odom_epoch,
            op.key.controller_generation, op.key.controller_token, self.owner_id, bound.authority_epoch,
            origin.revision.active_hash, anchor.anchor_id, hashlib.sha256(op.map_revision.workspace.encode()).digest(),
            op.map_revision.number, op.search.captured.identity.selection, op.search.captured.identity.manifest,
            op.search.captured.identity.transforms, self.coordinator.identity.instance, self.coordinator.identity.epoch)
        grant_id = uuid.uuid4().bytes
        motion = op.binding.configuration.resolved['policy']['motion']
        tolerance = op.binding.configuration.resolved['policy']['controller']['waypoint_tolerance_m']
        segment = n.Segment(scope, grant_id, op.index, deadline.value,
            (n.Vertex(endpoint, float(motion['max_speed_mps'] * .9), float(tolerance)),))
        request_id = uuid.uuid4().bytes
        request = n.Request(15, 2, n.Header(op.binding.identity, request_id,
            origin.runtime_instance, op.native_link), segment)
        installed = await self._exchange(op, 17, 0, n.Grant(scope, grant_id, op.index,
            body_digest(request), deadline.value, ()))
        if type(installed) is Error:
            return installed
        if not self._motion_current(op):
            return Error(Code.STALE)
        sent = await self._exchange(op, 15, 2, segment, request_id)
        if type(sent) is Error:
            return sent
        while time.monotonic_ns() < expires:
            if not self._motion_current(op):
                return Error(Code.STALE)
            observed = await self._exchange(op, 15, 3, op.key)
            if type(observed) is Error:
                return observed
            status = observed.value.body
            op.native_status = status
            if status.phase in (n.Phase.HELD, n.Phase.CANCELLED):
                return Error(Code.NOT_READY)
            if status.phase is n.Phase.COMPLETE:
                now = time.monotonic_ns()
                if (status.key != segment.scope.key or status.index != segment.index
                        or status.grant_id != segment.grant_id or status.deadline_us != segment.deadline_us
                        or observed.value.received_ns is None or now >= expires
                        or status.acquired_us >= segment.deadline_us
                        or not self._motion_current(op)):
                    return Error(Code.STALE)
                age = op.binding.peer.timing.interval(status.acquired_us, now,
                                                      receipt_ns=observed.value.received_ns)
                if (type(age) is Error or not status.state_id or status.state_id <= anchor.state_id
                        or status.acquired_us <= anchor.acquired_us
                        or now-age.value[0] > 350_000_000
                        or math.hypot(status.pose.x-endpoint.x, status.pose.y-endpoint.y) > tolerance
                        or abs(math.atan2(math.sin(status.pose.yaw-endpoint.yaw), math.cos(status.pose.yaw-endpoint.yaw))) > nav['endpoint_yaw_rad']):
                    return Error(Code.STALE)
                self.coordinator.release(op.grant.key, time.monotonic_ns())
                op.index += 1
                return Ok(None)
            await asyncio.sleep(.01)
        return Error(Code.STALE)

    async def _hold(self, op, reason, code):
        settlement = self._retire(op, Retirement(reason, code))
        if asyncio.current_task() is not op.task:
            return await asyncio.shield(settlement)
        return Ok(op.public())

    async def status(self, robot, operation_id, query_id):
        op = self.operations.get(operation_id)
        if op is None or op.robot != robot:
            return Error(Code.STALE)
        if op.key is not None and op.binding.current() and op.phase == 'ambiguous':
            result = await self._exchange(op, 15, 3, op.key, query_id)
            if type(result) is Ok:
                op.native_status = result.value.body
                if result.value.body.phase in (n.Phase.HELD, n.Phase.CANCELLED):
                    self._outcome(op, 'held', 'reconciled_stopped')
        return Ok(dict(op.public(), query_id=query_id.hex()))

    async def cancel(self, robot, operation_id):
        op = self.operations.get(operation_id)
        if op is None or op.robot != robot:
            return Error(Code.STALE)
        settlement = self._retire(op, Retirement('cancelled', None, 'cancelled'), retry=True)
        return await asyncio.shield(settlement)

    def assign(self, robots, required):
        if self.closed:
            return Error(Code.CLOSED)
        if self.runtime is None:
            return Error(Code.NOT_READY)
        captures = [self.runtime.capture(robot) for robot in robots]
        bindings = [bound for bound in captures if type(bound) is Ok
                    and not self.runtime.navigation_busy(bound.value)]
        available = next((bound.value for bound in bindings), None)
        if available is None:
            return Error(Code.BUSY if any(type(bound) is Ok for bound in captures) else Code.NOT_READY)
        planning = self.runtime.planning(available)
        if type(planning) is Error:
            return planning
        enrolled = self._enroll(planning.value[0], planning.value[1])
        if type(enrolled) is Error:
            return enrolled
        identities = tuple(b.value.identity for b in bindings)
        result = self.coordinator.assign(identities, required, time.monotonic_ns())
        return Ok(dict(robot_id=str(result.value.robot_id))) if type(result) is Ok else result

    async def close(self):
        self.closed = True
        settlements = [self._retire(op, Retirement('cancelled', None, 'cancelled'))
            for op in tuple(self.operations.values())
            if op.phase in ('admitted', 'planning', 'waiting', 'tracking', 'ambiguous')
            or op.task is not None and not op.task.done()
            or op.settlement is not None and not op.settlement.done()]
        await asyncio.gather(*(asyncio.shield(task) for task in settlements))
        result = await self.worker.close()
        if not result.settled:
            raise RuntimeError('navigation search child did not settle')
        self.pending.clear()
        if self._registered_control is not None:
            self._registered_control.bind_navigation_suspend(None)
            self._registered_control = None


def create_runtime_service(ports):
    return RuntimeService(ports)
