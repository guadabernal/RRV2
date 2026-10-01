"""Configuration codec conformance, not device execution/persistence simulation."""
from dataclasses import FrozenInstanceError, replace
import hashlib
import hmac
import json
from pathlib import Path
import random
import shutil
import struct
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import fleet_protocol as legacy
from rrv2.protocol import config_transaction as codec
from rrv2.protocol.contracts import ContractError, Frame, decode_frame
from rrv2.protocol.features import ConfigRequest, ConfigResult, RequestMeta, ZERO_HASH
from rrv2.protocol.session import credential_field
from rrv2.protocol.types import Identity, Revision

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / 'host/tests/fixtures/wire'
VECTORS = json.loads((FIXTURE / 'config-transactions.json').read_text())['vectors']
IDENTITY = Identity(0x123456789abc, 0x1020304050607080, 0x12345678)
TOKEN = b'0' * 32


def authenticate(frame):
    slot = credential_field(frame)
    return slot is not None and hmac.compare_digest(frame.payload[slot], TOKEN)


def seal(payload):
    return payload[:9] + TOKEN + payload[41:]


def fixture_frame(name):
    return decode_frame(bytes.fromhex(next(v['hex'] for v in VECTORS if v['name'] == name)), allow_v2=True)


def outcome(mode, raw):
    try:
        frame = decode_frame(raw, allow_v2=True)
        if mode == 'Q':
            value = codec.decode_request(frame, IDENTITY, authenticate)
            payload = seal(codec.encode_request(value))
        else:
            value = codec.decode_result(frame, IDENTITY)
            payload = codec.encode_result(value)
        return replace(frame, payload=payload).encode().hex()
    except codec.ConfigCodecError as exc:
        return exc.code
    except ContractError:
        return 'invalid'


@pytest.fixture(scope='module')
def native(tmp_path_factory):
    compiler = shutil.which('clang++') or shutil.which('g++')
    assert compiler
    build = tmp_path_factory.mktemp('config-transaction')
    binary = build / 'codec'
    subprocess.run([compiler, '-std=c++11', '-Wall', '-Wextra', '-Werror',
                    '-fsanitize=address,undefined', '-fno-omit-frame-pointer',
                    '-I', str(ROOT / 'include'), str(FIXTURE / 'config_transaction.cpp'),
                    '-o', str(binary)], check=True, capture_output=True, text=True)
    def run(cases):
        result = subprocess.run([str(binary)], input='\n'.join(mode + raw.hex() for mode, raw in cases) + '\n',
                                capture_output=True, text=True, check=True)
        return result.stdout.splitlines()
    return run


@pytest.mark.parametrize('vector', VECTORS, ids=lambda v: v['name'])
def test_cross_language_golden(vector, native):
    raw = bytes.fromhex(vector['hex'])
    assert outcome(vector['mode'], raw) == vector['hex']
    assert native([(vector['mode'], raw)]) == [vector['hex']]


def test_complete_canonical_sequence_receipt_is_not_activation(native):
    names = ['begin', 'chunk-first', 'chunk-last', 'commit']
    frames = [fixture_frame(name) for name in names]
    requests = [codec.decode_request(frame, IDENTITY, authenticate) for frame in frames]
    raw = requests[1].data + requests[2].data
    assert raw == (ROOT / 'host/tests/fixtures/config/cam.canonical.json').read_bytes()
    assert requests[0].total_bytes == len(raw)
    assert requests[0].hash == requests[-1].hash == hashlib.sha256(raw).digest()
    assert requests[1].offset == 0 and requests[2].offset == len(requests[1].data)
    for frame in frames:
        with pytest.raises(codec.ConfigCodecError):
            codec.decode_result(frame, IDENTITY)
    result = codec.decode_result(fixture_frame('result-0'), IDENTITY)
    assert result.result == codec.DURABLE_ACTIVE and result.revision.active_hash == requests[0].hash
    assert result.revision.config_epoch == 3 and result.revision.calibration_revision == 7
    assert native([('Q', f.encode()) for f in frames]) == [f.encode().hex() for f in frames]


