import asyncio
from dataclasses import replace
import hashlib
from pathlib import Path
import sys
import time
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'contracts'))
from test_config_publication import snapshot

import fleet_protocol as wire
from rrv2.control.authority import Authority
from rrv2.estimation.odometry import Odometry
from rrv2.estimation.state import EstimationState
from rrv2.config import Profile
from rrv2.config.schema import canonical_bytes
from rrv2.mapping.state import MappingState
from rrv2.protocol.lifecycle import ResetEvidence
from rrv2.protocol.types import Code, Error, Identity, Ok, ResetBarrier, Stamp, thaw_json
from rrv2.protocol.features import Sample
from rrv2.protocol.map_query import MapQueryPort, Readiness
from rrv2.runtime.lifecycle import Lifecycle, Peer
from rrv2.runtime.timing import Source
from test_timing import POLICY


def fixture():
    identity = Identity(1, 2, 3)
    config = snapshot()
    document = thaw_json(config.resolved)
    def test_evidence(value):
        if isinstance(value, dict):
            if 'status' in value and 'reference' in value:
                value['status'] = 'validated'
                value['reference'] = 'synthetic-host-unit-test'
            for child in value.values(): test_evidence(child)
        elif isinstance(value, list):
            for child in value: test_evidence(child)
    test_evidence(document)
    canonical = canonical_bytes(document)
    config = replace(config, readiness='active', resolved=document, canonical=canonical,
        revision=replace(config.revision, config_epoch=1, active_hash=hashlib.sha256(canonical).digest()))
    estimator = EstimationState(Odometry(Profile()))
    estimator.bind_config(config)
    mapping = MappingState()
    mapping.bind_config(config)
    session = SimpleNamespace(key='000000000001', robot_id=1, estimation=estimator, mapping=mapping,
                              profile=Profile(), config_snapshot=config)
    transport = SimpleNamespace(current=lambda s, i: s is session and i == identity,
                                connection_generation=lambda s: Ok(1))
    query = MapQueryPort(lambda _: Ok(Readiness(False, Code.NOT_READY, 0, 'world', 0)),
                         lambda *_: Error(Code.NOT_READY), lambda *_: Error(Code.NOT_READY))
    server = SimpleNamespace(sessions={session.key: session}, transport=transport,
        _map_queries=query, control=SimpleNamespace(authority=Authority()))
    owner = Lifecycle(server, POLICY)
    peer = Peer(owner, session, Source('a'*32, 1, identity))
    owner.peers[1] = peer
    evidence = ResetEvidence(None, 1, 900, 1000, config.revision)
    peer.evidence = evidence
    return owner, peer, session, evidence


def sample(peer, revision, seq, tick, stream='state'):
    payload = (wire.STATE_DATA.pack(0, 0, 0, 0, -40, 3, 200000, 0) if stream == 'state' else
               wire.IMU_DATA.pack(0, 0., 0., 0., 1., 0., 0., 0., 0., 0., 9.8, 0))
    return Sample(Stamp(peer.source.identity, stream, seq, tick, 0, time.monotonic_ns(),
                        None, None, revision, 1), 0, stream, payload)


def test_canonical_state_pose_age_cannot_be_refreshed_by_imu_or_copied_stamp():
    async def run():
        owner, peer, session, evidence = fixture()
        assert type(await owner.publish(peer, evidence)) is Ok
        origin = peer.origin
        first = sample(peer, evidence.revision, 1, 1100)
        assert type(session.estimation.receive_feature(first)) is Ok
        canonical = session.estimation.snapshot_estimate()
        assert peer.observe_state(canonical) == Ok(None)
        assert peer.accepts(first.stamp)
        now = first.stamp.received_ns
        assert peer.timing.add(now-100_000, now, 1100, 1100, 1) == Ok(None)
        first_age = peer.acquisition_age_ns(canonical.stamp, now)
        assert type(first_age) is Ok
        assert peer.acquisition_age_ns(replace(canonical.stamp), now) == Error(Code.STALE)
        newer = sample(peer, evidence.revision, 1, 1200, 'imu')
        session.estimation.receive_feature(newer)
        assert session.estimation.snapshot_estimate() is canonical
        assert peer.acquisition_age_ns(newer.stamp, now) == Error(Code.STALE)
        second = sample(peer, evidence.revision, 2, 1300)
        session.estimation.receive_feature(second)
        assert peer.observe_state(session.estimation.snapshot_estimate()) == Ok(None)
        assert peer.acquisition_age_ns(canonical.stamp, now+200_000).value >= first_age.value+200_000
        assert origin.planner._acquisition_age == peer.acquisition_age_ns
        peer.close_admission()
        assert not peer.accepts(first.stamp)
        assert peer.acquisition_age_ns(canonical.stamp, now) == Error(Code.NOT_READY)
        assert not origin.planner.readiness(1).ready
    asyncio.run(run())


