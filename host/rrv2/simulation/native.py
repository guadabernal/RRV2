"""Explicit loopback bridge to a prebuilt real-native, fake-SDK child.

The caller supplies one absolute monotonic deadline for the whole case, at most
55 seconds away. Import and construction open no sockets and launch no child.
"""
import asyncio
from dataclasses import dataclass, replace
import ipaddress
from pathlib import Path
import struct
import time

from rrv2.protocol.contracts import HEADER, decode_frame
from .proxy import read_frame

PACKET = struct.Struct('<BI')
MAX_PACKET = 8192
MAX_FRAME = 4130
MAX_FRAMES = 64
MAX_BYTES = MAX_FRAME * MAX_FRAMES


@dataclass(frozen=True)
class NativeSnapshot:
    native_ms: int = 0
    robot_id: int = 0
    boot_id: int = 0
    session_id: int = 0
    left_percent: int = 0
    right_percent: int = 0
    mode: int = 0
    safety_reason: int = 0
    native_epoch: int = 0
    left_encoder: int = 0
    right_encoder: int = 0
    native_tx_bytes: int = 0
    native_tx_records: int = 0
    native_input_bytes: int = 0
    connected: bool = False
    version: int = 0
    observed_ns: int = 0
    last_ack: int | None = None
    last_moving_ms: int = 0
    stopped_at_ms: int = 0
    pipe_bytes: int = 0
    output_bytes: int = 0
    motor_deadline_ms: int = 0
    ticks: int = 0
    parsed_seq: int = 0
    pipe_peak_bytes: int = 0
    output_peak_bytes: int = 0
    blocked_pipe_writes: int = 0
    permit_until_us: int = 0
    clock_base_us: int = 0
    clock_origin_steady_ns: int = 0
    host_launch_started_ns: int | None = None
    host_first_reply_ns: int | None = None
    child_pid: int | None = None
    child_returncode: int | None = None
    queued_frames: int = 0
    queued_bytes: int = 0
    received_frames: int = 0
    emitted_frames: int = 0
    failure: str | None = None
    owned_tasks: int = 0


