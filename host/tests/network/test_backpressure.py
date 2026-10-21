"""Bounded primitives and real runtime writer/subscription integration."""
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
        assert item.message.acquisition_id == 99
        box.complete(item)
        item = (await box.receive(deadline())).value
        assert item.message.topic == 'log'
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


# Real runtime callers below; kernel tests above are not fleet capacity evidence.
from test_host_liveness import legacy, finish, Peer, Writer, until, STATE
import fleet_protocol as wire
from rrv2.runtime.server import FleetServer, DEMO_TOKEN
from rrv2.transport.consumers import ConsumerQueues
from rrv2.storage.codec import encode, decode
from rrv2.mapping.values import Observation, STATE_BYTES


class DeliverySchedule:
    """Pause cooperative delivery only; socket/control tasks still run normally."""
    class Handle:
        def __init__(self, callback, args):
            self.callback, self.args, self.cancelled = callback, args, False
        def cancel(self): self.cancelled = True
    def __init__(self): self.pending = []
    def __call__(self, callback, *args):
        handle = self.Handle(callback, args)
        self.pending.append(handle)
        return handle
    async def flush(self, consumer=None):
        while True:
            selected = next((h for h in self.pending if consumer is None or h.args[0][-1] == consumer), None)
            if selected is None: break
            self.pending.remove(selected)
            if not selected.cancelled:
                selected.callback(*selected.args)
                for _ in range(8): await asyncio.sleep(0)


def pause_consumers(server, **kwargs):
    schedule = DeliverySchedule()
    server.transport.consumers = ConsumerQueues(server.transport._consumer_current,
        max_connections=server.registry.max_robots, schedule=schedule, **kwargs)
    return schedule


def pause_mapper(server):
    submitted, published = [], []
    slots = server._mapper_slots
    slots.grants.maximum = 0
    create = slots.create
    def observe_create(factory, options, callback):
        def receive(raw):
            value = decode(raw, STATE_BYTES, 32768)
            if 'submap' in value:
                published.append(value)
            callback(raw)
        worker = create(factory, options, receive)
        submit = worker.submit
        def observe_submit(raw):
            result = submit(raw)
            submitted.append((decode(raw), result))
            return result
        worker.submit = observe_submit
        return worker
    slots.create = observe_create
    return submitted, published


@pytest.mark.parametrize('capacity', [4,8,16])
def test_actual_fleet_admits_capacity_rejects_extra_and_each_robot_progresses(tmp_path, capacity):
    async def scenario():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path, max_robots=capacity)
        peers = []
        extra_task = None
        try:
            for robot in range(1,capacity+1): peers.append(await legacy(server,robot))
            assert sum(s.connected for s in server.sessions.values()) == capacity
            reader, writer = asyncio.StreamReader(), Writer()
            extra_task = asyncio.create_task(server._accept(reader,writer))
            reader.feed_data(Peer(robot_id=capacity+1).hello(DEMO_TOKEN.encode()).encode())
            await extra_task
            assert writer.closed and not writer.frames
            assert sum(s.connected for s in server.sessions.values()) == capacity
            # One bounded stalled writer doesn't own other robots' admission.
            peers[0][1].gate = asyncio.Event()
            blocked = asyncio.create_task(server._send(peers[0][3],wire.SENSORS,1))
            await until(lambda:len(peers[0][1].frames)==2)
            for index,(r,w,t,s) in enumerate(peers):
                r.feed_data(Peer(robot_id=index+1).frame(wire.STATE,3,STATE).encode())
            await until(lambda:all(s.state for r,w,t,s in peers))
            await asyncio.gather(*(server._send(s,wire.STOP) for r,w,t,s in peers[1:]))
            assert not blocked.done() and all(w.frames[-1].payload[0]==wire.STOP for r,w,t,s in peers[1:])
            peers[0][1].gate.set(); await blocked
        finally:
            if peers and peers[0][1].gate: peers[0][1].gate.set()
            await finish(server,*peers)
    run(scenario())


