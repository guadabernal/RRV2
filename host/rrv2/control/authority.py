"""Bounded authority owner; wire receipts register correlation, never grants."""
from __future__ import annotations
import asyncio
from dataclasses import dataclass
import time
from rrv2.protocol.features import AuthorityRequest, MotionRequest, RequestMeta, Event, CommandResult
from rrv2.protocol.types import Identity, Revision, Grant, ResetBarrier, Code, Error, Ok, uint

MODES = ('manual', 'waypoint', 'explore', 'calibration')
MAX_PEERS = 16
FRESH_NS = 350_000_000

@dataclass
class _Peer:
    identity: Identity
    generation: object
    revision: Revision
    send: object
    current: object
    state: object
    lease_ms: int = 350
    freshness_ms: int = 350
    grant: Grant | None = None
    mode: str = 'idle'
    expires: int = 0
    active: _Operation | None = None
    stopping: _Operation | None = None
    stop_assigned_ns: int = 0
    event_id: int = 0
    last_epoch: int = 0
    barrier: ResetBarrier | None = None
    stop_us: int | None = None


@dataclass(slots=True)
class _Operation:
    peer: _Peer
    kind: str
    deadline_ns: int
    loop_deadline: float
    ready: asyncio.Future
    cleaned: asyncio.Future
    owner: int = 0
    lease: int = 0
    sequence: int | None = None
    assigned_ns: int = 0
    received_ns: int | None = None
    admitted_ns: int | None = None
    evidence: Ok | Error | None = None
    grant: Grant | None = None
    expires: int = 0
    event_id: int = 0
    stop_us: int | None = None
    sent: Ok | Error | None = None
    settled_ns: int | None = None
    terminal: Ok | Error | None = None
    revoked: bool = False
    send: asyncio.Task | None = None
    task: asyncio.Task | None = None
    waiter_done: bool = False

