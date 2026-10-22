import asyncio
from dataclasses import replace
import json
import os
from pathlib import Path
import sys
import time

from test_runtime_evidence import CLOCK, evidence_document, snapshot
from test_shared_maps import capture, event, observation, workspace
from rrv2.protocol.types import Code, Error, Ok
from rrv2.runtime.navigation_supervisor import LocalControl, command
from rrv2.runtime.paths import DEMO_TOKEN
from rrv2.runtime.server import FleetServer
from rrv2.storage.store import DurableStore


async def published(server, previous=None):
    async with asyncio.timeout(8):
        while server.shared_maps.published is None or server.shared_maps.published is previous:
            await asyncio.sleep(.01)
    return server.shared_maps.published


async def cli(socket, action, path=None, expected=None):
    args = [sys.executable, '-B', '-m', 'rrv2.runtime.navigation_supervisor', '--socket', str(socket), action]
    if path is not None:
        args += ['--evidence', str(path), '--expected', expected]
    child = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        async with asyncio.timeout(5):
            out, err = await child.communicate()
    finally:
        if child.returncode is None:
            child.kill()
            await child.wait()
    assert child.returncode == 0, err.decode()
    print(json.dumps(dict(command=args, result=json.loads(out), exit=child.returncode)))
    return json.loads(out)


def test_persistent_supervisor_initial_successor_cas_transform_and_invalid(tmp_path, monkeypatch):
    monkeypatch.setenv('RRV2_CLIENT_API', '0')
    source = capture(tmp_path/'source', [observation(1)])
    selection = workspace(tmp_path, [source])
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path/'capture', shared_workspace=selection, timing_policy=CLOCK)
        local = tmp_path/'local'
        local.mkdir(mode=0o700)
        socket = (local/'n.sock').relative_to(Path.cwd())
        control = LocalControl(server, socket)
        await server.start('127.0.0.1', 0)
        try:
            await control.start()
            first = await published(server)
            before = await cli(socket, 'status')
            assert before['ok']['missing'] == ['missing_policy']
            token = before['ok']['target']['token']
            value = evidence_document(snapshot().revision, frame='odom/r1', digest=first.digest.hex(), utc=time.time_ns())
            value['expires_utc_ns'] = str(time.time_ns()+60_000_000_000)
            path = tmp_path/'evidence.json'
            path.write_text(json.dumps(value))
            assert 'ok' in await cli(socket, 'reload', path, token)
            old = server.navigation_runtime.policy
            expires = old.expires_ns
            assert type(server.shared_maps.planning_capture('000000000001', old, time.monotonic_ns())) is Ok
            store = DurableStore(source.directory)
            try:
                added = store.commit(event(observation(2, x=.1)))
                store.commit(dict(kind='status', admission_loss=0, writer_loss=0))
            finally:
                store.close()
            updated = replace(selection, sources=(replace(source, watermark=added['ordinal']),))
            assert server.shared_maps.select(updated) == Ok(None)
            second = await published(server, first)
            assert second.digest != first.digest
            target = (await cli(socket, 'status'))['ok']['target']['token']
            assert target != token
            assert type(server.shared_maps.planning_capture('000000000001', old, time.monotonic_ns())) is Error
            assert (await cli(socket, 'reenroll_unchanged', path, token))['error'] == 'stale'
            reenrolled = await cli(socket, 'reenroll_unchanged', path, target)
            assert 'ok' in reenrolled, reenrolled
            assert server.navigation_runtime.policy.digest != old.digest
            assert server.navigation_runtime.policy.expires_ns <= expires
            assert server.navigation_runtime.policy.maps[0].position_error_m == old.maps[0].position_error_m
            assert type(server.shared_maps.planning_capture('000000000001', server.navigation_runtime.policy, time.monotonic_ns())) is Ok
            path.write_text(json.dumps(reenrolled['ok']['evidence'], sort_keys=True, separators=(',', ':')))
            changed = replace(updated, alignments=(replace(updated.alignments[0], pose=(.1, 0., 0.)),))
            assert server.shared_maps.select(changed) == Ok(None)
            await published(server, second)
            target = (await cli(socket, 'status'))['ok']['target']['token']
            refused = await cli(socket, 'reenroll_unchanged', path, target)
            assert refused == {'error': 'not_ready', 'detail': 'physical_applicability_changed'}
            assert (await cli(socket, 'reload', path, token))['error'] == 'stale'
            assert server.navigation_runtime.policy is None
            path.write_text('{}')
            assert (await cli(socket, 'reload', path, target))['error'] == 'invalid'
            assert server.navigation_runtime.policy is None
        finally:
            await control.close()
            assert not socket.exists() and not control.tasks
            assert (await server.close()).settled
            assert server.recorder.worker.process.exitcode is not None
            assert server.shared_maps.inventory['children'] == 0
    asyncio.run(run())


