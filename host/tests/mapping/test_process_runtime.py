import asyncio
from dataclasses import replace
from pathlib import Path
import sys
import time

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_fleet import until
from rrv2.runtime.server import FleetServer
from rrv2.runtime.paths import DEMO_TOKEN
from rrv2.simulation.robot import SimRobot, demo_profiles
from rrv2.mapping.values import Delivery
from rrv2.protocol.types import Ok
from test_bounded_submaps import observation


def test_actual_two_robot_cpu_and_slow_disk_isolation_and_settlement(tmp_path):
    async def run():
        profiles = demo_profiles(2)
        server = FleetServer(DEMO_TOKEN, profiles, tmp_path, max_robots=2)
        server.recorder.options['fault'] = 'slow'
        create = server._mapper_slots.create
        children = []
        def worker(factory, options, callback):
            value = create(factory, dict(options, fault='cpu') if not children else options, callback)
            if value is not None:
                children.append(value)
            return value
        server._mapper_slots.create = worker
        await server.start('127.0.0.1', 0)
        robots = [SimRobot(int(key, 16), profile, DEMO_TOKEN, tof=True)
                  for key, profile in profiles.items()]
        tasks = [asyncio.create_task(robot.run('127.0.0.1', server.port)) for robot in robots]
        try:
            await until(lambda:len(server.sessions)==2 and all(s.ready and s.state for s in server.sessions.values()))
            await server.sensors(None, True)
            await until(lambda:all(s.tofs for s in server.sessions.values()))
            healthy = server.sessions[list(profiles)[1]]
            await until(lambda:healthy.mapping.revision().__class__ is Ok, 5)
            packets = healthy.packets
            await server.stop()
            await until(lambda:all(not s.pending for s in server.sessions.values()), .5)
            await until(lambda:healthy.packets > packets, .5)
            await until(lambda:children[0].process.exitcode is not None, 2)
            assert all(worker.inventory['entries'] <= 8 and worker.inventory['bytes'] <= 131072
                       for worker in server._mapper_slots.workers)
            assert len(server._mapper_slots.workers) <= 2
            for _ in range(300):
                server.recorder.write('test', 'pressure', payload=b'x' * 32000)
            assert server.recorder.dropped > 0
            assert server.recorder.worker.inventory['entries'] <= 256
            assert server.recorder.worker.inventory['bytes'] <= 4 * 1024 * 1024
            assert all(s.connected for s in server.sessions.values())
        finally:
            await server.close()
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        assert server.close_result.settled
        assert all(child.process.exitcode is not None for child in children)
        assert server.recorder.worker.process.exitcode is not None
    asyncio.run(run())


def test_service_durable_start_empty_close_and_failed_start(tmp_path):
    from rrv2.storage.store import HistoryReader
    async def run():
        server = FleetServer(DEMO_TOKEN, {}, tmp_path)
        await server.start('127.0.0.1', 0)
        with HistoryReader(server.recorder.path) as reader:
            assert reader.completeness['state'] == 'open'
            assert list(reader.events()) == []
        await server.close()
        assert server.close_result.settled
        with HistoryReader(server.recorder.path) as reader:
            assert reader.completeness['state'] == 'complete'
        invalid = tmp_path / 'occupied'
        invalid.write_bytes(b'file')
        failed = FleetServer(DEMO_TOKEN, {}, invalid)
        before = time.monotonic()
        with pytest.raises(RuntimeError, match='capture writer did not open'):
            await failed.start('127.0.0.1', 0)
        assert time.monotonic() - before < 3
        assert failed.recorder.count == 0
        assert failed.recorder.worker.process.exitcode is not None
        assert failed.close_result.settled
    asyncio.run(run())


