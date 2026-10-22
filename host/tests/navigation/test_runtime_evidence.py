import asyncio
from dataclasses import replace
from fractions import Fraction
import json
from pathlib import Path
import sys
import time

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'mapping'))
from test_geometry import document, flat_sensor, snapshot
from test_shared_maps import build, capture, observation, workspace

import fleet_protocol as wire
import protocol
from rrv2.api.remote import connect
from rrv2.mapping.shared import SharedMaps
from rrv2.mapping.state import MappingState
from rrv2.navigation.coordination import Envelope, ReservationSpace
from rrv2.navigation.evidence import CertificateSource, read_evidence
from rrv2.navigation.planning_values import OriginScope
from rrv2.protocol.features import Estimate, Sample
from rrv2.protocol.types import Code, Error, Identity, Ok, Pose2, Stamp, Velocity
from rrv2.runtime.paths import DEMO_TOKEN
from rrv2.runtime.server import FleetServer
from rrv2.runtime.timing import Source, Timing, TimingPolicy

COV = ((.01, 0., 0.), (0., .01, 0.), (0., 0., .01))
CLOCK = TimingPolicy('synthetic-navigation-test', Fraction(1000), Fraction(1000), 1_000_000_000, 0, 0, 0)


def evidence_document(revision, *, frame='odom/source/1', digest='c'*64, utc=10_000_000_000):
    return dict(version=2, status='validated', reference='synthetic-navigation-software-only',
        expires_utc_ns=str(utc+1_000_000_000),
        timing=dict(min_rate=[1000, 1], max_rate=[1000, 1], horizon_ns='1000000000',
                    quantization_us='0', capture_uncertainty_us='0', scheduling_margin_ns='0'),
        robots=[dict(robot_id='1', revision=dict(config_epoch=revision.config_epoch,
            calibration_revision=revision.calibration_revision, active_hash=revision.active_hash.hex()),
            coverage=dict(beam_radius_m=.15, range_margin_m=.01, position_error_m=.001,
                          yaw_error_rad=.001, max_age_ns='100000000'))],
        maps=[dict(workspace='study', revision_digest=digest, source_frame=frame,
            source=dict(kind='alignment', key=frame),
            target_frame='relative/study', pose=dict(x_m=0., y_m=0., yaw_rad=0.), covariance=COV,
            position_error_m=.001, yaw_error_rad=.001, reference='synthetic-survey-only')])


def write_policy(path, value, *, now=1_000_000_000, utc=10_000_000_000):
    path.write_text(json.dumps(value))
    return read_evidence(path, now_ns=now, utc_ns=utc)


def test_file_provenance_exact_revision_and_expiry(tmp_path):
    revision = snapshot().revision
    policy = write_policy(tmp_path/'evidence.json', evidence_document(revision))
    assert policy.expires_ns == 2_000_000_000
    coverage = policy.coverage(1, revision, 1_000_000_000)
    assert coverage.evidence == policy.digest
    assert policy.coverage(1, replace(revision, config_epoch=2), 1_000_000_000) is None
    assert policy.coverage(1, revision, policy.expires_ns) is None
    assert policy.certificates('study', bytes.fromhex('c'*64), policy.expires_ns) == ()
    certificate = policy.maps[0]
    assert certificate.covariance == COV and certificate.position_error_m == .001
    assert policy.digest in certificate.provenance


@pytest.mark.parametrize('fault', ['pending', 'zero_rate', 'zero_epoch', 'clock_overflow', 'duplicate', 'extra'])
def test_invalid_trusted_files_fail_closed(tmp_path, fault):
    value = evidence_document(snapshot().revision)
    if fault == 'pending': value['status'] = 'pending'
    if fault == 'zero_rate': value['timing']['min_rate'][1] = 0
    if fault == 'zero_epoch': value['robots'][0]['revision']['config_epoch'] = 0
    if fault == 'extra': value['robots'][0]['coverage']['caller_authorized'] = True
    path = tmp_path/'evidence.json'
    path.write_text(json.dumps(value))
    if fault == 'duplicate': path.write_text(path.read_text().replace('"version": 2', '"version": 2, "version": 2'))
    with pytest.raises((ValueError, TypeError)):
        read_evidence(path, now_ns=2**64-1 if fault == 'clock_overflow' else 1_000_000_000,
                      utc_ns=10_000_000_000)


