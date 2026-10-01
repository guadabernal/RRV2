"""Shared keepalive provider; actual transport scheduling remains T07b."""
import asyncio
from dataclasses import replace
from pathlib import Path
import importlib.util
import shutil
import subprocess
import pytest

from test_negotiation import P, V, context, policy, seal, upgrade
from rrv2.protocol.session import Credentials, create_policy
from rrv2.protocol.contracts import (Frame, Offer, KEEPALIVE_CAPABILITY, KEEPALIVE_FEATURE,
                                     UPGRADE_CAPABILITY, decode_frame)
from rrv2.protocol.negotiation import PolicyOptions, select_offer
from rrv2.protocol.types import Code, Error, Ok
import fleet_protocol as wire

ROOT = Path(__file__).resolve().parents[3]


def legacy_ready(cap=True):
    p = create_policy(Credentials(lambda _: True, seal))
    c = context(caps=3 | (KEEPALIVE_CAPABILITY if cap else 0))
    assert p.begin(c).dispatch_legacy
    assert p.heartbeat(c, 1) == Error(Code.NOT_READY if cap else Code.UNSUPPORTED)
    assert isinstance(p.encode(P.command(1, wire.WELCOME)), Ok)
    initial = p.received(c, P.ack(2, 1))
    assert initial.dispatch_legacy and not initial.actions
    return p, c


def active(features=KEEPALIVE_FEATURE):
    p = upgrade(policy(features=features))
    return p, context(identity=V.identity, now=1000)


@pytest.mark.parametrize('version', [1, 2])
def test_canonical_heartbeat_sealing_and_own_ack_has_no_owner_effect(version):
    p, c = legacy_ready() if version == 1 else active()
    seq = 5
    original = p.heartbeat(c, seq)
    assert isinstance(original, Ok)
    assert original.value.payload == bytes(37 if version == 1 else 93)
    assert original.value.uptime_ms == 0 and original.value.seq == seq
    assert p.heartbeat(c, seq+1) == Error(Code.BUSY)
    sealed = p.encode(original.value)
    assert isinstance(sealed, Ok)
    frame = decode_frame(sealed.value, allow_v2=True)
    assert frame.payload[5:37] == b'0'*32 if version == 1 else frame.payload[1:33] == b'0'*32
    assert original.value.payload == bytes(len(original.value.payload))
    d = p.received(c, (P if version == 1 else V).ack(7, seq))
    assert not d.dispatch_legacy and d.actions == ()
    assert d.mode == ('legacy' if version == 1 else 'active')
    assert isinstance(p.heartbeat(replace(c, now_us=2000), seq+1), Ok)


@pytest.mark.parametrize('version', [1, 2])
def test_absent_capability_never_builds_probe(version):
    p, c = legacy_ready(False) if version == 1 else active(3)
    assert p.heartbeat(c, 5) == Error(Code.UNSUPPORTED)
    assert p._hb_pending is None and p._hb_retired == ()


@pytest.mark.parametrize('version', [1, 2])
def test_pending_timeout_late_ack_and_retention_are_bounded(version):
    p, c = legacy_ready() if version == 1 else active()
    peer = P if version == 1 else V
    for n in range(20):
        c = replace(c, now_us=1000+n*5_000_000)
        assert isinstance(p.heartbeat(c, 5+n), Ok)
        assert p.heartbeat(replace(c, now_us=c.now_us+4_999_999), 6+n) == Error(Code.BUSY)
        assert len(p._hb_retired) <= 8
    assert p._hb_retired == tuple(range(16,24))
    # The old reply cannot clear the newer operation or reach a feature owner.
    d = p.received(c, peer.ack(30, 20))
    assert not d.actions and not d.dispatch_legacy and p._hb_pending[0] == 24
    d = p.received(c, peer.ack(31, 24))
    assert not d.actions and not d.dispatch_legacy and p._hb_pending is None
    assert p.heartbeat(c, 24) == Error(Code.STALE)


