import asyncio
from dataclasses import replace
import time

import pytest

from rrv2.control.authority import Authority, FRESH_NS
from rrv2.protocol.features import CommandResult, Event, Metric, RequestMeta
from rrv2.protocol.types import Code, Error, Identity, Ok, Revision

IDENTITY = Identity(1, 9, 10)
REVISION = Revision(1, 2, bytes([3])*32)


class Peer:
    def __init__(self, *, real_clock=False):
        self.now = 1_000_000_000
        self.core = Authority(now_ns=time.monotonic_ns if real_clock else lambda: self.now)
        self.gate = asyncio.Event()
        self.gate.set()
        self.assigned = asyncio.Event()
        self.requests = []
        self.sequence = 0
        self.failure = None
        self.cancelled = False
        self.core.bind(IDENTITY, self, REVISION, self.send, lambda: True, lambda: None)

    async def send(self, request, *, assigned):
        self.sequence += 1
        assert assigned(RequestMeta(IDENTITY, self.sequence)) == Ok(None)
        self.requests.append(request)
        self.assigned.set()
        try:
            await self.gate.wait()
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        return self.failure or Ok(None)

    def ack(self, receipt=None, result=0):
        return self.core.receive(CommandResult(RequestMeta(IDENTITY, self.sequence), result, receipt))

    def health(self, *, stop=False):
        return self.core.receive(Event(IDENTITY, 1, 1000, None, None, 5,
            2 if stop else 9, 0, None, 0,
            tuple(Metric(i, value) for i, value in
                  ((11, 7), (12, 1), (13, 101000), (14, self.sequence), (15, 1)))))

    async def settle(self):
        self.gate.set()
        for _ in range(30):
            if not self.core._sends and not self.core._stops:
                break
            await asyncio.sleep(0)
        assert not self.core._sends and not self.core._stops
        assert not [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]


@pytest.mark.parametrize('receipt', [None, 1_000_000_000])
def test_timely_evidence_survives_delayed_waiter(receipt):
    async def run():
        peer = Peer()
        task = asyncio.create_task(peer.core.stop(IDENTITY))
        await peer.assigned.wait()
        peer.ack(receipt)
        peer.now += FRESH_NS+1
        assert await task == Ok(None)
        await peer.settle()
    asyncio.run(run())


def test_actual_loop_stall_after_timely_ack():
    async def run():
        peer = Peer(real_clock=True)
        task = asyncio.create_task(peer.core.stop(IDENTITY))
        await peer.assigned.wait()
        peer.ack(time.monotonic_ns())
        time.sleep(.4)
        assert await task == Ok(None)
        await peer.settle()
    asyncio.run(run())


@pytest.mark.parametrize('case', ['late_ack', 'old_receipt_late_admission', 'future_receipt',
                                  'before_assignment', 'late_send', 'inflight'])
def test_late_or_incomplete_evidence_cannot_succeed(case):
    async def run():
        peer = Peer()
        if case in ('late_send', 'inflight'):
            peer.gate.clear()
        task = asyncio.create_task(peer.core.stop(IDENTITY))
        await peer.assigned.wait()
        if case in ('late_ack', 'old_receipt_late_admission'):
            peer.now += FRESH_NS+1
        receipt = {'old_receipt_late_admission': 1_000_000_000,
                   'future_receipt': peer.now+1, 'before_assignment': peer.now-1}.get(case)
        peer.ack(receipt)
        if case == 'late_send':
            peer.now += FRESH_NS+1
            peer.gate.set()
        assert await task == Error(Code.TIMEOUT)
        assert peer.core.snapshot(IDENTITY) == Ok(('idle', None))
        if case == 'inflight':
            assert len(peer.core._sends) == 1 and not peer.cancelled
        await peer.settle()
    asyncio.run(run())