def coverage_owner(tmp_path):
    doc = document()
    flat_sensor(doc, origin=(0., 0., 0.))
    doc['calibration']['evidence'] = dict(status='validated', reference='synthetic-navigation-test')
    cfg = snapshot(doc)
    owner = MappingState()
    owner.bind_config(cfg)
    owner.configure_runtime(None, None)
    identity = Identity(1, 2, 3)
    current = [True]
    owner.bind_runtime(identity, 1, lambda: current[0])
    admitted = []
    owner._admit = lambda observation, delivery: admitted.append((observation, delivery)) or Ok(None)
    timing = Timing(Source('a'*32, 1, identity), CLOCK, lambda: current[0])
    timing.reset(cfg.revision, 1)
    assert timing.add(1_000_000_000, 1_000_000_000, 1_000_000, 1_000_000, 1) == Ok(None)
    origin = OriginScope(bytes.fromhex('a'*32), 1, 2, 1, 1, cfg.revision)
    def state(sequence, tick):
        stamp = Stamp(identity, 'state', sequence, tick, 1000, tick*1000, None, None, cfg.revision, 1)
        estimate = Estimate(stamp, 1, Pose2(0., 0., 0.), Velocity(0., 0.),
                            (.01, 0., 0., 0., .01, 0., 0., 0., .01), 'ready')
        sample = Sample(stamp, 0, 'state', wire.STATE_DATA.pack(0, 0, 0, 0, -40, 3, 10000, 0))
        assert owner.receive_feature(sample, estimate) == Ok(None)
        return estimate
    estimate = state(1, 1_000_000)
    zones, targets = np.zeros(64, dtype=protocol.ZONE_DTYPE), np.zeros(64, dtype=protocol.TARGET_DTYPE)
    zones['ntgt'] = 1
    targets['dist'], targets['status'] = 500, 5
    raw = bytes([0])+protocol.HEADER_STRUCT.pack(1, 1, 1, 1000, 20, 64, 1, 0, 0, 0, 0, 0, 0, 5, 15, 0)+zones.tobytes()+targets.tobytes()
    stamp = Stamp(identity, 'tof:0', 1, 1_001_000, 1001, 1_001_000_000, None, None, cfg.revision, 1)
    assert owner.receive_feature(Sample(stamp, 0, 'tof', raw), estimate) == Ok(None)
    state(2, 1_002_000)
    value = evidence_document(cfg.revision, frame=f'odom/{owner._source}/1')
    value['maps'][0]['source'] = CertificateSource('live', f'odom/{owner._source}/1',
        identity=identity, origin=origin).public()
    policy = write_policy(tmp_path/'evidence.json', value)
    space = ReservationSpace('relative/study', b'p'*32, 1, 1, .20, -.025, .05)
    return owner, timing, origin, policy, Envelope(space, b'\x01'), stamp, state, current, admitted


def test_coverage_is_produced_from_original_cells_and_canonical_history(tmp_path):
    owner, timing, origin, policy, envelope, stamp, state, _, admitted = coverage_owner(tmp_path)
    result = owner.current_coverage(envelope, policy.maps[0], policy.robots[0][1], timing, origin, 1_002_000_000)
    assert type(result) is Ok
    assert result.value.sources == ((0, stamp),) and result.value.sources[0][1] is stamp
    assert result.value.valid_until_ns == 1_101_000_000
    assert len(admitted) == 3 and admitted[1][0].received_ns == stamp.received_ns
    assert len(result.value.estimates) == 2
    state(3, 1_102_000)
    assert owner.current_coverage(envelope, policy.maps[0], policy.robots[0][1], timing, origin,
                                  1_102_000_000) == Error(Code.NOT_READY)


@pytest.mark.parametrize('fault', ['replacement', 'reset', 'unproved', 'unknown', 'missing'])
def test_coverage_refuses_missing_or_replaced_proof(tmp_path, fault):
    owner, timing, origin, policy, envelope, _, _, current, _ = coverage_owner(tmp_path)
    certificate, coverage = policy.maps[0], policy.robots[0][1]
    if fault == 'replacement': current[0] = False
    if fault == 'reset': origin = replace(origin, host_odom_epoch=2)
    if fault == 'unproved': coverage = replace(coverage, beam_radius_m=.001)
    if fault == 'unknown': envelope = Envelope(replace(envelope.space, x0_m=2.), b'\x01')
    if fault == 'missing': coverage = None
    result = owner.current_coverage(envelope, certificate, coverage, timing, origin, 1_002_000_000)
    assert type(result) is Error and result.code in (Code.STALE, Code.NOT_READY)


