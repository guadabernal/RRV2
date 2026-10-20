"""Copied bounded admission to the sole capture writer."""
import asyncio
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
import time
import uuid

from rrv2.mapping.values import Observation, Delivery, CloseResult, STATE_BYTES, StructuredRecord
from rrv2.protocol.features import Record
from rrv2.protocol.types import Code, Error, Ok
from rrv2.workers import Worker
from .codec import encode, decode
from .store import StoreWorker


class Recorder:
    def __init__(self, directory: Path, *, quota_bytes=1024**3, fault=None):
        if type(quota_bytes) is not int or quota_bytes < 512 * 1024:
            raise ValueError("capture quota must be at least 512 KiB")
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.path = Path(directory) / f"fleet_{stamp}_{uuid.uuid4().hex[:8]}"
        self.options = dict(directory=str(self.path), quota=quota_bytes, fault=fault, state_directory=str(Path(directory)))
        self.count = self.durable_count = self.watermark = self.dropped = 0
        self.admission_loss = 0
        self.closed = False
        self.file = self
        self.worker = None
        self.pending = {}
        self.results = {}
        self.last_error = None

    def start(self):
        if self.worker is None and not self.closed:
            self.worker = Worker(StoreWorker, self.options, self._received,
                                 entries=256, byte_limit=4 * 1024 * 1024, timeout=30)

    async def _wait_ready(self, deadline):
        while self.worker is not None:
            if self.worker.failed or self.worker.process.exitcode is not None:
                self.last_error = "startup_failed"
                return Error(Code.FAILED)
            if self.worker.ready:
                return Ok(None)
            if time.monotonic() >= deadline:
                self.last_error = "startup_timeout"
                return Error(Code.TIMEOUT)
            await asyncio.sleep(.005)
        return Error(Code.NOT_READY)

    async def astart(self, timeout=10):
        if self.closed:
            return Error(Code.CLOSED)
        try:
            self.start()
        except (RuntimeError, OSError):
            self.last_error = "startup_failed"
            return Error(Code.FAILED)
        result = await self._wait_ready(time.monotonic() + timeout)
        if type(result) is Error and self.worker is not None:
            self.worker.retire()
            await self.worker.settle(time.monotonic() + .2)
        return result

    def _received(self, raw):
        value = decode(raw, 1024*1024, 32768)
        ticket = value["ticket"]
        callback = self.pending.pop(ticket, None)
        if value["status"] == "ok":
            if not value.get("shared", False) and not value.get("journal", False):
                self.durable_count += int(value["inserted"])
                self.watermark = max(self.watermark, value["ordinal"])
        elif not value.get("shared", False) and not value.get("journal", False):
            self.last_error = value["status"]
            self.dropped += 1
        if not value.get("journal", False):
            self.results[ticket] = value
            while len(self.results) > 256:
                del self.results[next(iter(self.results))]
        if callback is not None:
            callback(value)

    def submit(self, value, callback=None, *, limit=65536):
        if self.closed:
            return Error(Code.CLOSED)
        try:
            self.start()
            if not self.worker.ready or self.worker.failed or self.worker.process.exitcode is not None:
                self.dropped += 1
                self.admission_loss += 1
                return Error(Code.NOT_READY)
            ticket = self.count + 1
            raw = encode(dict(value, ticket=ticket), limit, 32768 if limit > 65536 else 4096)
        except (ValueError, TypeError, RuntimeError, OSError):
            self.dropped += 1
            self.admission_loss += 1
            return Error(Code.INVALID)
        result = self.worker.submit(raw)
        if type(result) is Ok:
            self.count = ticket
            self.pending[ticket] = callback
            return Ok(ticket)
        self.dropped += 1
        self.admission_loss += 1
        return result

    async def reset_journal(self, action, record=None, timeout=2):
        loop = asyncio.get_running_loop()
        future = loop.create_future()
        def received(value):
            if not future.done():
                future.set_result(value)
        request = dict(kind="reset_journal", action=action)
        if record is not None:
            request["record"] = record
        result = self.submit(request, received)
        if type(result) is Error:
            return result
        try:
            value = await asyncio.wait_for(future, timeout)
            return (Ok(value.get("rows")) if value["status"] == "ok" else
                    Error(Code.FULL if value["status"] == "full" else Code.FAILED))
        except TimeoutError:
            return Error(Code.TIMEOUT)

    def write(self, robot_id: str, event: str, **data):
        record = data.get("record")
        structured = type(record) is StructuredRecord
        if structured:
            record = record.record
        if type(record) is Record:
            stamp = record.stamp
            identity = record.identity
            data["record"] = dict(
                identity=dict(kind="connected" if hasattr(identity, "boot_id") else "legacy",
                              **asdict(identity)),
                stamp=dict(stream=stamp.stream, acquisition_id=stamp.acquisition_id,
                           acquired_us=stamp.acquired_us, serialized_ms=stamp.serialized_ms,
                           received_ns=stamp.received_ns, utc_ns=stamp.utc_ns,
                           uncertainty_us=stamp.uncertainty_us),
                event=record.event, payload=record.payload,
                structured=structured,
                revision=None if record.revision is None else asdict(record.revision),
                reset_epoch=record.reset_epoch)
        return self.submit(dict(kind="event", record=dict(
            host_time=time.time(), robot_id=robot_id, event=event, **data)))

    def submit_observation(self, observation, delivery, callback=None, *, geometry=()):
        if type(observation) is not Observation or type(delivery) is not Delivery:
            return Error(Code.INVALID)
        return self.submit(dict(kind="observation", observation=observation.value(),
                                delivery=asdict(delivery), geometry=geometry), callback)

    def submit_checkpoint(self, robot, checkpoint, callback=None, *, source_ticket=None):
        source = {} if source_ticket is None else dict(source_ticket=source_ticket)
        return self.submit(dict(kind="checkpoint", robot=str(robot), watermark=checkpoint.watermark,
                                state=checkpoint.state, checksum=checkpoint.checksum, **source),
                           callback, limit=STATE_BYTES)

    async def flush(self, timeout=5):
        if self.worker is None or not self.worker.ready:
            return Error(Code.NOT_READY)
        ticket = self.count
        deadline = time.monotonic() + timeout
        while any(key <= ticket for key in self.pending):
            if self.worker.failed or self.worker.process.exitcode is not None:
                return Error(Code.FAILED)
            if time.monotonic() >= deadline:
                return Error(Code.TIMEOUT)
            await asyncio.sleep(.005)
        return Error(Code.FAILED) if self.last_error else Ok(self.watermark)

    def close(self):
        self.closed = True
        if self.worker is not None:
            self.worker.retire()
            self.worker.parent.close()
            if self.worker.process.exitcode is None:
                self.worker.process.terminate()

    async def aclose(self):
        if not self.closed:
            try:
                self.start()
            except (RuntimeError, OSError):
                self.last_error = "startup_failed"
        self.closed = True
        if self.worker is None:
            return CloseResult(True)
        if not hasattr(self, "_close_task"):
            self._close_task = asyncio.create_task(self._finish_close(time.monotonic() + 2))
        result = await asyncio.shield(self._close_task)
        return CloseResult(result.settled, result.unsettled, self.watermark,
                           result.discarded + len(self.pending))

    async def _finish_close(self, deadline):
        ready = await self._wait_ready(deadline - .2)
        if type(ready) is Ok:
            ticket = self.count + 1
            status = self.worker.submit(encode(dict(kind="status", ticket=ticket,
                                                     admission_loss=self.admission_loss)))
            if type(status) is Ok:
                self.count = ticket
                self.pending[ticket] = None
        self.worker.retire(drain=type(ready) is Ok)
        return await self.worker.settle(deadline)
