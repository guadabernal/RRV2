"""Stopped opt-in host policy and reusable version-aware fixtures."""
from dataclasses import replace
from pathlib import Path
import struct
import sys
import pytest
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'host'));sys.path.insert(0,str(ROOT/'host/tests/fixtures/wire'))
from peers import Peer
import fleet_protocol as wire
from rrv2.protocol.session import Credentials, ProtocolContext, create_policy, credential_field
from rrv2.protocol.negotiation import PolicyOptions, select_offer, IMPLEMENTED_FEATURES
from rrv2.protocol.contracts import Offer, Frame, UPGRADE_CAPABILITY, decode_frame
from rrv2.protocol.types import Ok, Error, Code, LegacyIdentity, Identity, Revision
from rrv2.protocol.features import MotionRequest, RequestMeta, SampleStamp
from rrv2.protocol import feature_wire

P=Peer();V=Peer(version=2)
def context(identity=P.identity,now=1000,stopped=False,caps=UPGRADE_CAPABILITY|3,received_ns=None):
    return ProtocolContext(identity,True,stopped,now,5000,None,caps,received_ns)
def seal(f):
    span=credential_field(f)
    return Ok(replace(f,payload=f.payload if span is None else f.payload[:span.start]+b'0'*32+f.payload[span.stop:]))
def policy(mode='prefer_v2',features=1,required=0):return create_policy(Credentials(lambda _:True,seal),PolicyOptions(mode,features,required))
def send(p,d):
    frames=[]
    for a in d.actions:
        if a.kind=='send':
            encoded=p.encode(a.frame);assert isinstance(encoded,Ok)
            frames.append(decode_frame(encoded.value,allow_v2=True))
        elif a.kind=='set_version':assert isinstance(p.select_version(a.frame),Ok)
    return frames

def upgrade(p):
    assert [a.kind for a in p.begin(context()).actions]==['defer_start']
    assert isinstance(p.encode(P.command(1,0)),Ok)
    d=p.received(context(),P.ack(2,1));assert d.dispatch_legacy
    assert send(p,d)[0].payload[0]==2
    d=p.received(context(),P.ack(3,2));assert d.dispatch_legacy
    assert not p.tick(context()).actions
    assert send(p,p.tick(context(stopped=True)))[0].payload[0]==6
    assert p.received(context(),P.ack(4,3)).mode=='negotiating'
    assert p.header_size(V.offer(5).encode()[:26])==Ok(34)
    send(p,p.received(context(),V.offer(5,p.options.supported,p.options.required)))
    assert send(p,p.tick(context(identity=V.identity)))[0].kind==8
    d=p.received(context(identity=V.identity),V.ack(6,4))
    assert d.mode=='active' and [a.kind for a in d.actions]==['resume_start'] and not d.dispatch_legacy
    return p

@pytest.mark.parametrize('mode',['legacy','prefer_v2','require_v2'])
@pytest.mark.parametrize('device_upgrade',[False,True])
def test_old_new_compatibility_matrix(mode,device_upgrade):
    p=create_policy(Credentials(lambda _:True,seal),PolicyOptions(mode,0,0))
    c=context(caps=3|(UPGRADE_CAPABILITY if device_upgrade else 0))
    d=p.begin(c)
    assert d.mode==('legacy' if mode=='legacy' or mode=='prefer_v2' and not device_upgrade else 'closed' if not device_upgrade else 'negotiating')
    if d.mode=='legacy':
        encoded=p.encode(P.command(1,0));assert isinstance(encoded,Ok)
        assert encoded.value==replace(P.command(1,0),payload=wire.COMMAND_DATA.pack(0,0,0,0,b'0'*32)).encode()
        assert isinstance(p.header_size(V.offer(1).encode()[:26]),Error)

def test_complete_upgrade_requires_stop_ack_fresh_evidence_and_no_legacy_resume():upgrade(policy())

@pytest.mark.parametrize('caps',[3,19])
def test_unknown_optional_required_and_dependency_selection(caps):
    opts=PolicyOptions('prefer_v2',IMPLEMENTED_FEATURES,1)
    offer=select_offer(opts,Offer(2,2,IMPLEMENTED_FEATURES|(1<<63)),caps)
    assert not offer.supported&(1<<63)
    assert bool(offer.supported&16)==bool(caps&16)
    for peer in (Offer(2,2,(1<<63)|1,1<<63),Offer(1,3,1),Offer(2,2,0)):
        with pytest.raises(ValueError):select_offer(opts,peer,caps)
    # A peer's optional feature without its dependencies is removed, never invented.
    assert select_offer(PolicyOptions('prefer_v2',15),Offer(2,2,4),3).supported==0
    with pytest.raises(ValueError):select_offer(PolicyOptions('prefer_v2',15),Offer(2,2,4,4),3)
    for mask in (2,4,64,128,1024):
        with pytest.raises(ValueError):PolicyOptions('prefer_v2',mask)

