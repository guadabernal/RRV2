"""Owner-loop queue primitives, independent of policy and runtime composition.

Only complete immutable byte messages enter a Mailbox. Taking one pins it until
completion: partial writes and cooperative consumers cannot be evicted. Budgets
include queued AND active work; they are retained-object accounting, not a claim
about allocator RSS or external caller stacks. No task/thread is started here.
"""
from __future__ import annotations

import asyncio
from collections import deque
from contextlib import asynccontextmanager
from dataclasses import dataclass
from enum import StrEnum
import sys
import time

from rrv2.protocol.types import Code, Error, Ok, Submit, uint


class Traffic(StrEnum):
    CONTROL = 'control'
    LATEST = 'latest'
    SAMPLE = 'sample'
    BEST_EFFORT = 'best_effort'


@dataclass(frozen=True, slots=True)
class Message:
    topic: str
    traffic: Traffic
    payload: bytes
    acquisition_id: int | None = None

    def __post_init__(self):
        if type(self.topic) is not str or not 1 <= len(self.topic) <= 64 or not self.topic.isascii():
            raise ValueError('invalid queue topic')
        if type(self.traffic) is not Traffic or type(self.payload) is not bytes:
            raise ValueError('invalid immutable queue message')
        if self.acquisition_id is not None:
            uint(self.acquisition_id, 64)
        allowed = {Traffic.LATEST: ('state', 'health', 'imu:0', 'tof:0', 'tof:1', 'tof:2'),
                   Traffic.SAMPLE: ('imu', 'tof', 'tof:0', 'tof:1', 'tof:2', 'camera'),
                   Traffic.BEST_EFFORT: ('log', 'replay')}
        if self.traffic in allowed and self.topic not in allowed[self.traffic]:
            raise ValueError('topic cannot use this loss policy')

    @property
    def charge(self):
        # Include record, separate Python bytes/string/id objects, queue entry,
        # timestamp/cost ints and container references, even when objects alias.
        return (sys.getsizeof(self) + sys.getsizeof(self.payload)
                + sys.getsizeof(self.topic) + sys.getsizeof(self.acquisition_id) + 256)


@dataclass(frozen=True, slots=True)
class Queued:
    message: Message
    enqueued_ns: int
    cost: int


@dataclass(frozen=True, slots=True)
class Discard:
    topic: str
    acquisition_id: int | None
    reason: str


@dataclass(frozen=True, slots=True)
class MailboxSnapshot:
    queued: int
    active: int
    retained_bytes: int
    oldest_age_ns: int
    accepted: int
    completed: int
    replaced: int
    dropped: int
    rejected: int
    recent_loss: tuple[Discard, ...]
    closed: bool


def _budget(items, size, reserved_items, reserved_bytes):
    if (type(items) is not int or not 1 <= items <= 1024
            or type(size) is not int or not 1 <= size <= 16 * 1024 * 1024
            or type(reserved_items) is not int or not 0 <= reserved_items <= items
            or type(reserved_bytes) is not int or not 0 <= reserved_bytes <= size):
        raise ValueError('invalid queue budget')


