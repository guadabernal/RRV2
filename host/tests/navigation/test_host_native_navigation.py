import asyncio
from dataclasses import asdict
from fractions import Fraction
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import time

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from native_peer_support import build_native_peer
from native_peer_driver import floor_ranges
from test_runtime_evidence import evidence_document

from rrv2.api.remote import connect
from rrv2.config.schema import canonical_bytes
from rrv2.mapping.shared import SharedMaps
from rrv2.mapping.shared_values import Alignment, Source, Workspace
from rrv2.protocol.negotiation import PolicyOptions
from rrv2.navigation.evidence import CertificateSource
from rrv2.navigation.planning_values import OriginScope
from rrv2.protocol.types import Code, Error, Ok, Pose2
from rrv2.runtime.server import FleetServer
from rrv2.runtime.timing import TimingPolicy
from rrv2.simulation.native import NativePeer
from rrv2.storage.store import HistoryReader

TOKEN = 'synthetic-navigation-api-test-0000'
CLOCK = TimingPolicy('synthetic-native-clock-bounds', Fraction(999), Fraction(1001),
                     5_000_000_000, 1, 0, 1_000_000)


def configuration_with_synthetic_rearward_beam_origins(path):
    doc = json.loads(path.read_bytes())
    def evidence(value):
        if isinstance(value, dict):
            if 'status' in value and 'reference' in value:
                value.update(status='validated', reference='sim')
            for child in value.values(): evidence(child)
        elif isinstance(value, list):
            for child in value: evidence(child)
    evidence(doc)
    doc['policy']['navigation'] = dict(position_error=[.001, .001, .001],
        yaw_error=[.001, .001, .001], wire_error=[.0001, .0001], braking_mps2=.5,
        response_us=10000, anchor_us=350000, deviation_m=.1, endpoint_yaw_rad=.1,
        travel_m=1, local_ms=500, isolated=True,
        evidence=dict(status='validated', reference='synthetic-navigation'))
    for sensor in doc['calibration']['sensors']:
        if sensor['kind'] == 'tof':
            yaw = {'A': 2*math.pi/3, 'B': 0, 'C': -2*math.pi/3}[sensor['id']]
            sensor['base_from_sensor']['rotation_xyzw'] = [0, 0, round(math.sin(yaw/2), 6), round(math.cos(yaw/2), 6)]
            sensor['base_from_sensor']['translation_m'] = [round(-.1*math.cos(yaw), 6), round(-.1*math.sin(yaw), 6), .045]
            sensor['tof']['horizontal_fov_rad'] = 2*math.pi/3
    raw = canonical_bytes(doc)
    assert len(raw) <= 4608
    return raw


async def until(predicate, timeout=5):
    async with asyncio.timeout(timeout):
        while not predicate(): await asyncio.sleep(.005)
    return predicate()