@pytest.mark.parametrize('x,position_error,accepted', [
    (-.01, .001, False), (.20, .001, True), (.46, .001, False),
    (.02, .03, False), (.43, .03, False)])
def test_finite_beam_caps_contain_whole_cell_under_translation_error(tmp_path, x, position_error, accepted):
    owner, timing, origin, policy, envelope, _, _, _, _ = coverage_owner(tmp_path)
    certificate = replace(policy.maps[0], position_error_m=position_error)
    envelope = Envelope(replace(envelope.space, x0_m=x), b'\x01')
    result = owner.current_coverage(envelope, certificate, policy.robots[0][1], timing, origin, 1_002_000_000)
    assert (type(result) is Ok) is accepted


def test_shared_owner_captures_published_bytes_and_revision_fence(tmp_path):
    source = capture(tmp_path/'source', [observation(1)])
    selection = workspace(tmp_path, [source])
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path/'capture', shared_workspace=selection, timing_policy=CLOCK)
        await server.start('127.0.0.1', 0)
        try:
            async with asyncio.timeout(5):
                while server.shared_maps.published is None:
                    await asyncio.sleep(.01)
            owner = server.shared_maps
            revision = owner.published
            policy = write_policy(tmp_path/'evidence.json', evidence_document(snapshot().revision,
                frame='odom/r1', digest=revision.digest.hex()))
            result = owner.planning_capture('000000000001', policy, 1_000_000_000)
            assert type(result) is Ok
            assert result.value.cells is revision.occupancy
            assert result.value.identity.transforms and result.value.transforms[0].evidence
            assert owner.select(replace(selection, alignments=(replace(selection.alignments[0], pose=(.1, 0., 0.)),))) == Ok(None)
            assert type(owner.planning_capture('000000000001', policy, 1_000_000_000)) is Error
        finally:
            assert (await server.close()).settled
    asyncio.run(run())


def test_actual_api_and_host_supervisor_reload_never_grant_missing_robot(tmp_path, monkeypatch):
    monkeypatch.setenv('RRV2_CLIENT_API', '1')
    monkeypatch.setenv('RRV2_CLIENT_TOKEN', 'k'*32)
    monkeypatch.setenv('RRV2_CLIENT_PORT', '0')
    source = capture(tmp_path/'source', [observation(1)])
    selection = workspace(tmp_path, [source])
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path/'capture', shared_workspace=selection, timing_policy=CLOCK)
        await server.start('127.0.0.1', 0)
        client = None
        try:
            deadline = time.monotonic()+5
            while server.shared_maps.published is None and time.monotonic() < deadline:
                await asyncio.sleep(.01)
            revision = server.shared_maps.published
            assert revision is not None
            path = tmp_path/'supervisor-evidence.json'
            path.write_text(json.dumps(evidence_document(snapshot().revision, frame=revision.transforms[0][1],
                digest=revision.digest.hex(), utc=time.time_ns())))
            assert type(server.reload_navigation_evidence(path,
                expected=server.navigation_evidence_status().value['target']['token'])) is Ok
            assert server.lifecycle.policy is CLOCK
            assert type(server.shared_maps.planning_capture('000000000001', server.navigation_runtime.policy,
                                                           time.monotonic_ns())) is Ok
            service = server._services._started[-1]
            client = (await connect(service.endpoint, 'k'*32)).value
            assert await client.navigation_readiness(1) == Error(Code.NOT_READY)
            operation = '1'*32
            result = await client.navigate(1, operation, {}, Pose2(0., 0., 0.))
            assert type(result) is Ok and result.value['phase'] == 'held'
            assert await client.navigate(1, operation, {}, Pose2(0., 0., 0.)) == result
            assert await client.navigate(1, operation, {}, Pose2(.1, 0., 0.)) == Error(Code.CONFLICT)
            status = await client.navigation_status(1, operation)
            assert type(status) is Ok and status.value['query_id'] != operation
            assert (await client.navigation_cancel(1, operation)).value['phase'] == 'cancelled'
            path.write_text('{}')
            assert server.reload_navigation_evidence(path) == Error(Code.INVALID)
            assert server.navigation_runtime.policy is None
            assert type(await client.list_robots()) is Ok
        finally:
            if client is not None: await client.close()
            assert (await server.close()).settled
            assert server.recorder.worker.process.exitcode is not None
            assert server.shared_maps.inventory['children'] == 0
    asyncio.run(run())