def test_local_control_requires_owner_only_directory(tmp_path):
    tmp_path.chmod(0o755)
    async def run():
        control = LocalControl(None, tmp_path/'socket')
        try:
            await control.start()
        except ValueError:
            return
        raise AssertionError('insecure directory accepted')
    asyncio.run(run())


def test_real_gtsam_publication_matches_node_posterior_and_source_retraction(tmp_path, monkeypatch):
    import gtsam
    from test_shared_graph import fixture
    from rrv2.mapping.shared_values import graph_plan
    from rrv2.storage.codec import decode
    from rrv2.storage.store import HistoryReader
    monkeypatch.setenv('RRV2_CLIENT_API', '0')
    selection, original, snapshot_value = fixture(tmp_path)
    selection = replace(selection, graph_plan=graph_plan(snapshot_value, source_prefix=original.sources))
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path/'capture', shared_workspace=selection, timing_policy=CLOCK)
        await server.start('127.0.0.1', 0)
        try:
            async with asyncio.timeout(10):
                while server.shared_maps.published is None or not server.shared_maps.published.graph:
                    await asyncio.sleep(.01)
            revision = server.shared_maps.published
            graph = decode(revision.graph)['result']
            assert {key for key, _ in graph['marginals']} == {node.key for node in snapshot_value.nodes}
            inspected = server.navigation_evidence_status()
            assert type(inspected) is Ok, inspected
            target = inspected.value['target']
            value = evidence_document(snapshot().revision, utc=time.time_ns())
            value['expires_utc_ns'] = str(time.time_ns()+60_000_000_000)
            base = value['maps'][0]
            value['maps'] = [dict(base, **row, revision_digest=revision.digest.hex())
                             for row in target['applicability']['required']]
            path = tmp_path/'graph-physical.json'
            path.write_text(json.dumps(value))
            assert type(server.reload_navigation_evidence(path, expected=target['token'])) is Ok
            policy = server.navigation_runtime.policy
            captured = server.shared_maps.planning_capture('000000000001', policy, time.monotonic_ns())
            assert type(captured) is Ok, captured
            assert captured.value.identity.manifest and captured.value.identity.transforms
            assert all(c.source.kind == 'graph' and c.source.key in dict(graph['marginals']) for c in policy.maps)
            changed = json.loads(json.dumps(value))
            changed['maps'][0]['covariance'][0][0] *= 2
            path.write_text(json.dumps(changed))
            rejected = server.reload_navigation_evidence(path, expected=target['token'])
            assert rejected == Error(Code.STALE, 'transform_replaced')
            changed = json.loads(json.dumps(value))
            changed['maps'][0]['source']['node_revision'] = 'e'*64
            path.write_text(json.dumps(changed))
            assert server.reload_navigation_evidence(path, expected=target['token']) == Error(Code.NOT_READY, 'missing_map_proof')
            changed = json.loads(json.dumps(value))
            changed['maps'][0]['source']['key'] = 'missing-node'
            path.write_text(json.dumps(changed))
            assert server.reload_navigation_evidence(path, expected=target['token']) == Error(Code.NOT_READY, 'missing_map_proof')
            replacement = replace(selection, graph_plan=graph_plan(
                replace(snapshot_value, generation=snapshot_value.generation+1), source_prefix=original.sources))
            assert server.shared_maps.select(replacement) == Ok(None)
            successor = await published(server, revision)
            assert successor.digest != revision.digest
            path.write_text(json.dumps(value))
            assert server.reload_navigation_evidence(path, expected=target['token']) == Error(Code.STALE, 'target_replaced')
            assert type(server.shared_maps.planning_capture('000000000001', policy, time.monotonic_ns())) is Error
            target = server.navigation_evidence_status().value['target']
            for row in value['maps']: row['revision_digest'] = successor.digest.hex()
            path.write_text(json.dumps(value))
            assert type(server.reload_navigation_evidence(path, expected=target['token'])) is Ok
            revision = successor
            source = selection.sources[0]
            store = DurableStore(source.directory)
            try:
                conflict = store.commit(event(observation(1, distance=700)))
                assert conflict['status'] == 'conflict' and conflict['changed']
                store.commit(dict(kind='status', admission_loss=0, writer_loss=0))
            finally:
                store.close()
            with HistoryReader(source.directory) as reader:
                _, rows = reader.observation_page(after=0, through=source.watermark)
                assert rows[0][2] == 1
            assert server.shared_maps.select(replacement) == Ok(None)
            async with asyncio.timeout(8):
                while server.shared_maps._revision_current(revision):
                    await asyncio.sleep(.01)
            assert type(server.shared_maps.planning_capture('000000000001', policy, time.monotonic_ns())) is Error
            print(json.dumps(dict(gtsam=gtsam.__file__, posterior_nodes=len(graph['marginals']),
                graph_digest=target['graph_digest'], source_retracted=True)))
        finally:
            import multiprocessing
            children = tuple(multiprocessing.active_children())
            assert (await server.close()).settled
            pending = [str(t.get_coro()) for t in asyncio.all_tasks() if t is not asyncio.current_task() and not t.done()]
            print(json.dumps(dict(settlement=dict(children=[dict(pid=p.pid, exit=p.exitcode) for p in children],
                pending_tasks=pending, shared=server.shared_maps.inventory))))
            assert all(p.exitcode is not None and not p.is_alive() for p in children)
            assert not pending
    asyncio.run(run())