class NativePeer:
    """Own one child, one loopback connection, and bounded directional queues."""
    def __init__(self, binary, *, robot_id=1, boot_seed=100, deadline):
        if type(robot_id) is not int or not 1 <= robot_id < 2**48:
            raise ValueError('invalid synthetic robot identity')
        if type(boot_seed) is not int or not 1 <= boot_seed < 2**31:
            raise ValueError('invalid synthetic boot seed')
        if type(deadline) not in (float, int) or not time.monotonic() < deadline <= time.monotonic() + 55:
            raise ValueError('one absolute deadline within 55 seconds is required')
        self.binary, self.robot_id, self.boot_seed = Path(binary).resolve(), robot_id, boot_seed
        self.deadline = deadline
        self._child = self._writer = None
        self._tasks = []
        self._lock = asyncio.Lock()
        self._lifecycle = asyncio.Lock()
        self._up, self._down = asyncio.Queue(MAX_FRAMES), asyncio.Queue(MAX_FRAMES)
        self._bytes = 0
        self._snapshot = NativeSnapshot()
        self._close_task = None
        self._started = False
        self._stderr = bytearray()
        self._wire = bytearray()
        self._attached = False
        self._disconnect_task = None
        self._pump_stop = asyncio.Event()
        self._native_task = None

    def _remaining(self):
        remaining = self.deadline - time.monotonic() - 2
        if remaining <= 0:
            raise TimeoutError('native case deadline')
        return min(1, remaining)

    @property
    def stderr(self):
        return bytes(self._stderr)

    def snapshot(self):
        return replace(self._snapshot, child_pid=self._child.pid if self._child else None,
                       child_returncode=self._child.returncode if self._child else None,
                       queued_frames=self._up.qsize() + self._down.qsize(), queued_bytes=self._bytes,
                       owned_tasks=sum(not task.done() for task in self._tasks) +
                       sum(task is not None and not task.done() for task in (self._disconnect_task, self._close_task)))

    async def start(self, host, port):
        try:
            async with self._lifecycle:
                return await self._start(host, port)
        except BaseException:
            await self.close()
            raise

    async def _start(self, host, port):
        if self._started or self._close_task is not None or type(host) is not str or not ipaddress.ip_address(host).is_loopback:
            raise ValueError('start requires an unused peer and literal loopback')
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError('invalid loopback port')
        self._started = True
        self._snapshot = replace(self._snapshot, host_launch_started_ns=time.monotonic_ns())
        self._child = await asyncio.wait_for(asyncio.create_subprocess_exec(
                str(self.binary), str(self.robot_id), str(self.boot_seed),
                str(max(1, min(53000, int((self.deadline - time.monotonic() - 1) * 1000)))),
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE, limit=MAX_PACKET + 5), self._remaining())
        self._tasks.append(asyncio.create_task(self._errors()))
        self._child.stdin.transport.set_write_buffer_limits(high=MAX_FRAME, low=0)
        await self._reply()
        self._snapshot = replace(self._snapshot, host_first_reply_ns=time.monotonic_ns())
        reader, self._writer = await asyncio.wait_for(
            asyncio.open_connection(host, port, limit=MAX_FRAME), self._remaining())
        self._writer.transport.set_write_buffer_limits(high=MAX_FRAME, low=0)
        self._attached = True
        self._pumps(reader)
        return self

    def _pumps(self, reader):
        self._pump_stop.clear()
        self._native_task = asyncio.create_task(self._guard(self._run()))
        self._tasks.extend((asyncio.create_task(self._network(self._receive(reader))),
                            asyncio.create_task(self._network(self._send())),
                            self._native_task))

    async def _network(self, operation):
        try:
            await operation
        except (OSError, ValueError, EOFError, asyncio.IncompleteReadError, TimeoutError):
            if self._attached and self._close_task is None and (
                    self._disconnect_task is None or self._disconnect_task.done()):
                self._disconnect_task = asyncio.create_task(self.disconnect())

    async def _errors(self):
        while True:
            chunk = await self._child.stderr.read(1024)
            if not chunk:
                return
            if len(self._stderr) + len(chunk) > 16384:
                self._snapshot = replace(self._snapshot, failure='native stderr limit')
                self._child.kill()
                return
            self._stderr.extend(chunk)

    async def _guard(self, operation):
        try:
            await operation
        except (OSError, ValueError, EOFError, asyncio.IncompleteReadError, TimeoutError) as exc:
            self._snapshot = replace(self._snapshot, failure=type(exc).__name__)
            if self._close_task is None:
                self._close_task = asyncio.create_task(self._shutdown())

    async def _reply(self, *, discard=False):
        while True:
            header = await asyncio.wait_for(self._child.stdout.readexactly(PACKET.size), self._remaining())
            kind, size = PACKET.unpack(header)
            if kind not in (1, 2, 3) or size > MAX_PACKET or kind == 2 and size != 136 or kind == 3 and size:
                raise ValueError('invalid native packet')
            body = await asyncio.wait_for(self._child.stdout.readexactly(size), self._remaining())
            if kind == 3:
                if not discard:
                    raise ValueError('unexpected native transport boundary')
                self._wire.clear()
                self._snapshot = replace(self._snapshot, last_ack=None)
            elif kind == 1:
                if len(self._wire) + len(body) > MAX_PACKET + MAX_FRAME:
                    raise ValueError('native frame assembly full')
                self._wire.extend(body)
                while len(self._wire) >= HEADER.size:
                    fields = HEADER.unpack_from(self._wire)
                    if fields[3] > 4096:
                        raise ValueError('invalid native frame length')
                    length = HEADER.size + (8 if fields[1] == 2 else 0) + fields[3]
                    if len(self._wire) < length:
                        break
                    raw = bytes(self._wire[:length])
                    frame = decode_frame(raw, allow_v2=True)
                    del self._wire[:length]
                    if not discard and self._bytes + len(raw) > MAX_BYTES:
                        raise ValueError('native output queue full')
                    if not discard:
                        self._bytes += len(raw)
                        await asyncio.wait_for(self._down.put(raw), self._remaining())
                    if frame.kind == 4 and len(frame.payload) == 5:
                        self._snapshot = replace(self._snapshot, last_ack=int.from_bytes(frame.payload[:4], 'little'))
                    self._snapshot = replace(self._snapshot, emitted_frames=self._snapshot.emitted_frames + 1)
            else:
                def number(at, size, signed=False):
                    return int.from_bytes(body[at:at + size], 'little', signed=signed)
                self._snapshot = replace(self._snapshot, native_ms=number(0, 8), robot_id=number(8, 8),
                    boot_id=number(16, 8), session_id=number(24, 4), left_percent=number(28, 2, True),
                    right_percent=number(30, 2, True), mode=body[32], safety_reason=body[33],
                    native_epoch=number(34, 8), left_encoder=number(42, 4, True), right_encoder=number(46, 4, True),
                    native_tx_bytes=number(50, 4), native_tx_records=number(54, 4), native_input_bytes=number(58, 4),
                    connected=bool(body[62]), version=body[63], observed_ns=time.monotonic_ns(),
                    last_moving_ms=number(64, 8), stopped_at_ms=number(72, 8), pipe_bytes=number(80, 4),
                    output_bytes=number(84, 4), motor_deadline_ms=number(88, 4), ticks=number(92, 4), parsed_seq=number(96, 4),
                    pipe_peak_bytes=number(100, 4), output_peak_bytes=number(104, 4), blocked_pipe_writes=number(108, 4), permit_until_us=number(112, 8),
                    clock_base_us=number(120, 8), clock_origin_steady_ns=number(128, 8))
                return

    async def _command(self, kind, body=b'', *, discard=False):
        async with self._lock:
            self._child.stdin.write(PACKET.pack(kind, len(body)) + body)
            await asyncio.wait_for(self._child.stdin.drain(), self._remaining())
            await self._reply(discard=discard)

    async def set_output_limit(self, count):
        """Limit each fake socket send to 0..8192 bytes, without freezing safety."""
        if type(count) is not int or not 0 <= count <= MAX_PACKET:
            raise ValueError('invalid synthetic send limit')
        await self._command(4, struct.pack('<H', count))

    async def hold_tof(self, enabled):
        if type(enabled) is not bool:
            raise ValueError('invalid synthetic acquisition hold')
        await self._command(5, bytes([enabled]))

    async def inject_tof(self, sensor, distances_mm):
        if type(sensor) is not int or not 0 <= sensor < 3:
            raise ValueError('invalid synthetic sensor')
        if type(distances_mm) not in (tuple, list) or len(distances_mm) != 64 or any(
                type(value) is not int or not 0 <= value <= 32767 for value in distances_mm):
            raise ValueError('64 synthetic uint15 millimetre ranges are required')
        await self._command(8, bytes([sensor]) + struct.pack('<64H', *distances_mm))

    async def inject_encoders(self, left, right):
        if any(type(value) is not int or not -2**31 <= value < 2**31 for value in (left, right)):
            raise ValueError('invalid synthetic encoder counts')
        await self._command(9, struct.pack('<ii', left, right))

    async def observe(self):
        await self._command(3)
        return self.snapshot()

    async def _stop_pumps(self):
        self._pump_stop.set()
        workers = self._tasks[1:]
        for task in workers:
            if task is not self._native_task:
                task.cancel()
        await asyncio.gather(*(task for task in workers if task is not self._native_task), return_exceptions=True)
        if self._native_task is not None:
            await asyncio.wait_for(asyncio.shield(self._native_task), self._remaining())
        self._tasks = self._tasks[:1]

    def _discard(self, *, assembly=True):
        for queue in (self._up, self._down):
            while not queue.empty():
                queue.get_nowait()
        self._bytes = 0
        if assembly:
            self._wire.clear()

    async def disconnect(self):
        """Retire this TCP generation while preserving the native child and boot."""
        try:
            async with self._lifecycle:
                if self._close_task is not None or not self._attached:
                    return self.snapshot()
                self._attached = False
                await self._stop_pumps()
                self._writer.close()
                try:
                    await asyncio.wait_for(self._writer.wait_closed(), .2)
                except (OSError, TimeoutError):
                    pass
                self._writer = None
                self._discard(assembly=False)
                await self._command(7, b'\x00', discard=True)
                self._discard()
                self._pump_stop.clear()
                self._native_task = asyncio.create_task(self._guard(self._run()))
                self._tasks.append(self._native_task)
                return self.snapshot()
        except BaseException:
            await self.close()
            raise

    async def reconnect(self, host, port):
        """Open a new loopback stream and restore the same native boot's link."""
        if type(host) is not str or not ipaddress.ip_address(host).is_loopback or type(port) is not int or not 1 <= port <= 65535:
            raise ValueError('reconnect requires literal loopback and a valid port')
        try:
            async with self._lifecycle:
                if self._attached or self._close_task is not None or self._child is None or self._child.returncode is not None:
                    raise ValueError('reconnect requires a disconnected live native child')
                await self._stop_pumps()
                await self._command(7, b'\x01')
                while not self._snapshot.connected:
                    self._remaining()
                    await asyncio.sleep(.01)
                    await self._command(3)
                reader, self._writer = await asyncio.wait_for(
                    asyncio.open_connection(host, port, limit=MAX_FRAME), self._remaining())
                self._writer.transport.set_write_buffer_limits(high=MAX_FRAME, low=0)
                self._attached = True
                self._pumps(reader)
                return self
        except BaseException:
            await self.close()
            raise

    async def _receive(self, reader):
        while True:
            self._remaining()
            frame = await asyncio.wait_for(read_frame(reader), self.deadline - time.monotonic() - 2)
            raw = frame.encode()
            if self._up.full() or self._bytes + len(raw) > MAX_BYTES:
                raise ValueError('native input queue full')
            self._up.put_nowait(raw)
            self._bytes += len(raw)

    async def _send(self):
        while True:
            self._remaining()
            raw = await asyncio.wait_for(self._down.get(), self.deadline - time.monotonic() - 2)
            self._bytes -= len(raw)
            self._writer.write(raw)
            await asyncio.wait_for(self._writer.drain(), self._remaining())

    async def _run(self):
        while not self._pump_stop.is_set():
            self._remaining()
            for _ in range(8):
                if self._up.empty():
                    break
                raw = self._up.get_nowait()
                self._bytes -= len(raw)
                await self._command(1, raw)
                self._snapshot = replace(self._snapshot, received_frames=self._snapshot.received_frames + 1)
            await self._command(3)
            if self._attached and not self._snapshot.connected:
                raise ConnectionError('native connection retired')
            await asyncio.sleep(.01)

    async def close(self):
        if self._close_task is None:
            self._close_task = asyncio.create_task(self._shutdown())
        await asyncio.shield(self._close_task)

    async def _shutdown(self):
        async with self._lifecycle:
            await self._retire()

    async def _retire(self):
        if self._disconnect_task is not None and self._disconnect_task is not asyncio.current_task():
            self._disconnect_task.cancel()
            await asyncio.gather(self._disconnect_task, return_exceptions=True)
        force = False
        try:
            await asyncio.wait_for(self._stop_pumps(), .3)
        except TimeoutError:
            force = True
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        if self._writer is not None:
            self._writer.close()
            try:
                await asyncio.wait_for(self._writer.wait_closed(), .2)
            except (TimeoutError, OSError):
                pass
        if self._child is not None and self._child.returncode is None:
            try:
                if force:
                    raise TimeoutError('native pipe did not settle')
                await asyncio.wait_for(self._command(6, discard=True), .3)
                self._child.stdin.close()
                await asyncio.wait_for(self._child.wait(), .3)
            except (TimeoutError, OSError, ValueError, asyncio.IncompleteReadError):
                if self._child.returncode is None:
                    self._child.kill()
                await asyncio.wait_for(self._child.wait(), .3)
        if self._child is not None:
            tail = await asyncio.wait_for(self._child.stderr.read(16385 - len(self._stderr)), .2)
            self._stderr.extend(tail)
            if len(self._stderr) > 16384:
                self._snapshot = replace(self._snapshot, failure='native stderr limit')
        self._discard()