def test_runtime_stop_overtakes_only_unreserved_work_and_reserves_ack_budget(tmp_path):
    async def scenario():
        server = FleetServer(DEMO_TOKEN,capture_dir=tmp_path)
        peer = await legacy(server); r,w,t,s = peer
        jobs=[]
        try:
            w.gate=asyncio.Event()
            jobs.append(asyncio.create_task(server._send(s,wire.SENSORS,1)))
            await until(lambda:len(w.frames)==2)
            original=w.frames[-1].encode()
            jobs.extend(asyncio.create_task(server._send(s,wire.SENSORS,1)) for _ in range(6))
            await until(lambda:server.transport._slots[id(s)].contenders==7)
            before=(s.tx_seq,dict(s.pending),len(w.frames))
            with pytest.raises(ConnectionError,match='admission full'):
                await server._send(s,wire.SENSORS,1)
            assert before==(s.tx_seq,dict(s.pending),len(w.frames))
            jobs.append(asyncio.create_task(server._send(s,wire.STOP)))
            await until(lambda:server.transport._slots[id(s)].contenders==8)
            assert len(w.frames)==2 and w.frames[-1].encode()==original
            w.gate.set()
            outcomes=await asyncio.gather(*jobs,return_exceptions=True)
            assert w.frames[2].payload[0]==wire.STOP
            # Seven ordinary correlations total cannot consume STOP's eighth.
            assert len(s.pending)==7 and sum(isinstance(x,ConnectionError) for x in outcomes)==1
            prior=dict(s.pending); await server._send(s,wire.STOP)
            assert len(s.pending)==8 and all(s.pending[k]==v for k,v in prior.items())
            before=(s.tx_seq,dict(s.pending),len(w.frames))
            with pytest.raises(ConnectionError,match='acknowledgment backlog'): await server._send(s,wire.STOP)
            assert before==(s.tx_seq,dict(s.pending),len(w.frames)) and s.connected and not w.closed
            assert [frame.seq for frame in w.frames]==list(range(1,len(w.frames)+1))
            # Normal correlation completion releases capacity without eviction.
            first=next(iter(prior));r.feed_data(Peer().ack(3,first).encode())
            await until(lambda:first not in s.pending)
            await server._send(s,wire.STOP)
            assert len(s.pending)==8
        finally:
            if w.gate:w.gate.set()
            await asyncio.gather(*jobs,return_exceptions=True)
            await finish(server,peer)
    run(scenario())


def test_runtime_subscriber_queues_coalesce_per_consumer_and_cancel_without_cross_loss(tmp_path):
    async def scenario():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path)
        schedule=pause_consumers(server,max_items=2)
        peer=await legacy(server);r,w,t,s=peer
        one=[];two=[]
        cancel=server._services.subscribe('one',('tof','state'),one.append)
        server._services.subscribe('two',('tof','state'),two.append)
        try:
            receipt=time.monotonic_ns()-1_000_000
            for i in range(4):
                server._publish_optional(s,'tof',{'sensor':i%3,'acquisition_id':i},received_ns=receipt+i)
            snap=server.transport.consumers.snapshot(s)
            assert snap.contexts==2 and snap.queued==4 and snap.active==0
            assert snap.dropped==4 and snap.oldest_age_ns>=1_000_000
            assert 4*2048<snap.retained_bytes<4*(2048+1024)
            assert not one and not two
            await schedule.flush(2)
            assert [e.data['acquisition_id'] for e in two]==[2,3] and not one
            cancel();await schedule.flush()
            assert not one and server.transport.consumers.snapshot(s).contexts==0
            assert server.transport.consumers.snapshot(s).failed==2
            # Continuous subscription churn leaves no retained empty contexts.
            for i in range(30):
                stop=server._services.subscribe('churn',('state',),lambda e:None)
                server._publish_optional(s,'state',{'i':i},received_ns=receipt)
                await schedule.flush();stop()
            assert server.transport.consumers.snapshot(s).contexts==0 and s.connected
        finally:await finish(server,peer)
    run(scenario())


