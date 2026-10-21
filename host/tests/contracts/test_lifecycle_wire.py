"""Native/Python byte equality and explicit negotiation boundaries."""
from dataclasses import replace
from pathlib import Path
import shutil
import struct
import subprocess

import pytest

from rrv2.protocol.contracts import ContractError, Frame, LIFECYCLE_FEATURE
from rrv2.protocol.feature_wire import encode_request, decode_request, encode_event, decode_event, encode_measurement
from rrv2.protocol.features import SampleStamp
from rrv2.protocol.lifecycle import LifecycleRequest, LifecycleEvent, RequestId, ResetEvidence
from rrv2.protocol.negotiation import IMPLEMENTED_FEATURES, PolicyOptions, dependencies
from rrv2.protocol.session import credential_field
from rrv2.protocol.types import Code, Identity, Revision

ROOT = Path(__file__).resolve().parents[3]
IDENTITY = Identity(1, 2, 3)
ID = RequestId(bytes(range(1, 17)))
LOOKUP = RequestId(bytes(range(17, 33)))
REVISION = Revision(5, 6, bytes(range(32)))
RESULT = ResetEvidence(None, 7, 100, 110, REVISION)


@pytest.fixture(scope='module')
def native(tmp_path_factory):
    build = tmp_path_factory.mktemp('lifecycle-codec')
    source = build/'codec.cpp'
    source.write_text(r'''
#include <cassert>
#include <cstdio>
#include <vector>
#include <string>
#include "protocol/feature_wire.h"
#include "protocol/session.h"
static bool authenticated(const fleet_contract::Frame &){return true;}
static bool sealed(const fleet_contract::Frame &in,fleet_contract::Frame &out){out=in;return true;}
static void ownerHooks(){
 for(unsigned missing=0;missing<=3;++missing){
  protocol::FeatureHooks hooks;
  protocol::LifecycleHooks lifecycle={};
  if(missing!=1)lifecycle.request=[](const protocol::LifecycleRequest &,protocol::FeatureReplyBuffer &){return protocol::Result{protocol::Code::ok};};
  if(missing!=2)lifecycle.ready=[](const protocol::SampleStamp &){return true;};
  if(missing!=3)lifecycle.admitted=[](const protocol::LifecycleEvent &){};
  hooks.lifecycle=&lifecycle;
  protocol::NegotiatedState storage;
  protocol::SessionPolicy policy({authenticated,sealed});
  protocol::PolicyOptions options;options.mode=protocol::NegotiationMode::prefer_v2;options.supported=15|fleet_contract::LIFECYCLE_FEATURE;
  assert(policy.bind_features(hooks)&&policy.configure(options,storage));
  protocol::ProtocolContext ctx={};ctx.identity.kind=protocol::IdentityKind::connected;ctx.identity.connected={1,2,3};
  ctx.connect_timeout_ms=5000;ctx.capabilities=3;ctx.now_us=1000;ctx.stopped=true;
  assert(policy.begin(ctx).dispatch_legacy);ctx.authenticated=true;
  uint8_t payload[53]={};fleet_contract::Frame frame;frame.kind=5;frame.robot_id=1;frame.session_id=3;frame.seq=1;frame.payload=payload;frame.size=37;
  assert(policy.received(ctx,frame).dispatch_legacy);
  payload[0]=6;fleet_contract::Offer offer;offer.min_version=offer.max_version=2;offer.supported=options.supported|(uint64_t(1)<<10);
  assert(fleet_contract::encodeOffer(offer,payload+33,20));frame.seq=2;frame.size=53;
  const auto response=policy.received(ctx,frame);bool found=false;
  for(size_t i=0;i<response.count;++i)if(response.actions[i].frame&&response.actions[i].frame->kind==8){
   fleet_contract::Offer selected;assert(fleet_contract::decodeOffer(response.actions[i].frame->payload,20,selected));
   assert(selected.supported==(missing?15:options.supported));found=true;
  }
  assert(found);
  offer.required=uint64_t(1)<<10;fleet_contract::Offer selected;
  assert(!protocol::selectOffer(options,offer,3,selected));
 }
}
int main(int argc,char **argv){
 ownerHooks();
 assert(argc==3);std::string hex=argv[2];std::vector<uint8_t> bytes(hex.size()/2);
 for(size_t i=0;i<bytes.size();++i){unsigned n;assert(sscanf(hex.c_str()+2*i,"%2x",&n)==1);bytes[i]=uint8_t(n);}
 uint8_t out[256];size_t n=0;bool valid=false;
 if(argv[1][0]=='r'){protocol::LifecycleRequest value={};valid=protocol::lifecycle_wire::decodeRequest({bytes.data(),bytes.size()},{1,2,3},value)&&protocol::lifecycle_wire::encodeRequest(value,out,sizeof(out),n);}
 else{protocol::LifecycleEvent value={};valid=protocol::lifecycle_wire::decodeEvent({bytes.data(),bytes.size()},{1,2,3},value)&&protocol::lifecycle_wire::encodeEvent(value,out,sizeof(out),n);}
 if(!valid)return 2;
 assert(protocol::dependencies(11)==15);
 protocol::PolicyOptions options;options.mode=protocol::NegotiationMode::require_v2;options.supported=15|fleet_contract::LIFECYCLE_FEATURE;
 assert(protocol::valid(options));for(unsigned b=0;b<4;++b){auto missing=options;missing.supported&=~(uint64_t(1)<<b);assert(!protocol::valid(missing));}
 protocol::NegotiatedState unbound;protocol::FeatureHooks hooks;options.required=fleet_contract::LIFECYCLE_FEATURE;
 assert(!unbound.configure(options,{authenticated,sealed},hooks,&unbound));
 assert(fleet_contract::KNOWN_FEATURES&(uint64_t(1)<<10));assert(protocol::dependencies(10)==35);
 for(size_t i=0;i<n;++i)printf("%02x",out[i]);puts("");
}
''')
    binary = build/'codec'
    result = subprocess.run([shutil.which('clang++') or shutil.which('g++'), '-std=c++11', '-Wall', '-Wextra',
                             '-Werror', '-I', str(ROOT/'include'), str(source), '-o', str(binary)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return binary


def frame(kind, payload):
    return Frame(kind, 1, 3, 4, 5, payload, version=2, boot_id=2)


REQUESTS = [
    LifecycleRequest(IDENTITY, 'time', ID),
    LifecycleRequest(IDENTITY, 'reset', ID, expected_epoch=7, revision=REVISION),
    LifecycleRequest(IDENTITY, 'status', ID, LOOKUP),
]
EVENTS = [
    LifecycleEvent(IDENTITY, 'time', ID, current_epoch=7, received_us=100, admitted_us=110),
    LifecycleEvent(IDENTITY, 'reset', ID, result=RESULT),
    LifecycleEvent(IDENTITY, 'status', ID, LOOKUP, RESULT, 8, phase='complete'),
    LifecycleEvent(IDENTITY, 'epoch', result=RESULT, current_epoch=7, phase='complete'),
]


@pytest.mark.parametrize('value,size', list(zip(REQUESTS, [49, 97, 65])) + list(zip(EVENTS, [41, 82, 107, 66])))
def test_exact_cross_language_bytes(native, value, size):
    request = isinstance(value, LifecycleRequest)
    kind, payload = encode_request(value) if request else encode_event(value)
    assert kind == 14 and len(payload) == size
    result = subprocess.run([str(native), 'request' if request else 'event', payload.hex()], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == payload.hex()
    f = frame(kind, payload)
    decoded = decode_request(f, IDENTITY, lambda _: True) if request else decode_event(f, IDENTITY)
    assert decoded == value
    assert credential_field(f) == (slice(1, 33) if request else None)
    for malformed in (payload[:-1], payload+b'\0'):
        result = subprocess.run([str(native), 'request' if request else 'event', malformed.hex()], capture_output=True)
        assert result.returncode == 2
        with pytest.raises((ValueError, ContractError)):
            decode_request(frame(14, malformed), IDENTITY, lambda _: True) if request else decode_event(frame(14, malformed), IDENTITY)


def test_golden_requests():
    assert encode_request(REQUESTS[0])[1] == b'\0' + bytes(32) + ID.value
    assert encode_request(REQUESTS[1])[1] == b'\1' + bytes(32) + ID.value + struct.pack('<QII', 7, 5, 6) + bytes(range(32))
    with pytest.raises((ValueError, ContractError)):
        decode_request(frame(14, encode_request(REQUESTS[0])[1]), IDENTITY, lambda _: False)
    with pytest.raises(ValueError):
        replace(REQUESTS[2], lookup=ID)


@pytest.mark.parametrize('which,offset,value', [
    ('request', 0, 3), ('request', 33, 0),
    ('event', 17, 12),
])
def test_invalid_native_boundaries(native, which, offset, value):
    payload = bytearray(encode_request(REQUESTS[0])[1] if which == 'request' else encode_event(EVENTS[1])[1])
    if offset == 33:
        payload[33:49] = bytes(16)
    else:
        payload[offset] = value
    assert subprocess.run([str(native), which, payload.hex()], capture_output=True).returncode == 2
    with pytest.raises((ValueError, ContractError)):
        decode_request(frame(14, bytes(payload)), IDENTITY, lambda _: True) if which == 'request' else decode_event(frame(14, bytes(payload)), IDENTITY)


@pytest.mark.parametrize('index,offset,value', [(0, 25, 99), (1, 34, 99), (2, 50, 3), (3, 9, 2)])
def test_invalid_event_evidence(native, index, offset, value):
    raw = bytearray(encode_event(EVENTS[index])[1])
    raw[offset] = value
    assert subprocess.run([str(native), 'event', raw.hex()], capture_output=True).returncode == 2
    with pytest.raises((ValueError, ContractError)):
        decode_event(frame(14, bytes(raw)), IDENTITY)


def test_unknown_and_u64_limits(native):
    maximum = (1 << 64) - 1
    value = LifecycleEvent(IDENTITY, 'status', ID, LOOKUP, ResetEvidence(),
                           maximum, phase='failed')
    raw = encode_event(value)[1]
    assert decode_event(frame(14, raw), IDENTITY) == value
    assert subprocess.run([str(native), 'event', raw.hex()], capture_output=True, text=True).stdout.strip() == raw.hex()
    with pytest.raises(ValueError):
        replace(RESULT, epoch=1 << 64)
    with pytest.raises(ValueError):
        replace(EVENTS[0], admitted_us=99)


def test_epoch_prefix_and_feature_off_bytes():
    body = bytes(20)
    stamp = SampleStamp(9, 100, REVISION, 7)
    old = encode_measurement(2, body, stamp)
    new = encode_measurement(2, body, stamp, lifecycle=True)
    assert len(old) == 76 and len(new) == 84
    assert old[:56] == new[:56] and new[56:64] == struct.pack('<Q', 7) and old[56:] == new[64:]
    assert decode_event(frame(2, old), IDENTITY).stamp.native_epoch is None
    assert decode_event(frame(2, new), IDENTITY, lifecycle=True).stamp.native_epoch == 7
    with pytest.raises((ValueError, ContractError)):
        decode_event(frame(2, new), IDENTITY)
    with pytest.raises((ValueError, ContractError)):
        encode_measurement(2, body, replace(stamp, native_epoch=None), lifecycle=True)


def test_host_owner_requires_bound_runtime():
    assert IMPLEMENTED_FEATURES & LIFECYCLE_FEATURE
    assert dependencies(15 | LIFECYCLE_FEATURE)
    for bit in range(4):
        assert not dependencies((15 | LIFECYCLE_FEATURE) & ~(1 << bit))
    with pytest.raises(ValueError):
        PolicyOptions('require_v2', 7 | LIFECYCLE_FEATURE)
    from rrv2.protocol.negotiation import NegotiatedPolicy
    from rrv2.protocol.session import Credentials, ProtocolContext
    from rrv2.protocol.types import LegacyIdentity, Ok
    from rrv2.protocol.features import FeatureHooks
    policy = NegotiatedPolicy(Credentials(lambda _: True, lambda f: Ok(f)),
                              PolicyOptions('require_v2', 15 | LIFECYCLE_FEATURE))
    context = ProtocolContext(LegacyIdentity(1, 3), True, True, 100, 5000, None, (1 << 31) | 3)
    assert policy.begin(context).mode == 'closed'
    policy.close()
    policy.bind_features(FeatureHooks(lifecycle_ready=lambda: True))
    assert policy.begin(context).mode == 'negotiating'