def test_duplicate_requests_are_identical_values_not_an_execution_ack(native):
    original = fixture_frame('chunk-last')
    retry = replace(original, seq=original.seq + 100)
    first = codec.decode_request(original, IDENTITY, authenticate)
    second = codec.decode_request(retry, IDENTITY, authenticate)
    assert first == replace(second, meta=first.meta)
    assert codec.encode_request(first) == codec.encode_request(second)
    assert native([('Q', f.encode()) for f in (original, retry, original)]) == [f.encode().hex() for f in (original, retry, original)]
    commit = fixture_frame('commit')
    assert codec.decode_request(commit, IDENTITY, authenticate).action == 'commit'
    # A stateful duplicate/conflicting transaction belongs to T04b. Codec acceptance
    # only preserves exact candidate bytes; it never fabricates a durable result.
    conflict = replace(commit, payload=commit.payload[:-1] + bytes([commit.payload[-1] ^ 1]))
    assert codec.decode_request(conflict, IDENTITY, authenticate).hash != codec.decode_request(commit, IDENTITY, authenticate).hash
    response = codec.decode_result(fixture_frame('result-7'), IDENTITY)
    assert response.result == codec.CONFLICT and response.revision.active_hash != response.requested_hash


@pytest.mark.parametrize('name', ['begin', 'commit', 'abort', 'result-0', 'result-6'])
def test_every_truncated_fixed_payload_and_trailing_bytes(name, native):
    frame = fixture_frame(name)
    mode = 'R' if name.startswith('result') else 'Q'
    cases = [(mode, replace(frame, payload=frame.payload[:length]).encode()) for length in range(len(frame.payload))]
    cases.append((mode, replace(frame, payload=frame.payload + b'\0').encode()))
    expected = [outcome(mode, raw) for mode, raw in cases]
    assert all(value in ('invalid', 'unsupported') for value in expected)
    assert native(cases) == expected


def test_frame_truncation_and_no_chunk_truncation_guessing(native):
    frame = fixture_frame('chunk-first')
    raw = frame.encode()
    cases = [('Q', raw[:n]) for n in range(len(raw))] + [('Q', raw + b'\0')]
    assert native(cases) == ['invalid'] * len(cases)
    assert all(outcome(mode, data) == 'invalid' for mode, data in cases)
    # A shorter complete CHUNK frame is a valid prefix, not detectable truncation.
    # Only the owner's final byte-count/hash check rejects incomplete staging.
    shorter = replace(frame, payload=frame.payload[:-1])
    assert len(codec.decode_request(shorter, IDENTITY, authenticate).data) == 1999


def test_bounds_incompatible_versions_and_subtypes(native):
    begin, chunk, commit = (fixture_frame(name) for name in ('begin', 'chunk-first', 'commit'))
    invalid = []
    def changed(frame, offset, fmt, value):
        raw = bytearray(frame.payload); struct.pack_into(fmt, raw, offset, value)
        return replace(frame, payload=bytes(raw))
    invalid += [('Q', changed(begin, 41, '<I', n)) for n in (0, 65537, 0xffffffff)]
    invalid += [('Q', changed(begin, 45, '<I', n)) for n in (0, 2, 0xffffffff)]
    invalid += [('Q', changed(chunk, 41, '<I', n)) for n in (65535, 0xffffffff)]
    invalid += [('Q', replace(chunk, payload=chunk.payload[:45]))]
    invalid += [('Q', changed(begin, 0, '<B', n)) for n in (4, 5, 255)]
    invalid += [('Q', changed(commit, 1, '<Q', 0))]
    invalid += [('Q', replace(begin, version=1, kind=5, boot_id=0)), ('Q', replace(begin, kind=10))]
    cases = [(mode, frame.encode()) for mode, frame in invalid]
    expected = [outcome(mode, raw) for mode, raw in cases]
    assert all(x in ('invalid', 'unsupported') for x in expected)
    assert native(cases) == expected
    assert 'unsupported' in expected


