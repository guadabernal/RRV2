import csv
from pathlib import Path
import shutil
import struct
import subprocess

import pytest

from rrv2.protocol import navigation as n
from rrv2.protocol import navigation_wire as wire
from rrv2.protocol.contracts import ContractError
from rrv2.protocol.types import Identity

ROOT = Path(__file__).resolve().parents[3]
IDENTITY = Identity((1 << 64) - 1, (1 << 64) - 2, (1 << 32) - 1)
with Path(__file__).with_name('navigation_golden.tsv').open() as stream:
    GOLDEN = tuple(csv.DictReader(stream, delimiter='\t'))


@pytest.fixture(scope='module')
def native(tmp_path_factory):
    compiler = shutil.which('clang++') or shutil.which('g++')
    if compiler is None:
        pytest.skip('C++ compiler unavailable')
    binary = tmp_path_factory.mktemp('navigation-wire') / 'codec'
    subprocess.run([compiler, '-std=c++11', '-Wall', '-Wextra', '-Werror',
                    '-fsanitize=address,undefined', '-I', str(ROOT / 'include'),
                    str(Path(__file__).with_name('native_navigation_wire.cpp')),
                    '-o', str(binary)], check=True, timeout=30)
    return binary


def decoded(direction, kind, raw):
    return (wire.decode_request if direction == 'request' else wire.decode_event)(kind, raw, IDENTITY)


def encoded(direction, value):
    return (wire.encode_request if direction == 'request' else wire.encode_event)(value)


def native_result(native, direction, kind, raw):
    return subprocess.run([str(native), direction, str(kind), raw.hex()],
                          capture_output=True, text=True, timeout=5)


@pytest.mark.parametrize('row', GOLDEN, ids=lambda row: row['name'])
def test_shared_exact_bytes(native, row):
    kind, raw = int(row['kind']), bytes.fromhex(row['hex'])
    assert encoded(row['direction'], decoded(row['direction'], kind, raw)) == raw
    result = native_result(native, row['direction'], kind, raw)
    assert (result.returncode, result.stderr) == (0, '')
    assert result.stdout.strip() == raw.hex()


@pytest.mark.parametrize('row', GOLDEN, ids=lambda row: row['name'])
def test_exact_length_before_mutation(native, row):
    kind, raw = int(row['kind']), bytes.fromhex(row['hex'])
    for bad in (b'', raw[:-1], raw + b'\0', bytes([255]) + raw[1:]):
        with pytest.raises(ContractError):
            decoded(row['direction'], kind, bad)
        result = native_result(native, row['direction'], kind, bad)
        assert (result.returncode, result.stderr) == (2, '')


def cases():
    by_name = {row['name']: row for row in GOLDEN}
    for name, offset, replacement in (
        ('bind_path', 33, bytes(16)), ('bind_path', 49, bytes(16)),
        ('bind_path', 129, bytes(8)), ('bind_path', 225, b'\3'),
        ('anchor', 65, bytes(8)), ('segment_8', 437, b'\0'),
        ('segment_8', 437, b'\11'), ('segment_8', 438, struct.pack('<d', float('nan'))),
        ('segment_8', 454, struct.pack('<d', float('inf'))),
        ('segment_8', 462, struct.pack('<f', -1.0)),
        ('segment_8', 466, struct.pack('<f', 0.0)),
        ('segment_8', 201, bytes(32)), ('segment_8', 353, bytes(32)),
        ('grant_16', 469, b'\21'), ('grant_16', 470, bytes(16)),
        ('grant_16', 486, bytes([1])*16), ('anchored', 211, struct.pack('<d', float('nan'))),
        ('anchored', 199, b'\177'), ('status_15_130', 75, bytes(4)), ('status_15_130', 79, b'\7'),
        ('status_15_130', 101, bytes(8)), ('status_15_130', 117, bytes(8)),
        ('refusal_15_128', 41, b'\14'), ('refusal_15_128', 42, b'\20'),
    ):
        row = by_name[name]
        raw = bytes.fromhex(row['hex'])
        yield name + '-' + str(offset), row['direction'], int(row['kind']), raw[:offset] + replacement + raw[offset+len(replacement):]


@pytest.mark.parametrize('name,direction,kind,raw', tuple(cases()), ids=lambda value: value if type(value) is str else None)
def test_invalid_scalar_and_scope(native, name, direction, kind, raw):
    with pytest.raises(ContractError):
        decoded(direction, kind, raw)
    result = native_result(native, direction, kind, raw)
    assert (result.returncode, result.stderr) == (2, '')


def test_segment_digest_excludes_only_correlation_and_credentials():
    import dataclasses
    import hashlib
    row = next(row for row in GOLDEN if row['name'] == 'segment_8')
    raw = bytes.fromhex(row['hex'])
    request = wire.decode_request(15, raw, IDENTITY)
    expected = hashlib.sha256(bytes([15, 2]) + raw[49:]).digest()
    assert wire.body_digest(request) == expected
    changed = dataclasses.replace(request, header=dataclasses.replace(request.header, request_id=b'Q'*16))
    assert wire.body_digest(changed) == expected
    changed = dataclasses.replace(request, header=dataclasses.replace(request.header, runtime_instance=b'R'*16))
    assert wire.body_digest(changed) != expected


def test_wire_limits_are_not_motion_policy():
    row = next(row for row in GOLDEN if row['name'] == 'segment_8')
    request = wire.decode_request(15, bytes.fromhex(row['hex']), IDENTITY)
    assert request.body.deadline_us == (1 << 64) - 1
    assert len(wire.encode_request(request)) == 694
    assert max(len(bytes.fromhex(row['hex'])) for row in GOLDEN) == n.MAX_REQUEST


def test_status_preserves_delivery_and_original_sessions():
    import dataclasses
    row = next(row for row in GOLDEN if row['name'] == 'status_15_131')
    raw = bytes.fromhex(row['hex'])
    event = wire.decode_event(15, raw, Identity(IDENTITY.robot_id, IDENTITY.boot_id, 7))
    assert event.delivery_identity.session_id == 7
    assert event.operation_identity.session_id == IDENTITY.session_id
    original = dataclasses.replace(event.header, identity=IDENTITY)
    assert event.names_operation(original, event.body.key)
    for identity in (dataclasses.replace(IDENTITY, session_id=6),
                     dataclasses.replace(IDENTITY, boot_id=1),
                     dataclasses.replace(IDENTITY, robot_id=1)):
        assert not event.names_operation(dataclasses.replace(original, identity=identity), event.body.key)
    assert not event.names_operation(dataclasses.replace(original, runtime_instance=b'R'*16), event.body.key)
    assert not event.names_operation(dataclasses.replace(original, native_link=1), event.body.key)
    assert not event.names_operation(original, dataclasses.replace(event.body.key, controller_token=1))
    wrong = dataclasses.replace(event, body=dataclasses.replace(event.body, original_session=6))
    assert not wrong.names_operation(original, event.body.key)
