"""One live or retiring search child, with bounded immutable messages."""
import asyncio
from dataclasses import dataclass
import time

from rrv2.mapping.values import CloseResult
from rrv2.protocol.types import Code, Error, Ok, require
from rrv2.workers import Worker
from .planning_values import MAX_BYTES, MAX_REPLY_BYTES, SearchRequest, SearchResult
from .search import search


class SearchChild:
    def __init__(self, options):
        pass

    def __call__(self, raw):
        return search(SearchRequest.read(raw)).encode()


@dataclass(frozen=True, slots=True)
class WorkerLimits:
    requests: int = 16
    bytes: int = 4 * MAX_BYTES
    timeout_s: float = 1.
    startup_s: float = 10.
    close_s: float = 1.

    def __post_init__(self):
        require(type(self.requests) is int and 1 <= self.requests <= 16)
        require(type(self.bytes) is int and 4096 <= self.bytes <= 16 * MAX_BYTES)
        require(.05 <= self.timeout_s <= 2 and .1 <= self.startup_s <= 10)
        require(.3 <= self.close_s <= 2)


@dataclass
class _Pending:
    request_id: bytes
    digest: bytes
    robot_id: int
    admitted_ns: int
    max_age_ns: int
    cancelled: bool = False


class SearchWorker:
    def __init__(self, result, *, limits=WorkerLimits(), factory=SearchChild):
        require(callable(result) and callable(factory) and type(limits) is WorkerLimits)
        self.result, self.limits, self.factory = result, limits, factory
        self.worker = self.task = None
        self.pending = {}
        self.closed = self.failed = False

    @property
    def inventory(self):
        worker = self.worker
        return dict(children=int(worker is not None and worker.process.exitcode is None),
            pid=None if worker is None else worker.process.pid,
            exitcode=None if worker is None else worker.process.exitcode,
            retiring=worker is not None and worker.retired and worker.process.exitcode is None,
            pending=len(self.pending), cancelled=sum(p.cancelled for p in self.pending.values()),
            worker={} if worker is None else worker.inventory, failed=self.failed, closed=self.closed)

    def submit(self, request):
        if self.closed or self.failed:
            return Error(Code.CLOSED)
        if type(request) is not SearchRequest:
            return Error(Code.INVALID)
        now = time.monotonic_ns()
        if now < request.admitted_ns or now - request.admitted_ns > request.limits.max_age_ns:
            return Error(Code.STALE)
        previous = self.pending.get(request.request_id)
        if previous is not None:
            return Ok(None) if previous.digest == request.digest else Error(Code.CONFLICT)
        if any(p.robot_id == request.source.robot_id for p in self.pending.values()):
            return Error(Code.BUSY)
        if len(self.pending) >= self.limits.requests:
            return Error(Code.FULL)
        raw = request.encode()
        if len(raw) + 4 > self.limits.bytes:
            return Error(Code.FULL)
        if self.worker is None:
            self.worker = Worker(self.factory, {}, self._received, entries=self.limits.requests,
                byte_limit=self.limits.bytes, timeout=self.limits.timeout_s,
                startup_timeout=self.limits.startup_s, incoming_limit=MAX_REPLY_BYTES)
            self.task = asyncio.create_task(self._monitor())
        submitted = self.worker.submit(raw)
        if type(submitted) is Error:
            return submitted
        self.pending[request.request_id] = _Pending(request.request_id, request.digest,
            request.source.robot_id, request.admitted_ns, request.limits.max_age_ns)
        return Ok(None)

    def cancel(self, request_id):
        if type(request_id) is not bytes:
            return Error(Code.INVALID)
        pending = self.pending.get(request_id)
        if pending is None:
            return Error(Code.STALE)
        pending.cancelled = True
        return Ok(None)

    def _received(self, raw):
        result = SearchResult.read(raw)
        pending = self.pending.get(result.request_id)
        if pending is None or result.request_digest != pending.digest:
            raise ValueError('unmatched search result')
        now = time.monotonic_ns()
        if pending.cancelled or self.closed:
            result = SearchResult(result.request_id, pending.digest, Code.CLOSED, 'cancelled', result.expanded)
        elif now < pending.admitted_ns or now - pending.admitted_ns > pending.max_age_ns:
            result = SearchResult(result.request_id, pending.digest, Code.STALE, 'stale_query', result.expanded)
        del self.pending[result.request_id]
        self.result(result)

    def _fail_pending(self):
        pending, self.pending = self.pending, {}
        for item in pending.values():
            self.result(SearchResult(item.request_id, item.digest,
                Code.CLOSED if item.cancelled or self.closed else Code.FAILED,
                'cancelled' if item.cancelled or self.closed else 'worker_failed', 0))

    async def _monitor(self):
        worker = self.worker
        while not self.closed:
            if worker.failed or worker.process.exitcode is not None:
                self.failed = True
                worker.retire()
                await worker.settle(time.monotonic() + self.limits.close_s)
                self._fail_pending()
                return
            await asyncio.sleep(.005)

    async def close(self):
        self.closed = True
        if self.task is not None:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        if self.worker is None:
            return CloseResult(True, ())
        self.worker.retire()
        outcome = await self.worker.settle(time.monotonic() + self.limits.close_s)
        self._fail_pending()
        return outcome
