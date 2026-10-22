"""Copied bounded admission to the sole capture writer."""
import asyncio
from dataclasses import asdict, replace
from datetime import datetime, timezone
from pathlib import Path
import time
import uuid

from rrv2.mapping.values import Observation, Delivery, STATE_BYTES, StructuredRecord
from rrv2.protocol.features import Record
from rrv2.protocol.types import Code, Error, Ok
from rrv2.workers import Worker
from .codec import encode, decode
from .store import StoreWorker
from .coverage import CaptureClose, Coverage, HISTORY_REQUESTS, SHARED_REQUESTS, MARKER_EXCLUDED_REQUESTS, MAX_COUNTER, Pending, Prefix
from .domains import admission_effect, harmless, metadata_bytes, TrustedNativeBuild


class Recorder:
    def __init__(self, directory: Path, *, quota_bytes=1024**3, fault=None, native_builds=()):
        if type(quota_bytes) is not int or quota_bytes < 512 * 1024:
            raise ValueError("capture quota must be at least 512 KiB")
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.path = Path(directory) / f"fleet_{stamp}_{uuid.uuid4().hex[:8]}"
        self.options = dict(directory=str(self.path), quota=quota_bytes, fault=fault, state_directory=str(Path(directory)))
        if type(native_builds) is not tuple or len(native_builds) > 2:
            raise ValueError("native trust inventory bound")
        self.options["native_builds"] = tuple(asdict(TrustedNativeBuild(**build)) for build in native_builds)
        self.native_metadata = (metadata_bytes(self.options["native_builds"]) +
                                len(encode(self.options["native_builds"]))) if native_builds else 0
        self.count = self.durable_count = self.watermark = self.dropped = 0
        self.admission_loss = 0
        self._unreceived = 0
        self.closed = False
        self.file = self
        self.worker = None
        self.coverage_changed = None
        self.coverage = Coverage(self._coverage_changed)
        self.pending = self.coverage.pending
        self._open_ticket = None
        self.results = {}
        self.last_error = None
        self.evidence_changed = None
        self.histories = {}
        self.pending_metadata = 0
        self.certificate_metadata = 0

    def start(self):
        if self.worker is None and not self.closed:
            self.worker = Worker(StoreWorker, self.options, self._received,
                                 entries=256, byte_limit=4 * 1024 * 1024, timeout=30)
            self.worker.task.add_done_callback(self._writer_done)

    def _coverage_changed(self):
        for operation in tuple(self.histories.values()):
            operation.pump()
        if self.coverage_changed is not None:
            self.coverage_changed()

    def _writer_done(self, _):
        if self.coverage.state != "sealed":
            self.coverage.quarantine("writer_retired")
        pending, self.coverage.pending = self.pending, {}
        self.pending = self.coverage.pending
        self.pending_metadata = 0
        self._unreceived += len(pending)
        if pending and self.last_error is None:
            self.last_error = "writer_retired"
        for ticket, item in pending.items():
            if item.callback is not None:
                item.callback(dict(ticket=ticket, status="failed", ordinal=0, inserted=False))

    def _begin_open(self):
        if self.worker.ready and self._open_ticket is None:
            result = self._enqueue(dict(kind="coverage_open"), None, 65536)
            if type(result) is Ok:
                self._open_ticket = result.value

    async def _wait_ready(self, deadline):
        while self.worker is not None:
            if self.worker.failed or self.worker.process.exitcode is not None:
                self.last_error = "startup_failed"
                return Error(Code.FAILED)
            if self.worker.ready:
                self._begin_open()
                if self.coverage.head is not None:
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
        item = self.pending.pop(ticket, None)
        if item is None:
            raise ValueError("unexpected capture receipt")
        self.pending_metadata -= item.charge
        for operation in tuple(self.histories.values()):
            if item.effect and operation.domain is not None and not harmless(item.effect, operation.domain):
                operation.revoked = True
        if value["status"] == "ok" and ticket == self._open_ticket:
            self.coverage.opened(value["coverage"])
        elif self.coverage.head is not None:
            self.coverage.received(value["coverage"])
        if item.source and value["status"] != "ok":
            self.coverage.quarantine("source_write_failed")
        if (item.kind == "status" and value["status"] == "ok"
                and value.get("completeness") == "complete" and not self.pending
                and self.coverage.state == "healthy"):
            self.coverage.state = "sealed"
        if value["status"] == "ok":
            if not value.get("shared", False) and not value.get("journal", False):
                self.durable_count += int(value["inserted"])
                self.watermark = max(self.watermark, value["ordinal"])
        elif (not value.get("shared", False) and not value.get("journal", False)
              and item.kind not in (*HISTORY_REQUESTS, "history_barrier")):
            self.last_error = value["status"]
            self.dropped += 1
        if not value.get("journal", False):
            self.results[ticket] = value
            while len(self.results) > 256:
                del self.results[next(iter(self.results))]
        if value.get("changed") and self.evidence_changed is not None:
            self.evidence_changed(value)
        if item.callback is not None:
            item.callback(value)
        for operation in tuple(self.histories.values()):
            operation.pump()

    def submit(self, value, callback=None, *, limit=65536):
        if self.closed:
            return Error(Code.CLOSED)
        try:
            self.start()
            self._begin_open()
            if (not self.worker.ready or self.coverage.head is None or self.worker.failed
                    or self.worker.process.exitcode is not None):
                return self._refused(value, Error(Code.NOT_READY))
            return self._enqueue(value, callback, limit)
        except (ValueError, TypeError, RuntimeError, OSError):
            return self._refused(value, Error(Code.INVALID))

    def _refused(self, value, result):
        if value.get("kind") in SHARED_REQUESTS:
            return result
        self.dropped += 1
        if value.get("kind") not in (*HISTORY_REQUESTS, "history_barrier"):
            self.admission_loss = min(self.admission_loss + 1, MAX_COUNTER)
        if (value.get("kind") in ("observation", "retention_gap")
                and not value.get("projection_only")):
            self.coverage.quarantine("source_admission_refused")
        return result

    def _enqueue(self, value, callback, limit):
        try:
            prefixes = value.get("prefixes", ()) if value["kind"] == "shared_revision" else (
                (value["prefix"],) if value["kind"] == "shared_pin" and value.get("prefix") is not None else ())
            if type(prefixes) not in (tuple, list) or len(prefixes) > 1:
                raise ValueError("invalid shared active prefix inventory")
            for raw_prefix in prefixes:
                prefix = Prefix.read(raw_prefix)
                head = self.coverage.head
                if (head is not None and (prefix.source, prefix.storage) == (head.source, head.storage)
                        and not self.coverage.accepts(prefix)):
                    return self._refused(value, Error(Code.NOT_READY))
            if self.count == MAX_COUNTER:
                self.coverage.quarantine("counter_exhausted")
                return Error(Code.FULL)
            ticket = self.count + 1
            request = dict(value, ticket=ticket)
            if self.coverage.marker is not None and value["kind"] not in MARKER_EXCLUDED_REQUESTS:
                request["coverage_loss"] = self.coverage.marker
            raw = encode(request, limit, 32768 if limit > 65536 else 4096)
        except (ValueError, TypeError, RuntimeError, OSError):
            return self._refused(value, Error(Code.INVALID))
        source = value["kind"] in ("observation", "retention_gap", "coverage_loss") and not value.get("projection_only")
        effect = admission_effect(value) if value["kind"] in ("observation", "retention_gap", "coverage_loss") else b""
        pending = Pending(callback, source, value["kind"], effect)
        pending.charge = metadata_bytes(effect) + metadata_bytes(pending) + metadata_bytes(0)
        if (self.worker.queued_bytes + len(raw) + 4 + self.pending_metadata + pending.charge +
                self.certificate_metadata + self.native_metadata > self.worker.byte_limit):
            return self._refused(value, Error(Code.FULL))
        result = self.worker.submit(raw)
        if type(result) is Ok:
            self.count = ticket
            self.pending[ticket] = pending
            self.pending_metadata += pending.charge
            for operation in tuple(self.histories.values()):
                if effect and operation.domain is not None and not harmless(effect, operation.domain):
                    operation.revoked = True
            return Ok(ticket)
        return self._refused(value, result)

    def offer_replay(self, value, callback=None):
        if type(value) is not dict or value.get("kind") not in ("observation", "retention_gap"):
            return Error(Code.INVALID)
        return self.submit(value, callback)

    @staticmethod
    def optional_result(result):
        return (Ok(None) if type(result) is Ok or type(result) is Error and
                result.code in (Code.FULL, Code.NOT_READY, Code.CLOSED, Code.FAILED, Code.TIMEOUT) else result)

    def history_barrier(self, callback):
        if self.coverage.state != "healthy":
            return Error(Code.NOT_READY)
        coverage = self.coverage
        source = coverage.head
        cut, revision = self.count, coverage.revision
        def received(value):
            if value.get("status") == "ok":
                try:
                    prefix = Prefix.read(value["certificate"])
                    bound = replace(prefix, revision=coverage.revision)
                    if (self.coverage is not coverage or coverage.state != "healthy"
                            or value["ticket"] != cut + 1 or prefix.cut != cut
                            or prefix.revision != revision or coverage.head.cut != cut + 1
                            or prefix.through != coverage.head.through
                            or (prefix.source, prefix.storage, prefix.epoch) !=
                               (source.source, source.storage, source.epoch)
                            or not coverage.matches(bound)):
                        raise ValueError("unmatched history barrier")
                    value = dict(value, certificate=bound.value())
                except (KeyError, TypeError, ValueError):
                    value = dict(value, status="failed")
            callback(value)
        return self.submit(dict(kind="history_barrier", cut=cut, revision=revision), received)

    def reconstruct(self, robot, fence, dispatch, cancel, current, complete, *, domain=None, predecessor=None):
        from .history import HistoricalOperation
        operation = HistoricalOperation(self, robot, fence, dispatch, cancel, current, complete,
                                        domain=domain, predecessor=predecessor)
        operation.start()
        return operation

    def history_result(self, value):
        operation = self.histories.get(value.get("history_job"))
        if operation is not None:
            if (value.get("status") == "cancelled" and operation.certified and
                    value.get("fence") == operation.fence):
                operation.settled("mapper")
            else:
                operation.mapped(value)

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

    def submit_observation(self, observation, delivery, callback=None, *, geometry=(), calibration=None, projection_definition=None, projection_only=False):
        if type(observation) is not Observation or type(delivery) is not Delivery:
            return Error(Code.INVALID)
        submit = self.offer_replay if delivery.historical and not projection_only else self.submit
        return submit(dict(kind="observation", observation=observation.value(),
                                delivery=asdict(delivery), geometry=geometry, calibration=calibration,
                                projection_definition=projection_definition, projection_only=projection_only), callback)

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
                self.coverage.quarantine("flush_writer_failed")
                return Error(Code.FAILED)
            if time.monotonic() >= deadline:
                self.coverage.quarantine("flush_receipt_timeout")
                return Error(Code.TIMEOUT)
            await asyncio.sleep(.005)
        return Error(Code.FAILED) if self.last_error else Ok(self.watermark)

    def close(self):
        self.closed = True
        self.coverage.quarantine("closed_without_seal")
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
        for operation in tuple(self.histories.values()):
            operation.finish("closed")
        self.closed = True
        if self.worker is None:
            return CaptureClose(True)
        if not hasattr(self, "_close_task"):
            self._close_task = asyncio.create_task(self._finish_close(time.monotonic() + 2))
        result = await asyncio.shield(self._close_task)
        return CaptureClose(result.settled, result.unsettled, self.watermark,
                            result.discarded + self._unreceived + len(self.pending), self.coverage.state == "sealed")

    async def _finish_close(self, deadline):
        ready = await self._wait_ready(deadline - .2)
        if type(ready) is Ok:
            status = self._enqueue(dict(kind="status", admission_loss=self.admission_loss), None, 65536)
            if type(status) is Error:
                self.coverage.quarantine("seal_refused")
        self.worker.retire(drain=type(ready) is Ok)
        result = await self.worker.settle(deadline)
        if self.coverage.state != "sealed":
            self.coverage.quarantine("unsealed_close")
        return result
