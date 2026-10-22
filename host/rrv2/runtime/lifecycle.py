"""One captured source owns native timing, origin admission and reset reconciliation."""
import asyncio
from collections import OrderedDict, deque
from dataclasses import asdict, dataclass, replace
import time
import uuid

from rrv2.api.resets import ResetResult
from rrv2.protocol.lifecycle import (LifecycleRequest, RequestId, ZERO_ID, ResetEvidence,
                                     PreOriginState)
from rrv2.protocol.lifecycle_wire import encode_request
from rrv2.protocol.types import Code, Error, Identity, Ok, Revision
from rrv2.runtime.timing import Source, Timing


@dataclass(frozen=True, slots=True)
class HostOriginState:
    source: Source
    native: ResetEvidence
    estimator: object
    mapper: object
    host_odom_epoch: int
    planner: object
    host_origin_generation: int


@dataclass
class Operation:
    request: LifecycleRequest
    source: Source
    result: ResetResult
    configuration: object = None
    task: object = None
    possible_send: bool = False
    durable: bool = False

    def record(self):
        return dict(operation=self.request.id.value.hex(), source=asdict(self.source),
            revision=asdict(self.request.revision), expected_epoch=self.request.expected_epoch,
            body=encode_request(self.request), status=self.result.status,
            reason=None if self.result.reason is None else self.result.reason.value,
            native_epoch=self.result.native_epoch, host_odom_epoch=self.result.host_odom_epoch,
            canonical=self.configuration.canonical if self.configuration is not None and
                self.result.status in ('pending', 'ambiguous') else None)