@pytest.mark.parametrize('replace_peer', [False, True])
def test_recorded_success_is_revoked_by_retirement(replace_peer):
    async def run():
        peer = Peer()
        task = asyncio.create_task(peer.core.stop(IDENTITY))
        await peer.assigned.wait()
        peer.ack()
        peer.core.retire(IDENTITY)
        if replace_peer:
            peer.core.bind(IDENTITY, object(), REVISION, peer.send, lambda: True, lambda: None)
        assert await task == Error(Code.STALE)
        await peer.settle()
    asyncio.run(run())


@pytest.mark.parametrize('case', ['pending', 'late', 'failure', 'expired', 'timely'])
def test_grant_health_stays_provisional_until_provider_success(case):
    async def run():
        peer = Peer()
        peer.gate.clear()
        task = asyncio.create_task(peer.core.acquire(IDENTITY, 7, lease_ms=100))
        await peer.assigned.wait()
        peer.health()
        assert peer.core.snapshot(IDENTITY) == Ok(('idle', None))
        if case == 'failure': peer.failure = Error(Code.FAILED)
        if case == 'late': peer.now += FRESH_NS+1
        if case != 'pending': peer.gate.set()
        if case == 'expired':
            await asyncio.sleep(0)
            peer.now += 100_000_000
        result = await task
        if case == 'timely':
            assert isinstance(result, Ok)
            assert peer.core.snapshot(IDENTITY).value[1] == result.value
        else:
            assert result == Error(Code.FAILED if case == 'failure' else Code.TIMEOUT)
            assert peer.core.snapshot(IDENTITY) == Ok(('idle', None))
        await peer.settle()
    asyncio.run(run())


def test_proof_stop_rejects_ack_and_coalesces_ordinary_caller():
    async def run():
        peer = Peer()
        task = asyncio.create_task(peer.core.stop(IDENTITY, proof=True))
        await peer.assigned.wait()
        joiner = asyncio.create_task(peer.core.stop(IDENTITY))
        peer.ack()
        await asyncio.sleep(0)
        assert not task.done() and peer.core._peers[1].stop_us is None
        peer.health(stop=True)
        assert await task == await joiner == Ok(None)
        assert len(peer.requests) == 1 and peer.core._peers[1].stop_us == 1000
        await peer.settle()
    asyncio.run(run())


def test_queued_stop_retains_first_deadline_and_one_safety_send():
    async def run():
        peer = Peer()
        peer.gate.clear()
        prior = asyncio.create_task(peer.core.acquire(IDENTITY, 7, lease_ms=100))
        await peer.assigned.wait()
        task = asyncio.create_task(peer.core.stop(IDENTITY))
        await asyncio.sleep(0)
        assert await peer.core.stop(IDENTITY, proof=True) == Error(Code.BUSY)
        original = peer.core._peers[1].stopping
        peer.now += FRESH_NS+1
        assert await peer.core.stop(IDENTITY) == Error(Code.TIMEOUT)
        assert await task == Error(Code.TIMEOUT)
        assert await prior == Error(Code.STALE)
        assert peer.core._peers[1].stopping is original
        peer.core.invalidate(IDENTITY)
        assert await peer.core.stop(IDENTITY) == Error(Code.TIMEOUT)
        assert len(peer.requests) == 1 and not peer.cancelled
        peer.assigned.clear()
        peer.gate.set()
        await peer.assigned.wait()
        peer.ack()
        assert original.terminal == Error(Code.TIMEOUT)
        await peer.settle()
        assert len(peer.requests) == 2
        assert peer.core.snapshot(IDENTITY) == Ok(('idle', None))
    asyncio.run(run())


@pytest.mark.parametrize('queued', [False, True])
def test_explicit_cancellation_cancels_only_own_send(queued):
    async def run():
        peer = Peer()
        peer.gate.clear()
        prior = None
        if queued:
            prior = asyncio.create_task(peer.core.acquire(IDENTITY, 7, lease_ms=100))
            await peer.assigned.wait()
        task = asyncio.create_task(peer.core.stop(IDENTITY))
        if queued: await asyncio.sleep(0)
        else: await peer.assigned.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError): await task
        assert peer.cancelled is not queued
        if prior is not None: assert await prior == Error(Code.STALE)
        await peer.settle()
    asyncio.run(run())


