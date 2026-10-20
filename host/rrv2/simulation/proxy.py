"""Explicitly started loopback-only application proxy with bounded frame faults."""
import asyncio
import ipaddress
import time

from rrv2.protocol.contracts import HEADER, MAX_PAYLOAD, Frame, decode_frame
from rrv2.protocol.types import Error
from .faults import FaultLink, Faults, bounded, MAX_TIME


async def read_frame(reader):
    """Read one bounded public envelope; reject before allocating its body."""
    prefix = await reader.readexactly(HEADER.size)
    magic, version, kind, size, robot, session, _, _ = HEADER.unpack(prefix)
    if magic != b'RR' or version not in (1, 2) or size > MAX_PAYLOAD or not robot or not session:
        raise ValueError('invalid proxy envelope')
    Frame(kind, robot, session, 0, 0, version=version, boot_id=1 if version == 2 else 0).encode()
    boot = await reader.readexactly(8) if version == 2 else b''
    Frame(kind, robot, session, 0, 0, version=version, boot_id=int.from_bytes(boot, 'little')).encode()
    return decode_frame(prefix + boot + await reader.readexactly(size), allow_v2=True)


class FaultProxy:
    """Independent directional workers, no background work until start().

    Per connection there are two bounded FaultLinks and four tasks; acceptance
    above max_connections closes immediately. Slow destination drains time out.
    Half-open intentionally swallows messages without FIN/RST. Application loss,
    delay and frame bandwidth are not a model of kernel TCP retransmissions.
    """
    def __init__(self, *, seed=0, up=Faults(), down=Faults(), max_connections=16,
                 max_frames=128, max_bytes=262144, io_timeout=5):
        # Validate all settings without sockets or tasks.
        FaultLink(seed=seed, up=up, down=down, max_frames=max_frames, max_bytes=max_bytes)
        bounded(max_connections, 1, 16); bounded(io_timeout, 1, 60)
        self.seed, self.up, self.down = seed, up, down
        self.max_connections, self.max_frames, self.max_bytes = max_connections, max_frames, max_bytes
        self.io_timeout = io_timeout
        self._listener = None
        self._close_task = None
        self._lifecycle = asyncio.Lock()
        self._tasks, self._links = set(), {}
        self._serial = 0
        self._blocked = dict(up=False, down=False)
        self.port = None
        self.accepted = self.rejected = self.failures = 0

    async def start(self, target_host, target_port):
        async with self._lifecycle:
            if self._listener is not None:
                raise ValueError('proxy already started')
            if type(target_host) is not str or not ipaddress.ip_address(target_host).is_loopback:
                raise ValueError('proxy target must be literal loopback')
            bounded(target_port, 1, 65535)
            if self._close_task is not None and not self._close_task.done():
                raise ValueError('proxy is closing')
            self._close_task = None
            self._target = (target_host, target_port)
            self._listener = await asyncio.start_server(self._accept, '127.0.0.1', 0, limit=8192, backlog=8)
            self.port = self._listener.sockets[0].getsockname()[1]
            return self.port

    def half_open(self, direction, enabled=True):
        if direction not in self._blocked or type(enabled) is not bool:
            raise ValueError('invalid half-open setting')
        self._blocked[direction] = enabled
        for links in self._links.values():
            links[direction].half_open(direction, enabled)

    @property
    def connections(self):
        return len(self._tasks)

    @property
    def queued_bytes(self):
        return sum(link.stats.queued_bytes for pair in self._links.values() for link in pair.values())

    async def _accept(self, reader, writer):
        task = asyncio.current_task()
        if self._listener is None or len(self._tasks) >= self.max_connections:
            self.rejected = min(MAX_TIME, self.rejected + 1)
            writer.close(); return
        self._tasks.add(task)
        self.accepted = min(MAX_TIME, self.accepted + 1)
        # A reproducible RNG stream per accepted connection (accept order is not
        # claimed deterministic under real OS scheduling; use FaultLink fake time).
        self._serial = (self._serial + 1) & MAX_TIME
        links = {direction: FaultLink(seed=(self.seed + self._serial * 2 + index) & MAX_TIME,
                                     up=self.up, down=self.down, max_frames=self.max_frames,
                                     max_bytes=self.max_bytes)
                 for index, direction in enumerate(('up', 'down'))}
        self._links[task] = links
        for direction in links:
            links[direction].half_open(direction, self._blocked[direction])
        destination = None
        workers = []
        try:
            remote, destination = await asyncio.wait_for(asyncio.open_connection(*self._target, limit=8192), self.io_timeout)
            for direction, source, sink in (('up', reader, destination), ('down', remote, writer)):
                wake = asyncio.Event()
                workers.extend((asyncio.create_task(self._read(source, links[direction], direction, wake)),
                                asyncio.create_task(self._write(sink, links[direction], wake))))
            done, _ = await asyncio.wait(workers, return_when=asyncio.FIRST_COMPLETED)
            for completed in done:
                completed.result()
        except (OSError, ValueError, asyncio.IncompleteReadError, asyncio.TimeoutError):
            self.failures = min(MAX_TIME, self.failures + 1)
        finally:
            # EOF can begin cleanup just before close() cancels this handler.
            # Keep the one cleanup task alive through that cancellation race.
            cleanup = asyncio.create_task(self._cleanup(workers, links, writer, destination))
            try:
                await asyncio.shield(cleanup)
            except asyncio.CancelledError:
                await cleanup
                raise
            finally:
                self._links.pop(task, None); self._tasks.discard(task)

    async def _cleanup(self, workers, links, *writers):
        for worker in workers:
            worker.cancel()
        await asyncio.gather(*workers, return_exceptions=True)
        for link in links.values():
            link.close()
        for sink in writers:
            if sink is not None:
                sink.close()
                try:
                    await asyncio.wait_for(sink.wait_closed(), self.io_timeout)
                except (OSError, asyncio.TimeoutError):
                    pass

    async def _read(self, reader, link, direction, wake):
        while True:
            frame = await read_frame(reader)
            if isinstance(link.submit(direction, frame, time.monotonic_ns()), Error):
                raise ValueError('proxy queue exhausted')
            wake.set()

    async def _write(self, writer, link, wake):
        while True:
            wake.clear()
            for delivery in link.take(time.monotonic_ns(), max_items=1):
                writer.write(delivery.raw)
                await asyncio.wait_for(writer.drain(), self.io_timeout)
            due = link.next_due_ns
            if due is None:
                await wake.wait()
            else:
                try:
                    await asyncio.wait_for(wake.wait(), max(0, (due - time.monotonic_ns()) / 1e9))
                except asyncio.TimeoutError:
                    pass

    async def close(self):
        if self._close_task is None:
            self._close_task = asyncio.create_task(self._shutdown())
        await asyncio.shield(self._close_task)

    async def _shutdown(self):
        async with self._lifecycle:
            listener, self._listener = self._listener, None
            if listener is not None:
                listener.close()
            tasks = tuple(self._tasks)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if listener is not None:
                await listener.wait_closed()
            self.port = None
