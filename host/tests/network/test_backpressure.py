"""Actual isolated primitives; runtime integration deliberately remains pending."""
import asyncio
from dataclasses import FrozenInstanceError, replace
import time

import pytest

from rrv2.protocol.types import Code, Error, Ok
from rrv2.transport.backpressure import (
    AdmissionRejected, Mailbox, Message, PriorityAdmission, Traffic,
)


def deadline(seconds=1):
    return time.monotonic_ns() + int(seconds * 1e9)


def msg(topic='state', payload=b'x', ident=1, traffic=Traffic.LATEST):
    return Message(topic, traffic, payload, ident)


def run(coro):
    return asyncio.run(coro)


@pytest.mark.parametrize('args', [(0, 10), (True, 10), (1025, 10), (2, 0), (2, True), (2, 16777217)])
def test_invalid_budget_rejected(args):
    with pytest.raises(ValueError):
        Mailbox(*args)
    with pytest.raises(ValueError):
        PriorityAdmission(*args)


@pytest.mark.parametrize('topic,traffic', [('config', Traffic.LATEST), ('ack', Traffic.SAMPLE),
                                         ('registry', Traffic.BEST_EFFORT)])
def test_no_unapproved_loss_class(topic, traffic):
    with pytest.raises(ValueError):
        Message(topic, traffic, b'data')


def test_mutable_payload_and_acquisition_coercion_rejected():
    with pytest.raises(ValueError):
        msg(payload=bytearray(b'x'))
    with pytest.raises(ValueError):
        msg(ident=True)
    original = msg()
    with pytest.raises(FrozenInstanceError):
        original.payload = b'changed'


def test_atomic_coalescing_rejection_preserves_original_and_age():
    clock = [100]
    first = msg(payload=b'original', ident=41)
    box = Mailbox(2, first.charge, clock=lambda: clock[0])
    assert box.offer(first).accepted
    clock[0] = 150
    rejected = box.offer(msg(payload=b'x' * 1000, ident=42))
    assert not rejected.accepted and rejected.reason == Code.FULL
    assert box.snapshot().oldest_age_ns == 50
    assert box.snapshot().queued == 1
    assert box.snapshot().recent_loss[-1].acquisition_id == 42
    async def scenario():
        item = (await box.receive(deadline())).value
        assert item.message is first
        assert box.snapshot().retained_bytes == first.charge
        box.complete(item)
    run(scenario())


def test_latest_coalesces_with_new_time_but_never_active_bytes():
    async def scenario():
        clock = [0]
        box = Mailbox(2, 2048, clock=lambda: clock[0])
        first = msg(payload=b'partially-written', ident=1)
        box.offer(first)
        active = (await box.receive(deadline())).value
        clock[0] = 10
        box.offer(msg(ident=2))
        clock[0] = 20
        admitted = box.offer(msg(payload=b'latest', ident=3))
        assert admitted.accepted and admitted.replaced == 1
        assert active.message.payload == b'partially-written'
        snap = box.snapshot()
        assert (snap.queued, snap.active, snap.oldest_age_ns, snap.dropped) == (1, 1, 20, 1)
        assert snap.recent_loss[0].acquisition_id == 2
        assert box.complete(replace(active)) == Error(Code.STALE)
        assert box.complete(active) == Ok(None)
        assert box.complete(active) == Error(Code.STALE)
        latest = (await box.receive(deadline())).value
        assert latest.message.acquisition_id == 3 and latest.message.payload == b'latest'
        assert latest.enqueued_ns == 20
        box.complete(latest)
    run(scenario())


def test_samples_drop_only_same_stream_and_preserve_visible_ids():
    async def scenario():
        box = Mailbox(2, 2048)
        a = msg('tof:0', b'A1', 1, Traffic.SAMPLE)
        b = msg('tof:1', b'B7', 7, Traffic.SAMPLE)
        box.offer(a); box.offer(b)
        assert not box.offer(msg('imu', b'I9', 9, Traffic.SAMPLE)).accepted
        assert box.offer(msg('tof:0', b'A2', 2, Traffic.SAMPLE)).dropped == 1
        first = (await box.receive(deadline())).value
        assert first.message is b
        box.complete(first)
        second = (await box.receive(deadline())).value
        assert second.message.payload == b'A2' and second.message.acquisition_id == 2
        assert [(x.topic, x.acquisition_id) for x in box.snapshot().recent_loss] == [('imu', 9), ('tof:0', 1)]
        box.complete(second)
    run(scenario())


