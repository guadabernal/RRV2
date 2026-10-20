import asyncio
from dataclasses import replace
import struct
import time

import pytest

from test_origin_publication import fixture, sample
from rrv2.control.configuration import ConfigTransactions
from rrv2.protocol import feature_wire
from rrv2.protocol.contracts import Frame
from rrv2.protocol.features import Sample, SampleStamp
from rrv2.protocol.lifecycle import (PreOriginState, LifecycleEvent, LifecycleRequest,
                                     RequestId, ResetEvidence, ZERO_REVISION)
from rrv2.protocol.types import Code, Error, Ok, Stamp
from rrv2.runtime.server import FleetServer


def pre_origin(peer, acquisition=1):
    return PreOriginState(peer.source.identity, acquisition, 100, 10, time.monotonic_ns(),
                          struct.pack('<iibbBBII', 0, 0, 0, 0, 0, 3, 0, 0))


def test_zero_epoch_decoder_is_a_separate_control_value():
    _, peer, _, _ = fixture()
    value = pre_origin(peer)
    kind, payload = feature_wire.encode_event(value)
    i = value.identity
    frame = Frame(kind, i.robot_id, i.session_id, 1, value.serialized_ms, payload, 2, i.boot_id)
    decoded = feature_wire.decode_event(frame, i, value.received_ns, lifecycle=True)
    assert decoded == value and type(decoded) is PreOriginState
    assert not hasattr(decoded, 'stamp') and not isinstance(decoded, Sample)
    with pytest.raises(ValueError):
        SampleStamp(1, 100, ZERO_REVISION, 0)
    with pytest.raises(ValueError):
        Stamp(i, 'state', 1, 100, 10, 10, None, None, ZERO_REVISION, 0)
    for kind, changed in [(2, payload[:16] + struct.pack('<I', 1) + payload[20:]),
                          (7, payload[:64] + bytes(45)), (3, payload[:64] + b'\0')]:
        with pytest.raises(ValueError):
            feature_wire.decode_event(replace(frame, kind=kind, payload=changed), i, lifecycle=True)
    with pytest.raises(ValueError):
        feature_wire.decode_event(frame, i, lifecycle=False)


@pytest.mark.parametrize('fault', [None, 'missing_status', 'stale_status', 'early_state',
                                  'moving', 'prior_origin', 'prior_sample', 'wrong_source', 'replacement',
                                  'failed_reset', 'repeated_acquisition'])
def test_only_current_unconfigured_status_and_original_state_reach_raw_control(fault):
    async def run():
        owner, peer, session, _ = fixture()
        server = owner.server
        server.lifecycle = owner
        value = pre_origin(peer)
        now = value.received_ns
        request = LifecycleRequest(peer.source.identity, 'status', RequestId(b'q'*16))
        peer.pending['operation'] = request, asyncio.get_running_loop().create_future(), now-2
        current = LifecycleEvent(peer.source.identity, 'status', request.id,
            result=ResetEvidence(), current_epoch=0, phase='failed', received_ns=now-1)
        peer.receive(current)
        transactions = ConfigTransactions(current=lambda i: i == peer.source.identity,
                                         publish=lambda *_: Ok(None))
        server.control.configurations = transactions
        server.control._bind_config = lambda _: Ok(None)
        if fault == 'missing_status': peer.current_status = None
        if fault == 'stale_status': peer.current_status = replace(current, received_ns=now-400_000_000)
        if fault == 'early_state': value = replace(value, received_ns=now-2)
        if fault == 'moving': value = replace(value, payload=struct.pack('<iibbBBII', 0, 0, 1, 0, 0, 3, 0, 0))
        if fault == 'prior_origin': peer.observed_origin = True
        if fault == 'prior_sample':
            server.transport.negotiated_identity = lambda _: peer.source.identity
            assert await FleetServer._receive_feature(server, session,
                sample(peer, session.config_snapshot.revision, 1, 100)) == Ok(None)
        if fault == 'wrong_source': value = replace(value, identity=replace(value.identity, boot_id=99))
        if fault == 'replacement': server.transport.connection_generation = lambda _: Ok(2)
        if fault == 'failed_reset':
            peer.receive(LifecycleEvent(peer.source.identity, 'epoch',
                result=ResetEvidence(Code.FAILED, 1, 10, 0, session.config_snapshot.revision),
                current_epoch=1, phase='failed'))
        result = await FleetServer._receive_feature(server, session, value)
        assert result == Ok(None)
        raw = transactions.raw_state(peer.source.identity)
        if fault in (None, 'moving', 'repeated_acquisition'):
            assert raw.acquired_us == value.acquired_us and raw.received_ns == value.received_ns
            assert raw.revision == ZERO_REVISION
            assert transactions.stopped(peer.source.identity) == (fault != 'moving')
            if fault == 'repeated_acquisition':
                assert transactions.observe_pre_origin(value) == Error(Code.STALE)
        else:
            assert raw is None
        assert not peer.open and peer.origin is None
        assert session.estimation.snapshot_estimate() is None
        assert not peer.pose_stamps
    asyncio.run(run())