def test_pose_provenance_capacity_expires_without_replacing_general_clock_source():
    async def run():
        owner, peer, session, evidence = fixture()
        await owner.publish(peer, evidence)
        first = None
        for n in range(1, 130):
            state = sample(peer, evidence.revision, n, 1100+n)
            session.estimation.receive_feature(state)
            estimate = session.estimation.snapshot_estimate()
            if first is None: first = estimate
            peer.observe_state(estimate)
        assert len(peer.pose_stamps) == 128
        assert peer.acquisition_age_ns(first.stamp, first.stamp.received_ns) == Error(Code.STALE)
        now = first.stamp.received_ns
        assert peer.timing.add(now-100_000, now, 1101, 1101, 1) == Ok(None)
        assert type(peer.timing.acquisition_age_ns(first.stamp, now)) is Ok
    asyncio.run(run())


def test_prepared_estimator_preserves_acquisition_floor():
    owner, peer, session, evidence = fixture()
    first = sample(peer, evidence.revision, 5, 1100)
    session.estimation.receive_feature(first)
    replacement, commit = session.estimation.prepare_origin()
    assert session.estimation.snapshot_estimate() is not None
    commit()
    assert replacement.snapshot() is None
    assert session.estimation.receive_feature(first) == Error(Code.STALE)


def test_reset_barrier_commit_does_not_recheck_time_or_clear_replacement():
    identity = Identity(1, 2, 3)
    revision = snapshot().revision
    now = [100]
    authority = Authority(now_ns=lambda: now[0])
    raw = SimpleNamespace(revision=revision, acquired_us=10, received_ns=100, pwm_left=0, pwm_right=0)
    def bind(generation):
        return authority.bind(identity, generation, revision, None, lambda: True, lambda: raw)
    token = object()
    assert bind(token) == Ok(None)
    peer = authority._peers[1]
    barrier = ResetBarrier(1, revision)
    peer.barrier, peer.stop_us = barrier, 9
    finish = authority.prepare_reset_finish(identity, barrier)
    assert type(finish) is Ok
    now[0] += 1_000_000_000
    finish.value()
    assert peer.barrier is None and peer.grant is None
    now[0] = 100
    peer.barrier = barrier
    finish = authority.prepare_reset_finish(identity, barrier)
    successor = ResetBarrier(2, revision)
    peer.barrier = successor
    finish.value()
    assert peer.barrier is successor
    peer.barrier = barrier
    finish = authority.prepare_reset_finish(identity, barrier)
    assert bind(object()) == Ok(None)
    replacement = authority._peers[1]
    replacement.barrier = successor
    finish.value()
    assert replacement.barrier is successor


def test_stalled_worker_completion_cannot_publish_new_origin(tmp_path):
    async def run():
        owner, peer, session, evidence = fixture()
        assert type(await owner.publish(peer, evidence)) is Ok
        old = peer.origin
        prepared = owner.prepare(peer)
        peer.close_admission()
        entered, released = asyncio.Event(), asyncio.Event()
        async def retire():
            entered.set()
            await released.wait()
            return SimpleNamespace(settled=True)
        session.mapping.retire_origin = retire
        pending = asyncio.create_task(owner.publish(peer, evidence, prepared))
        await entered.wait()
        assert peer.origin is old and not peer.open
        peer.evidence = replace(evidence, epoch=2)
        released.set()
        assert await pending == Error(Code.STALE)
        assert peer.origin is old and not peer.open
    asyncio.run(run())


def test_origin_generation_is_reserved_before_publication_and_never_reused():
    async def run():
        owner, peer, session, evidence = fixture()
        abandoned = owner.prepare(peer)
        prepared = owner.prepare(peer)
        assert peer.origin is None
        assert type(await owner.publish(peer, evidence, prepared)) is Ok
        origin = peer.origin
        assert origin.host_origin_generation == 2
        assert origin.native.epoch == 1
        assert await owner.publish(peer, evidence, abandoned) == Error(Code.STALE)
        assert peer.origin is origin
        owner.origin_generation = 2**64 - 1
        assert await owner.publish(peer, evidence) == Error(Code.NOT_READY)
        assert peer.origin is origin
    asyncio.run(run())