def test_local_command_rejects_invalid_evidence_and_framing(tmp_path, monkeypatch):
    import struct
    monkeypatch.setenv('RRV2_CLIENT_API', '0')
    source = capture(tmp_path/'source', [observation(1)])
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path/'capture',
            shared_workspace=workspace(tmp_path, [source]), timing_policy=CLOCK)
        local = tmp_path/'local'
        local.mkdir(mode=0o700)
        socket = (local/'n.sock').relative_to(Path.cwd())
        control = LocalControl(server, socket)
        await server.start('127.0.0.1', 0)
        try:
            await control.start()
            revision = await published(server)
            token = (await command(socket, dict(action='status')))['ok']['target']['token']
            valid = evidence_document(snapshot().revision, frame='odom/r1', digest=revision.digest.hex(), utc=time.time_ns())
            valid['expires_utc_ns'] = str(time.time_ns()+60_000_000_000)
            path = tmp_path/'physical.json'
            request = dict(action='reload', path=str(path), expected=token)
            cases = []
            for fault in ('expired', 'timing', 'missing_bound', 'covariance', 'pending'):
                value = json.loads(json.dumps(valid))
                if fault == 'expired': value['expires_utc_ns'] = str(time.time_ns()-1)
                elif fault == 'timing': value['timing']['horizon_ns'] = '500000000'
                elif fault == 'missing_bound': del value['maps'][0]['position_error_m']
                elif fault == 'covariance': value['maps'][0]['covariance'] = [[-1, 0, 0], [0, 1, 0], [0, 0, 1]]
                else: value['status'] = 'pending'
                cases.append((fault, json.dumps(value), 'conflict' if fault == 'timing' else 'invalid'))
            cases.extend((('duplicate', json.dumps(valid).replace('"version": 2', '"version": 2, "version": 2'), 'invalid'),
                          ('oversized', ' ' * 65537, 'invalid')))
            for fault, raw, code in cases:
                path.write_text(json.dumps(valid))
                assert 'ok' in await command(socket, request)
                path.write_text(raw)
                rejected = await command(socket, request)
                assert rejected['error'] == code, (fault, rejected)
                assert (await command(socket, dict(action='status')))['ok']['evidence_digest'] is None
                print(json.dumps(dict(evidence_fault=fault, response=rejected)))
            frames = (struct.pack('!I', 0), struct.pack('!I', 65537),
                struct.pack('!I', 10)+b'{}',
                struct.pack('!I', len(b'{"action":"status","action":"status"}'))+b'{"action":"status","action":"status"}')
            for raw in frames:
                reader, writer = await asyncio.open_unix_connection(socket)
                try:
                    writer.write(raw)
                    await writer.drain()
                    writer.write_eof()
                    async with asyncio.timeout(3):
                        assert await reader.read() == b''
                finally:
                    writer.close()
                    await writer.wait_closed()
                assert 'ok' in await command(socket, dict(action='status'))
        finally:
            children = tuple(__import__('multiprocessing').active_children())
            await control.close()
            assert not control.tasks
            assert (await server.close()).settled
            pending = [str(t.get_coro()) for t in asyncio.all_tasks() if t is not asyncio.current_task() and not t.done()]
            print(json.dumps(dict(settlement=dict(children=[dict(pid=p.pid, exit=p.exitcode) for p in children], pending_tasks=pending))))
            assert all(p.exitcode is not None and not p.is_alive() for p in children)
            assert not pending
    asyncio.run(run())