def test_public_navigation_actual_native_motion_and_evidence_revocation(tmp_path, monkeypatch):
    saved = os.environ.get('RRV2_NAV_NATIVE_FIXTURE')
    binary, config_path = ((Path(saved)/'capture', Path(saved)/'configuration.json') if saved else
                          build_native_peer('bno085', tmp_path/'native', timeout=30, navigation=True))
    monkeypatch.setenv('RRV2_CLIENT_API', '1')
    monkeypatch.setenv('RRV2_CLIENT_TOKEN', TOKEN)
    monkeypatch.setenv('RRV2_CLIENT_PORT', '0')
    async def run():
        server = FleetServer('0'*32, capture_dir=tmp_path/'capture', timing_policy=CLOCK,
            protocol_options=PolicyOptions('require_v2', 15 | (1<<6) | (1<<7) | (1<<11)))
        child = NativePeer(binary, deadline=time.monotonic()+25)
        client = driver = None
        report = dict(synthetic=True, phase='starting')
        motor_samples = []
        try:
            await server.start('127.0.0.1', 0)
            await child.start('127.0.0.1', server.port)
            await until(lambda: server.lifecycle.peers)
            peer = server.lifecycle.peers[1]
            await until(lambda: server.control.configurations.stopped(peer.source.identity))
            endpoint = next(service.endpoint for service in server._services._started if hasattr(service, 'endpoint'))
            client = (await connect(endpoint, TOKEN)).value
            for slot in range(3): await child.inject_tof(slot, floor_ranges())
            raw = configuration_with_synthetic_rearward_beam_origins(config_path)
            configured = await client.configure(1, raw, hashlib.sha256(raw).digest())
            assert type(configured) is Ok, configured
            await until(lambda: peer.open and peer.pose_stamps and peer.timing.anchors)
            mapping = peer.session.mapping
            await until(lambda: len([v for v in mapping._runtime_latest.values() if v.kind == 'tof']) == 3)
            await asyncio.sleep(.25)
            assert type(await server.recorder.flush()) is Ok
            with HistoryReader(server.recorder.path) as reader:
                capture = reader.db.execute('SELECT source FROM capture_identity').fetchone()[0]
                watermark = reader.watermark
            frame = f'odom/{mapping._source}/{peer.origin.host_odom_epoch}'
            selection = Workspace('study', str(tmp_path/'workspace'),
                (Source('native', str(server.recorder.path), capture, watermark),),
                (Alignment(1, frame, 'relative/study', (0., 0., 0.), 'synthetic-software'),),
                'relative/study', -.8, -.8, 32, 32, .05)
            server.shared_maps = SharedMaps(server.recorder, selection)
            server.shared_maps.start()
            await until(lambda: server.shared_maps.published)
            revision = server.shared_maps.published
            report['map_cells'] = {str(value): revision.occupancy.count(value) for value in set(revision.occupancy)}
            value = evidence_document(peer.origin.native.revision, frame=frame, digest=revision.digest.hex(), utc=time.time_ns())
            value['expires_utc_ns'] = str(time.time_ns()+60_000_000_000)
            value['timing'].update(min_rate=[999, 1], max_rate=[1001, 1], horizon_ns='5000000000',
                                   quantization_us='1', scheduling_margin_ns='1000000')
            value['robots'][0]['coverage'].update(beam_radius_m=.3, max_age_ns='350000000')
            scope = OriginScope(bytes.fromhex(peer.source.runtime), peer.source.generation,
                peer.origin.host_origin_generation, peer.origin.host_odom_epoch, peer.origin.native.epoch,
                peer.origin.native.revision)
            value['maps'].append(dict(value['maps'][0], source=CertificateSource('live', frame,
                identity=peer.source.identity, origin=scope).public()))
            path = tmp_path/'synthetic-evidence.json'
            path.write_text(json.dumps(value))
            assert type(server.reload_navigation_evidence(path,
                expected=server.navigation_evidence_status().value['target']['token'])) is Ok
            ready = await client.navigation_readiness(1)
            report['ready'] = ready.value if type(ready) is Ok else ready.code.value
            assert type(ready) is Ok and ready.value['ready'], ready
            assigned = await client.assign([1])
            assert type(assigned) is Ok and assigned.value['robot_id'] == '1', assigned
            async def encoders():
                left = right = 0.
                previous = time.monotonic()
                while True:
                    await asyncio.sleep(.005)
                    now, observed = time.monotonic(), child.snapshot()
                    dt, previous = now-previous, now
                    if observed.left_percent or observed.right_percent:
                        motor_samples.append(asdict(observed))
                    scale = .4*1440/(math.pi*.065)/100
                    left += observed.left_percent*scale*dt
                    right += observed.right_percent*scale*dt
                    await child.inject_encoders(round(left), round(right))
            driver = asyncio.create_task(encoders())
            operation = '1'*32
            result = await client.navigate(1, operation, ready.value['source'], Pose2(.06, 0., 0.))
            assert type(result) is Ok and result.value['phase'] == 'planning', result
            async with asyncio.timeout(6):
                while True:
                    result = await client.navigation_status(1, operation)
                    assert type(result) is Ok, result
                    report['operation'] = result.value
                    if result.value['phase'] not in ('admitted', 'planning', 'tracking'): break
                    await asyncio.sleep(.01)
            assert result.value['phase'] == 'completed', result.value
            assert motor_samples, 'native parser/tracker/local safety never produced motor output'
            await until(lambda: not child.snapshot().left_percent and not child.snapshot().right_percent)
            assert (await client.navigation_status(1, operation)).value['phase'] == 'completed'
            old = dict(ready.value['source'], host_origin_generation='0')
            refused = await client.navigate(1, '2'*32, old, Pose2(.09, 0., 0.))
            assert refused.value['phase'] == 'held' and refused.value['code'] == 'stale'
            path.write_text('{}')
            assert server.reload_navigation_evidence(path) == Error(Code.INVALID)
            assert await client.navigation_readiness(1) == Error(Code.NOT_READY)
            assert type(await client.list_robots()) is Ok
            assert type(await client.stop(1)) is Ok
            report['phase'] = 'completed'
        finally:
            report['native'] = asdict(child.snapshot())
            report['moving_samples'] = len(motor_samples)
            report['native_stderr'] = child.stderr.decode(errors='replace')
            if driver is not None:
                driver.cancel()
                await asyncio.gather(driver, return_exceptions=True)
            if client is not None: await client.close()
            await child.close()
            closed = await server.close()
            report['closed'] = asdict(closed)
            report['settled_native'] = asdict(child.snapshot())
            (tmp_path/'navigation-evidence.json').write_text(json.dumps(report, indent=2))
            assert closed.settled
            assert child.snapshot().child_returncode == 0 and not child.snapshot().owned_tasks
            assert server.recorder.worker.process.exitcode is not None
            if server.shared_maps is not None: assert server.shared_maps.inventory['children'] == 0
    asyncio.run(run())