def test_hash_ack_consistency_and_all_failure_codes(native):
    frame = fixture_frame('result-0')
    invalid = []
    for offset, width in ((1, 8), (10, 4), (14, 4), (50, 32)):
        payload = bytearray(frame.payload); payload[offset:offset + width] = bytes(width)
        invalid.append(replace(frame, payload=bytes(payload)))
    for offset, value in ((0, 5), (9, 9), (18, 0)):
        payload = bytearray(frame.payload); payload[offset] = value
        invalid.append(replace(frame, payload=bytes(payload)))
    failure = fixture_frame('failure-unconfigured')
    payload = bytearray(failure.payload); payload[10] = 1
    invalid.append(replace(failure, payload=bytes(payload)))
    cases = [('R', f.encode()) for f in invalid]
    expected = [outcome(mode, raw) for mode, raw in cases]
    assert all(value in ('invalid', 'unsupported') for value in expected)
    assert native(cases) == expected
    for status in range(1, 9):
        result = codec.decode_result(fixture_frame(f'result-{status}'), IDENTITY)
        assert result.result == status and result.revision.active_hash == b'p' * 32


def test_reset_reconnect_robot_fences_and_unchanged_active_failure(native):
    cases = []
    for name, mode in (('begin', 'Q'), ('commit', 'Q'), ('result-0', 'R')):
        frame = fixture_frame(name)
        for field in ('robot_id', 'boot_id', 'session_id'):
            stale = replace(frame, **{field: getattr(frame, field) + 1})
            cases.append((mode, stale.encode()))
            assert outcome(mode, stale.encode()) == 'stale'
    assert native(cases) == ['stale'] * len(cases)
    # A reset between receipt and activation invalidates the old boot identity.
    # No test here claims to persist/discard storage or complete activation.
    next_boot = replace(IDENTITY, boot_id=IDENTITY.boot_id + 1)
    with pytest.raises(codec.ConfigCodecError, match='stale'):
        codec.decode_result(fixture_frame('result-0'), next_boot)
    failure = codec.decode_result(fixture_frame('result-6'), IDENTITY)
    assert failure.result == codec.PERSISTENCE_FAILED and failure.revision.active_hash != failure.requested_hash


def test_authentication_literal_true_and_credential_free_records(native):
    frame = fixture_frame('begin')
    changed = replace(frame, payload=frame.payload[:9] + b'secret-test-value'.ljust(32, b'x') + frame.payload[41:])
    with pytest.raises(codec.ConfigCodecError, match='unauthorized') as exc:
        codec.decode_request(changed, IDENTITY, authenticate)
    assert 'secret' not in str(exc.value) and 'secret' not in repr(exc.value)
    assert native([('Q', changed.encode())]) == ['unauthorized']
    for value in (False, None, 1, object()):
        with pytest.raises(codec.ConfigCodecError, match='unauthorized'):
            codec.decode_request(frame, IDENTITY, lambda _: value)
    def failing(_):
        raise RuntimeError('secret-test-value')
    with pytest.raises(codec.ConfigCodecError, match='unauthorized') as exc:
        codec.decode_request(frame, IDENTITY, failing)
    assert exc.value.__context__ is None
    record = codec.decode_request(frame, IDENTITY, authenticate)
    assert TOKEN.decode() not in repr(record)
    with pytest.raises(FrozenInstanceError):
        record.total_bytes = 1
    encoded = codec.encode_request(record)
    assert encoded[9:41] == bytes(32)
    assert credential_field(replace(frame, payload=encoded)) == slice(9, 41)


def test_deterministic_malformed_native_python_parity(native):
    rng = random.Random(404)
    cases = []
    for _ in range(400):
        vector = rng.choice(VECTORS)
        raw = bytearray.fromhex(vector['hex'])
        for _ in range(rng.randrange(1, 5)):
            raw[rng.randrange(len(raw))] = rng.randrange(256)
        if rng.randrange(4) == 0:
            raw = raw[:rng.randrange(len(raw) + 1)]
        cases.append((vector['mode'], bytes(raw)))
    assert native(cases) == [outcome(mode, raw) for mode, raw in cases]