@pytest.mark.parametrize('phase',['welcome','stop_ack','stopped','offer_ack','offer_v2','confirm'])
def test_one_total_timeout_no_fallback(phase):
    p=policy();p.begin(context());p.encode(P.command(1,0))
    if phase!='welcome':send(p,p.received(context(),P.ack(2,1)))
    if phase in ('stopped','offer_ack','offer_v2','confirm'):p.received(context(),P.ack(3,2))
    if phase in ('offer_ack','offer_v2','confirm'):send(p,p.tick(context(stopped=True)))
    if phase in ('offer_v2','confirm'):p.received(context(),P.ack(4,3))
    if phase=='confirm':send(p,p.received(context(),V.offer(5)));send(p,p.tick(context(identity=V.identity)))
    assert p.phase==phase
    assert p.tick(context(identity=p.identity,now=5_001_000)).mode=='closed'
    assert p.version==(2 if phase=='confirm' else 1)

@pytest.mark.parametrize('bad',[P.ack(2,99),P.ack(2,1,1),replace(P.ack(2,1),robot_id=2),V.ack(2,1)])
def test_upgrade_rejection_wrong_ack_identity_version(bad):
    p=policy();p.begin(context());p.encode(P.command(1,0))
    assert p.received(context(),bad).mode=='closed'

def test_sequence_wrap_replay_and_wrong_boot():
    p=upgrade(policy());p.rx_seq=0xfffffffe
    assert p.received(context(identity=V.identity),V.ack(0xffffffff,20)).mode=='active'
    assert p.received(context(identity=V.identity),V.ack(0,21)).mode=='active'
    assert p.received(context(identity=V.identity),V.ack(0,21)).mode=='closed'
    p=upgrade(policy())
    assert p.received(context(identity=V.identity),replace(V.ack(7,22),boot_id=100)).mode=='closed'

def test_capability_gate_and_outgoing_sequence_owner():
    p=upgrade(policy());r=MotionRequest(RequestMeta(V.identity,999),'stop',0,0,0,0,bytes(32))
    frame=p.encode_request(r);assert isinstance(frame,Ok) and frame.value.seq==5
    assert isinstance(p.encode(frame.value),Ok)
    assert p.encode_request(r).value.seq==6  # request's incoming sequence is not reused
    drive=replace(r,opcode='drive',owner_id=1,authority_epoch=2,config_epoch=3,observed_state_id=4,active_hash=bytes([1])*32,left=1,lease_ms=300)
    assert p.encode_request(drive)==Error(Code.UNSUPPORTED)
    assert p.encode_request(replace(r,meta=RequestMeta(Identity(1,100,10),3)))==Error(Code.STALE)

def test_measurement_stream_replay_and_host_receipt_time():
    p=upgrade(policy());payload=feature_wire.encode_measurement(2,bytes(20),SampleStamp(1,100,Revision(0,0,bytes(32))))
    d=p.received(context(identity=V.identity,now=2000,received_ns=2_000_001),V.frame(2,7,payload))
    assert d.actions[0].event.stamp.received_ns==2_000_001
    assert d.actions[0].event.stamp.acquired_us==100
    assert p.received(context(identity=V.identity,now=2001),V.frame(2,8,payload)).mode=='closed'

def test_seal_cannot_change_envelope_or_noncredential_bytes():
    p=policy();p.begin(context());p._credentials=Credentials(lambda _:True,lambda f:Ok(replace(f,seq=8)))
    assert isinstance(p.encode(P.command(1,0)),Error)

def test_native_real_policy_exchange_and_freshness(tmp_path):
    import shutil,subprocess
    binary=tmp_path/'negotiation'
    result=subprocess.run([shutil.which('clang++') or shutil.which('g++'),'-std=c++11','-Wall','-Wextra','-Werror',
        '-fsanitize=address,undefined','-I',str(ROOT/'include'),str(ROOT/'host/tests/fixtures/wire/negotiation.cpp'),'-o',str(binary)],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    result=subprocess.run([str(binary)],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    assert 'negotiated-state=' in result.stdout