from rrv2.mapping.shared import SharedWorker


class PosteriorlessWorker(SharedWorker):
    def __init__(self, options):
        from rrv2.mapping import fusion
        from rrv2.mapping.graph import GTSAM
        class PosteriorlessBackend:
            def solve(self, snapshot, gauges):
                return replace(GTSAM().solve(snapshot, gauges), marginals=())
        fusion.GTSAM = PosteriorlessBackend
        super().__init__(options)


def test_actual_shared_publication_without_posterior_cannot_enroll(tmp_path, monkeypatch):
    import gtsam
    from rrv2.mapping import shared
    from rrv2.mapping.shared_values import graph_plan
    from rrv2.storage.codec import decode
    from test_shared_graph import fixture
    monkeypatch.setenv('RRV2_CLIENT_API', '0')
    monkeypatch.setattr(shared, 'SharedWorker', PosteriorlessWorker)
    selection, original, graph = fixture(tmp_path)
    selection = replace(selection, graph_plan=graph_plan(graph, source_prefix=original.sources))
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path/'capture', shared_workspace=selection, timing_policy=CLOCK)
        await server.start('127.0.0.1', 0)
        try:
            async with asyncio.timeout(10):
                while server.shared_maps.published is None or not server.shared_maps.published.graph:
                    await asyncio.sleep(.01)
            revision = server.shared_maps.published
            assert decode(revision.graph)['result']['marginals'] == ()
            assert server.shared_maps._revision_current(revision)
            assert server.navigation_evidence_status() == Error(Code.NOT_READY, 'missing_posterior')
            value = evidence_document(snapshot().revision, digest=revision.digest.hex(), utc=time.time_ns())
            path = tmp_path/'physical.json'
            path.write_text(json.dumps(value))
            assert server.reload_navigation_evidence(path, expected='0'*64) == Error(Code.NOT_READY, 'missing_posterior')
            assert server.navigation_runtime.policy is None
            print(json.dumps(dict(gtsam=gtsam.__file__, actual_published_without_marginals=revision.digest.hex())))
        finally:
            children = tuple(__import__('multiprocessing').active_children())
            assert (await server.close()).settled
            pending = [str(t.get_coro()) for t in asyncio.all_tasks() if t is not asyncio.current_task() and not t.done()]
            print(json.dumps(dict(settlement=dict(children=[dict(pid=p.pid, exit=p.exitcode) for p in children], pending_tasks=pending))))
            assert all(p.exitcode is not None and not p.is_alive() for p in children)
            assert not pending
    asyncio.run(run())


