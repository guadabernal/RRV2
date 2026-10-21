from dataclasses import replace
import struct

import pytest
import fleet_protocol as wire
from rrv2.protocol import feature_wire as codec
from rrv2.protocol.contracts import ContractError
from rrv2.protocol.replay import Source, ReplayObservation, ReplayGap, encode, decode
from rrv2.protocol.types import Revision
from test_feature_wire import ID, frame, native, native_result


def tof(zones=64, targets=4, extra=32):
    raw = bytearray(22 + extra + zones*(9+targets*10))
    raw[0:2] = b'\1\1'
    raw[11:13] = bytes((zones, targets))
    raw[21] = extra
    return b'\2' + bytes(raw)


@pytest.mark.parametrize('kind,payload', [
    (2, wire.STATE_DATA.pack(-1, 2, -100, 100, -30, 3, 1234, 0)),
    (7, wire.IMU_DATA.pack(0, 0., 0., 0., 1., *([0.]*6), 3)),
    (3, tof()), (3, tof(64, 2, 32)),
])
def test_native_python_original_body_round_trip(native, kind, payload):
    source = Source(ID.robot_id, ID.boot_id, kind, 2 if kind == 3 else 0,
                    Revision(1, 2, b'x'*32), 3, 4)
    value = ReplayObservation(ID, source, 2**64-1, 0, payload)
    raw = encode(value)
    assert decode(raw, ID) == value
    received = codec.decode_event(frame(13, raw), ID, 123)
    assert received.received_ns == 123 and received.acquired_us == 0
    assert codec.encode_event(received) == (13, raw)
    assert native_result(native, 'event', frame(13, raw)) == f'13 {raw.hex()}'
    if kind == 3 and len(payload) == 3191:
        assert len(raw) == 3287
    for bad in (raw[:-1], raw+b'\0', raw[:2]+struct.pack('<H', 128)+raw[4:]):
        with pytest.raises(ContractError):
            codec.decode_event(frame(13, bad), ID)
        assert native_result(native, 'event', frame(13, bad)) == 'error'


def test_absence_zero_epoch_and_gap_scopes(native):
    body = wire.STATE_DATA.pack(0, 0, 0, 0, 0, 0, 0, 0)
    absent = ReplayObservation(ID, Source(1, 99, 2), 1, 0, body)
    zero = replace(absent, source=Source(1, 99, 2, revision=Revision(0, 0, bytes(32)), native_epoch=0))
    assert encode(absent) != encode(zero)
    for value in (absent, zero,
                  ReplayGap(ID, absent.source, 4, 7, 0, 300, 4, 1, 4),
                  ReplayGap(ID, absent.source, 4, 9, 0, 300, 2, 2, 5, True),
                  ReplayGap(ID, absent.source, None, None, None, None, 5, 3, 5, True)):
        raw = encode(value)
        assert decode(raw, ID) == value
        assert native_result(native, 'event', frame(13, raw)) == f'13 {raw.hex()}'
    with pytest.raises(ValueError):
        Source(1, 99, 7, native_epoch=0)
    with pytest.raises(ValueError):
        decode(encode(absent), replace(ID, boot_id=100))