def test_legacy_config_exact_bytes_and_actual_guard(native):
    payload = legacy.pack_config(TOKEN, -1, 1, 1, -1, .02, .01, .05, 20)
    expected = bytes.fromhex('04' + '30' * 32 + 'ff0101ff0ad7a33c0ad7233ccdcc4c3d14')
    assert payload == expected and len(payload) == 50
    frame = Frame(5, IDENTITY.robot_id, IDENTITY.session_id, 1, 100, payload)
    assert legacy.Packet(5, frame.robot_id, frame.session_id, 1, 100, payload).encode() == frame.encode()
    assert native([('L', frame.encode())]) == ['legacy']
    with pytest.raises(codec.ConfigCodecError, match='unsupported'):
        codec.decode_request(frame, IDENTITY, authenticate)


def test_result_wrong_version_kind_and_request_oversize(native):
    result = fixture_frame('result-0')
    frames = [replace(result, version=1, kind=4, boot_id=0), replace(result, kind=8)]
    assert native([('R', f.encode()) for f in frames]) == ['unsupported'] * 2
    assert all(outcome('R', f.encode()) == 'unsupported' for f in frames)
    chunk = bytearray(fixture_frame('chunk-limit').encode())
    chunk.append(1); struct.pack_into('<H', chunk, 4, 4097)
    assert native([('Q', bytes(chunk))]) == ['invalid']
    assert outcome('Q', bytes(chunk)) == 'invalid'


def test_awaitable_authentication_never_admits_a_request():
    async def authenticate_async(_):
        return True
    coroutine = authenticate_async(None)
    try:
        with pytest.raises(codec.ConfigCodecError, match='unauthorized'):
            codec.decode_request(fixture_frame('begin'), IDENTITY, lambda _: coroutine)
    finally:
        coroutine.close()


def test_native_codec_has_no_allocator_or_large_stack(tmp_path):
    compiler = shutil.which('clang++') or shutil.which('g++')
    assert compiler
    source = tmp_path / 'codec.cpp'
    source.write_text('''
#include "protocol/config_transaction.h"
namespace cw=protocol::config_wire;
protocol::Code request(const fleet_contract::Frame& f, protocol::Identity i,
 bool (*auth)(const fleet_contract::Frame&), protocol::ConfigRequest& out) {
 return cw::decodeRequest(f,i,auth,out);
}
protocol::Code result(const fleet_contract::Frame& f, protocol::Identity i, protocol::ConfigResult& out) {
 return cw::decodeResult(f,i,out);
}
bool encode_request(const protocol::ConfigRequest& r,uint8_t* out,size_t cap,size_t& n) {
 return cw::encodeRequest(r,out,cap,n);
}
bool encode_result(const protocol::ConfigResult& r,uint8_t* out,size_t cap,size_t& n) {
 return cw::encodeResult(r,out,cap,n);
}
''')
    obj = tmp_path / 'codec.o'
    subprocess.run([compiler, '-std=c++11', '-Wall', '-Wextra', '-Werror', '-O1', '-fno-inline',
                    '-fstack-usage', '-I', str(ROOT / 'include'), '-c', str(source), '-o', str(obj)],
                   check=True, capture_output=True, text=True)
    symbols = subprocess.run(['nm', '-u', str(obj)], check=True, capture_output=True, text=True).stdout
    assert not any(name in symbols for name in ('__Znwm', '__Znam', '_malloc', '_calloc', '_realloc'))
    rows = [line.split('\t') for report in tmp_path.glob('*.su') for line in report.read_text().splitlines()]
    assert len(rows) >= 10
    assert all(row[2] == 'static' and int(row[1]) <= 1024 for row in rows), rows
