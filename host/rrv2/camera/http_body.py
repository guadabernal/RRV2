"""Bounded independent HTTP JPEG response parsing, without identity association."""
import asyncio
from dataclasses import dataclass
import time

from rrv2.protocol.types import Code, Error, Ok, Result, uint
from .frames import MAX_JPEG_BYTES, dimensions

MAX_HEADER_BYTES = 8192
MAX_REQUEST_NS = 5_000_000_000


@dataclass(frozen=True, slots=True)
class CapturedBody:
    frame_id: int
    width: int
    height: int
    content: bytes


def decimal(value: bytes, maximum: int) -> int:
    if not value or len(value) > 20 or not value.isdigit():
        raise ValueError('invalid numeric header')
    result = int(value)
    if not 1 <= result <= maximum:
        raise ValueError('invalid numeric header')
    return result


async def read_response(reader: asyncio.StreamReader, deadline_ns: int, max_bytes: int) -> Result[CapturedBody]:
    """Caller uses a reader with MAX_HEADER_BYTES limit and closes after this body.

    The absolute host deadline covers all header/body waits; partial results never
    escape. No redirect, transfer/content encoding, or ambiguous duplicate header
    is accepted. No header is treated as device identity or trusted device time.
    """
    try:
        uint(deadline_ns, 64)
        uint(max_bytes, 32)
        remaining = deadline_ns - time.monotonic_ns()
        if not 4 <= max_bytes <= MAX_JPEG_BYTES or remaining > MAX_REQUEST_NS:
            return Error(Code.INVALID)
        if remaining <= 0:
            return Error(Code.TIMEOUT)
        async with asyncio.timeout(remaining / 1e9):
            raw = await reader.readuntil(b'\r\n\r\n')
            if len(raw) > MAX_HEADER_BYTES:
                return Error(Code.FULL)
            lines = raw[:-4].split(b'\r\n')
            status = lines[0].split(b' ', 2)
            if len(status) < 2 or status[0] not in (b'HTTP/1.0', b'HTTP/1.1'):
                return Error(Code.INVALID)
            if status[1] != b'200':
                return Error(Code.NOT_READY)
            headers = {}
            for line in lines[1:]:
                key, value = line.split(b':', 1)
                if not key or any(c not in b'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-' for c in key):
                    return Error(Code.INVALID)
                key, value = key.lower(), value.strip(b' \t')
                if key in headers or any(c < 32 or c > 126 for c in value):
                    return Error(Code.INVALID)
                headers[key] = value
            if b'transfer-encoding' in headers or b'content-encoding' in headers:
                return Error(Code.UNSUPPORTED)
            if headers.get(b'content-type', b'').lower() != b'image/jpeg':
                return Error(Code.INVALID)
            length = decimal(headers.get(b'content-length', b''), MAX_JPEG_BYTES)
            if length > max_bytes:
                return Error(Code.FULL)
            frame_id = decimal(headers.get(b'x-camera-frame-id', b''), (1 << 64) - 1)
            body = await reader.readexactly(length)
            width, height = dimensions(body)
            if time.monotonic_ns() > deadline_ns:
                return Error(Code.TIMEOUT)
            return Ok(CapturedBody(frame_id, width, height, body))
    except TimeoutError:
        return Error(Code.TIMEOUT)
    except asyncio.LimitOverrunError:
        return Error(Code.FULL)
    except (ValueError, asyncio.IncompleteReadError, OSError):
        return Error(Code.INVALID)