def test_negative_ack_keeps_failure_instead_of_cleanup_stale():
    async def run():
        peer = Peer()
        task = asyncio.create_task(peer.core.stop(IDENTITY))
        await peer.assigned.wait()
        peer.ack(result=3)
        assert await task == Error(Code.FAILED)
        await peer.settle()
    asyncio.run(run())


def test_ack_decoder_preserves_optional_original_receipt():
    import struct
    from rrv2.protocol.contracts import Frame
    from rrv2.protocol.feature_wire import decode_event
    frame = Frame(4, 1, 10, 5, 100, struct.pack('<IB', 20, 0), 2, 9)
    assert decode_event(frame, IDENTITY, 1234) == CommandResult(RequestMeta(IDENTITY, 20), 0, 1234)
    assert decode_event(frame, IDENTITY).received_ns is None
    with pytest.raises(ValueError): CommandResult(RequestMeta(IDENTITY, 20), 0, -1)


@pytest.mark.parametrize('case', ['pending', 'late', 'failed', 'timely'])
def test_stopped_health_stays_provisional_until_send_settlement(case):
    async def run():
        peer = Peer()
        peer.gate.clear()
        task = asyncio.create_task(peer.core.stop(IDENTITY, proof=True))
        await peer.assigned.wait()
        peer.health(stop=True)
        assert peer.core._peers[1].stop_us is None
        if case == 'failed': peer.failure = Error(Code.FAILED)
        if case == 'late': peer.now += FRESH_NS+1
        if case != 'pending': peer.gate.set()
        result = await task
        assert result == (Ok(None) if case == 'timely' else
                          Error(Code.FAILED if case == 'failed' else Code.TIMEOUT))
        assert peer.core._peers[1].stop_us == (1000 if case == 'timely' else None)
        await peer.settle()
        assert peer.core._peers[1].stop_us == (1000 if case == 'timely' else None)
    asyncio.run(run())


def test_actual_late_ack_before_overdue_timer_callbacks():
    async def run():
        peer = Peer(real_clock=True)
        task = asyncio.create_task(peer.core.stop(IDENTITY))
        await peer.assigned.wait()
        receipt = time.monotonic_ns()
        time.sleep(.4)
        peer.ack(receipt)
        assert await task == Error(Code.TIMEOUT)
        await peer.settle()
    asyncio.run(run())


def test_expiry_read_between_recorded_grant_and_return_is_timeout():
    async def run():
        peer = Peer(real_clock=True)
        task = asyncio.create_task(peer.core.acquire(IDENTITY, 7, lease_ms=100))
        await peer.assigned.wait()
        peer.health()
        time.sleep(.4)
        assert peer.core.snapshot(IDENTITY) == Ok(('idle', None))
        assert await task == Error(Code.TIMEOUT)
        await peer.settle()
    asyncio.run(run())


async def _pending_drive(*, ack=True):
    from test_authority import Peer as DrivePeer
    peer = DrivePeer()
    granted = await peer.core.acquire(IDENTITY, 7, lease_ms=100)
    assert isinstance(granted, Ok)
    peer.gate = asyncio.Event()
    peer.respond = ack
    task = asyncio.create_task(peer.core.drive(IDENTITY, 7, granted.value.epoch, 10, 10, 100))
    while len(peer.sent) != 2:
        await asyncio.sleep(0)
    return peer, granted.value, task


async def _settle_drive(peer):
    peer.gate.set()
    for _ in range(30):
        if not peer.core._sends and not peer.core._stops:
            break
        await asyncio.sleep(0)
    assert not peer.core._sends and not peer.core._stops
    assert not [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]


