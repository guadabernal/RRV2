"""Bounded optional owner-loop delivery using the accepted M14 byte ABI.

This schedules synchronous bounded callbacks cooperatively, not on threads. It
cannot isolate arbitrary blocking callback CPU or disk work. No domain imports.
"""
import asyncio
from collections import OrderedDict
from dataclasses import dataclass, field
import inspect
import json
import re
import time
import weakref

from rrv2.protocol.types import Code, Error, Ok, Submit, uint
from .backpressure import Mailbox, Message, Traffic


@dataclass(frozen=True, slots=True)
class ConsumerSnapshot:
    contexts: int
    queued: int
    active: int
    retained_bytes: int
    oldest_age_ns: int
    accepted: int
    replaced: int
    dropped: int
    rejected: int
    failed: int


@dataclass(slots=True)
class _Context:
    session: weakref.ReferenceType
    generation: int
    mailbox: Mailbox
    callbacks: dict = field(default_factory=dict)
    retired: bool = False


class ConsumerQueues:
    """At most25 contexts/connection, eight entries/128KiB in each by default.

    Three existing service owners have at most eight subscriptions each, plus
    one mapping consumer. Contexts retire when empty; subscription churn cannot
    accumulate empty queues. Totals retain only live connection keys.
    """
    def __init__(self, current, *, max_connections=4, max_contexts=25,
                 max_items=8, max_bytes=131072, schedule=None):
        for value, maximum in ((max_connections, 16), (max_contexts, 25), (max_items, 64)):
            if type(value) is not int or not 1 <= value <= maximum:
                raise ValueError('invalid consumer limit')
        if type(max_bytes) is not int or not 2049 <= max_bytes <= 1048576:
            raise ValueError('invalid consumer byte limit')
        self.current = current
        self.max_connections, self.max_contexts = max_connections, max_contexts
        self.max_items, self.max_bytes = max_items, max_bytes
        self._schedule = schedule
        self._contexts = OrderedDict()
        self._handle = None
        self._task = None
        self._active = None
        self._active_settled = None
        self._totals = {}
        self._closed = False

    @staticmethod
    def _decode(topic, received_ns, value, key):
        uint(received_ns, 64)
        if (type(topic) is not str or not topic.isascii() or len(topic) > 43
                or type(value) is not tuple or len(value) != 2
                or type(value[0]) is not str or type(value[1]) is not bytes
                or not 0 < len(value[1]) <= 65536):
            raise ValueError('invalid consumer envelope')
        body = json.loads(value[1])
        if json.dumps(body, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                      allow_nan=False).encode('utf8') != value[1]:
            raise ValueError('noncanonical consumer body')
        if value[0] == 'mapping' and topic == 'mapping:tof':
            # Owner-issued mapping work stays opaque: no pose/ordinal invention.
            return 'mapping', 'tof', Traffic.SAMPLE
        match = re.fullmatch(r'service:([1-9][0-9]{0,19}):(state|imu(?::0)?|tof(?::[0-2])?|health|map_revision)', topic)
        if value[0] != 'service' or match is None:
            raise ValueError('invalid consumer grouping')
        subscription, stream = int(match[1]), match[2]
        if (subscription >= 2**64 or type(body) is not dict
                or set(body) != {'subscription','topic','robot_key','received_ns','data'}
                or type(body['subscription']) is not int or body['subscription'] != subscription
                or body['received_ns'] is not None and
                    (type(body['received_ns']) is not int or body['received_ns'] != received_ns)
                or body['topic'] != stream.split(':')[0] or body['robot_key'] != key):
            raise ValueError('consumer grouping mismatch')
        traffic = (Traffic.LATEST if stream in ('state','health','imu:0','tof:0','tof:1','tof:2') else
                   Traffic.SAMPLE if stream in ('imu','tof') else Traffic.CONTROL)
        return subscription, stream, traffic

    def submit(self, session, generation, topic, received_ns, value, deliver):
        if self._closed:
            return Submit(False, 0, 1, Code.CLOSED)
        if not self.current(session, generation):
            return Submit(False, 0, 1, Code.STALE)
        try:
            if not callable(deliver):
                raise ValueError('missing consumer callback')
            consumer, stream, traffic = self._decode(topic, received_ns, value, session.key)
        except (ValueError, TypeError, UnicodeError, OverflowError, RecursionError):
            return Submit(False, 0, 1, Code.INVALID)
        connection = (id(session), generation)
        key = (*connection, consumer)
        if connection not in self._totals:
            if len(self._totals) >= self.max_connections:
                return Submit(False, 0, 1, Code.FULL)
            self._totals[connection] = [0] * 5  # accepted/replaced/dropped/rejected/failed
        totals = self._totals[connection]
        context = self._contexts.get(key)
        if context is None:
            if sum(k[:2] == connection for k in self._contexts) >= self.max_contexts:
                totals[2] += 1; totals[3] += 1
                return Submit(False, 0, 1, Code.FULL)
            context = _Context(weakref.ref(session), generation,
                Mailbox(self.max_items, self.max_bytes, control_first=False))
            self._contexts[key] = context
        message = Message(stream, traffic, value[1])
        previous = dict(context.callbacks)
        previous_streams = {id(m): m.topic for m in context.mailbox.retained_messages()}
        result = context.mailbox.offer(message, charged_bytes=2048+len(value[1]), received_ns=received_ns)
        totals[0] += int(result.accepted)
        totals[1] += result.replaced
        totals[2] += result.replaced + result.dropped
        totals[3] += int(not result.accepted)
        if result.accepted:
            retained = {id(m) for m in context.mailbox.retained_messages()}
            for message_id, (_, old_delivery) in previous.items():
                if message_id not in retained and callable(getattr(old_delivery, 'discard', None)):
                    old_delivery.discard('coalesced' if traffic == Traffic.LATEST and
                                         previous_streams[message_id] == stream else 'overflow')
            context.callbacks = {k: v for k, v in context.callbacks.items() if k in retained}
            context.callbacks[id(message)] = (value[0], deliver)
            self._arm()
        elif not context.mailbox.snapshot().queued and self._active is not context:
            self._contexts.pop(key, None)
        if not result.accepted and callable(getattr(deliver, 'discard', None)):
            deliver.discard('rejected')
        return result

    def _arm(self):
        if self._handle is None and self._task is None and not self._closed:
            schedule = self._schedule or asyncio.get_running_loop().call_soon
            self._handle = schedule(self._start)

    def _start(self):
        self._handle = None
        if self._closed:
            return
        self._task = asyncio.create_task(self._run())
        self._task.add_done_callback(self._settled)

    async def _run(self):
        # Publish runner ownership and arm delivery guards before eager execution.
        await asyncio.sleep(0)
        while self._contexts and not self._closed:
            key, context = next(iter(self._contexts.items()))
            if context.retired or not context.mailbox.snapshot().queued:
                self._discard(key, context)
                continue
            self._active = context
            self._active_settled = asyncio.get_running_loop().create_future()
            try:
                await self._one(key, context)
            finally:
                self._active = None
                self._active_settled.set_result(None)
                self._active_settled = None
                if context.retired or not context.mailbox.snapshot().queued:
                    self._discard(key, context)
                elif self._contexts.get(key) is context:
                    self._contexts.move_to_end(key)
            await asyncio.sleep(0)

    async def _one(self, key, context):
        result = await context.mailbox.receive(time.monotonic_ns()+1_000_000_000)
        if type(result) is not Ok:
            return
        q = result.value
        try:
            session = context.session()
            if context.retired or session is None or not self.current(session, context.generation):
                outcome = Error(Code.STALE)
            else:
                kind, deliver = context.callbacks[id(q.message)]
                outcome = deliver((kind, q.message.payload))
                if inspect.isawaitable(outcome):
                    if inspect.iscoroutine(outcome): outcome.close()
                    outcome = Error(Code.FAILED)
            if type(outcome) is not Ok or outcome.value is not None:
                delivery = context.callbacks.get(id(q.message))
                if delivery is not None and callable(getattr(delivery[1], 'discard', None)):
                    delivery[1].discard('stale' if type(outcome) is Error and
                                        outcome.code in (Code.STALE, Code.CLOSED) else 'failed')
                self._failed(key)
        except Exception:
            delivery = context.callbacks.get(id(q.message))
            if delivery is not None and callable(getattr(delivery[1], 'discard', None)):
                delivery[1].discard('failed')
            self._failed(key)  # fixed counters, no recursive consumer logging
        finally:
            context.callbacks.pop(id(q.message), None)
            context.mailbox.complete(q)

    def _failed(self, key):
        totals = self._totals.get(key[:2])
        if totals is not None:
            totals[2] += 1; totals[4] += 1

    def _settled(self, task):
        if not task.cancelled(): task.exception()
        self._task = None
        if self._contexts and not self._closed:
            self._arm()

    def _discard(self, key, context):
        for _, delivery in context.callbacks.values():
            if callable(getattr(delivery, 'discard', None)):
                delivery.discard('retired')
        context.mailbox.close()
        context.callbacks.clear()
        if self._contexts.get(key) is context:
            self._contexts.pop(key)
        if context.retired and not any(k[:2] == key[:2] for k in self._contexts):
            self._totals.pop(key[:2], None)

    def snapshot(self, session):
        contexts = [c.mailbox.snapshot() for k,c in self._contexts.items() if k[0] == id(session)]
        totals = [v for k,v in self._totals.items() if k[0] == id(session)]
        return ConsumerSnapshot(len(contexts), sum(c.queued for c in contexts), sum(c.active for c in contexts),
            sum(c.retained_bytes for c in contexts), max((c.oldest_age_ns for c in contexts), default=0),
            *(sum(t[i] for t in totals) for i in range(5)))

    def _retire(self, key, context):
        context.retired = True
        context.mailbox.close()
        retained = {id(m) for m in context.mailbox.retained_messages()}
        for message_id, (_, delivery) in list(context.callbacks.items()):
            if message_id not in retained:
                context.callbacks.pop(message_id, None)
                if callable(getattr(delivery, 'discard', None)):
                    delivery.discard('retired')
        if self._active is not context:
            self._discard(key, context)

    def retire(self, session):
        for key, context in list(self._contexts.items()):
            if key[0] == id(session):
                self._retire(key, context)
        for key in list(self._totals):
            if key[0] == id(session) and not any(k[:2] == key for k in self._contexts):
                self._totals.pop(key)

    async def quiesce(self, session):
        self.retire(session)
        if self._active is not None and self._active.session() is session:
            await asyncio.shield(self._active_settled)

    async def aclose(self):
        self.close()
        if self._task is not None:
            await asyncio.gather(self._task, return_exceptions=True)

    def close(self):
        self._closed = True
        if self._handle is not None:
            self._handle.cancel()
            self._handle = None
        for key, context in list(self._contexts.items()):
            self._retire(key, context)
        self._totals = {key: value for key, value in self._totals.items()
                        if any(k[:2] == key for k in self._contexts)}