class Mailbox:
    """Bounded pull subscription/writer storage with one in-flight delivery.

    Latest snapshots replace queued same-topic snapshots in place, retaining FIFO
    position with the new sample receipt time and charge. Samples may evict
    only queued same-stream samples; other classes reject when full. Selection
    is control first then FIFO, so independent non-control topics make progress.
    Recent loss evidence is capped at16 records (fixed metadata outside the
    payload budget); aggregate counters are retained without per-topic growth.
    """
    def __init__(self, max_items, max_bytes, *, control_items=0, control_bytes=0,
                 clock=time.monotonic_ns, control_first=True):
        _budget(max_items, max_bytes, control_items, control_bytes)
        self.max_items, self.max_bytes = max_items, max_bytes
        self.control_items, self.control_bytes = control_items, control_bytes
        self._clock = clock
        self._control_first = control_first
        self._pending = []
        self._active = None
        self._closed = False
        self._waiting = False
        self._changed = asyncio.Event()
        self._loss = deque(maxlen=16)
        self._accepted = self._completed = self._replaced = self._dropped = self._rejected = 0

    def _fits(self, messages):
        ordinary = [q for q in messages if q.message.traffic != Traffic.CONTROL]
        return (len(messages) <= self.max_items
                and sum(q.cost for q in messages) <= self.max_bytes
                and len(ordinary) <= self.max_items - self.control_items
                and sum(q.cost for q in ordinary) <= self.max_bytes - self.control_bytes)

    def _lose(self, q, reason):
        self._dropped += 1
        self._loss.append(Discard(q.message.topic, q.message.acquisition_id, reason))

    def offer(self, message, *, charged_bytes=None, received_ns=None):
        if type(message) is not Message:
            return Submit(False, 0, 0, Code.INVALID)
        if self._closed:
            return Submit(False, 0, 0, Code.CLOSED)
        cost = message.charge if charged_bytes is None else charged_bytes
        if type(cost) is not int or cost < message.charge:
            return Submit(False, 0, 0, Code.INVALID)
        at = self._clock() if received_ns is None else received_ns
        uint(at, 64)
        q = Queued(message, at, cost)
        # Plan evictions before mutation: an oversized replacement must not
        # destroy the last deliverable snapshot or any complete sample.
        survivors = list(self._pending)
        victims = []
        if message.traffic == Traffic.LATEST:
            victims = [old for old in survivors if old.message.topic == message.topic
                       and old.message.traffic == Traffic.LATEST]
            survivors = [old for old in survivors if old not in victims]
        retained = ([self._active] if self._active is not None else [])
        if message.traffic == Traffic.SAMPLE:
            for old in self._pending:
                if self._fits(retained + survivors + [q]):
                    break
                if old.message.topic == message.topic and old.message.traffic == Traffic.SAMPLE:
                    victims.append(old)
                    survivors.remove(old)
        if not self._fits(retained + survivors + [q]):
            self._rejected += 1
            self._lose(q, 'full')
            return Submit(False, 0, 1, Code.FULL)
        if victims and message.traffic == Traffic.LATEST:
            survivors.insert(self._pending.index(victims[0]), q)
        else:
            survivors.append(q)
        self._pending = survivors
        self._accepted += 1
        replaced = len(victims) if message.traffic == Traffic.LATEST else 0
        self._replaced += replaced
        for old in victims:
            self._lose(old, 'coalesced' if replaced else 'overflow')
        self._changed.set()
        return Submit(True, replaced, len(victims) - replaced, None)

    async def receive(self, deadline_ns):
        """One waiter, absolute host monotonic deadline; caller completes Ok(q)."""
        uint(deadline_ns, 64)
        if self._waiting or self._active is not None:
            return Error(Code.BUSY)
        self._waiting = True
        try:
            while True:
                if self._closed:
                    return Error(Code.CLOSED)
                if time.monotonic_ns() >= deadline_ns:
                    return Error(Code.TIMEOUT)
                if self._pending:
                    index = next((i for i, q in enumerate(self._pending)
                                  if self._control_first and q.message.traffic == Traffic.CONTROL), 0)
                    self._active = self._pending.pop(index)
                    return Ok(self._active)
                self._changed.clear()
                try:
                    async with asyncio.timeout((deadline_ns - time.monotonic_ns()) / 1e9):
                        await self._changed.wait()
                except TimeoutError:
                    return Error(Code.TIMEOUT)
        finally:
            self._waiting = False

    def retained_messages(self):
        """Bounded immutable handles for a separately charged callback adapter."""
        return tuple(q.message for q in self._pending) + ((self._active.message,) if self._active else ())

    def complete(self, q):
        if self._active is not q or q is None:
            return Error(Code.STALE)
        self._active = None
        self._completed += 1
        self._changed.set()
        return Ok(None)

    def close(self):
        if self._closed:
            return
        self._closed = True
        for q in self._pending:
            self._lose(q, 'closed')
        self._pending.clear()
        # An active write/delivery stays charged until its owner actually exits.
        self._changed.set()

    def snapshot(self):
        retained = self._pending + ([self._active] if self._active is not None else [])
        now = self._clock()
        return MailboxSnapshot(len(self._pending), int(self._active is not None),
            sum(q.cost for q in retained), max((max(0, now-q.enqueued_ns) for q in retained), default=0),
            self._accepted, self._completed, self._replaced, self._dropped, self._rejected,
            tuple(self._loss), self._closed)