@pytest.mark.parametrize('advance_ns', [99_999_999, 100_000_000, 100_000_001])
@pytest.mark.parametrize('snapshot', [False, True])
@pytest.mark.parametrize('settled_before_expiry', [False, True])
def test_drive_requires_unexpired_grant_at_return(advance_ns, snapshot, settled_before_expiry):
    async def run():
        peer, grant, task = await _pending_drive()
        if settled_before_expiry:
            peer.gate.set()
            await asyncio.sleep(0)
            assert peer.core._peers[1].active.sent == Ok(None)
        assert not task.done()
        peer.now += advance_ns
        expired = advance_ns >= 100_000_000
        if snapshot:
            assert peer.core.snapshot(IDENTITY) == Ok(('idle', None) if expired else ('manual', grant))
        peer.gate.set()
        assert await task == (Error(Code.TIMEOUT) if expired else Ok(None))
        assert peer.core.snapshot(IDENTITY) == Ok(('idle', None) if expired else ('manual', grant))
        await _settle_drive(peer)
    asyncio.run(run())


@pytest.mark.parametrize('case', ['pending', 'deadline', 'failure', 'nack', 'missing_ack'])
@pytest.mark.parametrize('snapshot', [False, True])
def test_drive_expiry_preserves_provider_and_terminal_errors(case, snapshot):
    async def run():
        peer, _, task = await _pending_drive(ack=case not in ('nack', 'missing_ack'))
        if case == 'nack':
            assert peer.core.receive(CommandResult(RequestMeta(IDENTITY, peer.seq), 3)) == Ok(None)
        peer.failure = case == 'failure'
        peer.now += FRESH_NS if case == 'deadline' else 100_000_000
        if snapshot:
            assert peer.core.snapshot(IDENTITY) == Ok(('idle', None))
        if case != 'pending': peer.gate.set()
        expected = Error(Code.FAILED if case in ('failure', 'nack') else Code.TIMEOUT)
        assert await task == expected
        if case == 'pending':
            operation = peer.core._peers[1].active
            assert len(peer.core._sends) == 1 and not operation.send.done()
            peer.core.invalidate(IDENTITY)
            assert operation.terminal == expected
        await _settle_drive(peer)
        assert peer.core.snapshot(IDENTITY) == Ok(('idle', None))
    asyncio.run(run())


@pytest.mark.parametrize('case', ['invalidate', 'retire', 'replace'])
@pytest.mark.parametrize('settled', [False, True])
def test_drive_rejects_revoked_or_replaced_peer(case, settled):
    async def run():
        peer, grant, task = await _pending_drive()
        if settled:
            peer.gate.set()
            await asyncio.sleep(0)
        assert not task.done()
        successor_grant = None
        if case == 'invalidate': peer.core.invalidate(IDENTITY)
        elif case == 'retire': peer.core.retire(IDENTITY)
        else:
            from test_authority import Peer as DrivePeer
            successor = DrivePeer()
            successor.core = peer.core
            successor.epoch = grant.epoch
            assert peer.core.bind(IDENTITY, successor, REVISION, successor.send,
                                  lambda: True, lambda: successor.raw, lease_ms=100) == Ok(None)
            result = await peer.core.acquire(IDENTITY, 8, lease_ms=100)
            assert isinstance(result, Ok)
            successor_grant = result.value
        peer.gate.set()
        assert await task == Error(Code.STALE)
        await _settle_drive(peer)
        if successor_grant is not None:
            assert peer.core.snapshot(IDENTITY) == Ok(('manual', successor_grant))
    asyncio.run(run())


@pytest.mark.parametrize('expired', [False, True])
def test_drive_captured_grant_cannot_clear_a_replacement(expired):
    async def run():
        peer, grant, task = await _pending_drive()
        current = peer.core._peers[1]
        replacement = replace(grant, owner_id=8, epoch=grant.epoch+1)
        current.grant = replacement
        current.expires += 100_000_000
        if expired: peer.now += 100_000_000
        peer.gate.set()
        assert await task == Error(Code.STALE)
        await _settle_drive(peer)
        assert peer.core.snapshot(IDENTITY) == Ok(('manual', replacement))
    asyncio.run(run())