def stall_reader(monkeypatch, marker, delay='5'):
    original = asyncio.create_subprocess_exec
    monkeypatch.setenv('RRV2_EVIDENCE_WITNESS', str(marker))
    monkeypatch.setenv('RRV2_EVIDENCE_DELAY', delay)
    async def spawn(*args, **kwargs):
        if args[-2:] == ('-m', 'rrv2.navigation.evidence_io'):
            args = (*args[:-2], str(Path(__file__).with_name('evidence_stall_helper.py')))
        return await original(*args, **kwargs)
    monkeypatch.setattr(asyncio, 'create_subprocess_exec', spawn)


def test_bounded_files_keep_public_stop_and_local_status_progress(tmp_path, monkeypatch):
    from dataclasses import asdict
    from test_host_native_navigation import TOKEN, NativePeer, PolicyOptions, connect, until, configuration_with_synthetic_rearward_beam_origins
    import hashlib
    from rrv2.navigation.evidence import read_evidence
    monkeypatch.setenv('RRV2_CLIENT_API', '1')
    monkeypatch.setenv('RRV2_CLIENT_TOKEN', TOKEN)
    monkeypatch.setenv('RRV2_CLIENT_PORT', '0')
    saved = Path(os.environ['RRV2_NAV_NATIVE_FIXTURE'])
    local = tmp_path/'local'
    local.mkdir(mode=0o700)
    socket = (local/'n.sock').relative_to(Path.cwd())
    regular, fifo, marker = tmp_path/'regular.json', tmp_path/'fifo', tmp_path/'reading'
    value = evidence_document(snapshot().revision, utc=time.time_ns())
    value['expires_utc_ns'] = str(time.time_ns()+60_000_000_000)
    regular.write_text(json.dumps(value))
    os.mkfifo(fifo)
    original_spawn = asyncio.create_subprocess_exec
    async def run():
        server = FleetServer('0'*32, capture_dir=tmp_path/'capture', timing_policy=CLOCK,
            protocol_options=PolicyOptions('require_v2', 15 | (1<<6) | (1<<7) | (1<<11)))
        control = LocalControl(server, socket)
        native = NativePeer(saved/'capture', robot_id=1, deadline=time.monotonic()+25)
        clients = []
        try:
            await server.start('127.0.0.1', 0)
            await control.start()
            await native.start('127.0.0.1', server.port)
            await until(lambda: len(server.lifecycle.peers) == 1)
            endpoint = next(s.endpoint for s in server._services._started if hasattr(s, 'endpoint'))
            clients.extend([(await connect(endpoint, TOKEN)).value for _ in range(2)])
            await until(lambda: all(server.control.configurations.stopped(p.source.identity)
                                   for p in server.lifecycle.peers.values()))
            body = configuration_with_synthetic_rearward_beam_origins(saved/'configuration.json')
            assert type(await clients[0].configure(1, body, hashlib.sha256(body).digest(), transaction=1)) is Ok
            async with asyncio.timeout(5):
                while True:
                    configured = await clients[0].configuration_result(1)
                    if type(configured) is Ok and configured.value is not None:
                        break
                    assert type(configured) is Ok or configured.code is Code.NOT_READY, configured
                    await asyncio.sleep(.01)
            ready = await clients[1].list_robots()
            assert type(ready) is Ok and ready.value[0]['revision'] is not None, ready
            assert type(await clients[0].stop(1)) is Ok
            for action in ('reload', 'reenroll_unchanged'):
                for path in (fifo, regular):
                    monkeypatch.setattr(asyncio, 'create_subprocess_exec', original_spawn)
                    if path == regular:
                        marker.unlink(missing_ok=True)
                        stall_reader(monkeypatch, marker)
                    server.navigation_runtime.policy = read_evidence(regular)
                    started = time.monotonic()
                    pending = asyncio.create_task(command(socket, dict(action=action, path=str(path), expected='0'*64)))
                    if path == regular:
                        await until(marker.exists)
                        pid = int(marker.read_text())
                        assert len(control.files.processes) == 1
                        assert not pending.done()
                    progress = time.monotonic()
                    status, stopped, robots = await asyncio.gather(command(socket, dict(action='status')),
                        clients[0].stop(1), clients[1].list_robots())
                    assert time.monotonic()-progress < .5
                    assert type(stopped) is Ok and type(robots) is Ok, (stopped, robots)
                    if path == regular:
                        assert not pending.done()
                    reply = await pending
                    elapsed = time.monotonic()-started
                    assert elapsed < 2 and reply['error'] == 'invalid', (elapsed, reply)
                    assert server.navigation_runtime.policy is None
                    assert not control.files.processes
                    if path == regular:
                        try:
                            os.kill(pid, 0)
                        except ProcessLookupError:
                            pass
                        else:
                            raise AssertionError('reader still alive')
                    print(json.dumps(dict(action=action, input=path.name, elapsed=elapsed,
                        stop=str(stopped), status=status, workers=len(control.files.processes))))
        finally:
            await control.close()
            for client in clients:
                await client.close()
            await native.close()
            assert (await server.close()).settled
            state = asdict(native.snapshot())
            pending = [str(t.get_coro()) for t in asyncio.all_tasks() if t is not asyncio.current_task() and not t.done()]
            print(json.dumps(dict(native=state, pending=pending, workers=len(control.files.processes),
                recorder_exit=server.recorder.worker.process.exitcode)))
            assert state['child_returncode'] is not None and state['owned_tasks'] == 0
            assert not pending and not control.tasks and not control.files.processes
    asyncio.run(run())


