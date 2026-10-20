"""Bounded host correlation for durable device configuration.

This owner never treats disk validation, a write completion or a plain ACK as
activation. Callbacks are supplied by composition; current/publish are synchronous
and send is awaitable. Raw STATE evidence is separate from calibrated estimation.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field, replace
import inspect
import struct
import time
from collections.abc import Mapping

from rrv2.config.snapshot import ConfigSnapshot
from rrv2.protocol.config_transaction import MAX_CHUNK, DURABLE_ACTIVE
from rrv2.protocol.features import ConfigRequest, ConfigResult, RequestMeta, Sample, ZERO_HASH
from rrv2.protocol.lifecycle import LifecycleEvent, PreOriginState, ZERO_ID, ZERO_REVISION
from rrv2.protocol.types import Code, Error, Identity, Ok, Revision, uint

MAX_DOCUMENT = 4608
MAX_PEERS = 16
MAX_HISTORY = 32
MAX_TREE_NODES = 1024
MAX_RETAINED_CHARGE = 8 * 1024 * 1024
FRESH_NS = 350_000_000
_STATE = struct.Struct('<iibbBBII')


@dataclass(frozen=True, slots=True)
class RawState:
    identity: Identity
    acquisition_id: int
    acquired_us: int
    received_ns: int
    revision: Revision
    pwm_left: int
    pwm_right: int


@dataclass(slots=True)
class _Transaction:
    identity: Identity
    transaction_id: int
    candidate: ConfigSnapshot
    phase: str = 'sending'
    expires_ns: int = 0
    commit_ns: int | None = None
    result: ConfigResult | None = None
    active: ConfigSnapshot | None = None
    failure: Error | None = None
    send_task: asyncio.Task | None = None
    fenced: bool = False


@dataclass(slots=True)
class _Peer:
    identity: Identity
    evidence: RawState | None = None
    observed: bool = False
    invalidated: bool = False
    transaction: _Transaction | None = None
    charge: int = 4096
    publishing: bool = False
    history: dict[int, bytes] = field(default_factory=dict)
    recovered: ConfigSnapshot | None = None


class ConfigTransactions:
    def __init__(self, *, current, publish, now_ns=time.monotonic_ns, timeout_s=10.):
        if type(timeout_s) not in (int, float) or not .01 <= timeout_s <= 60:
            raise ValueError('invalid configuration operation timeout')
        self._current = current
        self._publish = publish
        self._now = now_ns
        self._timeout_s = timeout_s
        self._peers: dict[int, _Peer] = {}

    @property
    def retained_charge(self):
        return sum(p.charge for p in self._peers.values())

    def _is_current(self, identity):
        return type(identity) is Identity and self._current(identity) is True

    def _peer(self, identity):
        if not self._is_current(identity):
            return None
        peer = self._peers.get(identity.robot_id)
        if peer is not None and peer.identity != identity:
            self.retire(peer.identity)
            peer = None
        if (peer is None and len(self._peers) < MAX_PEERS
                and self.retained_charge + 4096 <= MAX_RETAINED_CHARGE):
            peer = self._peers[identity.robot_id] = _Peer(identity)
        return peer

    def retire(self, identity):
        """Fence one captured identity; stale cleanup cannot delete its successor."""
        peer = self._peers.get(identity.robot_id)
        if peer is not None and peer.identity == identity:
            if peer.transaction and peer.transaction.send_task:
                peer.transaction.send_task.cancel()
            del self._peers[identity.robot_id]

    def invalidate(self, identity):
        """Reset local activation proof without forgetting admitted identities."""
        peer = self._peers.get(identity.robot_id)
        if peer is None or peer.identity != identity:
            return
        peer.invalidated = True
        peer.recovered = None
        txn = peer.transaction
        if txn is not None:
            if txn.send_task is not None:
                txn.send_task.cancel()
            txn.phase, txn.failure, txn.active = 'failed', Error(Code.CLOSED), None
            txn.fenced = True

    def has_observed(self, identity):
        peer = self._peers.get(identity.robot_id)
        return bool(peer and peer.identity == identity and self._live(peer) and peer.observed)

    def _live(self, peer, transaction=None):
        return (self._peers.get(peer.identity.robot_id) is peer
                and self._is_current(peer.identity)
                and (transaction is None or peer.transaction is transaction and not transaction.fenced))

    def _expire(self, peer):
        txn = peer.transaction
        if (txn is not None and txn.phase in ('waiting_result', 'waiting_state')
                and txn.send_task is None and self._now() > txn.expires_ns):
            txn.phase, txn.failure = 'expired', Error(Code.TIMEOUT)

    def status(self, identity, transaction_id=None):
        peer = self._peers.get(identity.robot_id)
        if peer is None or peer.identity != identity or not self._live(peer):
            return Error(Code.STALE)
        self._expire(peer)
        txn = peer.transaction
        if txn is None:
            return Ok(peer.recovered) if transaction_id is None and peer.recovered is not None else Error(Code.NOT_READY)
        if transaction_id is not None and txn.transaction_id != transaction_id:
            return Error(Code.CONFLICT)
        return txn.failure or Ok(txn.active)

    def raw_state(self, identity):
        peer = self._peers.get(identity.robot_id)
        return peer.evidence if peer and peer.identity == identity and self._live(peer) and not peer.invalidated else None

    def stopped(self, identity):
        evidence = self.raw_state(identity)
        return (evidence is not None and 0 <= self._now() - evidence.received_ns <= FRESH_NS
                and evidence.pwm_left == evidence.pwm_right == 0)

    def matches(self, identity, snapshot):
        """Configuration portion of an arming check; this never grants authority."""
        peer = self._peers.get(identity.robot_id)
        if (peer is None or peer.identity != identity or not self._live(peer)
                or type(snapshot) is not ConfigSnapshot or snapshot.readiness != 'active'
                or snapshot.robot_id != identity.robot_id or not self.stopped(identity)):
            return False
        txn = peer.transaction
        return ((peer.recovered == snapshot or txn is not None and txn.phase == 'active' and txn.active == snapshot)
                and peer.evidence.revision == snapshot.revision)

    def recover(self, identity, snapshot, current):
        """Restore persisted configuration evidence for explicit reset reconciliation."""
        if (type(snapshot) is not ConfigSnapshot or snapshot.readiness != 'active'
                or snapshot.robot_id != identity.robot_id or len(snapshot.canonical) > MAX_DOCUMENT
                or type(current) is not LifecycleEvent or current.identity != identity
                or current.kind != 'status' or current.lookup != ZERO_ID
                or current.phase != 'complete' or current.result.code is not None
                or current.result.epoch != current.current_epoch or not current.result.completed_us
                or current.result.revision != snapshot.revision or current.received_ns is None):
            return Error(Code.INVALID)
        try:
            charge = self._charge(snapshot)
        except ValueError:
            return Error(Code.INVALID)
        peer = self._peer(identity)
        if peer is None:
            return Error(Code.STALE)
        if peer.transaction is not None or peer.publishing:
            return Error(Code.BUSY)
        if self.retained_charge - peer.charge + charge > MAX_RETAINED_CHARGE:
            return Error(Code.FULL)
        raw = self.raw_state(identity)
        if (not self.stopped(identity) or raw.revision != snapshot.revision
                or raw.acquired_us <= current.result.completed_us
                or raw.received_ns < current.received_ns
                or not 0 <= self._now() - current.received_ns <= FRESH_NS):
            return Error(Code.NOT_READY)
        peer.publishing = True
        try:
            result = self._publish(snapshot, identity)
            if inspect.isawaitable(result):
                if inspect.iscoroutine(result):
                    result.close()
                return Error(Code.FAILED)
            if not self._live(peer):
                return Error(Code.STALE)
            if type(result) is not Ok or result.value is not None:
                return result if type(result) is Error else Error(Code.FAILED)
            peer.recovered, peer.charge = snapshot, charge
            return Ok(None)
        except Exception:
            return Error(Code.FAILED)
        finally:
            peer.publishing = False

    def observe(self, sample):
        if type(sample) is not Sample or sample.kind != 'state':
            return Error(Code.UNSUPPORTED)
        stamp = sample.stamp
        if (type(stamp.identity) is not Identity or stamp.acquisition_id is None
                or stamp.acquired_us is None or stamp.received_ns is None or stamp.revision is None):
            return Error(Code.INVALID)
        return self._observe(stamp, stamp.revision, sample.payload)

    def observe_pre_origin(self, state):
        if type(state) is not PreOriginState or state.received_ns is None:
            return Error(Code.INVALID)
        return self._observe(state, ZERO_REVISION, state.payload)

    def _observe(self, stamp, revision, payload):
        now = self._now()
        if not 0 <= now - stamp.received_ns <= FRESH_NS:
            return Error(Code.STALE)
        try:
            _, _, left, right, _, flags, _, _ = _STATE.unpack(payload)
        except (struct.error, TypeError):
            return Error(Code.INVALID)
        if not -100 <= left <= 100 or not -100 <= right <= 100 or flags & ~3:
            return Error(Code.INVALID)
        if ((revision.active_hash == ZERO_HASH and (revision.config_epoch or revision.calibration_revision))
                or (revision.active_hash != ZERO_HASH and (not revision.config_epoch or not revision.calibration_revision))):
            return Error(Code.INVALID)
        peer = self._peer(stamp.identity)
        if peer is None:
            return Error(Code.STALE if not self._is_current(stamp.identity) else Code.FULL)
        previous = peer.evidence
        if previous and (stamp.acquisition_id <= previous.acquisition_id
                         or stamp.acquired_us < previous.acquired_us
                         or stamp.received_ns < previous.received_ns):
            return Error(Code.STALE)
        peer.observed, peer.invalidated = True, False
        peer.evidence = RawState(stamp.identity, stamp.acquisition_id, stamp.acquired_us,
                                 stamp.received_ns, revision, left, right)
        # Valid raw evidence is admitted even if geometry/estimation is unavailable.
        return self._try_publish(peer)

    @staticmethod
    def _charge(candidate):
        nodes = 0
        def visit(value):
            nonlocal nodes
            nodes += 1
            if nodes > MAX_TREE_NODES:
                raise ValueError('configuration tree budget')
            if isinstance(value, Mapping):
                if 'status' in value and 'reference' in value and value['status'] != 'validated':
                    raise ValueError('configuration evidence is not validated')
                for key, child in value.items():
                    visit(key); visit(child)
            elif isinstance(value, tuple):
                for child in value:
                    visit(child)
        visit(candidate.resolved)
        # Logical retained-storage charge, not a claim about Python process RSS:
        # reserve both candidate and active trees plus bytes and owner metadata.
        return 2 * len(candidate.canonical) + nodes * 512 + 4096

    async def begin(self, identity, transaction_id, candidate, send):
        try:
            uint(transaction_id, 64)
            if (not transaction_id or type(candidate) is not ConfigSnapshot
                    or candidate.robot_id != identity.robot_id or candidate.readiness not in ('validated', 'staged')
                    or candidate.revision.config_epoch):
                return Error(Code.INVALID)
            if len(candidate.canonical) > MAX_DOCUMENT:
                return Error(Code.UNSUPPORTED)
            charge = self._charge(candidate)
        except (AttributeError, ValueError):
            return Error(Code.INVALID)
        peer = self._peer(identity)
        if peer is None:
            return Error(Code.STALE if not self._is_current(identity) else Code.FULL)
        if peer.publishing:
            return Error(Code.BUSY)
        self._expire(peer)
        old = peer.transaction
        retry = False
        if transaction_id in peer.history and (old is None or old.transaction_id != transaction_id):
            return Error(Code.CONFLICT)
        if transaction_id not in peer.history and len(peer.history) >= MAX_HISTORY:
            return Error(Code.FULL)
        if old and old.transaction_id == transaction_id:
            if old.candidate.canonical != candidate.canonical:
                return Error(Code.CONFLICT)
            if old.phase == 'active':
                return Ok(old.active) if self.matches(identity, old.active) else Error(Code.CONFLICT)
            if old.phase == 'failed':
                return old.failure
            if old.phase == 'sending' or old.send_task is not None:
                return Error(Code.BUSY)
            retry = old.phase in ('waiting_result', 'waiting_state', 'expired')
        if not retry and old and old.phase in ('sending', 'waiting_result', 'waiting_state'):
            return Error(Code.BUSY)
        if self.retained_charge - peer.charge + charge > MAX_RETAINED_CHARGE:
            return Error(Code.FULL)
        if not self.stopped(identity):
            return Error(Code.NOT_READY)
        txn = old if retry else _Transaction(identity, transaction_id, candidate)
        txn.failure = None
        txn.expires_ns = self._now() + int(self._timeout_s * 1_000_000_000)
        peer.transaction, peer.charge = txn, charge
        peer.recovered = None
        peer.history[transaction_id] = candidate.revision.active_hash
        meta = RequestMeta(identity, 0)  # the transport writer assigns frame sequence
        requests = [ConfigRequest(meta, 'begin', transaction_id, len(candidate.canonical), 1,
                                  candidate.revision.active_hash)]
        requests.extend(ConfigRequest(meta, 'chunk', transaction_id, offset=offset,
                                      data=candidate.canonical[offset:offset+MAX_CHUNK])
                        for offset in range(0, len(candidate.canonical), MAX_CHUNK))
        commit = ConfigRequest(meta, 'commit', transaction_id, hash=candidate.revision.active_hash)
        requests = [commit] if retry else [*requests, commit]
        deadline = asyncio.get_running_loop().time() + self._timeout_s
        try:
            for request in requests:
                if not self._live(peer, txn):
                    return Error(Code.STALE)
                if txn.phase == 'failed':
                    return txn.failure
                if request.action == 'commit':
                    # Allow RESULT/STATE to arrive before drain completes, but
                    # never accept a success before a COMMIT was submitted.
                    txn.commit_ns = self._now()
                    txn.phase = 'waiting_result'
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    raise TimeoutError
                txn.send_task = asyncio.create_task(send(request))
                result = await asyncio.wait_for(txn.send_task, remaining)
                txn.send_task = None
                if not self._live(peer, txn):
                    return Error(Code.STALE)
                if txn.phase == 'active':
                    # A current durable RESULT plus matching STATE is stronger
                    # completion evidence than the final local drain status.
                    return Ok(txn.active)
                if not isinstance(result, Ok) or result.value is not None:
                    txn.phase, txn.failure = 'failed', result if isinstance(result, Error) else Error(Code.FAILED)
                    return txn.failure
            return Ok(txn.active) if txn.phase == 'active' else txn.failure or Ok(None)
        except asyncio.CancelledError:
            if not self._live(peer, txn):
                return Error(Code.STALE)
            if txn.phase != 'active':
                txn.phase, txn.failure = 'failed', Error(Code.CLOSED)
            raise
        except Exception as exc:
            if not self._live(peer, txn):
                return Error(Code.STALE)
            if txn.phase == 'active':
                return Ok(txn.active)
            txn.phase, txn.failure = ('expired' if isinstance(exc, TimeoutError) else 'failed'), Error(Code.TIMEOUT if isinstance(exc, TimeoutError) else Code.FAILED)
            return txn.failure
        finally:
            txn.send_task = None

    async def abort(self, identity, send, transaction_id=None):
        peer = self._peers.get(identity.robot_id)
        if peer is None or peer.identity != identity or not self._live(peer):
            return Error(Code.STALE)
        txn = peer.transaction
        if txn is None:
            return Error(Code.NOT_READY)
        if transaction_id is not None and txn.transaction_id != transaction_id:
            return Error(Code.CONFLICT)
        if txn.send_task is not None or peer.publishing:
            return Error(Code.BUSY)
        txn.phase, txn.failure = 'failed', Error(Code.CLOSED)
        request = ConfigRequest(RequestMeta(identity, 0), 'abort', txn.transaction_id)
        try:
            txn.send_task = asyncio.create_task(send(request))
            result = await asyncio.wait_for(txn.send_task, self._timeout_s)
            if not self._live(peer, txn):
                return Error(Code.STALE)
            return result if isinstance(result, Error) or isinstance(result, Ok) and result.value is None else Error(Code.FAILED)
        except asyncio.CancelledError:
            if not self._live(peer, txn):
                return Error(Code.STALE)
            raise
        except Exception as exc:
            return Error(Code.TIMEOUT if isinstance(exc, TimeoutError) else Code.FAILED)
        finally:
            txn.send_task = None

    def receive_result(self, result):
        if type(result) is not ConfigResult:
            return Error(Code.UNSUPPORTED)
        identity = result.meta.identity
        peer = self._peers.get(identity.robot_id)
        if peer is None or peer.identity != identity or not self._live(peer):
            return Error(Code.STALE)
        txn = peer.transaction
        requested = peer.history.get(result.transaction_id)
        if requested is None or (result.requested_hash != requested
                                 and not (result.result != DURABLE_ACTIVE and result.requested_hash == ZERO_HASH)):
            return Error(Code.CONFLICT)
        if txn is None or txn.transaction_id != result.transaction_id:
            # Retained retired identities admit delayed replies without changing
            # the replacement transaction. A zero hash on a NACK means the
            # device never knew the proposal (e.g. ABORT after a lost BEGIN).
            return Ok(None)
        self._expire(peer)
        if txn.phase in ('failed', 'expired'):
            # A delayed, already-correlated reply cannot revive an expired or
            # aborted operation. It is still a valid delivered frame.
            return Ok(None)
        if result.result != DURABLE_ACTIVE:
            errors = (Code.FAILED, Code.INVALID, Code.UNSUPPORTED, Code.UNAUTHORIZED,
                      Code.BUSY, Code.INVALID, Code.FAILED, Code.CONFLICT, Code.CLOSED)
            txn.phase, txn.failure = 'failed', Error(errors[result.result])
            txn.result = result
            return Ok(None)
        if (txn.commit_ns is None or result.revision.calibration_revision != txn.candidate.revision.calibration_revision
                or (txn.result is not None and txn.result != result and txn.result.revision != result.revision)):
            return Error(Code.CONFLICT)
        if txn.phase == 'active':
            return Ok(None) if self.matches(identity, txn.active) else Error(Code.CONFLICT)
        txn.result, txn.phase = result, 'waiting_state'
        return self._try_publish(peer)

    def _try_publish(self, peer):
        self._expire(peer)
        txn = peer.transaction
        if txn is None or txn.phase != 'waiting_state':
            return Ok(None)
        if peer.publishing:
            return Error(Code.BUSY)
        evidence = peer.evidence
        if (not self._live(peer, txn) or not self.stopped(peer.identity) or evidence.received_ns < txn.commit_ns
                or evidence.revision != txn.result.revision):
            return Ok(None)
        active = replace(txn.candidate, revision=txn.result.revision, readiness='active')
        peer.publishing = True
        try:
            result = self._publish(active, peer.identity)
            if inspect.isawaitable(result):
                if inspect.iscoroutine(result):
                    result.close()
                txn.failure = Error(Code.FAILED)
                return Ok(None)
            if not self._live(peer, txn):
                return Error(Code.STALE)
            if isinstance(result, Ok) and result.value is None:
                txn.active, txn.phase, txn.failure = active, 'active', None
                return Ok(None)
            txn.failure = result if isinstance(result, Error) else Error(Code.FAILED)
            return Ok(None)
        except Exception:
            txn.failure = Error(Code.FAILED)
            return Ok(None)
        finally:
            peer.publishing = False