class Peer:
    def __init__(self, owner, session, source):
        self.owner, self.session, self.source = owner, session, source
        self.origin = None
        self.evidence = None
        self.current_status = None
        self.observed_origin = False
        self.open = False
        self.pending = {}
        self.pose_stamps = deque(maxlen=128)
        self.retired = False
        self.timing = Timing(source, owner.policy, self.current)
        self.maintenance = None

    def current(self):
        s, server = self.session, self.owner.server
        return (not self.retired and not self.owner.closed and server.sessions.get(s.key) is s
                and server.transport.current(s, self.source.identity)
                and server.transport.connection_generation(s) == Ok(self.source.generation))

    def close_admission(self):
        self.open = False
        if self.owner.unresolved(self.source.identity.robot_id) is None:
            self.owner.server.control.authority.invalidate(self.source.identity)
        self.timing.invalidate()
        self.session._consumer_epoch = getattr(self.session, '_consumer_epoch', 0)+1
        if self.origin is not None:
            self.origin.planner._retired = True
            self.origin.planner._estimate = None

    def accepts(self, stamp):
        return (self.current() and self.open and self.origin is not None
                and stamp.identity == self.source.identity
                and stamp.revision == self.origin.native.revision
                and stamp.native_epoch == self.origin.native.epoch
                and stamp.acquired_us is not None
                and stamp.acquired_us > self.origin.native.completed_us)

    def raw_state(self, stamp):
        e = self.evidence
        return (self.current() and e is not None and stamp.identity == self.source.identity
                and stamp.revision == e.revision and stamp.native_epoch == e.epoch
                and stamp.acquired_us is not None and stamp.acquired_us > e.completed_us)

    def accepts_pre_origin(self, state):
        status = self.current_status
        now = time.monotonic_ns()
        return (type(state) is PreOriginState and self.current() and self.origin is None
                and not self.observed_origin and state.identity == self.source.identity
                and status is not None and status.phase == 'failed'
                and status.result == ResetEvidence() and status.current_epoch == 0
                and status.received_ns is not None and state.received_ns is not None
                and 0 <= now - status.received_ns <= 350_000_000
                and status.received_ns <= state.received_ns <= now)

    def acquisition_age_ns(self, stamp, now_ns):
        if not self.open or self.origin is None:
            return Error(Code.NOT_READY)
        if stamp.stream != 'state' or not any(saved is stamp for saved in self.pose_stamps):
            return Error(Code.STALE)
        return self.timing.acquisition_age_ns(stamp, now_ns)

    def observe_state(self, estimate):
        if (self.origin is None or self.origin.estimator.snapshot() is not estimate
                or not self.accepts(estimate.stamp)):
            return Error(Code.STALE)
        self.pose_stamps.append(estimate.stamp)
        return self.origin.planner.observe(estimate)

    async def exchange(self, request, timeout=1):
        lane = 'time' if request.action == 'time' else 'operation'
        if lane in self.pending: return Error(Code.BUSY)
        if not self.current(): return Error(Code.STALE)
        future = asyncio.get_running_loop().create_future()
        sent_ns = time.monotonic_ns()
        self.pending[lane] = (request, future, sent_ns)
        def assigned(meta):
            if not self.current() or self.pending.get(lane, (None,))[0] is not request:
                return Error(Code.STALE)
            return Ok(None)
        try:
            result = await self.owner.server._feature_sender(self.source.identity)(request, assigned=assigned)
            if type(result) is Error: return result
            return await asyncio.wait_for(future, timeout)
        except TimeoutError:
            return Error(Code.TIMEOUT)
        finally:
            if self.pending.get(lane, (None,))[0] is request:
                self.pending.pop(lane)
            if not future.done(): future.cancel()

    def receive(self, event):
        if not self.current() or event.identity != self.source.identity:
            return Error(Code.STALE)
        if event.current_epoch or event.result.epoch:
            self.observed_origin = True
        if event.kind == 'epoch':
            self.current_status = None
            previous = self.evidence
            self.evidence = event.result
            if previous != event.result:
                self.close_admission()
            return Ok(None)
        lane = 'time' if event.kind == 'time' else 'operation'
        pending = self.pending.get(lane)
        if pending is None: return Ok(None)
        request, future, sent_ns = pending
        if event.id != request.id or event.kind != request.action:
            return Ok(None)
        if event.kind == 'status' and event.lookup != request.lookup:
            return Error(Code.INVALID)
        if event.kind == 'time':
            if event.received_ns is None: return Error(Code.INVALID)
            if self.origin is not None and event.current_epoch != self.origin.native.epoch:
                self.close_admission()
            result = self.timing.add(sent_ns, event.received_ns, event.received_us,
                                     event.admitted_us, event.current_epoch)
        else:
            if event.kind == 'status' and request.lookup == ZERO_ID:
                self.current_status = event
                if self.evidence != event.result:
                    self.close_admission()
                self.evidence = event.result
            if event.kind == 'reset' and event.result.code == Code.BUSY:
                return Ok(None)
            result = Ok(event)
        if not future.done(): future.set_result(result)
        return Ok(None)

    async def maintain(self):
        try:
            while self.current():
                operation = self.owner.unresolved(self.source.identity.robot_id)
                if operation is None or operation.task is None or operation.task.done():
                    if not self.open and operation is None:
                        result = await self.exchange(LifecycleRequest(self.source.identity, 'status', request_id()))
                        if type(result) is Ok and self.evidence.code is None:
                            await self.owner.publish(self, self.evidence)
                    if self.open:
                        await self.exchange(LifecycleRequest(self.source.identity, 'time', request_id()))
                await asyncio.sleep(.25)
        except asyncio.CancelledError:
            pass
        except Exception:
            self.close_admission()


def request_id():
    return RequestId(uuid.uuid4().bytes)