def test_actual_deferred_mapping_keeps_safety_inline_and_original_pose(tmp_path):
    async def scenario():
        from rrv2.simulation.robot import SimRobot
        from rrv2.config import Profile
        server=FleetServer(DEMO_TOKEN,profiles={wire.robot_key(1):Profile(calibrated=True)},capture_dir=tmp_path)
        peers=[]
        try:
            assert type(await server.recorder.astart()) is Ok
            submitted,published=pause_mapper(server)
            a=await legacy(server,caps=wire.ENCODERS|wire.TOF_SENSOR);peers.append(a)
            b=await legacy(server,2);peers.append(b);r,w,t,s=a
            sim=SimRobot(1,Profile(),DEMO_TOKEN);sim.uptime=lambda:100
            assert server._bind_mapping(s)==Ok(None)
            assert type(s.mapping.observe_legacy_pose(50,s.odom.pose,1)) is Ok
            s.odom.pose.x_m=.1
            assert type(s.mapping.observe_legacy_pose(150,s.odom.pose,2)) is Ok
            s.odom.previous=(0,0,150)
            packet=wire.Packet(wire.TOF,1,s.session_id,3,100,bytes([0])+sim._tof())
            data=await server._receive_tof(s,packet,1)
            server._record_received(s,packet,data)
            assert s.tofs[0]==data and s.last_tof_at==1 and s.map is None
            body,result=submitted[-1]
            observation=Observation.read(body['observation'])
            assert result==Ok(None) and observation.pose==pytest.approx((.05,0,0))
            assert observation.id.robot==1 and observation.id.boot is None
            assert observation.id.stream=='tof:0' and len(observation.id.legacy_source)==32
            assert observation.serialized_ms==100 and observation.received_ns==10**9
            assert observation.acquired_us is None and observation.origin_session is None
            assert observation.payload==encode(data)
            assert not published and s.mapping.revision()==Error(Code.NOT_READY)
            assert server._mapper_slots.workers[0].inventory['entries']==3
            b[0].feed_data(Peer(robot_id=2).frame(wire.STATE,3,STATE).encode())
            await until(lambda:bool(b[3].state))
            await server._send(s,wire.STOP)
            r.feed_data(Peer().ack(3,s.tx_seq).encode())
            await until(lambda:not s.pending)
            r.feed_data(replace(Peer().frame(wire.STATE,4,STATE),uptime_ms=200).encode())
            await until(lambda:bool(s.state))
            assert s.last_state_at>0 and s.map is None and not published
            s.odom.pose.x_m=10;s.odom.pose.y_m=10;s.odom.pose.heading_rad=1
            assert type(s.mapping.observe_legacy_pose(250,s.odom.pose,2*10**9)) is Ok
            data['dist'][0][0]=9999
            assert Observation.read(body['observation'])==observation
            assert decode(observation.payload)['dist'][0][0]!=9999 and s.tofs[0]['dist'][0][0]!=9999
            server._mapper_slots.grants.maximum=1
            await until(lambda:type(s.mapping.revision()) is Ok)
            assert s.map.frames==1 and s.last_tof_at==1 and s.connected and b[3].connected
            assert s.map.rays>0 and len(published)==1
            assert type(await server.recorder.flush()) is Ok
            from rrv2.storage.store import HistoryReader
            with HistoryReader(server.recorder.path) as history:
                stored=[value for _,value in history.events() if value['kind']=='observation'
                        and value['observation']['kind']=='tof']
            assert len(stored)==1 and Observation.read(stored[0]['observation'])==observation
            assert stored[0]['delivery']==dict(session=s.session_id,
                generation=server.transport.connection_generation(s).value,arrival_ns=10**9,historical=False)
        finally:await finish(server,*peers)
        assert server.close_result.settled
        assert all(worker.process.exitcode is not None and worker.task.done()
                   for worker in server._mapper_slots.workers)
    run(scenario())