class ObservedSearchChild:
    def __init__(self, options):
        self.marker = Path(os.environ['RRV2_SEARCH_WITNESS'])

    def __call__(self, raw):
        from rrv2.navigation.planning_values import SearchRequest
        from rrv2.navigation.search import search
        count = 0
        def clock():
            nonlocal count
            count += 1
            now = time.monotonic_ns()
            if count == 10:
                self.marker.write_text(json.dumps(dict(pid=os.getpid(), started_ns=now)))
            return now
        result = search(SearchRequest.read(raw), clock=clock)
        self.marker.with_suffix('.done').write_text(json.dumps(dict(pid=os.getpid(),
            finished_ns=time.monotonic_ns(), checks=count, reason=result.reason)))
        return result.encode()


def test_public_stop_and_second_robot_progress_during_actual_search(tmp_path, monkeypatch):
    from rrv2.navigation.search_worker import SearchWorker
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'control'))
    from test_navigation_search import request
    saved = os.environ.get('RRV2_NAV_NATIVE_FIXTURE')
    assert saved, 'requires the frozen existing native fixture'
    binary, config_path = Path(saved)/'capture', Path(saved)/'configuration.json'
    monkeypatch.setenv('RRV2_CLIENT_API', '1')
    monkeypatch.setenv('RRV2_CLIENT_TOKEN', TOKEN)
    monkeypatch.setenv('RRV2_CLIENT_PORT', '0')
    marker = tmp_path/'search-start.json'
    monkeypatch.setenv('RRV2_SEARCH_WITNESS', str(marker))
    async def run():
        server = FleetServer('0'*32, capture_dir=tmp_path/'capture', timing_policy=CLOCK,
            protocol_options=PolicyOptions('require_v2', 15 | (1<<6) | (1<<7) | (1<<11)))
        children = [NativePeer(binary, robot_id=robot, deadline=time.monotonic()+25) for robot in (1, 2)]
        results = []
        search = SearchWorker(results.append, factory=ObservedSearchChild)
        client = other = None
        process = None
        try:
            await server.start('127.0.0.1', 0)
            for child in children:
                await child.start('127.0.0.1', server.port)
            await until(lambda: len(server.lifecycle.peers) == 2)
            await until(lambda: all(server.control.configurations.stopped(p.source.identity)
                                   for p in server.lifecycle.peers.values()))
            endpoint = next(service.endpoint for service in server._services._started if hasattr(service, 'endpoint'))
            client = (await connect(endpoint, TOKEN)).value
            other = (await connect(endpoint, TOKEN)).value
            raw = configuration_with_synthetic_rearward_beam_origins(config_path)
            for robot in (1, 2):
                value = json.loads(raw)
                value['identity']['robot_key'] = f'{robot:012x}'
                body = canonical_bytes(value)
                configured = await client.configure(robot, body, hashlib.sha256(body).digest(), transaction=robot)
                assert type(configured) is Ok, configured
            job = request(width=256, height=256, start=(.25, .25), goal=(25.25, 25.25), now=time.monotonic_ns())
            assert type(search.submit(job)) is Ok
            process = search.worker.process
            await until(marker.exists)
            assert not marker.with_suffix('.done').exists()
            async def timed(call):
                started = time.monotonic_ns()
                result = await call
                return result, started, time.monotonic_ns()
            stop_reply, robot_reply = await asyncio.gather(timed(client.stop(1)), timed(other.stop(2)))
            stopped, stop_started_ns, stop_ns = stop_reply
            second, second_started_ns, second_ns = robot_reply
            robots = await other.list_robots()
            assert type(second) is Ok, second
            assert type(stopped) is Ok, stopped
            assert type(robots) is Ok and len(robots.value) == 2, robots
            assert not marker.with_suffix('.done').exists(), 'search finished before control settlement'
            await until(lambda: bool(results))
            finished = json.loads(marker.with_suffix('.done').read_text())
            started = json.loads(marker.read_text())
            assert started['started_ns'] < stop_started_ns < stop_ns < finished['finished_ns']
            assert started['started_ns'] < second_started_ns < second_ns < finished['finished_ns']
            print(json.dumps(dict(search_started=started, search_finished=finished,
                stop_started_ns=stop_started_ns, stop_settled_ns=stop_ns, stop=str(stopped),
                second_started_ns=second_started_ns, second_settled_ns=second_ns, second_stop=str(second),
                robots=len(robots.value))))
        finally:
            assert (await search.close()).settled
            if client is not None: await client.close()
            if other is not None: await other.close()
            for child in children: await child.close()
            assert (await server.close()).settled
            native = [asdict(child.snapshot()) for child in children]
            pending = [str(t.get_coro()) for t in asyncio.all_tasks() if t is not asyncio.current_task() and not t.done()]
            print(json.dumps(dict(settlement=dict(native=native, search=search.inventory,
                search_pid=process.pid if process else None, search_exit=process.exitcode if process else None,
                recorder_pid=server.recorder.worker.process.pid, recorder_exit=server.recorder.worker.process.exitcode,
                pending_tasks=pending))))
            assert process is None or process.exitcode is not None and not process.is_alive()
            assert all(p['child_returncode'] is not None and p['owned_tasks'] == 0 for p in native)
            assert not pending
    asyncio.run(run())
