"""Bounded loopback-only read-only viewer over the shared host camera worker."""
import asyncio
import json
import time
import uuid
from urllib.parse import parse_qs, urlsplit

from rrv2.protocol.types import Error
from .page import PAGE


class Viewer:
    def __init__(self, worker, port=8081):
        if type(port) is not int or not 0 <= port <= 65535:
            raise ValueError('invalid viewer port')
        self.worker, self.port = worker, port
        self.instance_id = uuid.uuid4().hex  # this viewer lifetime, never a device boot ID
        self._server = None
        self._handlers = set()
        self._closed = False

    @property
    def address(self):
        return None if self._server is None else self._server.sockets[0].getsockname()

    async def start(self):
        if self._closed:
            raise RuntimeError('viewer closed')
        if self._server is None:
            self._server = await asyncio.start_server(self._accept, '127.0.0.1', self.port, limit=8192, backlog=16)

    def _accept(self, reader, writer):
        if self._closed or len(self._handlers) >= 16:
            writer.transport.abort()
            return
        task = asyncio.create_task(self._serve(reader, writer), name='camera-viewer')
        self._handlers.add(task)
        def finished(done):
            self._handlers.discard(done)
            # Cancellation before the coroutine's first turn never enters its
            # finally block. Retire the accepted socket in either case.
            writer.transport.abort()
        task.add_done_callback(finished)

    async def _send(self, writer, status, body=b'', content_type='text/plain', extra=''):
        header = (f'HTTP/1.1 {status}\r\nContent-Type: {content_type}\r\nContent-Length: {len(body)}\r\n'
                  f'X-Host-Viewer-Instance: {self.instance_id}\r\nConnection: close\r\nCache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\n'
                  "Content-Security-Policy: default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src blob:; connect-src 'self'\r\n"
                  + extra + '\r\n')
        writer.write(header.encode('ascii'))
        for offset in range(0, len(body), 16384):
            writer.write(body[offset:offset + 16384])
            await writer.drain()
        await writer.drain()

    async def _serve(self, reader, writer):
        sub = None
        try:
            writer.transport.set_write_buffer_limits(high=16384, low=8192)
            async with asyncio.timeout(5):
                async with asyncio.timeout(1):
                    raw = await reader.readuntil(b'\r\n\r\n')
                if len(raw) > 8192:
                    return
                lines = raw.decode('ascii').split('\r\n')
                method, target, version = lines[0].split(' ')
                if method != 'GET' or version != 'HTTP/1.1' or len(target) > 256:
                    await self._send(writer, '400 Bad Request')
                    return
                headers = {}
                for line in lines[1:-2]:
                    key, value = line.split(':', 1)
                    key = key.lower()
                    if key in headers:
                        return
                    headers[key] = value.strip()
                allowed = (f'127.0.0.1:{self.address[1]}', f'localhost:{self.address[1]}')
                if (headers.get('host') not in allowed or headers.get('sec-fetch-site') == 'cross-site'
                        or 'origin' in headers and headers['origin'] != 'http://' + headers.get('host', '')):
                    await self._send(writer, '403 Forbidden')
                    return
                url = urlsplit(target)
                if url.scheme or url.netloc or url.fragment:
                    return
                if url.path == '/' and not url.query:
                    await self._send(writer, '200 OK', PAGE.encode(), 'text/html; charset=utf-8')
                elif url.path == '/robots' and not url.query:
                    data = [dict(key=format(i, '012x'), connected=self.worker.health(i).state not in ('offline', 'closed'))
                            for i in self.worker.robot_ids()]
                    await self._send(writer, '200 OK', json.dumps(data).encode(), 'application/json')
                elif url.path.startswith('/frame/'):
                    key = url.path[7:]
                    if not 12 <= len(key) <= 16 or any(c not in '0123456789abcdef' for c in key):
                        return
                    query = parse_qs(url.query, keep_blank_values=True, max_num_fields=1)
                    after = query.get('after', [''])[0]
                    if set(query) - {'after'} or len(after) > 41:
                        return
                    if after and (len(after.split(':')) != 2 or any(not x.isdigit() or len(x) > 20 for x in after.split(':'))):
                        return
                    robot_id = int(key, 16)
                    sub = self.worker.subscribe(robot_id)
                    expires = time.monotonic_ns() + 4_000_000_000
                    while True:
                        result = await sub.next(expires)
                        if isinstance(result, Error):
                            await self._send(writer, '503 Unavailable')
                            return
                        health = self.worker.health(robot_id)
                        if health.state in ('offline', 'closed') or health.identity != result.value.identity:
                            continue
                        cursor = f'{health.generation}:{result.value.frame_id}'
                        if cursor != after:
                            break
                    await self._send(writer, '200 OK', result.value.content, 'image/jpeg',
                                     f'X-Host-Camera-Generation: {health.generation}\r\nX-Camera-Frame-Id: {result.value.frame_id}\r\n')
                else:
                    await self._send(writer, '404 Not Found')
        except (TimeoutError, OSError, ValueError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            pass
        finally:
            if sub is not None:
                sub.close()
            writer.transport.abort()

    async def close(self):
        self._closed = True
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
        tasks = tuple(self._handlers)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._handlers.clear()
        self._server = None
