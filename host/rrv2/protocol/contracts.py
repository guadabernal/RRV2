"""Strict, side-effect-free fleet envelope/offer codecs. No negotiation policy."""
from dataclasses import dataclass
import struct

MAX_PAYLOAD = 4096
HEADER = struct.Struct("<2sBBHQIII")
BOOT = struct.Struct("<Q")
OFFER = struct.Struct("<BBHQQ")
UPGRADE_CAPABILITY = 1 << 31
CAMERA_CAPABILITY = 1 << 4
KEEPALIVE_CAPABILITY = 1 << 5
KEEPALIVE_FEATURE = 1 << 9
LIFECYCLE_FEATURE = 1 << 11
REPLAY_FEATURE = 1 << 10
LOCAL_NAVIGATION_FEATURE = 1 << 12
NAVIGATION_FEATURES = (1 << 6) | (1 << 7) | LOCAL_NAVIGATION_FEATURE
KNOWN_FEATURES = (1 << 13) - 1


class ContractError(ValueError):
    """Malformed, unsupported or out-of-bound contract data."""


def _uint(value, bits, nonzero=False):
    if type(value) is not int or not int(nonzero) <= value < 1 << bits:
        raise ContractError("invalid unsigned integer")


@dataclass(frozen=True)
class Frame:
    kind: int
    robot_id: int
    session_id: int
    seq: int
    uptime_ms: int
    payload: bytes = b""
    version: int = 1
    boot_id: int = 0

    def encode(self) -> bytes:
        _uint(self.version, 8, True)
        _uint(self.kind, 8, True)
        if self.version not in (1, 2) or self.kind > (7 if self.version == 1 else 17):
            raise ContractError("unsupported version or kind")
        for value, bits, required in ((self.robot_id, 64, True), (self.session_id, 32, True),
                                      (self.seq, 32, False), (self.uptime_ms, 32, False),
                                      (self.boot_id, 64, self.version == 2)):
            _uint(value, bits, required)
        if self.version == 1 and self.boot_id:
            raise ContractError("v1 has no boot identity")
        if type(self.payload) is not bytes or len(self.payload) > MAX_PAYLOAD:
            raise ContractError("invalid payload")
        prefix = HEADER.pack(b"RR", self.version, self.kind, len(self.payload), self.robot_id,
                             self.session_id, self.seq, self.uptime_ms)
        return prefix + (BOOT.pack(self.boot_id) if self.version == 2 else b"") + self.payload


def decode_frame(raw: bytes, *, allow_v2: bool = False) -> Frame:
    """Decode exactly one complete frame; v2 requires explicit caller opt-in."""
    if type(allow_v2) is not bool or type(raw) is not bytes or len(raw) < HEADER.size:
        raise ContractError("invalid frame input")
    magic, version, kind, size, robot, session, seq, uptime = HEADER.unpack_from(raw)
    if magic != b"RR" or version not in ((1, 2) if allow_v2 else (1,)):
        raise ContractError("unsupported fleet header")
    offset = HEADER.size + (BOOT.size if version == 2 else 0)
    if size > MAX_PAYLOAD or len(raw) != offset + size:
        raise ContractError("invalid frame length")
    boot = BOOT.unpack_from(raw, HEADER.size)[0] if version == 2 else 0
    result = Frame(kind, robot, session, seq, uptime, raw[offset:], version, boot)
    result.encode()  # One validation path for identity, type and numeric domains.
    return result


@dataclass(frozen=True)
class Offer:
    min_version: int
    max_version: int
    supported: int
    required: int = 0

    def encode(self) -> bytes:
        _uint(self.min_version, 8, True)
        _uint(self.max_version, 8, True)
        _uint(self.supported, 64)
        _uint(self.required, 64)
        if self.min_version > self.max_version or self.required & ~self.supported:
            raise ContractError("invalid capability offer")
        return OFFER.pack(self.min_version, self.max_version, 0, self.supported, self.required)


def decode_offer(raw: bytes) -> Offer:
    if type(raw) is not bytes or len(raw) != OFFER.size:
        raise ContractError("invalid offer size")
    low, high, reserved, supported, required = OFFER.unpack(raw)
    if reserved:
        raise ContractError("nonzero reserved bits")
    result = Offer(low, high, supported, required)
    result.encode()
    return result
