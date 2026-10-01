"""Bounded v2 configuration payload codecs, without staging or activation.

Only authenticated, current-identity requests publish credential-free shared
feature records. Callers still enforce negotiation, sequence freshness and the
transaction lifecycle specified in contracts/protocol/config-transaction.md.
"""
import struct

from .contracts import ContractError, Frame
from .features import ConfigRequest, ConfigResult, RequestMeta, ZERO_HASH
from .types import Identity, Revision

KIND = 9
MAX_DOCUMENT = 65536
MAX_CHUNK = 4051
BEGIN, CHUNK, COMMIT, ABORT, RESULT = range(5)
DURABLE_ACTIVE, INVALID, UNSUPPORTED, UNAUTHORIZED, BUSY_MOVING, HASH_MISMATCH, PERSISTENCE_FAILED, CONFLICT, ABORTED = range(9)
ACTIONS = ('begin', 'chunk', 'commit', 'abort')
_PREFIX = struct.Struct('<BQ')
_BEGIN = struct.Struct('<II32s')
_OFFSET = struct.Struct('<I')
_RESULT = struct.Struct('<BII32s32s')


class ConfigCodecError(ContractError):
    def __init__(self, code):
        self.code = code
        super().__init__('configuration codec: ' + code)


def _require(ok, code='invalid'):
    if not ok:
        raise ConfigCodecError(code)


def _frame(frame, identity):
    _require(type(frame) is Frame and type(identity) is Identity)
    try:
        frame.encode()
    except ContractError:
        raise ConfigCodecError('invalid') from None
    _require(frame.version == 2 and frame.kind == KIND, 'unsupported')
    _require((frame.robot_id, frame.boot_id, frame.session_id) ==
             (identity.robot_id, identity.boot_id, identity.session_id), 'stale')
    return RequestMeta(identity, frame.seq)


def encode_request(request: ConfigRequest) -> bytes:
    _require(type(request) is ConfigRequest)
    prefix = _PREFIX.pack(ACTIONS.index(request.action), request.transaction_id) + bytes(32)
    if request.action == 'begin':
        return prefix + _BEGIN.pack(request.total_bytes, request.schema_version, request.hash)
    if request.action == 'chunk':
        return prefix + _OFFSET.pack(request.offset) + request.data
    if request.action == 'commit':
        return prefix + request.hash
    return prefix


def decode_request(frame: Frame, identity: Identity, authenticate) -> ConfigRequest:
    meta = _frame(frame, identity)
    raw = frame.payload
    _require(len(raw) >= 41)
    subtype, transaction = _PREFIX.unpack_from(raw)
    _require(subtype in range(4), 'unsupported')
    _require(len(raw) == 81 if subtype == BEGIN else 46 <= len(raw) <= 4096 if subtype == CHUNK
             else len(raw) == 73 if subtype == COMMIT else len(raw) == 41)
    try:
        authenticated = authenticate(frame)
    except Exception:
        authenticated = False
    _require(authenticated is True, 'unauthorized')
    _require(transaction != 0)
    suffix = raw[41:]
    args = {}
    if subtype == BEGIN:
        _require(len(suffix) == _BEGIN.size)
        total, version, digest = _BEGIN.unpack(suffix)
        _require(version == 1, 'unsupported')
        args = dict(total_bytes=total, schema_version=version, hash=digest)
    elif subtype == CHUNK:
        _require(5 <= len(suffix) <= MAX_CHUNK + 4)
        args = dict(offset=_OFFSET.unpack_from(suffix)[0], data=suffix[4:])
    elif subtype == COMMIT:
        _require(len(suffix) == 32)
        args = dict(hash=suffix)
    else:
        _require(not suffix)
    try:
        return ConfigRequest(meta, ACTIONS[subtype], transaction, **args)
    except ValueError:
        raise ConfigCodecError('invalid') from None


def _result(result):
    _require(type(result) is ConfigResult)
    revision = result.revision
    _require((revision.config_epoch == revision.calibration_revision == 0) if revision.active_hash == ZERO_HASH
             else revision.config_epoch != 0 and revision.calibration_revision != 0)
    # Shared ConfigResult already requires a nonzero matching active hash for OK.


def encode_result(result: ConfigResult) -> bytes:
    _result(result)
    return _PREFIX.pack(RESULT, result.transaction_id) + _RESULT.pack(
        result.result, result.revision.config_epoch, result.revision.calibration_revision,
        result.requested_hash, result.revision.active_hash)


def decode_result(frame: Frame, identity: Identity) -> ConfigResult:
    meta = _frame(frame, identity)
    _require(len(frame.payload) == 82)
    subtype, transaction = _PREFIX.unpack_from(frame.payload)
    _require(subtype == RESULT, 'unsupported')
    status, epoch, calibration, requested, active = _RESULT.unpack_from(frame.payload, 9)
    try:
        result = ConfigResult(meta, transaction, status, Revision(epoch, calibration, active), requested)
    except ValueError:
        raise ConfigCodecError('invalid') from None
    _result(result)
    return result
