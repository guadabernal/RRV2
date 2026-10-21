"""Spawned owners with bounded, nonblocking parent-side socket IO."""
import asyncio
from collections import deque
import multiprocessing
import os
import socket
import struct
import time

from rrv2.mapping.values import CloseResult
from rrv2.protocol.types import Code, Error, Ok

FRAME_BYTES = 4 * 1024 * 1024
TURN_BYTES = 65536


def _read(sock, size):
    chunks = bytearray()
    while len(chunks) < size:
        value = sock.recv(size - len(chunks))
        if not value:
            raise EOFError
        chunks.extend(value)
    return bytes(chunks)


def child_loop(sock, factory, options, source_incarnation=None):
    try:
        owner = factory(options)
        sock.sendall(struct.pack(">I", 1) + b"R")
        while True:
            size = struct.unpack(">I", _read(sock, 4))[0]
            if size == 0:
                break
            if size > FRAME_BYTES:
                raise ValueError("oversize job")
            raw = _read(sock, size)
            if source_incarnation is not None and raw.startswith(b'\xffSOURCE'):
                from rrv2.storage.codec import decode
                incarnation, binding, request = decode(raw[7:], FRAME_BYTES, 32768)
                if incarnation != source_incarnation:
                    raise ValueError('source worker incarnation changed')
                result = owner.source_call(request, binding, source_incarnation)
            else:
                result = owner(raw)
            if type(result) is not bytes or len(result) > FRAME_BYTES:
                raise ValueError("oversize result")
            sock.sendall(struct.pack(">I", len(result)) + result)
    except EOFError:
        pass
    finally:
        sock.close()


class Worker:
    """One child with an incoming payload cap, excluding the four-byte frame header."""
    def __init__(self, factory, options, result, *, entries=8, byte_limit=131072,
                 timeout=.5, startup_timeout=10, grants=None, incoming_limit=FRAME_BYTES,
                 source_channel=False):
        if type(incoming_limit) is not int or not 1 <= incoming_limit <= FRAME_BYTES:
            raise ValueError("invalid incoming payload limit")
        loop = asyncio.get_running_loop()
        self.queue = deque()
        self.queued_bytes = 0
        self.entries, self.byte_limit = entries, byte_limit
        self.result = result
        self.timeout, self.startup_timeout = timeout, startup_timeout
        self.grants = grants
        self.source_incarnation = os.urandom(16) if source_channel else None
        self.sent = b""
        self.offset = 0
        self.incoming = bytearray()
        self.incoming_limit = incoming_limit
        self.expected = None
        self.busy = self.ready = self.retired = self.failed = False
        self.dropped = 0
        self.started = self.dispatched = time.monotonic()
        self.parent, child = socket.socketpair()
        self.parent.setblocking(False)
        self.process = multiprocessing.get_context("spawn").Process(
            target=child_loop, args=(child, factory, options, self.source_incarnation), daemon=True)
        try:
            self.process.start()
        except BaseException:
            self.parent.close()
            child.close()
            raise
        child.close()
        self.task = loop.create_task(self._run())

    def submit(self, raw):
        if self.retired or self.failed or self.process.exitcode is not None:
            return Error(Code.CLOSED)
        if type(raw) is not bytes or len(raw) > FRAME_BYTES:
            return Error(Code.INVALID)
        if (len(self.queue) + int(self.busy) >= self.entries
                or self.queued_bytes + len(raw) + 4 > self.byte_limit):
            self.dropped += 1
            return Error(Code.FULL)
        self.queue.append(raw)
        self.queued_bytes += len(raw) + 4
        return Ok(None)

    def submit_source(self, raw, binding):
        from rrv2.storage.codec import encode
        if self.source_incarnation is None:
            return Error(Code.INVALID)
        try:
            packet = b'\xffSOURCE' + encode((self.source_incarnation, binding, raw), FRAME_BYTES - 7, 32768)
        except (ValueError, TypeError, OverflowError):
            return Error(Code.INVALID)
        return self.submit(packet)

    @property
    def inventory(self):
        return dict(entries=len(self.queue) + int(self.busy), bytes=self.queued_bytes,
                    result_bytes=len(self.incoming), alive=self.process.exitcode is None)

    def retire(self, *, drain=False):
        self.retired = True
        if not drain:
            self.dropped += len(self.queue)
            self.queued_bytes -= sum(len(raw) + 4 for raw in self.queue)
            self.queue.clear()

    def _pump(self):
        budget = TURN_BYTES
        for _ in range(2):
            remaining = (4 if self.expected is None else self.expected) - len(self.incoming)
            try:
                data = self.parent.recv(min(budget, remaining))
                if not data:
                    raise EOFError
                self.incoming.extend(data)
                budget -= len(data)
            except BlockingIOError:
                break
            if self.expected is None and len(self.incoming) == 4:
                self.expected = struct.unpack(">I", self.incoming)[0]
                self.incoming.clear()
                if not 0 < self.expected <= self.incoming_limit:
                    raise ValueError("invalid worker frame")
            else:
                break
        if self.expected is not None and len(self.incoming) >= self.expected:
            raw = bytes(self.incoming[:self.expected])
            del self.incoming[:self.expected]
            self.expected = None
            if not self.ready:
                if raw != b"R":
                    raise ValueError("invalid worker readiness")
                self.ready = True
            else:
                self.busy = False
                if self.grants is not None:
                    self.grants.release(self)
                self.queued_bytes = sum(len(value) + 4 for value in self.queue)
                self.result(raw)
        if (self.ready and not self.busy and self.queue
                and (self.grants is None or self.grants.acquire(self))):
            raw = self.queue.popleft()
            self.sent, self.offset = struct.pack(">I", len(raw)) + raw, 0
            self.busy = True
            self.dispatched = time.monotonic()
        if self.sent:
            try:
                amount = self.parent.send(memoryview(self.sent)[self.offset:self.offset + TURN_BYTES])
                self.offset += amount
                if self.offset == len(self.sent):
                    self.sent = b""
                    self.offset = 0
            except BlockingIOError:
                pass
        now = time.monotonic()
        if ((not self.ready and now - self.started > self.startup_timeout)
                or self.busy and now - self.dispatched > self.timeout):
            raise TimeoutError

    async def _run(self):
        try:
            while self.process.exitcode is None:
                self._pump()
                if self.retired and not self.busy and not self.queue:
                    self.parent.shutdown(socket.SHUT_WR)
                    break
                await asyncio.sleep(.002)
        except Exception:
            self.failed = True
            self.retire()
            if self.process.exitcode is None:
                self.process.terminate()
        finally:
            if self.failed:
                await asyncio.sleep(.2)
                if self.process.exitcode is None:
                    self.process.kill()

    async def settle(self, deadline):
        while self.process.exitcode is None and time.monotonic() < deadline - .2:
            await asyncio.sleep(.005)
        if self.process.exitcode is None:
            self.process.terminate()
        while self.process.exitcode is None and time.monotonic() < deadline - .1:
            await asyncio.sleep(.005)
        if self.process.exitcode is None:
            self.process.kill()
        while self.process.exitcode is None and time.monotonic() < deadline:
            await asyncio.sleep(.005)
        settled = self.process.exitcode is not None
        if settled:
            self.parent.close()
            if not self.task.done():
                self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        return CloseResult(settled, () if settled else (self.process.pid,), discarded=self.dropped)