@pytest.mark.parametrize('fault', ['writer', 'checkpoint_receipt', 'checkpoint_admission'])
def test_storage_failure_suppresses_later_runtime_checkpoints(tmp_path, fault):
    from rrv2.mapping.state import MappingState
    from rrv2.protocol.types import LegacyIdentity, Error, Code
    from rrv2.storage.recorder import Recorder
    from rrv2.storage.store import HistoryReader
    from rrv2.workers import MapperSlots
    async def run():
        recorder = Recorder(tmp_path, fault='disk_full' if fault == 'writer' else None)
        assert type(await recorder.astart()) is Ok
        slots = MapperSlots(1)
        mapping = MappingState()
        mapping.configure_runtime(slots, recorder)
        identity = LegacyIdentity(observation(1).id.robot, 1)
        mapping.bind_runtime(identity, 1, lambda: True)
        attempts = []
        submit = recorder.submit_checkpoint
        def checkpoint(*args, **kwargs):
            attempts.append(args[1])
            if fault == 'checkpoint_admission':
                return Error(Code.FULL)
            if fault == 'checkpoint_receipt':
                kwargs['source_ticket'] = 2**63
            return submit(*args, **kwargs)
        recorder.submit_checkpoint = checkpoint
        try:
            assert type(mapping._admit(observation(1), Delivery(1, 1, 1))) is Ok
            await until(lambda: not mapping._checkpoint_complete, 5)
            await until(lambda: type(mapping.revision()) is Ok, 5)
            count = len(attempts)
            assert type(mapping._admit(observation(2, .1), Delivery(1, 1, 2))) is Ok
            await until(lambda: mapping.revision().value.number == 2, 5)
            assert len(attempts) == count
            await recorder.flush()
            with HistoryReader(recorder.path) as reader:
                assert reader.checkpoint(identity.robot_id) == (0, None)
        finally:
            mapping.retire_runtime()
            assert (await slots.close()).settled
            assert (await recorder.aclose()).settled
    asyncio.run(run())


def test_history_domain_port_preserves_live_estimation_and_latest_tof(tmp_path):
    async def run():
        profiles = demo_profiles(1)
        server = FleetServer(DEMO_TOKEN, profiles, tmp_path)
        await server.start('127.0.0.1', 0)
        robot = SimRobot(1, next(iter(profiles.values())), DEMO_TOKEN)
        task = asyncio.create_task(robot.run('127.0.0.1', server.port))
        try:
            await until(lambda:len(server.sessions)==1 and next(iter(server.sessions.values())).ready)
            session = next(iter(server.sessions.values()))
            server._bind_mapping(session)
            value = observation(1)
            value = replace(value, id=replace(value.id, robot=1))
            generation = server.transport.connection_generation(session).value
            before = (session.estimation.snapshot_estimate(), session.last_state_at,
                      session.mapping.last_tof_at, dict(session.mapping.tof_at), session.uptime_ms)
            admitted = server.receive_history(session, value,
                Delivery(session.session_id, generation, 2**64 - 1, True))
            assert admitted == Ok(None)
            assert before == (session.estimation.snapshot_estimate(), session.last_state_at,
                      session.mapping.last_tof_at, dict(session.mapping.tof_at), session.uptime_ms)
            await server.recorder.flush()
            from rrv2.storage.store import HistoryReader
            with HistoryReader(server.recorder.path) as reader:
                stored = [event for _, event in reader.events() if event['kind']=='observation'
                          and event['observation']['id']['legacy_source'] == value.id.legacy_source]
            assert len(stored) == 1
            assert stored[0]['observation']['received_ns'] == value.received_ns
            assert stored[0]['delivery']['arrival_ns'] == 2**64 - 1
        finally:
            await server.close()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        assert server.close_result.settled
    asyncio.run(run())


def test_mapper_loss_disables_later_checkpoint_and_recovery_replays_durable_tail(tmp_path):
    from rrv2.mapping.state import MappingState
    from rrv2.protocol.types import LegacyIdentity, Error, Code
    from rrv2.storage.recorder import Recorder
    from rrv2.storage.store import HistoryReader
    from rrv2.storage.replay import replay
    from rrv2.workers import MapperSlots
    async def run():
        recorder = Recorder(tmp_path)
        assert type(await recorder.astart()) is Ok
        slots = MapperSlots(0)
        mapping = MappingState()
        mapping.configure_runtime(slots, recorder)
        identity = LegacyIdentity(observation(1).id.robot, 1)
        mapping.bind_runtime(identity, 1, lambda: True)
        delivery = Delivery(1, 1, 1)
        assert mapping._admit(observation(1), delivery) == Error(Code.FULL)
        assert not mapping._checkpoint_complete
        slots.maximum = 1
        assert type(mapping._admit(observation(2, .1), delivery)) is Ok
        await until(lambda: type(mapping.revision()) is Ok, 5)
        assert mapping.revision().value.number == 1
        assert type(await recorder.flush()) is Ok
        mapping.retire_runtime()
        assert (await slots.close()).settled
        assert (await recorder.aclose()).settled
        with HistoryReader(recorder.path) as reader:
            assert reader.checkpoint(identity.robot_id) == (0, None)
            assert reader.completeness['state'] == 'complete'
        recovered = replay(recorder.path, identity.robot_id)
        assert recovered.number == 2 and recovered.snapshot().observations == 2
    asyncio.run(run())