def test_pending_evidence_replacement_concurrency_and_close(tmp_path, monkeypatch):
    from test_host_native_navigation import until
    monkeypatch.setenv('RRV2_CLIENT_API', '0')
    source = capture(tmp_path/'source', [observation(1)])
    selection = workspace(tmp_path, [source])
    local = tmp_path/'local'
    local.mkdir(mode=0o700)
    socket = (local/'n.sock').relative_to(Path.cwd())
    marker = tmp_path/'reading'
    stall_reader(monkeypatch, marker, '.6')
    async def run():
        nonlocal selection
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path/'capture', shared_workspace=selection, timing_policy=CLOCK)
        control = LocalControl(server, socket)
        await server.start('127.0.0.1', 0)
        pending = []
        processes = []
        try:
            await control.start()
            first = await published(server)
            token = server.navigation_evidence_status().value['target']['token']
            path = tmp_path/'regular.json'
            path.write_text(json.dumps(evidence_document(snapshot().revision, frame='odom/r1', digest=first.digest.hex(), utc=time.time_ns())))
            assert type(server.reload_navigation_evidence(path, expected=token)) is Ok
            for action in ('reload', 'reenroll_unchanged'):
                marker.unlink(missing_ok=True)
                task = asyncio.create_task(command(socket, dict(action=action, path=str(path), expected=token)))
                await until(marker.exists)
                changed = replace(selection, alignments=(replace(selection.alignments[0], pose=(selection.alignments[0].pose[0]+.01, 0., 0.)),))
                assert server.shared_maps.select(changed) == Ok(None)
                await published(server, first)
                reply = await task
                assert reply == dict(error='stale', detail='target_replaced'), reply
                assert not control.files.processes
                first = server.shared_maps.published
                selection_value = changed
                token = server.navigation_evidence_status().value['target']['token']
                value = evidence_document(snapshot().revision, frame='odom/r1', digest=first.digest.hex(), utc=time.time_ns())
                value['maps'][0]['pose']['x_m'] = changed.alignments[0].pose[0]
                path.write_text(json.dumps(value))
                assert type(server.reload_navigation_evidence(path, expected=token)) is Ok
                selection = selection_value
            monkeypatch.setenv('RRV2_EVIDENCE_DELAY', '5')
            cancelled = asyncio.create_task(command(socket, dict(action='reload', path=str(path), expected=token)))
            await until(lambda: len(control.files.processes) == 1)
            cancelled_process = next(iter(control.files.processes))
            handlers = tuple(control.tasks)
            for handler in handlers:
                handler.cancel()
            await asyncio.gather(*handlers, return_exceptions=True)
            await asyncio.gather(cancelled, return_exceptions=True)
            assert cancelled_process.returncode is not None
            assert not control.files.processes and not control.tasks
            assert server.navigation_runtime.policy is None
            pending = [asyncio.create_task(command(socket, dict(action='reload', path=str(path), expected=token))) for _ in range(4)]
            await until(lambda: len(control.files.processes) == 4)
            processes = tuple(control.files.processes)
            try:
                await command(socket, dict(action='status'))
            except (ConnectionError, asyncio.IncompleteReadError):
                pass
            else:
                raise AssertionError('fifth client admitted')
            started = time.monotonic()
            await control.close()
            assert time.monotonic()-started < .5
            assert not control.tasks and not control.files.processes
            assert all(p.returncode is not None for p in processes)
            assert all(p.stdin.is_closing() and p.stdout.at_eof() for p in processes)
            assert server.navigation_runtime.policy is None
        finally:
            await control.close()
            await asyncio.gather(*pending, return_exceptions=True)
            assert (await server.close()).settled
            tasks = [str(t.get_coro()) for t in asyncio.all_tasks() if t is not asyncio.current_task() and not t.done()]
            print(json.dumps(dict(readers=[dict(pid=p.pid, exit=p.returncode) for p in processes], pending=tasks)))
            assert not tasks
    asyncio.run(run())