def test_control_reserved_items_bytes_priority_and_full_rejection():
    async def scenario():
        sample = msg('imu', b'i', 1, Traffic.SAMPLE)
        stop = msg('stop', b'canonical-stop', None, Traffic.CONTROL)
        second = msg('tof:0', b't', 2, Traffic.SAMPLE)
        box = Mailbox(3, sample.charge + second.charge + stop.charge,
                      control_items=1, control_bytes=stop.charge)
        assert box.offer(sample).accepted
        assert box.offer(second).accepted
        assert not box.offer(msg('log', b'l', 3, Traffic.BEST_EFFORT)).accepted
        assert box.offer(stop).accepted
        assert not box.offer(stop).accepted
        selected = (await box.receive(deadline())).value
        assert selected.message is stop
        assert box.snapshot().active == 1
        box.complete(selected)
        # Priority did not rewrite/drop the complete existing ordinary records.
        first = (await box.receive(deadline())).value
        assert first.message is sample
        box.complete(first)
    run(scenario())


def test_byte_bound_includes_record_overhead_and_inflight():
    async def scenario():
        value = msg('log', b'a', 1, Traffic.BEST_EFFORT)
        box = Mailbox(8, value.charge)
        assert value.charge > len(value.payload)
        assert box.offer(value).accepted
        item = (await box.receive(deadline())).value
        assert not box.offer(value).accepted  # empty pending list is not free capacity
        assert box.snapshot().retained_bytes == value.charge
        box.complete(item)
        assert box.offer(value).accepted
    run(scenario())


def test_loss_history_is_bounded_and_close_keeps_active_charged():
    async def scenario():
        box = Mailbox(2, 2048)
        box.offer(msg())
        active = (await box.receive(deadline())).value
        for i in range(2, 102):
            assert box.offer(msg(ident=i)).accepted
        assert len(box.snapshot().recent_loss) == 16
        assert box.snapshot().dropped == 99
        box.close(); box.close()
        snap = box.snapshot()
        assert snap.dropped == 100 and snap.queued == 0 and snap.active == 1
        assert not box.offer(msg()).accepted
        assert box.complete(active) == Ok(None)
        assert (await box.receive(deadline())) == Error(Code.CLOSED)
        assert box.snapshot().retained_bytes == 0
    run(scenario())


def test_receive_waiter_cancel_deadline_and_close():
    async def scenario():
        box = Mailbox(2, 2048)
        waiter = asyncio.create_task(box.receive(deadline()))
        await asyncio.sleep(0)
        assert await box.receive(deadline()) == Error(Code.BUSY)
        waiter.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiter
        assert await box.receive(time.monotonic_ns()) == Error(Code.TIMEOUT)
        assert await box.receive(deadline(.001)) == Error(Code.TIMEOUT)
        waiter = asyncio.create_task(box.receive(deadline()))
        await asyncio.sleep(0)
        box.close()
        assert await waiter == Error(Code.CLOSED)
    run(scenario())


def test_slow_subscription_is_independent_and_active_sample_not_evicted():
    async def scenario():
        slow, fast = Mailbox(2, 2048), Mailbox(2, 2048)
        paused, release = asyncio.Event(), asyncio.Event()
        seen = []
        async def consume_slow():
            q = (await slow.receive(deadline())).value
            paused.set()
            await release.wait()
            seen.append(q.message.acquisition_id)
            slow.complete(q)
        slow.offer(msg('imu', b'1', 1, Traffic.SAMPLE))
        consumer = asyncio.create_task(consume_slow())
        await paused.wait()
        for i in range(2, 52):
            value = msg('imu', str(i).encode(), i, Traffic.SAMPLE)
            slow.offer(value)
            fast.offer(value)
            q = (await fast.receive(deadline())).value
            assert q.message.acquisition_id == i
            fast.complete(q)
        assert slow.snapshot().dropped == 49 and fast.snapshot().dropped == 0
        release.set(); await consumer
        q = (await slow.receive(deadline())).value
        assert seen == [1] and q.message.acquisition_id == 51
        slow.complete(q)
    run(scenario())


