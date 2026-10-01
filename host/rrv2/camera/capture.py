"""Independent bounded HTTP capture; supplied identity is association, not auth."""
import asyncio
import ipaddress
import time
from typing import Protocol
from urllib.parse import urlsplit

from rrv2.protocol.types import Code, Error, Identity, LegacyIdentity, Ok, Result, uint
from .frames import Jpeg, MAX_JPEG_BYTES
from .http_body import MAX_HEADER_BYTES, MAX_REQUEST_NS, read_response


def capture_address(url):
    if type(url) is not str or len(url) > 256 or not url.isascii():
        raise ValueError('invalid camera address')
    parts = urlsplit(url)
    if (parts.scheme != 'http' or parts.username is not None or parts.password is not None
            or parts.path != '/capture' or parts.query or parts.fragment or '%' in parts.netloc):
        raise ValueError('invalid camera address')
    host = str(ipaddress.ip_address(parts.hostname))
    port = 80 if parts.port is None else parts.port
    if not 1 <= port <= 65535:
        raise ValueError('invalid camera port')
    authority = f'[{host}]:{port}' if ':' in host else f'{host}:{port}'
    return host, port, authority


class CaptureClient(Protocol):
    async def capture(self, identity: Identity | LegacyIdentity, url: str,
                      deadline_ns: int, max_bytes: int) -> Result[Jpeg]: ...


class HttpCaptureClient:
    async def capture(self, identity, url, deadline_ns, max_bytes):
        writer = None
        try:
            if type(identity) not in (Identity, LegacyIdentity):
                return Error(Code.INVALID)
            uint(deadline_ns, 64)
            uint(max_bytes, 32)
            host, port, authority = capture_address(url)
            remaining = deadline_ns - time.monotonic_ns()
            if not 4 <= max_bytes <= MAX_JPEG_BYTES or remaining > MAX_REQUEST_NS:
                return Error(Code.INVALID)
            if remaining <= 0:
                return Error(Code.TIMEOUT)
            async with asyncio.timeout(remaining / 1e9):
                reader, writer = await asyncio.open_connection(host, port, limit=MAX_HEADER_BYTES)
                writer.transport.set_write_buffer_limits(high=16384, low=8192)
                timeout_ms = max(500, min(5000, (deadline_ns - time.monotonic_ns()) // 1_000_000))
                writer.write((f'GET /capture HTTP/1.1\r\nHost: {authority}\r\nConnection: close\r\n'
                              f'X-Camera-Timeout-Ms: {timeout_ms}\r\n\r\n').encode('ascii'))
                await writer.drain()
                result = await read_response(reader, deadline_ns, max_bytes)
                if isinstance(result, Error):
                    return result
                body = result.value
                frame = Jpeg(identity, body.frame_id, time.monotonic_ns(), body.width, body.height, body.content)
                return Ok(frame) if frame.received_ns <= deadline_ns else Error(Code.TIMEOUT)
        except TimeoutError:
            return Error(Code.TIMEOUT)
        except (OSError, ValueError, TypeError):
            return Error(Code.FAILED)
        finally:
            if writer is not None:
                # No pending body is reusable; abort retires the socket synchronously,
                # including cancellation during headers/body and repeated replacement.
                writer.transport.abort()