def test_delayed_policy_forwards_original_receipt_to_runtime_subscription(tmp_path):
    async def scenario():
        from rrv2.protocol.session import SessionPolicy
        class Delayed(SessionPolicy):
            async def received(self,context,packet):
                if packet.kind==wire.STATE:
                    entered.set();await release.wait()
                return super().received(context,packet)
        entered,release=asyncio.Event(),asyncio.Event()
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path)
        from rrv2.transport import ConnectionServer
        server.transport=ConnectionServer(server.token,server.registry,server.transport.hooks,policy_factory=Delayed)
        schedule=pause_consumers(server)
        peer=await legacy(server);r,w,t,s=peer;seen=[]
        server._services.subscribe('receipt',('state',),seen.append)
        try:
            before=time.monotonic_ns()
            r.feed_data(Peer().frame(wire.STATE,3,STATE).encode())
            await entered.wait();arrival_upper=time.monotonic_ns()
            await asyncio.sleep(.03);release.set()
            await until(lambda:bool(s.state))
            assert not seen
            await schedule.flush()
            assert len(seen)==1 and before<=seen[0].received_ns<=arrival_upper
            assert abs(int(s.last_state_at*1e9)-seen[0].received_ns)<=256
            assert server.transport.consumers.snapshot(s).contexts==0
        finally:release.set();await finish(server,peer)
    run(scenario())


@pytest.mark.parametrize('active', [False,True])
def test_retirement_releases_queued_guards_with_charge_and_pins_active(tmp_path,active):
    async def scenario():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path)
        schedule=pause_consumers(server)
        peer=await legacy(server);r,w,t,s=peer
        seen=[];original_cancel=server._services.subscribe('accounting',('tof',),seen.append)
        queues=server.transport.consumers
        try:
            for i in range(2):server._publish_optional(s,'tof',{'i':i},received_ns=time.monotonic_ns())
            context=next(iter(queues._contexts.values()))
            assert len(context.callbacks)==2 and queues.snapshot(s).queued==2
            if not active:
                handle=schedule.pending.pop();handle.callback(*handle.args)
                # The task exists, but its initial suspension precedes receive.
                assert context.task is not None and queues.snapshot(s).active==0
                queues.retire(s)
                assert not context.callbacks and queues.snapshot(s).retained_bytes==0
                await queues.quiesce(s)
                assert not seen and queues.snapshot(s).contexts==0
            else:
                # Public synchronous listener retires its connection while active.
                def listener(event):
                    snap=queues.snapshot(s)
                    assert snap.active==1 and snap.queued==1
                    queues.retire(s)
                    after=queues.snapshot(s)
                    assert after.active==1 and after.queued==0 and after.retained_bytes>2048
                    assert len(context.callbacks)==1
                    seen.append(event)
                # Keep the production guard and replace only its listener collaborator.
                # Recreate subscription/queue so it captures this real listener.
                queues.retire(s);await queues.quiesce(s);original_cancel()
                cancel=server._services.subscribe('active',('tof',),listener)
                server._publish_optional(s,'tof',{'i':2},received_ns=time.monotonic_ns())
                server._publish_optional(s,'tof',{'i':3},received_ns=time.monotonic_ns())
                context=next(c for k,c in queues._contexts.items() if k[-1]==2)
                await schedule.flush(2)
                assert len(seen)==1 and queues.snapshot(s).contexts==0
                cancel()
        finally:await finish(server,peer)
    run(scenario())