def test_priority_gate_preserves_active_and_orders_before_ordinary():
    async def scenario():
        gate = PriorityAdmission(max_items=4)
        order = []
        async def send(name, priority=False):
            async with gate.enter(priority=priority, deadline_ns=deadline()):
                # Actual reservation/handoff stand-ins occur only after admission.
                order.append(name)
        async with gate.enter(deadline_ns=deadline()):
            a = asyncio.create_task(send('a'))
            b = asyncio.create_task(send('b'))
            await asyncio.sleep(0)
            with pytest.raises(AdmissionRejected) as full:
                await send('ordinary-overflow')
            # Same-task recursion is BUSY; a distinct pending ordinary hits FULL.
            assert full.value.code == Code.BUSY
            overflow = asyncio.create_task(send('ordinary-overflow'))
            with pytest.raises(AdmissionRejected) as full:
                await overflow
            assert full.value.code == Code.FULL
            stop = asyncio.create_task(send('STOP', True))
            await asyncio.sleep(0)
            assert gate.retained[0] == 4 and not order
        await asyncio.gather(a, b, stop)
        assert order == ['STOP', 'a', 'b'] and gate.retained == (0, 0)
    run(scenario())


def test_gate_cancel_waiting_and_just_granted_does_not_reserve_or_leak():
    async def scenario():
        gate = PriorityAdmission()
        calls = []
        async def operation(name):
            async with gate.enter(deadline_ns=deadline()): calls.append(name)
        async with gate.enter(deadline_ns=deadline()):
            cancelled = asyncio.create_task(operation('cancelled'))
            survivor = asyncio.create_task(operation('survivor'))
            await asyncio.sleep(0)
            cancelled.cancel()
            with pytest.raises(asyncio.CancelledError): await cancelled
        # The survivor has been granted but has not resumed to enter its body.
        survivor.cancel()
        with pytest.raises(asyncio.CancelledError): await survivor
        await operation('next')
        assert calls == ['next'] and gate.retained == (0, 0)
    run(scenario())


def test_gate_wait_deadline_does_not_cancel_active_transport():
    async def scenario():
        gate = PriorityAdmission()
        active = asyncio.Event(); release = asyncio.Event()
        async def slow():
            async with gate.enter(deadline_ns=deadline(.01)):
                active.set()
                await release.wait()
        task = asyncio.create_task(slow()); await active.wait()
        with pytest.raises(AdmissionRejected) as timeout:
            async with gate.enter(deadline_ns=deadline(.002)): pytest.fail('entered')
        assert timeout.value.code == Code.TIMEOUT
        await asyncio.sleep(.015)
        assert not task.done() and gate.retained[0] == 1
        release.set(); await task
        assert gate.retained == (0, 0)
        with pytest.raises(TimeoutError):
            async with gate.enter(deadline_ns=deadline()): raise TimeoutError('transport budget')
        assert gate.retained == (0, 0)
    run(scenario())


def test_gate_close_retains_active_uncooperative_task_and_rejects_waiters():
    async def scenario():
        gate = PriorityAdmission()
        entered, release, cancelled = asyncio.Event(), asyncio.Event(), asyncio.Event()
        async def active():
            async with gate.enter(deadline_ns=deadline()):
                entered.set()
                try: await release.wait()
                except asyncio.CancelledError:
                    cancelled.set(); await release.wait()
        async def queued():
            async with gate.enter(priority=True, deadline_ns=deadline()): pytest.fail('closed entry')
        owner = asyncio.create_task(active()); await entered.wait()
        waiter = asyncio.create_task(queued()); await asyncio.sleep(0)
        gate.close(); gate.close(); owner.cancel(); await cancelled.wait()
        with pytest.raises(AdmissionRejected) as closed: await waiter
        assert closed.value.code == Code.CLOSED
        assert gate.retained[0] == 1
        with pytest.raises(AdmissionRejected) as closed:
            async with gate.enter(deadline_ns=deadline()): pytest.fail('closed entry')
        assert closed.value.code == Code.CLOSED
        release.set(); await owner
        assert gate.retained == (0, 0)
    run(scenario())