@pytest.mark.parametrize('version', [1, 2])
@pytest.mark.parametrize('fault', ['identity', 'boot', 'failure', 'replay', 'clock'])
def test_bad_correlated_ack_fails_closed_without_owner_dispatch(version, fault):
    p, c = legacy_ready() if version == 1 else active()
    peer = P if version == 1 else V
    assert isinstance(p.heartbeat(c, 5), Ok)
    frame = peer.ack(7, 5)
    if fault == 'identity': frame = replace(frame, session_id=11)
    if fault == 'boot': frame = replace(frame, boot_id=100)
    if fault == 'failure': frame = peer.ack(7, 5, 1)
    if fault == 'clock': c = replace(c, now_us=999)
    if fault == 'replay':
        assert not p.received(c, frame).dispatch_legacy
    d = p.received(c, frame)
    assert d.mode == 'closed' and not d.dispatch_legacy
    assert all(a.kind == 'close' for a in d.actions)


@pytest.mark.parametrize('version', [1, 2])
def test_cancelled_reservation_and_reused_identity_do_not_reuse_correlation(version):
    p, c = legacy_ready() if version == 1 else active()
    seq = p.heartbeat(c, 5).value.seq  # cancelled before any encode/write
    assert p.heartbeat(c, seq) == Error(Code.BUSY)
    assert p.heartbeat(replace(c, now_us=c.now_us+5_000_000), seq) == Error(Code.STALE)
    p.close()
    assert isinstance(p.heartbeat(c, 6), Error) and p._hb_pending is None
    replacement, fresh = legacy_ready() if version == 1 else active()
    assert isinstance(replacement.heartbeat(fresh, 5), Ok)
    assert p._hb_pending is None  # state is per policy instance, never keyed by reused wire IDs


@pytest.mark.parametrize('bad', [-1, True, 2**32, '1'])
def test_invalid_sequence_does_not_reserve(bad):
    p,c = active()
    assert p.heartbeat(c,bad)==Error(Code.INVALID) and p._hb_pending is None


def test_heartbeat_capability_is_independent_and_unknown_required_stays_rejected():
    bit = KEEPALIVE_FEATURE
    for mask in (bit, bit|3, bit|15):
        opts=PolicyOptions('prefer_v2',mask,bit)
        assert select_offer(opts,Offer(2,2,mask),3).supported==mask
        with pytest.raises(ValueError): select_offer(opts,Offer(2,2,mask&~bit),3)
    opts=PolicyOptions('prefer_v2',bit|3)
    assert select_offer(opts,Offer(2,2,3),3).supported==3
    assert select_offer(PolicyOptions('prefer_v2',3),Offer(2,2,bit|3),3).supported==3
    with pytest.raises(ValueError): select_offer(opts,Offer(2,2,(1<<10)|bit,1<<10),3)


def test_provider_has_no_scheduler_and_does_not_resume_during_negotiation():
    p=policy(features=KEEPALIVE_FEATURE)
    assert p.heartbeat(context(),1)==Error(Code.NOT_READY)
    p.begin(context())
    assert p.heartbeat(context(),1)==Error(Code.NOT_READY)
    assert not p.tick(context()).actions
    p,c=active()
    for n in range(1,41):
        assert not p.tick(replace(c,now_us=1000+n*1_000_000)).actions
    assert p._hb_pending is None


def test_actual_captured_writer_fences_heartbeat_after_reused_id_replacement(tmp_path):
    from test_authority_provider import opened, close
    from test_negotiated_runtime import Session, Profile, Writer
    async def run():
        server,r,w,t,s=await opened(tmp_path,KEEPALIVE_FEATURE|3)
        try:
            policy=server.transport._policies[id(s)][0]
            frame=policy.heartbeat(server.transport._context(s),s.tx_seq+1).value
            replacement=Session(s.robot_id,s.session_id,Writer(),Profile(),3,'replacement','fake',1,0)
            server.registry.register(replacement)
            before=len(w.frames)
            with pytest.raises(wire.WireError,match='stale'):
                await server.transport._write_frame(s,frame,fence=V.identity)
            assert len(w.frames)==before and not replacement.writer.closed
        finally: await close(server,r,w,t)
    asyncio.run(run())


