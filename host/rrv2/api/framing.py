"""API v1 framing. This is not the robot wire protocol."""
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from enum import Enum
import asyncio
import json
import struct

MAX_REQUEST = 16384
MAX_RESPONSE = 262144


def value(obj):
    if isinstance(obj, Enum):
        return obj.value
    if type(obj) is bytes:
        return obj.hex()
    if is_dataclass(obj):
        return {f.name: value(getattr(obj, f.name)) for f in fields(obj)}
    if isinstance(obj, Mapping):
        return {k: value(v) for k, v in obj.items()}
    if type(obj) in (tuple, list):
        return [value(v) for v in obj]
    if type(obj) in (str, int, float, bool, type(None)):
        return obj
    raise ValueError('unsupported response value')


def encode(obj, limit=MAX_RESPONSE):
    body = json.dumps(value(obj), ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()
    if not 0 < len(body) <= limit:
        raise ValueError('frame exceeds limit')
    return struct.pack('!I', len(body))+body


def unique(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError('duplicate key')
        out[k] = v
    return out


async def read(reader, limit=MAX_REQUEST):
    size, = struct.unpack('!I', await reader.readexactly(4))
    if not 0 < size <= limit:
        raise ValueError('frame exceeds limit')
    raw = await reader.readexactly(size)
    obj = json.loads(raw, object_pairs_hook=unique,
                     parse_constant=lambda _: (_ for _ in ()).throw(ValueError('nonfinite')))
    from rrv2.protocol.types import freeze_json
    freeze_json(obj, max_bytes=limit)
    return obj


async def write(writer, packet, timeout=2.):
    writer.write(packet)
    await asyncio.wait_for(writer.drain(), timeout)