class AdmissionRejected(Exception):
    """Local bounded-admission outcome, never evidence of peer death."""
    def __init__(self, code):
        self.code = code
        super().__init__(code.value)


@dataclass(slots=True, eq=False)
class _Turn:
    priority: bool
    cost: int
    ready: asyncio.Future
    task: asyncio.Task


class PriorityAdmission:
    """Serialize unreserved operations with reserved priority capacity.

    No bytes/sequence are created here. The caller retains responsibility for
    validating priority, captured identity and operation/drain deadlines. The
    queue deadline expires only admission, never cancels an active operation.
    There are at most max_items futures/turns including the active owner.
    """
    TURN_BYTES = 512  # logical per-turn metadata/future/reference reservation

    def __init__(self, max_items=8, max_bytes=8192, *, priority_items=1, priority_bytes=512):
        _budget(max_items, max_bytes, priority_items, priority_bytes)
        self.max_items, self.max_bytes = max_items, max_bytes
        self.priority_items, self.priority_bytes = priority_items, priority_bytes
        self._pending = []
        self._active = None
        self._closed = False

    @property
    def retained(self):
        rows = self._pending + ([self._active] if self._active is not None else [])
        return len(rows), sum(row.cost for row in rows)

    def _release(self, turn):
        if self._active is turn:
            self._active = None
        elif turn in self._pending:
            self._pending.remove(turn)
        if not self._closed and self._active is None and self._pending:
            index = next((i for i, row in enumerate(self._pending) if row.priority), 0)
            self._active = self._pending.pop(index)
            self._active.ready.set_result(None)

    @asynccontextmanager
    async def enter(self, *, priority=False, payload_bytes=0, deadline_ns):
        if type(priority) is not bool or type(payload_bytes) is not int or payload_bytes < 0:
            raise AdmissionRejected(Code.INVALID)
        uint(deadline_ns, 64)
        if self._closed:
            raise AdmissionRejected(Code.CLOSED)
        if time.monotonic_ns() >= deadline_ns:
            raise AdmissionRejected(Code.TIMEOUT)
        task = asyncio.current_task()
        if self._active is not None and self._active.task is task:
            # Do not silently allocate/reclassify recursively retained work.
            raise AdmissionRejected(Code.BUSY)
        cost = payload_bytes + self.TURN_BYTES
        rows = self._pending + ([self._active] if self._active is not None else [])
        ordinary = [row for row in rows if not row.priority]
        if (len(rows) >= self.max_items or sum(row.cost for row in rows) + cost > self.max_bytes
                or not priority and (len(ordinary) >= self.max_items-self.priority_items
                    or sum(row.cost for row in ordinary) + cost > self.max_bytes-self.priority_bytes)):
            raise AdmissionRejected(Code.FULL)
        turn = _Turn(priority, cost, asyncio.get_running_loop().create_future(), task)
        if self._active is None:
            self._active = turn
            turn.ready.set_result(None)
        else:
            self._pending.append(turn)
        try:
            try:
                async with asyncio.timeout((deadline_ns - time.monotonic_ns()) / 1e9):
                    await asyncio.shield(turn.ready)
            except TimeoutError:
                raise AdmissionRejected(Code.TIMEOUT) from None
            if self._closed:
                raise AdmissionRejected(Code.CLOSED)
            if time.monotonic_ns() >= deadline_ns:
                raise AdmissionRejected(Code.TIMEOUT)
            yield
        finally:
            if not turn.ready.done():
                turn.ready.cancel()
            self._release(turn)

    def close(self):
        if self._closed:
            return
        self._closed = True
        for turn in self._pending:
            if not turn.ready.done():
                turn.ready.set_result(None)
        # Wake pending tasks, but keep their reservations until their finally
        # runs; close cannot hide cancellation-resistant retained work.