def test_offline_evidence_rejects_nonregular_before_open(tmp_path):
    import pytest
    from rrv2.navigation.evidence import read_evidence
    fifo = tmp_path/'evidence.fifo'
    os.mkfifo(fifo)
    with pytest.raises(ValueError):
        read_evidence(fifo)


def test_reader_cancellation_during_spawn_settles_child_and_pipes(tmp_path, monkeypatch):
    from rrv2.navigation.evidence_io import EvidenceFileOwner, EvidenceRequest
    path, marker = tmp_path/'regular.json', tmp_path/'reading'
    path.write_text(json.dumps(evidence_document(snapshot().revision, utc=time.time_ns())))
    stall_reader(monkeypatch, marker)
    original = asyncio.create_subprocess_exec
    children = []
    async def run():
        entered = asyncio.Event()
        async def delayed(*args, **kwargs):
            child = await original(*args, **kwargs)
            children.append(child)
            entered.set()
            await asyncio.sleep(.1)
            return child
        monkeypatch.setattr(asyncio, 'create_subprocess_exec', delayed)
        owner = EvidenceFileOwner()
        task = asyncio.create_task(owner.read(EvidenceRequest(str(path)), asyncio.get_running_loop().time()+1.75))
        await entered.wait()
        started = time.monotonic()
        task.cancel()
        asyncio.get_running_loop().call_later(.02, task.cancel)
        result = await asyncio.gather(task, return_exceptions=True)
        assert isinstance(result[0], asyncio.CancelledError)
        assert time.monotonic()-started < .5
        assert not owner.processes and not owner.spawns
        assert all(p.returncode is not None and p.stdin.is_closing() and p.stdout.at_eof() for p in children)
        pending = [str(t.get_coro()) for t in asyncio.all_tasks() if t is not asyncio.current_task() and not t.done()]
        print(json.dumps(dict(spawn_cancel=[dict(pid=p.pid, exit=p.returncode) for p in children], pending=pending)))
        assert not pending
    asyncio.run(run())