class MapperSlots:
    def __init__(self, maximum=16):
        self.maximum = maximum
        self.workers = []
        self.grants = Grants(min(4, max(1, (os.cpu_count() or 2) - 1)))
        self.deadline = None

    def create(self, factory, options, result):
        if self.deadline is not None:
            return None
        for worker in self.workers:
            if worker.process.exitcode is not None:
                worker.parent.close()
                if not worker.task.done():
                    worker.task.cancel()
        self.workers[:] = [worker for worker in self.workers if worker.process.exitcode is None]
        if len(self.workers) >= self.maximum:
            return None
        worker = Worker(factory, options, result, byte_limit=131072, grants=self.grants)
        self.workers.append(worker)
        return worker

    def retire(self):
        if self.deadline is None:
            self.deadline = time.monotonic() + 1
        for worker in self.workers:
            worker.retire()

    async def close(self):
        self.retire()
        deadline = self.deadline
        results = await asyncio.gather(*(worker.settle(deadline) for worker in self.workers))
        return CloseResult(all(value.settled for value in results),
                           tuple(pid for value in results for pid in value.unsettled),
                           discarded=sum(value.discarded for value in results))


class Grants:
    def __init__(self, maximum):
        self.maximum = maximum
        self.active = set()
        self.waiting = deque(maxlen=16)

    def acquire(self, worker):
        self.active = {item for item in self.active if item.process.exitcode is None}
        self.waiting = deque((item for item in self.waiting
                              if not item.retired and item.process.exitcode is None), maxlen=16)
        if worker not in self.waiting:
            self.waiting.append(worker)
        if len(self.active) >= self.maximum or self.waiting[0] is not worker:
            return False
        self.waiting.popleft()
        self.active.add(worker)
        return True

    def release(self, worker):
        self.active.discard(worker)
