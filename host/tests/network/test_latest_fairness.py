import asyncio
import time

import pytest

from rrv2.protocol.types import Code, Ok
from rrv2.transport.backpressure import Mailbox, Message, Traffic


def latest(topic, ident, payload=b'x'):
    return Message(topic, Traffic.LATEST, payload, ident)


async def take(box):
    result = await box.receive(time.monotonic_ns() + 1_000_000_000)
    assert type(result) is Ok
    return result.value


def test_sustained_replacement_gives_each_pending_stream_a_turn():
    async def scenario():
        box = Mailbox(3, 4096)
        topics = ('tof:0', 'tof:1', 'tof:2')
        for topic in topics:
            assert box.offer(latest(topic, 1)).accepted
        delivered = []
        for ident in range(2, 14):
            assert box.offer(latest('tof:1', ident), received_ns=ident).accepted
            item = await take(box)
            delivered.append(item.message.topic)
            if item.message.topic == 'tof:1':
                assert item.message.acquisition_id == ident
                assert item.enqueued_ns == ident
            assert box.complete(item) == Ok(None)
            assert box.offer(latest(item.message.topic, ident)).accepted
        assert delivered == list(topics) * 4
    asyncio.run(scenario())


@pytest.mark.parametrize('cost', [500, 900])
def test_replacement_keeps_position_new_time_exact_charge_and_control_reserve(cost):
    async def scenario():
        box = Mailbox(4, 2600, control_items=1, control_bytes=500, clock=lambda: 100)
        first, second, third = (latest(topic, 1) for topic in ('tof:0', 'tof:1', 'tof:2'))
        for value, charge in ((first, 600), (second, 600), (third, 600)):
            assert box.offer(value, charged_bytes=charge, received_ns=10).accepted
        replacement = latest('tof:0', 2, b'new')
        result = box.offer(replacement, charged_bytes=cost, received_ns=90)
        assert result.accepted and result.replaced == 1 and result.dropped == 0
        snap = box.snapshot()
        assert snap.retained_bytes == cost + 1200
        assert (snap.accepted, snap.replaced, snap.dropped, snap.rejected) == (4, 1, 1, 0)
        assert [(loss.topic, loss.acquisition_id, loss.reason) for loss in snap.recent_loss] == [('tof:0', 1, 'coalesced')]
        too_large = box.offer(latest('tof:1', 3), charged_bytes=1501-cost)
        assert too_large.reason == Code.FULL and not too_large.accepted
        assert not box.offer(latest('health', 1)).accepted
        stop = Message('stop', Traffic.CONTROL, b'stop')
        assert box.offer(stop, charged_bytes=500).accepted
        active = await take(box)
        assert active.message is stop
        assert box.complete(active) == Ok(None)
        for expected in (replacement, second, third):
            item = await take(box)
            assert item.message is expected
            if expected is replacement:
                assert (item.enqueued_ns, item.cost) == (90, cost)
            assert box.complete(item) == Ok(None)
        assert box.snapshot().retained_bytes == 0
    asyncio.run(scenario())


def test_oversized_replacement_preserves_original_pending_order():
    async def scenario():
        box = Mailbox(3, 1800)
        originals = [latest(topic, 1) for topic in ('tof:0', 'tof:1', 'tof:2')]
        for value in originals:
            assert box.offer(value, charged_bytes=600, received_ns=10).accepted
        result = box.offer(latest('tof:1', 2), charged_bytes=601, received_ns=20)
        assert not result.accepted and result.reason == Code.FULL
        assert box.snapshot().retained_bytes == 1800
        assert box.snapshot().replaced == 0
        for expected in originals:
            item = await take(box)
            assert item.message is expected and item.enqueued_ns == 10
            assert box.complete(item) == Ok(None)
    asyncio.run(scenario())
