"""Cross-language exact v2 feature vectors and malformed boundary cases."""
from dataclasses import replace
from pathlib import Path
import math
import shutil
import struct
import subprocess
import sys
import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'host'))
import fleet_protocol as wire
from rrv2.protocol import feature_wire as codec
from rrv2.protocol.contracts import Frame, ContractError
from rrv2.protocol.types import Identity

ID = Identity(1, 99, 10)
HASH = bytes(range(32))
TOKEN = bytes(32)

def frame(kind, payload): return Frame(kind, 1, 10, 5, 100, payload, 2, 99)

def vectors():
    for op, suffix in ((0,b''),(2,b''),(1,struct.pack('<bbH',-100,100,350)),
                       (3,struct.pack('<hhH',-20000,20000,350)),(5,struct.pack('<BH',1,60000))):
        yield 'request',frame(5,struct.pack('<B32sQQIQ32s',op,TOKEN,11,12,13,14,HASH)+suffix)
    for action in range(3):
        yield 'request',frame(10,struct.pack('<B32sQQIH32s',action,TOKEN,11,0 if action==0 else 12,13,300,HASH))
    for action in range(4):
        body=b'\x04path'+(b'\x00' if action==3 else b'\x02\x01a\x01b')
        yield 'request',frame(12,struct.pack('<BQQQQI',action,11,0 if action in (0,3) else 12,13,0 if action in (0,3) else 14,len(body))+body)
    for status in range(5):
        yield 'event',frame(4,struct.pack('<IB',0xffffffff,status))
    for raw,kind in ((wire.STATE_DATA.pack(-5,6,-100,100,-40,3,10000,9),2),
                     (wire.IMU_DATA.pack(0xffffffff,*[.125]*10,3),7),
                     (b'\x02'+struct.pack('<BBIIbBBBBBBBBBBB',1,1,99,100,-1,16,1,0,0,0,0,0,0,5,10,0)+bytes(16*19),3)):
        yield 'event',frame(kind,struct.pack('<QQII32s',14,1500,13,15,HASH)+raw)
    for metrics in (((16,1),(1,-50)),((16,7),(17,-2)),((16,0),(11,2**64-1),(12,12),(13,13),(14,14),(15,15))):
        body=bytes([len(metrics)])+b''.join(struct.pack('<HQ',k,v%(1<<64)) for k,v in metrics)
        yield 'event',frame(11,struct.pack('<BBHiQQI',5 if len(metrics)==6 else 0,9 if len(metrics)==6 else 0,0,-17,11,12,len(body))+body)

VECTORS=list(vectors())

@pytest.fixture(scope='module')
def native(tmp_path_factory):
    path=tmp_path_factory.mktemp('feature-wire')/'codec'
    result=subprocess.run([shutil.which('clang++') or shutil.which('g++'),'-std=c++11','-Wall','-Wextra','-Werror',
        '-fsanitize=address,undefined','-I',str(ROOT/'include'),str(ROOT/'host/tests/fixtures/wire/features.cpp'),'-o',str(path)],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    return path

def native_result(native,mode,f):
    result=subprocess.run([str(native),mode,f.encode().hex()],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    return result.stdout.strip()

def python_result(mode,f):
    if mode=='request': return codec.encode_request(codec.decode_request(f,ID,lambda _: True))
    return codec.encode_event(codec.decode_event(f,ID))

@pytest.mark.parametrize('mode,f',VECTORS)
def test_cross_language_feature_bytes(native,mode,f):
    assert python_result(mode,f)==(f.kind,f.payload)
    assert native_result(native,mode,f)==f'{f.kind} {f.payload.hex()}'
    if mode=='request':
        assert native_result(native,'unauthorized',f)=='error'
        for auth in (False,1,object(),None):
            with pytest.raises(ContractError):codec.decode_request(f,ID,lambda _:auth)

@pytest.mark.parametrize('mode,f',VECTORS)
def test_every_short_payload_and_trailing_byte(native,mode,f):
    for size in range(len(f.payload)):
        short=replace(f,payload=f.payload[:size])
        with pytest.raises(ContractError):python_result(mode,short)
    for payload in (f.payload[:1],f.payload[:-1],f.payload+b'\0'):
        bad=replace(f,payload=payload)
        assert native_result(native,mode,bad)=='error'
        with pytest.raises(ContractError):python_result(mode,bad)

@pytest.mark.parametrize('value',[math.nan,math.inf,-math.inf])
def test_nonfinite_imu_rejected_both(native,value):
    f=next(f for mode,f in VECTORS if f.kind==7)
    raw=bytearray(f.payload);struct.pack_into('<f',raw,60,value);bad=replace(f,payload=bytes(raw))
    with pytest.raises(ContractError):python_result('event',bad)
    assert native_result(native,'event',bad)=='error'

def test_identity_kind_version_and_unsupported_legacy(native):
    mode,f=VECTORS[0]
    for bad in (replace(f,robot_id=2),replace(f,boot_id=100),replace(f,session_id=11),replace(f,version=1,boot_id=0),replace(f,kind=8)):
        with pytest.raises(ContractError):python_result(mode,bad)
        assert native_result(native,mode,bad)=='error'

def test_health_reserved_missing_source_duplicates_and_unknown(native):
    f=next(f for _,f in VECTORS if f.kind==11)
    for index,value in ((2,1),(29,18),(39,16)):
        raw=bytearray(f.payload);raw[index]=value;bad=replace(f,payload=bytes(raw))
        with pytest.raises(ContractError):python_result('event',bad)
        assert native_result(native,'event',bad)=='error'

def test_no_error_value_or_token_leaks():
    f=VECTORS[0][1]
    def bad_auth(_):raise RuntimeError('secret-unprintable')
    with pytest.raises(ContractError,match='^invalid feature payload$'):
        codec.decode_request(f,ID,bad_auth)


@pytest.mark.parametrize('demand,ttl', [(False, 0), (True, 1), (True, 300), (True, 5000)])
def test_acquisition_aggregate_uses_only_existing_bool_ttl(native, demand, ttl):
    # Consumer-table/rate/TTL admission belongs to T05b; this pins its exact wire projection.
    from rrv2.protocol.features import MotionRequest, RequestMeta
    value = MotionRequest(RequestMeta(ID, 5), 'sensors', 0, 0, 0, 0, bytes(32),
                          lease_ms=ttl, demand=demand)
    kind, payload = codec.encode_request(value)
    expected = struct.pack('<B32sQQIQ32sBH', wire.SENSORS, TOKEN, 0, 0, 0, 0,
                           bytes(32), demand, ttl)
    assert kind == wire.COMMAND and payload == expected and len(payload) == 96
    f = frame(kind, payload)
    assert codec.decode_request(f, ID, lambda _: True) == value
    assert native_result(native, 'request', f) == f'{kind} {payload.hex()}'