def test_actual_health_coalescing_never_defers_critical_control(tmp_path):
    async def scenario():
        from test_host_liveness import controlled, V
        from rrv2.protocol.features import Event,Metric
        from rrv2.protocol.features import Disposition,Action
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path)
        peer,policy=await controlled(server)
        schedule=pause_consumers(server);r,w,t,s=peer
        calls=[];seen=[]
        async def control(event):calls.append(event);return Ok(None)
        server.control.receive_feature=control
        server._services.subscribe('health',('health',),seen.append)
        events=tuple(Event(V.identity,i,100+i,200+i,None,5,9,0,None,0,
            tuple(Metric(k,v) for k,v in ((11,2),(12,3),(13,200),(14,4),(15,1),(16,0)))) for i in (1,2))
        received=policy.received
        def batch(context,frame):
            if frame.kind==wire.LOG:return Disposition('active',tuple(Action('deliver',event=e) for e in events),False)
            return received(context,frame)
        policy.received=batch
        try:
            r.feed_data(V.frame(wire.LOG,8,b'health delivery').encode())
            await until(lambda:len(calls)==2)
            assert calls==list(events) and not seen
            snap=server.transport.consumers.snapshot(s)
            assert snap.queued==1 and snap.replaced==1 and snap.dropped==1
            await schedule.flush()
            assert len(seen)==1 and seen[0].data['event_id']==2 and seen[0].received_ns==202
            assert seen[0].data['identity']==dict(robot_id=1,boot_id=99,session_id=10)
            assert s.connected and not w.closed
        finally:await finish(server,peer)
    run(scenario())


def test_real_pending_optional_delivery_is_invalidated_by_reset(tmp_path):
    async def scenario():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path)
        schedule=pause_consumers(server);peer=await legacy(server);r,w,t,s=peer
        seen=[];server._services.subscribe('reset',('state','reset'),seen.append)
        try:
            server._publish_optional(s,'state',{'left_count':0},received_ns=1)
            assert server.transport.consumers.snapshot(s).queued==1 and not seen
            await server.reset_map(s.key)
            assert [e.topic for e in seen]==['reset']
            await schedule.flush()
            assert [e.topic for e in seen]==['reset']
            assert server.transport.consumers.snapshot(s).failed==1 and s.connected
        finally:await finish(server,peer)
    run(scenario())


def consumer_value(s, *, subscription=1, topic='state', received_ns=1, data=None):
    import json
    return ('service',json.dumps(dict(subscription=subscription,topic=topic,robot_key=s.key,
        received_ns=received_ns,data={} if data is None else data),sort_keys=True,
        separators=(',',':'),ensure_ascii=False,allow_nan=False).encode())


@pytest.mark.parametrize('case', ['mutable','subclass','oversize','empty','noncanonical','nan',
    'kind','topic','leading_zero','overflow_id','subscription','receipt','robot','bool_time'])
def test_actual_consumer_rejects_invalid_closed_envelope_without_hidden_work(tmp_path,case):
    async def scenario():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path);schedule=pause_consumers(server)
        peer=await legacy(server);r,w,t,s=peer;seen=[]
        topic,at,value='service:1:state',1,consumer_value(s)
        if case=='mutable':value=('service',bytearray(value[1]))
        elif case=='subclass':
            class Bytes(bytes):pass
            value=('service',Bytes(value[1]))
        elif case=='oversize':value=('service',b' '*65537)
        elif case=='empty':value=('service',b'')
        elif case=='noncanonical':value=('service',b' '+value[1])
        elif case=='nan':value=('mapping',b'NaN');topic='mapping:tof'
        elif case=='kind':value=('mapping',value[1])
        elif case=='topic':topic='service:1:config'
        elif case=='leading_zero':topic='service:01:state'
        elif case=='overflow_id':topic='service:18446744073709551616:state'
        elif case=='subscription':value=consumer_value(s,subscription=2)
        elif case=='receipt':at=2
        elif case=='robot':value=('service',value[1].replace(s.key.encode(),b'wrong'))
        elif case=='bool_time':at=True
        try:
            result=server.transport.submit_consumer(s,topic=topic,received_ns=at,value=value,
                deliver=lambda v:seen.append(v) or Ok(None))
            assert not result.accepted and result.reason==Code.INVALID
            assert server.transport.consumers.snapshot(s).contexts==0 and not schedule.pending
            assert not seen and s.connected and not w.closed
        finally:await finish(server,peer)
    run(scenario())


