"""Exact little-endian kind 14 layouts."""
import struct
from .contracts import ContractError
from .lifecycle import (LifecycleRequest, LifecycleEvent, RequestId, ResetEvidence,
                        REQUEST_SIZES, EVENT_SIZES, ZERO_ID, ZERO_REVISION)
from .types import Code, Revision, require

REQUESTS = ('time', 'reset', 'status')
EVENTS = ('time', 'reset', 'status', 'epoch')
PHASES = ('pending', 'complete', 'failed')
CODES = (None, *Code)
REVISION = struct.Struct('<II32s')
TIME = struct.Struct('<B16sQQQ')
RESET = struct.Struct('<B16sBQQQII32s')
STATUS = struct.Struct('<B16s16sBQQBQQII32s')
EPOCH = struct.Struct('<BQBQQII32s')
assert tuple(x.size for x in (TIME, RESET, STATUS, EPOCH)) == EVENT_SIZES


def encode_request(value):
    require(type(value) is LifecycleRequest)
    op = REQUESTS.index(value.action)
    raw = bytes([op]) + bytes(32) + value.id.value
    if op == 1:
        r = value.revision
        raw += struct.pack('<QII32s', value.expected_epoch, r.config_epoch, r.calibration_revision, r.active_hash)
    elif op == 2:
        raw += value.lookup.value
    assert len(raw) == REQUEST_SIZES[op]
    return raw


def decode_request(raw, identity):
    try:
        require(type(raw) is bytes and bool(raw) and raw[0] < 3 and len(raw) == REQUEST_SIZES[raw[0]])
        op = raw[0]; expected = 0; revision = ZERO_REVISION; lookup = ZERO_ID
        if op == 1:
            expected, epoch, calibration, digest = struct.unpack_from('<QII32s', raw, 49)
            revision = Revision(epoch, calibration, digest)
        elif op == 2:
            lookup = RequestId(raw[49:65])
        return LifecycleRequest(identity, REQUESTS[op], RequestId(raw[33:49]), lookup, expected, revision)
    except (ValueError, TypeError, IndexError, struct.error):
        raise ContractError('invalid lifecycle request') from None


def encode_event(value):
    require(type(value) is LifecycleEvent)
    op = EVENTS.index(value.kind) + 128
    r = value.result; revision = (r.revision.config_epoch, r.revision.calibration_revision, r.revision.active_hash)
    if op == 128:
        return TIME.pack(op, value.id.value, value.received_us, value.admitted_us, value.current_epoch)
    if op == 129:
        return RESET.pack(op, value.id.value, CODES.index(r.code), r.epoch, r.began_us, r.completed_us, *revision)
    if op == 130:
        return STATUS.pack(op, value.id.value, value.lookup.value, CODES.index(r.code), r.epoch,
                           value.current_epoch, PHASES.index(value.phase), r.began_us, r.completed_us, *revision)
    return EPOCH.pack(op, value.current_epoch, PHASES.index(value.phase), r.began_us, r.completed_us, *revision)


def decode_event(raw, identity):
    try:
        require(type(raw) is bytes and bool(raw) and 128 <= raw[0] <= 131 and len(raw) == EVENT_SIZES[raw[0]-128])
        if raw[0] == 128:
            _, id, received, admitted, epoch = TIME.unpack(raw)
            return LifecycleEvent(identity, 'time', RequestId(id), current_epoch=epoch, received_us=received, admitted_us=admitted)
        if raw[0] == 129:
            _, id, code, epoch, began, completed, config, calibration, digest = RESET.unpack(raw)
            result = ResetEvidence(CODES[code], epoch, began, completed, Revision(config, calibration, digest))
            return LifecycleEvent(identity, 'reset', RequestId(id), result=result)
        if raw[0] == 130:
            _, id, lookup, code, epoch, current, phase, began, completed, config, calibration, digest = STATUS.unpack(raw)
            result = ResetEvidence(CODES[code], epoch, began, completed, Revision(config, calibration, digest))
            return LifecycleEvent(identity, 'status', RequestId(id), RequestId(lookup), result, current, phase=PHASES[phase])
        _, epoch, phase, began, completed, config, calibration, digest = EPOCH.unpack(raw)
        result = ResetEvidence((Code.BUSY, None, Code.FAILED)[phase], epoch, began, completed, Revision(config, calibration, digest))
        return LifecycleEvent(identity, 'epoch', result=result, current_epoch=epoch, phase=PHASES[phase])
    except (ValueError, TypeError, IndexError, struct.error):
        raise ContractError('invalid lifecycle event') from None
