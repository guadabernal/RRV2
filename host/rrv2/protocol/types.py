"""Shared inert in-process values; no wire, configuration or runtime policy."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
import json
import math
from types import MappingProxyType
from typing import Generic, TypeVar

ReadOnlyJSON = None | bool | int | float | str | tuple['ReadOnlyJSON', ...] | Mapping[str, 'ReadOnlyJSON']


def uint(value, bits):
    if type(value) is not int or not 0 <= value < 1 << bits:
        raise ValueError("invalid unsigned integer")


def freeze_json(value, max_bytes=65536):
    """Detach finite JSON with exact integer values and bounded depth/encoded size."""
    uint(max_bytes, 32)
    remaining, ancestors = max_bytes, set()

    def charge(size):
        nonlocal remaining
        remaining -= size
        if remaining < 0:
            raise ValueError("JSON exceeds byte budget")

    def atom(item):
        if type(item) is str and len(item) > max_bytes:
            raise ValueError("JSON exceeds byte budget")
        try:
            charge(len(json.dumps(item, ensure_ascii=False, allow_nan=False,
                                  separators=(',', ':')).encode('utf-8')))
        except (UnicodeError, OverflowError) as exc:
            raise ValueError("invalid JSON scalar") from None
        return item

    def visit(item, depth):
        if depth > 32:
            raise ValueError("JSON exceeds nesting budget")
        if type(item) in (str, bool, type(None), int, float):
            if type(item) is float and not math.isfinite(item):
                raise ValueError("nonfinite JSON number")
            if type(item) is int and not -(1 << 63) <= item < 1 << 64:
                raise ValueError("JSON integer outside 64-bit domain")
            return atom(item)
        if not isinstance(item, Mapping) and type(item) not in (list, tuple):
            raise ValueError("invalid JSON value")
        if id(item) in ancestors:
            raise ValueError("cyclic JSON value")
        ancestors.add(id(item))
        charge(2 + max(0, len(item) - 1))
        if isinstance(item, Mapping):
            result = {}
            for key, child in item.items():
                if type(key) is not str:
                    raise ValueError("JSON keys must be strings")
                atom(key)
                charge(1)
                result[key] = visit(child, depth + 1)
            result = MappingProxyType(result)
        else:
            result = tuple(visit(child, depth + 1) for child in item)
        ancestors.remove(id(item))
        return result

    return visit(value, 0)


def thaw_json(value):
    if isinstance(value, Mapping):
        return {key: thaw_json(child) for key, child in value.items()}
    if isinstance(value, tuple):
        return [thaw_json(child) for child in value]
    return value


@dataclass(frozen=True)
class Revision:
    config_epoch: int
    calibration_revision: int
    active_hash: bytes

    def __post_init__(self):
        uint(self.config_epoch, 32)
        uint(self.calibration_revision, 32)
        if type(self.active_hash) is not bytes or len(self.active_hash) != 32:
            raise ValueError("invalid revision hash")


class Code(StrEnum):
    INVALID = 'invalid'
    UNSUPPORTED = 'unsupported'
    UNAUTHORIZED = 'unauthorized'
    STALE = 'stale'
    BUSY = 'busy'
    FULL = 'full'
    NOT_READY = 'not_ready'
    CLOSED = 'closed'
    FAILED = 'failed'
    CONFLICT = 'conflict'
    TIMEOUT = 'timeout'


T = TypeVar('T')


@dataclass(frozen=True)
class Ok(Generic[T]):
    value: T


@dataclass(frozen=True)
class Error:
    code: Code
    detail: str = ''  # Callers supply fixed redacted descriptions, never exception text.

    def __post_init__(self):
        if not isinstance(self.code, Code) or type(self.detail) is not str or len(self.detail.encode('utf-8')) > 256:
            raise ValueError("invalid error record")


Result = Ok[T] | Error


# New records remain inert; validators reject coercion and never read clocks.
def require(condition):
    if not condition:
        raise ValueError('invalid protocol value')


def sint(value, bits):
    require(type(value) is int and -(1 << (bits - 1)) <= value < 1 << (bits - 1))


def finite(value):
    require(type(value) in (int, float))
    try:
        require(math.isfinite(value))
    except OverflowError:
        raise ValueError('invalid finite number') from None


def identifier(value):
    require(type(value) is str and 1 <= len(value) <= 64 and value.isascii())


def octets(value, limit, exact=None):
    require(type(value) is bytes and len(value) <= limit and (exact is None or len(value) == exact))


def collection(value, limit):
    require(type(value) in (tuple, list) and len(value) <= limit)
    return tuple(value)


@dataclass(frozen=True, slots=True)
class BootIdentity:
    """Diagnostic identity before connection; absence of session is explicit."""
    robot_id: int; boot_id: int
    def __post_init__(self):
        uint(self.robot_id, 64); uint(self.boot_id, 64)
        require(self.robot_id != 0 and self.boot_id != 0)


@dataclass(frozen=True, slots=True)
class Identity:
    robot_id: int; boot_id: int; session_id: int
    def __post_init__(self):
        BootIdentity(self.robot_id, self.boot_id); uint(self.session_id, 32)
        require(self.session_id != 0)


@dataclass(frozen=True, slots=True)
class LegacyIdentity:
    robot_id: int; session_id: int
    def __post_init__(self):
        uint(self.robot_id, 64); uint(self.session_id, 32)
        require(self.robot_id != 0 and self.session_id != 0)


@dataclass(frozen=True, slots=True)
class Stamp:
    identity: Identity | LegacyIdentity; stream: str; acquisition_id: int
    acquired_us: int | None; serialized_ms: int; received_ns: int | None
    utc_ns: int | None; uncertainty_us: int | None; revision: Revision | None
    native_epoch: int | None = None
    def __post_init__(self):
        require(type(self.identity) in (Identity, LegacyIdentity)); identifier(self.stream)
        uint(self.acquisition_id, 64); uint(self.serialized_ms, 32)
        require(type(self.identity) is LegacyIdentity or self.acquisition_id != 0)
        for value, bits in ((self.acquired_us, 64), (self.received_ns, 64), (self.utc_ns, 64), (self.uncertainty_us, 32)):
            if value is not None: uint(value, bits)
        require(self.revision is None or type(self.revision) is Revision)
        if self.native_epoch is not None:
            uint(self.native_epoch, 64); require(self.native_epoch != 0)


@dataclass(frozen=True, slots=True)
class Pose2:
    x_m: float; y_m: float; yaw_rad: float
    def __post_init__(self):
        finite(self.x_m); finite(self.y_m); finite(self.yaw_rad)


@dataclass(frozen=True, slots=True)
class Velocity:
    v_mps: float; w_radps: float
    def __post_init__(self):
        finite(self.v_mps); finite(self.w_radps)


@dataclass(frozen=True, slots=True)
class Submit:
    accepted: bool; replaced: int; dropped: int; reason: Code | None
    def __post_init__(self):
        require(type(self.accepted) is bool and (self.reason is None or type(self.reason) is Code))
        uint(self.replaced, 32); uint(self.dropped, 32)


@dataclass(frozen=True, slots=True)
class Grant:
    """Structural grant evidence only; construction proves no live authority."""
    identity: Identity
    owner_id: int
    epoch: int
    expires_us: int
    revision: Revision

    def __post_init__(self):
        require(type(self.identity) is Identity and type(self.revision) is Revision)
        for value in (self.owner_id, self.epoch, self.expires_us):
            uint(value, 64)
            require(value != 0)
        require(self.revision.config_epoch != 0 and self.revision.calibration_revision != 0
                and self.revision.active_hash != bytes(32))


@dataclass(frozen=True, slots=True)
class ResetBarrier:
    """A structural identifier; only a trusted issuer can prove a stopped reset."""
    id: int
    old_revision: Revision

    def __post_init__(self):
        uint(self.id, 64)
        require(self.id != 0 and type(self.old_revision) is Revision)