class Authority:
    def __init__(self, *, now_ns=time.monotonic_ns):
        self._now = now_ns
        self._peers = {}
        self._barrier_id = 0
        self._sends = set()
        self._stops = set()

    def bind(self, identity, generation, revision, send, current, state, *, lease_ms=350, freshness_ms=350):
        if type(identity) is not Identity or type(revision) is not Revision:
            return Error(Code.INVALID)
        if type(lease_ms) is not int or type(freshness_ms) is not int or not 1<=lease_ms<=350 or not 1<=freshness_ms<=65535:
            return Error(Code.INVALID)
        peer = self._peers.get(identity.robot_id)
        if peer and (peer.identity != identity or peer.generation is not generation or peer.revision != revision):
            self.retire(peer.identity)
            peer = None
        if peer is None:
            if len(self._peers) >= MAX_PEERS: return Error(Code.FULL)
            peer = _Peer(identity,generation,revision,send,current,state,lease_ms,min(freshness_ms,350))
            self._peers[identity.robot_id] = peer
        return Ok(None)

    def _current(self, peer):
        return self._peers.get(peer.identity.robot_id) is peer and peer.current()

    def _peer(self, identity):
        peer = self._peers.get(identity.robot_id)
        if not peer or peer.identity != identity or not self._current(peer): return None
        if peer.grant and self._now() >= peer.expires:
            self._clear(peer)
        return peer

    def _clear(self, peer):
        peer.grant = None; peer.mode = 'idle'; peer.expires = 0
        peer.barrier = None; peer.stop_us = None

    def _invalidate(self, peer):
        self._clear(peer)
        for operation in (peer.active, peer.stopping):
            if operation is not None and not isinstance(operation.terminal, Error):
                operation.revoked = True
                if not operation.ready.done(): operation.ready.set_result(None)

    def retire(self, identity):
        peer = self._peers.get(identity.robot_id)
        if peer and peer.identity == identity:
            self._invalidate(peer)
            del self._peers[identity.robot_id]

    def invalidate(self, identity):
        peer = self._peer(identity)
        if peer: self._invalidate(peer)

    def snapshot(self, identity):
        peer = self._peer(identity)
        return Error(Code.STALE) if not peer else Ok((peer.mode,peer.grant))

    def navigation_busy(self, identity, generation):
        peer = self._peer(identity)
        return (peer is not None and peer.generation is generation
                and (peer.active is not None or peer.stopping is not None or peer.grant is not None))

    def _operation(self, peer, kind, owner=0, lease=0):
        loop = asyncio.get_running_loop()
        return _Operation(peer, kind, self._now()+FRESH_NS, loop.time()+.35,
                          loop.create_future(), loop.create_future(), owner, lease,
                          grant=peer.grant if kind == 'drive' else None,
                          expires=peer.expires if kind == 'drive' else 0)

    def _result(self, operation, *, timeout=False):
        peer = operation.peer
        if operation.revoked or not self._current(peer):
            return Error(Code.STALE)
        if operation.terminal is None:
            if isinstance(operation.sent, Error):
                operation.terminal = operation.sent
            elif operation.sent is not None and operation.evidence is not None:
                if operation.settled_ns < operation.deadline_ns:
                    operation.terminal = operation.evidence
                else:
                    operation.terminal = Error(Code.TIMEOUT)
            elif timeout or self._now() >= operation.deadline_ns:
                operation.terminal = Error(Code.TIMEOUT)
            if isinstance(operation.terminal, Ok):
                if operation.kind in ('acquire', 'renew'):
                    peer.grant = operation.terminal.value
                    peer.expires = operation.expires
                    peer.last_epoch = peer.grant.epoch
                if operation.stop_us is not None:
                    peer.stop_us = operation.stop_us
                    peer.stop_assigned_ns = operation.assigned_ns
                peer.event_id = max(peer.event_id, operation.event_id)
            if isinstance(operation.terminal, Error):
                self._clear(peer)
            if operation.terminal is not None and not operation.ready.done():
                operation.ready.set_result(None)
        result = operation.terminal
        if isinstance(result, Ok) and operation.kind in ('acquire', 'renew'):
            if peer.grant is not result.value or self._now() >= peer.expires:
                self._clear(peer)
                return Error(Code.TIMEOUT)
        if isinstance(result, Ok) and operation.kind == 'drive':
            expired = self._now() >= operation.expires
            if peer.grant is not operation.grant and (peer.grant is not None or not expired):
                return Error(Code.STALE)
            if expired:
                if peer.grant is operation.grant: self._clear(peer)
                return Error(Code.TIMEOUT)
        return result

    async def _await_result(self, operation):
        result = self._result(operation)
        if result is not None: return result
        remaining = operation.loop_deadline-asyncio.get_running_loop().time()
        if remaining > 0:
            try:
                await asyncio.wait_for(asyncio.shield(operation.ready), remaining)
            except asyncio.TimeoutError:
                pass
        return self._result(operation, timeout=True)

    def _cleanup(self, operation):
        if not operation.waiter_done or operation.send is not None and not operation.send.done():
            return
        peer = operation.peer
        if peer.active is operation: peer.active = None
        if not operation.cleaned.done(): operation.cleaned.set_result(None)

    def _start_send(self, operation, request):
        peer = operation.peer
        peer.active = operation
        def assigned(meta):
            safety = operation.kind in ('stop', 'stop_proof')
            if (not self._current(peer) or operation.revoked or meta.identity != peer.identity
                    or operation.sequence is not None
                    or not safety and self._now() >= operation.deadline_ns):
                return Error(Code.STALE)
            operation.sequence = meta.command_seq
            operation.assigned_ns = self._now()
            return Ok(None)
        async def send():
            try:
                result = await peer.send(request, assigned=assigned)
            except asyncio.CancelledError:
                raise
            except Exception:
                result = Error(Code.FAILED)
            operation.sent = result
            operation.settled_ns = self._now()
            self._result(operation)
            return result
        task = asyncio.create_task(send())
        operation.send = task
        self._sends.add(task)
        def completed(done):
            self._sends.discard(done)
            if not done.cancelled(): done.exception()
            self._cleanup(operation)
        task.add_done_callback(completed)

    async def _cancel(self, operation):
        operation.revoked = True
        self._clear(operation.peer)
        if not operation.ready.done(): operation.ready.set_result(None)
        if operation.send is not None:
            operation.send.cancel()
            await asyncio.gather(operation.send, return_exceptions=True)

    async def _exchange(self, peer, request, kind, owner=0, lease=0):
        if peer.active is not None or peer.stopping is not None: return Error(Code.BUSY)
        if not self._current(peer): return Error(Code.STALE)
        if len(self._sends) >= MAX_PEERS: return Error(Code.FULL)
        operation = self._operation(peer, kind, owner, lease)
        self._start_send(operation, request)
        try:
            return await self._await_result(operation)
        except asyncio.CancelledError:
            await self._cancel(operation)
            raise
        finally:
            operation.waiter_done = True
            self._cleanup(operation)

    async def acquire(self, identity, owner, mode='manual', lease_ms=300, *, takeover=False, suspend=None):
        try: uint(owner,64);uint(lease_ms,16)
        except ValueError:return Error(Code.INVALID)
        if not owner or mode not in MODES or not 1<=lease_ms<=350:return Error(Code.INVALID)
        peer=self._peer(identity)
        if not peer:return Error(Code.STALE)
        if lease_ms>peer.lease_ms:return Error(Code.INVALID)
        if peer.active or peer.stopping:return Error(Code.BUSY)
        if peer.grant and not takeover:return Error(Code.BUSY)
        if suspend is not None:suspend()
        if peer.grant:
            result=await self.stop(identity, proof=True)
            if isinstance(result,Error):return result
        if not self._current(peer):return Error(Code.STALE)
        peer.barrier=None;peer.stop_us=None
        request=AuthorityRequest(RequestMeta(identity,0),'acquire',owner,0,
                                 peer.revision.config_epoch,lease_ms,peer.revision.active_hash)
        result=await self._exchange(peer,request,'acquire',owner,lease_ms)
        if isinstance(result,Ok) and peer.grant is result.value and self._current(peer):peer.mode=mode
        return result

    async def renew(self, identity, owner, epoch, lease_ms=300):
        try: uint(owner,64);uint(epoch,64)
        except ValueError:return Error(Code.INVALID)
        peer=self._peer(identity)
        if not peer or not peer.grant:return Error(Code.STALE)
        if (owner,epoch)!=(peer.grant.owner_id,peer.grant.epoch):return Error(Code.STALE)
        if type(lease_ms) is not int or not 1<=lease_ms<=peer.lease_ms:return Error(Code.INVALID)
        request=AuthorityRequest(RequestMeta(identity,0),'renew',owner,epoch,
                                 peer.revision.config_epoch,lease_ms,peer.revision.active_hash)
        return await self._exchange(peer,request,'renew',owner,lease_ms)

    async def stop(self, identity, *, proof=False):
        """Coalesce one STOP; proof=True additionally requires stopped HEALTH.

        Ordinary command ACK never supplies reset/takeover evidence. A running
        ordinary STOP cannot be promoted or have its correlation reused.
        """
        peer=self._peer(identity)
        if not peer:return Error(Code.STALE)
        if peer.stopping is not None and proof and peer.stopping.kind != 'stop_proof':
            return Error(Code.BUSY)
        if peer.stopping is None:
            previous = peer.active
            self._invalidate(peer)
            if len(self._stops) >= MAX_PEERS: return Error(Code.FULL)
            operation = self._operation(peer, 'stop_proof' if proof else 'stop')
            peer.stopping = operation
            async def stopped():
                try:
                    if previous is not None:
                        await asyncio.shield(previous.cleaned)
                    if not self._current(peer) or operation.revoked: return
                    if len(self._sends) >= MAX_PEERS:
                        operation.sent = Error(Code.FULL)
                        self._result(operation)
                        return
                    request = MotionRequest(RequestMeta(identity,0),'stop',0,0,0,0,bytes(32))
                    self._start_send(operation, request)
                    await self._await_result(operation)
                    await asyncio.shield(operation.send)
                except asyncio.CancelledError:
                    await self._cancel(operation)
                    raise
                finally:
                    operation.waiter_done = True
                    self._cleanup(operation)
            task = asyncio.create_task(stopped())
            operation.task = task
            self._stops.add(task)
            def completed(done):
                self._stops.discard(done)
                if peer.stopping is operation: peer.stopping = None
                if not done.cancelled(): done.exception()
            task.add_done_callback(completed)
        operation = peer.stopping
        try:
            result = await self._await_result(operation)
            if operation.sent is not None:
                await asyncio.shield(operation.task)
                result = self._result(operation, timeout=True)
            return result
        except asyncio.CancelledError:
            operation.task.cancel()
            await asyncio.gather(operation.task, return_exceptions=True)
            await self._cancel(operation)
            operation.waiter_done = True
            self._cleanup(operation)
            raise

    async def release(self, identity, owner, epoch):
        try: uint(owner,64);uint(epoch,64)
        except ValueError:return Error(Code.INVALID)
        peer=self._peer(identity)
        if not peer or not peer.grant or (owner,epoch)!=(peer.grant.owner_id,peer.grant.epoch):return Error(Code.STALE)
        return await self.stop(identity)

    async def drive(self, identity, owner, epoch, left, right, lease_ms=200):
        try: uint(owner,64);uint(epoch,64)
        except ValueError:return Error(Code.INVALID)
        peer=self._peer(identity)
        if not peer or not peer.grant or (owner,epoch)!=(peer.grant.owner_id,peer.grant.epoch):return Error(Code.STALE)
        raw=peer.state()
        if raw is None or raw.revision!=peer.revision or not 0<=self._now()-raw.received_ns<=peer.freshness_ms*1_000_000:return Error(Code.NOT_READY)
        try:
            if type(lease_ms) is not int or not 1<=lease_ms<=peer.lease_ms:return Error(Code.INVALID)
            request=MotionRequest(RequestMeta(identity,0),'drive_speed',owner,epoch,
                peer.revision.config_epoch,raw.acquisition_id,peer.revision.active_hash,left,right,lease_ms)
        except ValueError:return Error(Code.INVALID)
        return await self._exchange(peer,request,'drive')

    def receive(self, event):
        identity=event.meta.identity if type(event) is CommandResult else event.identity if type(event) is Event else None
        if type(identity) is not Identity:return Error(Code.UNSUPPORTED)
        peer=self._peer(identity)
        if not peer:return Ok(None)  # no pending owner consumes unsolicited control evidence
        operation = peer.active
        if (operation is None or operation.revoked or operation.terminal is not None
                or operation.evidence is not None or operation.sequence is None): return Ok(None)
        admitted = self._now()
        receipt = event.received_ns
        if not operation.assigned_ns <= admitted < operation.deadline_ns: return Ok(None)
        if receipt is not None and not operation.assigned_ns <= receipt <= admitted: return Ok(None)
        result = None
        if type(event) is CommandResult:
            if event.meta.command_seq != operation.sequence: return Ok(None)
            if event.result:
                result = Error(Code.FAILED)
                self._clear(peer)
            elif operation.kind in ('drive', 'stop'): result = Ok(None)
        else:
            if event.category != 5 or event.source != 0 or event.event_id <= peer.event_id: return Ok(None)
            metrics = {m.id:m.value for m in event.metrics}
            if metrics.get(14) != operation.sequence or metrics.get(15) != peer.revision.config_epoch: return Ok(None)
            if operation.kind in ('acquire', 'renew') and event.reason == 9:
                if metrics.get(11) != operation.owner or not metrics.get(12) or metrics.get(13,0) <= event.occurred_us: return Error(Code.INVALID)
                if metrics[13]-event.occurred_us > operation.lease*1000: return Error(Code.INVALID)
                if operation.kind == 'acquire' and metrics[12] <= peer.last_epoch: return Error(Code.STALE)
                if operation.kind == 'renew' and (not peer.grant or metrics[12] != peer.grant.epoch): return Error(Code.STALE)
                operation.expires = operation.assigned_ns+(metrics[13]-event.occurred_us)*1000
                result = (Error(Code.TIMEOUT) if admitted >= operation.expires else
                          Ok(Grant(identity,operation.owner,metrics[12],metrics[13],peer.revision)))
                operation.event_id = event.event_id
            elif operation.kind in ('stop', 'stop_proof') and event.reason == 2:
                operation.stop_us = event.occurred_us
                operation.event_id = event.event_id
                result = Ok(None)
        if result is not None:
            operation.received_ns = receipt
            operation.admitted_ns = admitted
            operation.evidence = result
            self._result(operation)
        return Ok(None)

    async def begin_reset(self, identity):
        peer=self._peer(identity)
        if not peer:return Error(Code.STALE)
        result=await self.stop(identity, proof=True)
        if isinstance(result,Error):return result
        stop_us=peer.stop_us
        if stop_us is None:return Error(Code.NOT_READY)
        deadline=asyncio.get_running_loop().time()+.35
        while self._current(peer) and peer.stop_us==stop_us and not peer.grant and asyncio.get_running_loop().time()<deadline:
            raw=peer.state()
            if (raw and raw.revision==peer.revision and raw.acquired_us>=stop_us
                    and raw.received_ns>=peer.stop_assigned_ns and 0<=self._now()-raw.received_ns<=peer.freshness_ms*1_000_000
                    and raw.pwm_left==raw.pwm_right==0):
                if self._barrier_id==2**64-1:return Error(Code.FULL)
                self._barrier_id+=1;peer.barrier=ResetBarrier(self._barrier_id,peer.revision)
                return Ok(peer.barrier)
            await asyncio.sleep(.005)
        return Error(Code.NOT_READY if self._current(peer) else Code.STALE)

    def validate_reset(self, identity, barrier):
        peer=self._peer(identity)
        if not peer or type(barrier) is not ResetBarrier or peer.barrier!=barrier or peer.grant or peer.active:
            return Error(Code.STALE)
        raw=peer.state()
        if (raw is None or raw.revision!=barrier.old_revision or raw.pwm_left or raw.pwm_right
                or raw.acquired_us<peer.stop_us or not 0<=self._now()-raw.received_ns<=peer.freshness_ms*1_000_000):return Error(Code.NOT_READY)
        return Ok(None)

    def prepare_reset_finish(self, identity, barrier):
        result = self.validate_reset(identity, barrier)
        if isinstance(result, Error):
            return result
        peer = self._peers[identity.robot_id]
        def commit():
            if self._peers.get(identity.robot_id) is peer and peer.barrier is barrier:
                peer.barrier = None
        return Ok(commit)

    def finish_reset(self, identity, barrier):
        result=self.validate_reset(identity,barrier)
        if isinstance(result,Ok):self._peers[identity.robot_id].barrier=None
        return result
