"""Independent wire fixtures, native round trips, adversarial framing and legacy defaults."""
import asyncio
from dataclasses import FrozenInstanceError, replace
import json
from pathlib import Path
import random
import shutil
import struct
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pytest
import fleet_protocol as legacy
from rrv2.protocol.contracts import ContractError, Frame, Offer, decode_frame, decode_offer

ROOT = Path(__file__).resolve().parents[3]
VECTORS = json.loads((ROOT / 'host/tests/fixtures/wire/contracts.json').read_text())


@pytest.fixture(scope='module')
def native(tmp_path_factory):
    compiler = shutil.which('clang++') or shutil.which('g++')
    assert compiler, 'native compiler required for cross-language contract check'
    binary = tmp_path_factory.mktemp('wire-contract') / 'codec'
    subprocess.run([compiler, '-std=c++11', '-Wall', '-Wextra', '-Werror',
                    '-I', str(ROOT / 'include'),
                    str(Path(__file__).with_name('wire_contract_test.cpp')), '-o', str(binary)], check=True)
    def run(cases):
        result = subprocess.run([str(binary)], input='\n'.join(mode + raw.hex() for mode, raw in cases)+'\n',
                                capture_output=True, text=True, check=True)
        return result.stdout.splitlines()
    return run


@pytest.mark.parametrize('vector', VECTORS['frames'], ids=lambda v:v['name'])
def test_frame_goldens(vector, native):
    fields = dict(vector['fields']); fields['payload'] = bytes.fromhex(fields['payload'])
    frame = Frame(**fields); expected = bytes.fromhex(vector['hex'])
    assert frame.encode() == expected
    assert decode_frame(expected, allow_v2=True) == frame
    assert native([('F1', expected)]) == [vector['hex']]
    if frame.version == 1:
        assert legacy.Packet(frame.kind, frame.robot_id, frame.session_id, frame.seq,
                             frame.uptime_ms, frame.payload).encode() == expected
        async def read():
            reader = asyncio.StreamReader(); reader.feed_data(expected); reader.feed_eof()
            return await legacy.read_packet(reader)
        assert asyncio.run(read()).payload == frame.payload
    else:
        with pytest.raises(ContractError): decode_frame(expected)
        assert native([('F0', expected)]) == ['ERROR']


@pytest.mark.parametrize('vector', VECTORS['offers'])
def test_offer_goldens(vector, native):
    offer = Offer(**vector['fields']); raw = bytes.fromhex(vector['hex'])
    assert offer.encode() == raw
    assert decode_offer(raw) == offer
    assert native([('O0', raw)]) == [raw.hex()]


def test_frame_boundaries_and_malformed(native):
    raw = Frame(1, 1, 1, 0, 0).encode()
    v2 = Frame(17, (1<<64)-1, (1<<32)-1, 0, 0, b'\xff'*4096, 2, (1<<64)-1).encode()
    assert decode_frame(v2, allow_v2=True).payload == b'\xff'*4096
    assert native([('F1', v2)]) == [v2.hex()]
    invalid = [raw[:n] for n in range(len(raw))] + [raw+b'\x00', v2[:-1], v2+b'\x00']
    for offset,values in ((0,(0,)),(1,(0,)),(2,(0,3,255)),(3,(0,8,255))):
        for value in values:
            bad=bytearray(raw); bad[offset]=value; invalid.append(bytes(bad))
    for offset,size in ((6,8),(14,4)):
        bad=bytearray(raw);bad[offset:offset+size]=bytes(size);invalid.append(bytes(bad))
    for size in (1,4096,4097,65535):
        bad=bytearray(raw);struct.pack_into('<H',bad,4,size);invalid.append(bytes(bad))
    invalid.extend([raw[:2]+b'\x02'+raw[3:]+bytes(8), v2[:3]+b'\x12'+v2[4:]])
    for bad in invalid:
        with pytest.raises(ContractError): decode_frame(bad, allow_v2=True)
    assert native([('F1',bad) for bad in invalid]) == ['ERROR']*len(invalid)


def test_offer_malformed_and_unknown_bits(native):
    raw=Offer(2,2,511,7).encode()
    invalid=[raw[:n] for n in range(20)]+[raw+b'\x00']
    for offset,value in ((0,0),(0,3),(2,1),(3,1)):
        bad=bytearray(raw);bad[offset]=value;invalid.append(bytes(bad))
    invalid.append(struct.pack('<BBHQQ',2,2,0,0,1))
    for bad in invalid:
        with pytest.raises(ContractError): decode_offer(bad)
    assert native([('O0',bad) for bad in invalid]) == ['ERROR']*len(invalid)
    # Decoder preserves unknown optional/required bits; negotiation policy decides support.
    assert decode_offer(Offer(2,2,1<<63,1<<63).encode()).required == 1<<63


@pytest.mark.parametrize('field,value', [('robot_id',0),('robot_id',-1),('robot_id',1<<64),
    ('session_id',0),('session_id',1<<32),('seq',-1),('seq',1<<32),('uptime_ms',True),
    ('kind',True),('kind',8),('version',True),('version',3),('boot_id',1),
    ('payload',bytearray()),('payload',b'x'*4097)])
def test_python_encode_domains(field,value):
    with pytest.raises(ContractError): replace(Frame(1,1,1,0,0),**{field:value}).encode()


def test_immutable_defaults_and_offer_domains():
    frame=Frame(1,1,1,0,0)
    with pytest.raises(FrozenInstanceError): frame.kind=2
    for offer in (Offer(True,2,0),Offer(1,256,0),Offer(2,1,0),Offer(1,2,-1),
                  Offer(1,2,1<<64),Offer(1,2,0,True),Offer(1,2,0,1)):
        with pytest.raises(ContractError): offer.encode()
    with pytest.raises(ContractError): decode_frame(frame.encode(),allow_v2=1)
    assert legacy.VERSION == 1
    assert legacy.newer(0,0xffffffff) and not legacy.newer(0x80000000,0)


def test_deterministic_native_python_malformed_parity(native):
    rng=random.Random(2101); cases=[]; expected=[]
    good=Frame(10,0x12345678,7,0xffffffff,0xffffffff,b'abcd',2,9).encode()
    for _ in range(512):
        raw=bytearray(good)
        for _ in range(rng.randrange(1,5)): raw[rng.randrange(len(raw))]=rng.randrange(256)
        if rng.randrange(3)==0:raw=raw[:rng.randrange(len(raw)+1)]
        raw=bytes(raw);cases.append(('F1',raw))
        try: expected.append(decode_frame(raw,allow_v2=True).encode().hex())
        except ContractError: expected.append('ERROR')
    assert native(cases)==expected