class Lifecycle:
    def __init__(self, server, policy=None):
        self.server, self.policy = server, policy
        self.peers = {}
        self.operations = OrderedDict()
        self.closed = False
        self.loaded = False
        self.origin_generation = 0

    async def start(self):
        result = await self.server.recorder.reset_journal('read')
        if type(result) is Error: return result
        try:
            for record in result.value:
                source = record['source']
                source = Source(source['runtime'], source['generation'], Identity(**source['identity']))
                revision = Revision(**record['revision'])
                request = LifecycleRequest(source.identity, 'reset', RequestId(bytes.fromhex(record['operation'])),
                    expected_epoch=record['expected_epoch'], revision=revision)
                if encode_request(request) != record['body']: raise ValueError('changed reset body')
                status = 'ambiguous' if record['status'] in ('pending', 'ambiguous') else record['status']
                value = ResetResult(status, record['operation'], source, revision,
                    Code.NOT_READY if status == 'ambiguous' else None if record['reason'] is None else Code(record['reason']),
                    record.get('native_epoch'), record.get('host_odom_epoch'))
                configuration = None
                if status == 'ambiguous':
                    from rrv2.control.client_commands import validated_candidate
                    if type(record.get('canonical')) is not bytes:
                        raise ValueError('missing unresolved configuration')
                    configuration = validated_candidate(source.identity.robot_id,
                        record['canonical'].hex(), revision.active_hash.hex())
                    configuration = replace(configuration, revision=revision, readiness='active')
                self.operations[request.id] = Operation(request, source, value, configuration,
                                                        possible_send=True, durable=True)
            self.loaded = True
            return Ok(None)
        except (KeyError, TypeError, ValueError):
            return Error(Code.INVALID)

    def bind(self, session):
        identity = self.server.transport.negotiated_identity(session)
        generation = self.server.transport.connection_generation(session)
        if type(identity) is not Identity or type(generation) is not Ok: return None
        prior = self.peers.get(identity.robot_id)
        if prior is not None:
            if prior.session is session and prior.current(): return prior
            self.retire(prior.session)
        peer = Peer(self, session, Source(self.server._observation_source, generation.value, identity))
        peer.observed_origin = bool(prior is not None and prior.source.identity.boot_id == identity.boot_id
                                    and (prior.observed_origin or prior.origin is not None))
        if self.unresolved(identity.robot_id) is not None:
            peer.observed_origin = True
        self.peers[identity.robot_id] = peer
        peer.maintenance = asyncio.create_task(peer.maintain())
        return peer

    def peer(self, session):
        peer = self.peers.get(session.robot_id)
        return peer if peer is not None and peer.session is session else None

    def unresolved(self, robot):
        return next((op for op in self.operations.values() if op.source.identity.robot_id == robot
                     and op.result.status in ('pending', 'ambiguous')), None)

    def outcome(self, op, status, reason=None, native=None, host=None):
        op.result = ResetResult(status, op.request.id.value.hex(), op.source, op.request.revision,
                               reason, native, host)
        return Ok(op.result)

    async def begin(self, robot):
        if self.closed: return Error(Code.CLOSED)
        peer = self.peers.get(robot)
        if peer is None or not peer.current(): return Error(Code.UNSUPPORTED)
        if self.unresolved(robot) is not None: return Error(Code.BUSY)
        if not peer.open or peer.origin is None: return Error(Code.NOT_READY)
        revision = peer.origin.native.revision
        request = LifecycleRequest(peer.source.identity, 'reset', request_id(),
                                   expected_epoch=peer.origin.native.epoch, revision=revision)
        op = Operation(request, peer.source, ResetResult('pending', request.id.value.hex(), peer.source, revision),
                       peer.session.config_snapshot)
        terminal = [key for key, value in self.operations.items() if value.result.status in ('complete', 'failed')]
        while len(terminal) > 127:
            self.operations.pop(terminal.pop(0))
        if len(self.operations) >= 144: return Error(Code.FULL)
        peer.close_admission()
        self.operations[request.id] = op
        op.task = asyncio.create_task(self.run_reset(peer, op))
        return Ok(op.result)

    async def status(self, robot, operation):
        try: key = RequestId(bytes.fromhex(operation))
        except (ValueError, TypeError): return Error(Code.INVALID)
        op = self.operations.get(key)
        if op is None or op.source.identity.robot_id != robot: return Error(Code.STALE)
        if op.task is not None and not op.task.done(): return Ok(op.result)
        if op.result.status in ('complete', 'failed'): return Ok(op.result)
        peer = self.peers.get(robot)
        if peer is None or not peer.current(): return self.outcome(op, 'ambiguous', Code.STALE)
        if peer.source.identity.boot_id != op.source.identity.boot_id:
            return self.outcome(op, 'ambiguous', Code.STALE)
        peer.close_admission()
        op.task = asyncio.create_task(self.reconcile(peer, op))
        return Ok(op.result)

    async def stopped(self, peer):
        server, identity = self.server, peer.source.identity
        bound = server.control._authority_binding(peer.session.key)
        if type(bound) is Error: return bound
        server.control._pause_authority_mission(bound.value)
        return await server.control.authority.begin_reset(identity)

    def prepare(self, peer):
        s = peer.session
        if self.origin_generation == 2**64 - 1:
            raise ValueError('host origin generation exhausted')
        if s.config_snapshot is None or s.config_snapshot.readiness != 'active':
            raise ValueError('active configuration unavailable')
        estimator, commit_estimator = s.estimation.prepare_origin()
        commit_mapping = s.mapping.prepare_reset(s.profile.calibrated)
        from rrv2.navigation.planner import Planner
        planner = Planner(s.config_snapshot, self.server._map_queries,
                          acquisition_age_ns=peer.acquisition_age_ns)
        self.origin_generation += 1
        return estimator, commit_estimator, commit_mapping, planner, object(), self.origin_generation

    async def publish(self, peer, evidence, prepared=None, barrier=None):
        s = peer.session
        if (not peer.current() or evidence.code is not None or not evidence.completed_us
                or s.config_snapshot is None or s.config_snapshot.revision != evidence.revision):
            return Error(Code.NOT_READY)
        if prepared is None:
            try: prepared = self.prepare(peer)
            except Exception: return Error(Code.NOT_READY)
        estimator, commit_estimator, commit_mapping, planner, query_generation, generation = prepared
        origin = HostOriginState(peer.source, evidence, estimator, s.mapping, estimator.epoch, planner, generation)
        settled = await s.mapping.retire_origin()
        if not settled.settled: return Error(Code.BUSY)
        if not peer.current() or peer.evidence != evidence or s.config_snapshot.revision != evidence.revision:
            return Error(Code.STALE)
        if peer.origin is not None and generation <= peer.origin.host_origin_generation:
            return Error(Code.STALE)
        finish = None
        if barrier is not None:
            proof = self.server.control.authority.prepare_reset_finish(peer.source.identity, barrier)
            if type(proof) is Error: return proof
            finish = proof.value
        commit_estimator()
        commit_mapping()
        s._map_query_generation = query_generation
        peer.pose_stamps.clear()
        peer.origin = origin
        peer.timing.reset(evidence.revision, evidence.epoch)
        peer.open = True
        if finish is not None:
            finish()
        return Ok(origin)

    async def run_reset(self, peer, op):
        try:
            prepared = self.prepare(peer)
            stopped = await self.stopped(peer)
            if type(stopped) is Error:
                self.outcome(op, 'failed', stopped.code)
                return
            persisted = await self.server.recorder.reset_journal('put', op.record())
            if type(persisted) is Error:
                op.durable = persisted.code == Code.TIMEOUT
                self.outcome(op, 'failed', persisted.code)
                return
            op.durable = True
            if not peer.current() or peer.evidence.epoch != op.request.expected_epoch:
                self.outcome(op, 'failed', Code.STALE)
                return
            op.possible_send = True
            response = await peer.exchange(op.request, timeout=2)
            await self.complete(peer, op, response, prepared, stopped.value)
        except asyncio.CancelledError:
            self.outcome(op, 'ambiguous' if op.durable else 'failed', Code.CLOSED)
        except Exception:
            self.outcome(op, 'ambiguous' if op.durable else 'failed', Code.FAILED)
        finally:
            if op.durable and not self.closed:
                await self.server.recorder.reset_journal('put', op.record())

    async def reconcile(self, peer, op):
        try:
            query = LifecycleRequest(peer.source.identity, 'status', request_id(), lookup=op.request.id)
            response = await peer.exchange(query)
            if type(response) is Ok and response.value.result.code is None:
                event = response.value
                if event.current_epoch != event.result.epoch:
                    self.outcome(op, 'ambiguous', Code.STALE)
                    return
                current = await peer.exchange(LifecycleRequest(peer.source.identity, 'status', request_id()))
                if type(current) is Error or current.value.result != event.result:
                    self.outcome(op, 'ambiguous', Code.STALE)
                    return
                recovered = await self.recover_configuration(peer, op, current.value)
                if type(recovered) is Error:
                    self.outcome(op, 'ambiguous', recovered.code)
                    return
                stopped = await self.stopped(peer)
                if type(stopped) is Error:
                    self.outcome(op, 'ambiguous', stopped.code)
                    return
                await self.complete(peer, op, response, self.prepare(peer), stopped.value)
            else:
                await self.complete(peer, op, response, None, None)
        except asyncio.CancelledError:
            self.outcome(op, 'ambiguous', Code.CLOSED)
        except Exception:
            self.outcome(op, 'ambiguous', Code.FAILED)
        finally:
            if not self.closed:
                await self.server.recorder.reset_journal('put', op.record())

    async def recover_configuration(self, peer, op, current):
        config = peer.session.config_snapshot
        if config is not None and config.readiness == 'active' and config.revision == op.request.revision:
            return Ok(None)
        if op.configuration is None:
            return Error(Code.NOT_READY)
        control = self.server.control
        bound = control._bind_config(peer.source.identity)
        if type(bound) is Error:
            return bound
        deadline = time.monotonic() + .3
        while peer.current() and peer.evidence == current.result:
            result = control.configurations.recover(peer.source.identity, op.configuration, current)
            if result != Error(Code.NOT_READY) or time.monotonic() >= deadline:
                return result
            await asyncio.sleep(.005)
        return Error(Code.STALE)

    async def complete(self, peer, op, response, prepared, barrier):
        if type(response) is Error:
            self.outcome(op, 'ambiguous', response.code)
            return
        evidence = response.value.result
        if evidence.code is not None:
            status = 'ambiguous' if evidence.code in (Code.BUSY, Code.NOT_READY) else 'failed'
            self.outcome(op, status, evidence.code)
            return
        if (evidence.revision != op.request.revision or evidence.epoch != op.request.expected_epoch+1
                or not evidence.began_us or not evidence.completed_us or peer.evidence != evidence):
            self.outcome(op, 'ambiguous', Code.STALE)
            return
        result = await self.publish(peer, evidence, prepared, barrier)
        if type(result) is Error:
            self.outcome(op, 'ambiguous', result.code)
        else:
            self.outcome(op, 'complete', native=evidence.epoch, host=result.value.host_odom_epoch)
            self.server._services.publish('reset', peer.session.key,
                lambda: dict(operation_id=op.result.operation_id, native_epoch=str(evidence.epoch),
                             host_odom_epoch=str(result.value.host_odom_epoch)))

    def retire(self, session):
        peer = self.peer(session)
        if peer is None: return
        peer.close_admission()
        peer.retired = True
        if peer.maintenance is not None: peer.maintenance.cancel()
        for _, future, _ in peer.pending.values():
            if not future.done(): future.set_result(Error(Code.STALE))

    async def close(self):
        self.closed = True
        tasks = []
        for peer in self.peers.values():
            self.retire(peer.session)
            if peer.maintenance is not None: tasks.append(peer.maintenance)
        for op in self.operations.values():
            if op.task is not None and not op.task.done():
                op.task.cancel()
                tasks.append(op.task)
        if tasks: await asyncio.gather(*tasks, return_exceptions=True)