def test_gate_byte_reserve_and_independent_peer_progress():
    async def scenario():
        slow = PriorityAdmission(max_items=8, max_bytes=1536)
        fast = PriorityAdmission()
        entered, release = asyncio.Event(), asyncio.Event()
        async def blocked():
            async with slow.enter(payload_bytes=512, deadline_ns=deadline()):
                entered.set(); await release.wait()
        async def extra():
            async with slow.enter(deadline_ns=deadline()): pytest.fail('ordinary bytes exceeded')
        task = asyncio.create_task(blocked()); await entered.wait()
        with pytest.raises(AdmissionRejected) as full: await extra()
        assert full.value.code == Code.FULL
        for _ in range(20):
            async with fast.enter(deadline_ns=deadline()): await asyncio.sleep(0)
        assert not task.done() and slow.retained == (1, 1024)
        release.set(); await task
    run(scenario())


def test_oversize_sample_cannot_destroy_queued_samples():
    async def scenario():
        one = msg('imu', b'one', 1, Traffic.SAMPLE)
        two = msg('imu', b'two', 2, Traffic.SAMPLE)
        box = Mailbox(2, one.charge + two.charge)
        box.offer(one); box.offer(two)
        assert not box.offer(msg('imu', b'x' * 4096, 3, Traffic.SAMPLE)).accepted
        for expected in (one, two):
            item = (await box.receive(deadline())).value
            assert item.message is expected
            box.complete(item)
        assert box.snapshot().dropped == 1
    run(scenario())


def test_best_effort_rejects_newest_and_control_cannot_evict_it():
    async def scenario():
        box = Mailbox(1, 1024)
        log = msg('log', b'original', 1, Traffic.BEST_EFFORT)
        assert box.offer(log).accepted
        assert not box.offer(msg('log', b'new', 2, Traffic.BEST_EFFORT)).accepted
        assert not box.offer(msg('stop', b'STOP', None, Traffic.CONTROL)).accepted
        item = (await box.receive(deadline())).value
        assert item.message is log
        box.complete(item)
    run(scenario())


def test_continuous_latest_producer_cannot_starve_other_queued_topic():
    async def scenario():
        box = Mailbox(3, 4096)
        box.offer(msg())
        box.offer(msg('log', b'replay', 77, Traffic.BEST_EFFORT))
        for i in range(2, 100): box.offer(msg(ident=i))
        item = (await box.receive(deadline())).value
        assert item.message.topic == 'log'
        box.complete(item)
        item = (await box.receive(deadline())).value
        assert item.message.acquisition_id == 99
        box.complete(item)
    run(scenario())


def test_gate_cancelled_priority_waiter_does_not_hold_reserve():
    async def scenario():
        gate = PriorityAdmission(max_items=2)
        async def priority():
            async with gate.enter(priority=True, deadline_ns=deadline()): return 'entered'
        async with gate.enter(deadline_ns=deadline()):
            first = asyncio.create_task(priority()); await asyncio.sleep(0)
            second = asyncio.create_task(priority())
            with pytest.raises(AdmissionRejected) as full: await second
            assert full.value.code == Code.FULL
            first.cancel()
            with pytest.raises(asyncio.CancelledError): await first
            replacement = asyncio.create_task(priority()); await asyncio.sleep(0)
            assert gate.retained[0] == 2
        assert await replacement == 'entered'
        assert gate.retained == (0, 0)
    run(scenario())


@pytest.mark.parametrize('count', [4, 8, 16])
def test_configured_number_of_independent_primitive_consumers(count):
    # This is primitive scheduling evidence, not registry/caller capacity proof.
    async def scenario():
        boxes = [Mailbox(2, 2048) for _ in range(count)]
        paused, release = asyncio.Event(), asyncio.Event()
        async def slow():
            active = (await boxes[0].receive(deadline())).value
            paused.set()
            await release.wait()
            boxes[0].complete(active)
        boxes[0].offer(msg('imu', b'first', 1, Traffic.SAMPLE))
        task = asyncio.create_task(slow()); await paused.wait()
        for sample_id in range(2, 22):
            for box in boxes:
                assert box.offer(msg('imu', b'complete-frame', sample_id, Traffic.SAMPLE)).accepted
            async def drain(box):
                item = (await box.receive(deadline())).value
                assert item.message.acquisition_id == sample_id
                box.complete(item)
            await asyncio.gather(*(drain(box) for box in boxes[1:]))
        assert not task.done()
        assert all(box.snapshot().completed == 20 and box.snapshot().dropped == 0 for box in boxes[1:])
        assert boxes[0].snapshot().dropped == 19
        release.set(); await task
        for box in boxes: box.close()
        assert all(box.snapshot().retained_bytes == 0 for box in boxes)
    run(scenario())
