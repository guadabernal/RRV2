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
    pending: object = None
    sequence: int | None = None
    assigned_ns: int = 0
    operation: str = ''
    owner: int = 0
    lease: int = 0
    event_id: int = 0
    last_epoch: int = 0
    barrier: ResetBarrier | None = None
    stop_us: int | None = None
    inflight: object = None
    inflight_operation: str = ""
    stopping: object = None
    stopping_proof: bool = False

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
            self._invalidate(peer)
        return peer

    def _invalidate(self, peer):
        peer.grant = None; peer.mode = 'idle'; peer.expires = 0
        peer.barrier = None; peer.stop_us = None
        if peer.pending and not peer.pending.done(): peer.pending.set_result(Error(Code.STALE))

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

    async def _exchange(self, peer, request, operation, owner=0, lease=0):
        if peer.pending is not None or peer.inflight is not None or (peer.stopping is not None and operation not in ("stop", "stop_proof")): return Error(Code.BUSY)
        if not self._current(peer): return Error(Code.STALE)
        if len(self._sends) >= MAX_PEERS: return Error(Code.FULL)
        future = asyncio.get_running_loop().create_future()
        peer.pending=future;peer.sequence=None;peer.operation=operation;peer.owner=owner;peer.lease=lease
        def assigned(meta):
            if not self._current(peer) or peer.pending is not future or future.done() or meta.identity != peer.identity:
                return Error(Code.STALE)
            peer.sequence=meta.command_seq;peer.assigned_ns=self._now()
            return Ok(None)
        send=asyncio.create_task(peer.send(request,assigned=assigned))
        peer.inflight=send;peer.inflight_operation=operation;self._sends.add(send)
        def completed(task):
            self._sends.discard(task)
            if peer.inflight is task:peer.inflight=None;peer.inflight_operation=""
            # A locally retired write still belongs to transport. Consume its
            # outcome without touching a replacement or restoring authority.
            if not task.cancelled():task.exception()
        send.add_done_callback(completed)
        deadline=asyncio.get_running_loop().time()+.35
        try:
            result=await asyncio.wait_for(asyncio.shield(send),.35)
            if not self._current(peer) or peer.pending is not future: return Error(Code.STALE)
            if isinstance(result,Error):
                self._invalidate(peer);return result
            remaining=deadline-asyncio.get_running_loop().time()
            if remaining<=0:raise asyncio.TimeoutError
            result=await asyncio.wait_for(asyncio.shield(future),remaining)
            if not self._current(peer):return Error(Code.STALE)
            if isinstance(result,Error):self._invalidate(peer)
            if isinstance(result,Ok) and operation in ('acquire','renew') and (self._now()>=peer.expires or peer.grant is None):
                self._invalidate(peer);return Error(Code.TIMEOUT)
            return result
        except asyncio.CancelledError:
            # Explicit caller cancellation retains the provider's captured-send
            # fail-close rule. A local motion deadline never cancels this send.
            send.cancel()
            await asyncio.gather(send,return_exceptions=True)
            if peer.pending is future:self._invalidate(peer)
            raise
        except asyncio.TimeoutError:
            if peer.pending is future:self._invalidate(peer)
            return Error(Code.TIMEOUT)
        except Exception:
            if peer.pending is future:self._invalidate(peer)
            return Error(Code.FAILED)
        finally:
            if peer.pending is future: peer.pending=None;peer.sequence=None;peer.operation=''
            if not future.done(): future.cancel()

    async def acquire(self, identity, owner, mode='manual', lease_ms=300, *, takeover=False, suspend=None):
        try: uint(owner,64);uint(lease_ms,16)
        except ValueError:return Error(Code.INVALID)
        if not owner or mode not in MODES or not 1<=lease_ms<=350:return Error(Code.INVALID)
        peer=self._peer(identity)
        if not peer:return Error(Code.STALE)
        if lease_ms>peer.lease_ms:return Error(Code.INVALID)
        if peer.pending or peer.inflight or peer.stopping:return Error(Code.BUSY)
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
        if peer.stopping is not None and proof and not peer.stopping_proof:
            return Error(Code.BUSY)  # an ordinary ACK cannot satisfy stopped proof
        if peer.stopping is None:
            self._invalidate(peer)
            if peer.inflight is not None and peer.inflight_operation in ("stop", "stop_proof"):return Error(Code.TIMEOUT)
            if len(self._stops)>=MAX_PEERS:return Error(Code.FULL)
            async def stopped():
                # One priority STOP can wait behind the captured transport
                # operation. Repeated calls share it; never cancel that write
                # merely because the authority deadline has elapsed.
                inflight=peer.inflight
                if inflight is not None:
                    try:await asyncio.shield(inflight)
                    except Exception:pass
                while peer.pending is not None and self._current(peer):await asyncio.sleep(0)
                if not self._current(peer):return Error(Code.STALE)
                request=MotionRequest(RequestMeta(identity,0),'stop',0,0,0,0,bytes(32))
                return await self._exchange(peer,request,'stop_proof' if proof else 'stop')
            task=asyncio.create_task(stopped());peer.stopping=task;peer.stopping_proof=proof;self._stops.add(task)
            def completed(done):
                self._stops.discard(done)
                if peer.stopping is done:peer.stopping=None
                if not done.cancelled():done.exception()
            task.add_done_callback(completed)
        task=peer.stopping
        try:return await asyncio.wait_for(asyncio.shield(task),.35)
        except asyncio.TimeoutError:return Error(Code.TIMEOUT)
        except asyncio.CancelledError:
            task.cancel();await asyncio.gather(task,return_exceptions=True);raise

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
        future=peer.pending
        if future is None or future.done() or peer.sequence is None:return Ok(None)
        if type(event) is CommandResult:
            if event.meta.command_seq!=peer.sequence:return Ok(None)
            if event.result:
                future.set_result(Error(Code.FAILED))
                self._invalidate(peer)
            elif peer.operation in ('drive','stop'):future.set_result(Ok(None))
            return Ok(None)  # ordinary ACK never grants authority or proves stopped
        if event.category!=5 or event.source!=0 or event.event_id<=peer.event_id:return Ok(None)
        metrics={m.id:m.value for m in event.metrics}
        if metrics.get(14)!=peer.sequence or metrics.get(15)!=peer.revision.config_epoch:return Ok(None)
        if peer.operation in ('acquire','renew') and event.reason==9:
            if metrics.get(11)!=peer.owner or not metrics.get(12) or metrics.get(13,0)<=event.occurred_us:return Error(Code.INVALID)
            if metrics[13]-event.occurred_us>peer.lease*1000:return Error(Code.INVALID)
            if peer.operation=='acquire' and metrics[12]<=peer.last_epoch:return Error(Code.STALE)
            if peer.operation=='renew' and (not peer.grant or metrics[12]!=peer.grant.epoch):return Error(Code.STALE)
            expiry=peer.assigned_ns+(metrics[13]-event.occurred_us)*1000
            if self._now()>=expiry:future.set_result(Error(Code.TIMEOUT));return Ok(None)
            grant=Grant(identity,peer.owner,metrics[12],metrics[13],peer.revision)
            peer.grant=grant;peer.expires=expiry;peer.event_id=event.event_id;peer.last_epoch=grant.epoch
            future.set_result(Ok(grant))
        elif peer.operation in ('stop','stop_proof') and event.reason==2:
            peer.stop_us=event.occurred_us;peer.event_id=event.event_id;future.set_result(Ok(None))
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
                    and raw.received_ns>=peer.assigned_ns and 0<=self._now()-raw.received_ns<=peer.freshness_ms*1_000_000
                    and raw.pwm_left==raw.pwm_right==0):
                if self._barrier_id==2**64-1:return Error(Code.FULL)
                self._barrier_id+=1;peer.barrier=ResetBarrier(self._barrier_id,peer.revision)
                return Ok(peer.barrier)
            await asyncio.sleep(.005)
        return Error(Code.NOT_READY if self._current(peer) else Code.STALE)

    def validate_reset(self, identity, barrier):
        peer=self._peer(identity)
        if not peer or type(barrier) is not ResetBarrier or peer.barrier!=barrier or peer.grant or peer.pending:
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