def test_actual_consumer_byte_rejection_keeps_previous_latest_and_exact_charge(tmp_path):
    async def scenario():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path)
        schedule=pause_consumers(server,max_bytes=3000);peer=await legacy(server);r,w,t,s=peer;seen=[]
        first=consumer_value(s,data={'text':'a'*400})
        try:
            submit=server.transport.submit_consumer
            assert submit(s,topic='service:1:state',received_ns=1,value=first,
                deliver=lambda v:seen.append(v) or Ok(None)).accepted
            original=server.transport.consumers.snapshot(s)
            assert original.retained_bytes==2048+len(first[1])
            large=consumer_value(s,data={'text':'b'*1100})
            rejected=submit(s,topic='service:1:state',received_ns=1,value=large,
                deliver=lambda v:pytest.fail('rejected callback'))
            snap=server.transport.consumers.snapshot(s)
            assert rejected.reason==Code.FULL and not rejected.accepted
            assert snap.queued==1 and snap.retained_bytes==original.retained_bytes and snap.replaced==0
            assert snap.rejected==1 and snap.dropped==1
            await schedule.flush();assert seen==[first]
            assert server.transport.consumers.snapshot(s).retained_bytes==0
        finally:await finish(server,peer)
    run(scenario())


def test_runtime_context_limit_rejects_one_subscriber_without_cross_consumer_loss(tmp_path):
    async def scenario():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path)
        schedule=pause_consumers(server,max_contexts=2);peer=await legacy(server);r,w,t,s=peer
        groups=[[],[],[]]
        for i,group in enumerate(groups):server._services.subscribe(str(i),('state',),group.append)
        try:
            server._publish_optional(s,'state',{'i':1},received_ns=1)
            snap=server.transport.consumers.snapshot(s)
            assert snap.contexts==2 and snap.queued==2 and snap.rejected==1 and server.consumer_dropped==1
            await schedule.flush()
            assert [len(g) for g in groups]==[1,1,0] and s.connected
            assert server.transport.consumers.snapshot(s).contexts==0
        finally:await finish(server,peer)
    run(scenario())


@pytest.mark.parametrize('fence',['replacement','retiring','writer','closed'])
def test_actual_consumer_pending_delivery_and_new_admission_are_fenced(tmp_path,fence):
    async def scenario():
        from rrv2.runtime.session import Session
        from rrv2.config import Profile
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path);schedule=pause_consumers(server)
        peer=await legacy(server);r,w,t,s=peer;seen=[]
        server._services.subscribe('fence',('state',),seen.append)
        try:
            server._publish_optional(s,'state',{'i':1},received_ns=1)
            assert server.transport.consumers.snapshot(s).queued==1
            if fence=='replacement':
                successor=Session(s.robot_id,s.session_id,Writer(),Profile(),3,'next','fake',1,0)
                server.registry.register(successor)
            elif fence=='retiring':s._transport_retiring=True
            elif fence=='writer':w.close()
            else:server.transport.consumers.close()
            result=server.transport.submit_consumer(s,topic='service:1:state',received_ns=1,
                value=consumer_value(s),deliver=lambda v:pytest.fail('late admission'))
            assert not result.accepted and result.reason in (Code.STALE,Code.CLOSED)
            await schedule.flush()
            assert not seen and server.transport.consumers.snapshot(s).retained_bytes==0
            if fence=='replacement':assert not successor.writer.closed
        finally:await finish(server,peer)
    run(scenario())


def test_eager_task_factory_never_delivers_before_runtime_guard_armed(tmp_path):
    async def scenario():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path);peer=await legacy(server);r,w,t,s=peer;seen=[]
        server._services.subscribe('eager',('state',),seen.append)
        loop=asyncio.get_running_loop();previous=loop.get_task_factory()
        try:
            loop.set_task_factory(asyncio.eager_task_factory)
            server._publish_optional(s,'state',{'i':1},received_ns=1)
            assert not seen and server.transport.consumers.snapshot(s).queued==1
            await until(lambda:len(seen)==1)
            assert seen[0].data['i']==1 and server.transport.consumers.snapshot(s).failed==0
        finally:loop.set_task_factory(previous);await finish(server,peer)
    run(scenario())


