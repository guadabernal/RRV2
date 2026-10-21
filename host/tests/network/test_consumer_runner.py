import asyncio
import json

import pytest

from rrv2.protocol.types import Ok
from rrv2.transport.consumers import ConsumerQueues


class Session:
    def __init__(self, key): self.key = key


class Delivery:
    def __init__(self, callback):
        self.callback = callback
        self.discards = []
        self.calls = 0
    def __call__(self, value):
        self.calls += 1
        return self.callback(value)
    def discard(self, reason): self.discards.append(reason)


def offer(queue, session, consumer, value, delivery, *, stream='tof'):
    body = json.dumps(dict(subscription=consumer, topic=stream.split(':')[0],
        robot_key=session.key, received_ns=1, data=value), sort_keys=True,
        separators=(',', ':')).encode()
    result = queue.submit(session, 1, f'service:{consumer}:{stream}', 1,
                          ('service', body), delivery)
    return result, len(body)+2048


@pytest.mark.parametrize('eager', [False, True])
def test_sixteen_ready_contexts_yield_to_control_and_rotate(eager):
    async def run():
        loop = asyncio.get_running_loop()
        if eager: loop.set_task_factory(asyncio.eager_task_factory)
        queue = ConsumerQueues(lambda s, g: True, max_connections=16)
        sessions = [Session(str(i)) for i in range(16)]
        turns, delivered = [], []
        running = True
        def control():
            turns.append(len(delivered))
            if running: loop.call_soon(control)
        loop.call_soon(control)
        for i, session in enumerate(sessions):
            for n in range(2):
                guard = Delivery(lambda payload, i=i, n=n: delivered.append((i,n)) or Ok(None))
                assert offer(queue, session, 1, {'n':n}, guard)[0].accepted
        assert not delivered
        for _ in range(50):
            if len(delivered) == 32: break
            await asyncio.sleep(0)
        running = False
        assert delivered == [(i,n) for n in range(2) for i in range(16)]
        assert all(b-a <= 1 for a,b in zip(turns, turns[1:]))
        assert all(queue.snapshot(s).retained_bytes == 0 for s in sessions)
        await queue.aclose()
    asyncio.run(run())


def test_fifo_latest_position_loss_rejection_and_active_charge():
    async def run():
        handles = []
        class Handle:
            def __init__(self, callback): self.callback = callback
            def cancel(self): self.callback = lambda: None
        def schedule(callback):
            handle = Handle(callback); handles.append(handle); return handle
        queue = ConsumerQueues(lambda s,g: True, max_items=3, max_bytes=10000, schedule=schedule)
        session = Session('one')
        seen, snapshots = [], []
        def deliver(value):
            snapshots.append(queue.snapshot(session))
            seen.append(json.loads(value[1])['data'])
            return Ok(None)
        first, old, third, new, refused = [Delivery(deliver) for _ in range(5)]
        _, first_bytes = offer(queue, session, 1, 1, first)
        offer(queue, session, 1, 2, old, stream='state')
        _, third_bytes = offer(queue, session, 1, 3, third)
        result, latest_bytes = offer(queue, session, 1, 4, new, stream='state')
        assert result.accepted and result.replaced == 1 and old.discards == ['coalesced']
        result, _ = offer(queue, session, 1, 'x'*20000, refused)
        assert not result.accepted and refused.discards == ['rejected']
        snap = queue.snapshot(session)
        assert snap.queued == 3 and snap.retained_bytes == first_bytes+third_bytes+latest_bytes
        assert (snap.accepted, snap.replaced, snap.dropped, snap.rejected) == (4,1,2,1)
        assert len(handles) == 1
        handles[0].callback()
        for _ in range(12): await asyncio.sleep(0)
        assert seen == [1,4,3]
        assert snapshots[0].active == 1 and snapshots[0].retained_bytes == snap.retained_bytes
        assert queue.snapshot(session).retained_bytes == 0
        assert not first.discards and not new.discards and not third.discards
        await queue.aclose()
    asyncio.run(run())


def test_reentrant_retirement_keeps_other_context_and_once_only_guards():
    async def run():
        queue = ConsumerQueues(lambda s,g: True)
        one, two = Session('one'), Session('two')
        seen = []
        def retire(value):
            assert queue.snapshot(one).active == 1
            queue.retire(one)
            assert queue.snapshot(one).active == 1 and queue.snapshot(one).queued == 0
            seen.append('one')
            return Ok(None)
        active = Delivery(retire)
        discarded = Delivery(lambda _: Ok(None))
        other = Delivery(lambda _: seen.append('two') or Ok(None))
        offer(queue, one, 1, 1, active)
        offer(queue, one, 1, 2, discarded)
        offer(queue, two, 1, 3, other)
        for _ in range(10): await asyncio.sleep(0)
        await queue.quiesce(one)
        assert seen == ['one','two']
        assert discarded.discards == ['retired'] and discarded.calls == 0
        assert active.calls == 1 and not active.discards
        assert queue.snapshot(one).contexts == queue.snapshot(two).contexts == 0
        await queue.aclose()
        assert not [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
    asyncio.run(run())


def test_shutdown_retires_pending_bootstrap_and_joins_runner():
    async def run():
        queue = ConsumerQueues(lambda s,g: True)
        session = Session('one')
        guard = Delivery(lambda _: Ok(None))
        offer(queue, session, 1, 1, guard)
        await queue.aclose()
        assert guard.calls == 0 and guard.discards == ['retired']
        assert queue.snapshot(session).retained_bytes == 0
        assert not [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
    asyncio.run(run())
