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