def test_runtime_subscription_preserves_cross_topic_fifo_after_coalescing(tmp_path):
    async def scenario():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path);schedule=pause_consumers(server)
        peer=await legacy(server);r,w,t,s=peer;seen=[]
        server._services.subscribe('fifo',('imu','state','map_revision'),seen.append)
        try:
            for i,topic in enumerate(('imu','state','map_revision','state')):
                server._publish_optional(s,topic,{'ordinal':i},received_ns=i)
            snap=server.transport.consumers.snapshot(s)
            assert snap.contexts==1 and snap.queued==3 and snap.replaced==1
            await schedule.flush()
            assert [(e.topic,e.data['ordinal'],e.received_ns) for e in seen]==[
                ('imu',0,0),('state',3,3),('map_revision',2,2)]
        finally:await finish(server,peer)
    run(scenario())


def test_actual_mapping_all_sensor_slots_share_original_fifo(tmp_path):
    async def scenario():
        from rrv2.simulation.robot import SimRobot
        from rrv2.config import Profile
        server=FleetServer(DEMO_TOKEN,profiles={wire.robot_key(1):Profile(calibrated=True)},capture_dir=tmp_path)
        peers=[]
        try:
            assert type(await server.recorder.astart()) is Ok
            submitted,published=pause_mapper(server)
            peer=await legacy(server,caps=wire.ENCODERS|wire.TOF_SENSOR);peers.append(peer);r,w,t,s=peer
            sim=SimRobot(1,Profile(),DEMO_TOKEN);sim.uptime=lambda:100
            assert server._bind_mapping(s)==Ok(None)
            assert type(s.mapping.observe_legacy_pose(50,s.odom.pose,1)) is Ok
            s.odom.pose.x_m=.1
            assert type(s.mapping.observe_legacy_pose(150,s.odom.pose,2)) is Ok
            s.odom.previous=(0,0,150)
            losses=server.consumer_dropped
            for index in range(7):
                slot=index%3
                packet=wire.Packet(wire.TOF,1,s.session_id,index+3,100,bytes([slot])+sim._tof())
                await server._receive_tof(s,packet,index+1)
            admitted=[Observation.read(body['observation']) for body,result in submitted if result==Ok(None)]
            rejected=[body for body,result in submitted if result==Error(Code.FULL)]
            assert len(admitted)==8 and len(rejected)==1 and server.consumer_dropped==losses+1
            frames=[value for value in admitted if value.kind=='tof']
            assert [(value.id.sequence,value.id.stream,value.received_ns) for value in frames]==[
                (i+3,f'tof:{i%3}',(i+1)*10**9) for i in range(6)]
            assert len({value.id.legacy_source for value in admitted})==1
            assert all(value.id.robot==1 and value.id.boot is None and value.acquired_us is None
                       and value.pose==pytest.approx((.05,0,0)) and value.serialized_ms==100 for value in frames)
            assert [decode(value.payload)['sensor'] for value in frames]==[0,1,2,0,1,2]
            worker=server._mapper_slots.workers[0]
            assert worker.inventory['entries']==8 and worker.inventory['bytes']<=131072
            assert worker.dropped==1 and not published and s.map is None
            assert set(s.tofs)=={0,1,2} and s.last_tof_at==7 and s.tof_at=={0:7,1:5,2:6}
            server._mapper_slots.grants.maximum=1
            await until(lambda:len(published)==6)
            assert [decode(value['summary'])['frames'] for value in published]==list(range(1,7))
            assert s.map.frames==6 and s.map.rays>0 and s.connected
            assert type(await server.recorder.flush()) is Ok
        finally:await finish(server,*peers)
        assert server.close_result.settled
        assert all(worker.process.exitcode is not None and worker.task.done()
                   for worker in server._mapper_slots.workers)
    run(scenario())