def test_actual_native_shared_keepalive_and_held_authority_untouched(tmp_path):
    binary=tmp_path/'transport-heartbeat'
    result=subprocess.run([shutil.which('clang++') or shutil.which('g++'),'-std=c++11',
        '-Wall','-Wextra','-Werror','-fsanitize=address,undefined','-I',str(ROOT/'include'),
        str(ROOT/'host/tests/fixtures/wire/transport_heartbeat.cpp'),'-o',str(binary)],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    result=subprocess.run([str(binary)],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    assert result.stdout=='heartbeat provider ok\n'


# Reuse the actual native owner fixture without editing its existing assertions.
spec=importlib.util.spec_from_file_location('heartbeat_liveness_sdk',ROOT/'host/tests/network/test_firmware_liveness.py')
_native=importlib.util.module_from_spec(spec);spec.loader.exec_module(_native)
old_host_native=_native.binary


def test_old_host_without_heartbeat_still_hits_native_10s_idle_limit(old_host_native):
    subprocess.run([str(old_host_native),'peer-silence'],check=True,capture_output=True,text=True,timeout=10)


def test_deadline_fixture_preserves_exact_old_new_and_rejects_unknown_marker():
    from types import SimpleNamespace
    spec=importlib.util.spec_from_file_location('deadline_fixture',ROOT/'host/tests/foundation/test_host_transport_extraction.py')
    fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)
    old=([2.0,1.0,1.0],[.2,.2,.3]);new=([5.0,1.0,1.0],[5.0,5.0,.3])
    assert fixture.deadline_expectations(SimpleNamespace())==old
    assert fixture.deadline_expectations(SimpleNamespace(HOST_DEADLINES_VERSION=0))==old
    assert fixture.deadline_expectations(SimpleNamespace(HOST_DEADLINES_VERSION=1))==new
    for value in (-1,2,True,None,'1'):
        with pytest.raises(AssertionError,match='unknown host deadline'):
            fixture.deadline_expectations(SimpleNamespace(HOST_DEADLINES_VERSION=value))


@pytest.mark.parametrize('marker', [None, '0', '1', '-1', '2', 'unknown', '"1"'])
def test_native_hello_expectation_versions_are_exact(tmp_path, marker):
    source = tmp_path/'expectation.cpp'
    extra = KEEPALIVE_CAPABILITY if marker == '1' else 0
    source.write_text('''#include "protocol/contracts.h"
int main() {
#include "heartbeat_expectations.h"
  static_assert((7 | keepaliveCapability) == EXPECTED_BASE, "base");
  static_assert((7 | keepaliveCapability | fleet_contract::UPGRADE_CAPABILITY) ==
                (EXPECTED_BASE | fleet_contract::UPGRADE_CAPABILITY), "upgrade");
  static_assert((7 | keepaliveCapability | fleet_contract::UPGRADE_CAPABILITY |
                fleet_contract::CAMERA_CAPABILITY) == (EXPECTED_BASE |
                fleet_contract::UPGRADE_CAPABILITY | fleet_contract::CAMERA_CAPABILITY), "camera");
}
''')
    command = [shutil.which('clang++') or shutil.which('g++'), '-std=c++11',
        '-Wall', '-Wextra', '-Werror', '-I', str(ROOT/'include'), '-I',
        str(ROOT/'host/tests/fixtures/wire'), f'-DEXPECTED_BASE={7 | extra}']
    if marker is not None:
        command.append(f'-DRRV2_NETWORK_KEEPALIVE_VERSION={marker}')
    result = subprocess.run(command+[str(source), '-o', str(tmp_path/'expectation')],
                            capture_output=True, text=True)
    if marker in (None, '0', '1'):
        assert result.returncode == 0, result.stderr
        subprocess.run([str(tmp_path/'expectation')], check=True)
    else:
        assert result.returncode != 0
