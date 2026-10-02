"""Bounded inline service lifecycle composition; no queues or background work."""
import inspect
import json
from collections.abc import Mapping
import re
import time

from rrv2.api.client import RuntimePorts, SERVICE_TOPICS, ServiceEvent
from rrv2.protocol.types import Code, Error, Ok, Submit


CONSUMER_BYTES = 65536
CONSUMER_OVERHEAD = 2048  # fixed logical charge for envelope/guard/weakrefs/queue metadata
DEFERRED_TOPICS = frozenset(('state', 'imu', 'tof', 'health', 'map_revision'))


def consumer_bytes(value):
    """Closed built-in transport envelope; independent of domain imports."""
    if (type(value) is not tuple or len(value) != 2 or type(value[0]) is not str
            or value[0] not in ('mapping', 'service') or type(value[1]) is not bytes
            or not 0 < len(value[1]) <= CONSUMER_BYTES):
        raise ValueError('invalid consumer envelope')
    return CONSUMER_OVERHEAD + len(value[1])


def _plain(value):
    if isinstance(value, Mapping):
        return {key: _plain(item) for key, item in value.items()}
    if type(value) is tuple:
        return [_plain(item) for item in value]
    return value


def service_value(event, subscription):
    if type(event) is not ServiceEvent or type(subscription) is not int or not 0 < subscription < 2**64:
        raise ValueError('invalid service delivery')
    body = dict(subscription=subscription, topic=event.topic, robot_key=event.robot_key,
                received_ns=event.received_ns, data=_plain(event.data))
    value = ('service', json.dumps(body, sort_keys=True, separators=(',', ':'),
                                  ensure_ascii=False, allow_nan=False).encode('utf-8'))
    consumer_bytes(value)
    return value


def redact(value, secret):
    """Detach optional client reads; preserve legacy shapes, remove credentials."""
    if isinstance(value, dict):
        return {k: redact(v, secret) for k, v in value.items()
                if not any(word in str(k).lower() for word in ('token', 'password', 'secret', 'credential'))}
    if isinstance(value, (list, tuple)):
        return type(value)(redact(v, secret) for v in value)
    if isinstance(value, str):
        return re.sub(r'(?<=://)[^/@]+@', '[redacted]@', value.replace(secret, '[redacted]'))
    return value


class Services:
    def __init__(self, failure):
        self._failure = failure
        self._listeners = {}
        self._started = []
        self._closed = False
        self._publishing = False
        self._navigation = None
        self._subscription_id = 0
        self.delivery_dropped = 0

    def subscribe(self, owner, topics, callback):
        if self._closed or self._publishing:
            raise RuntimeError('subscriptions closed or delivery in progress')
        if type(topics) is not tuple or not topics or len(topics) > len(SERVICE_TOPICS) or not all(t in SERVICE_TOPICS for t in topics) or not callable(callback):
            raise ValueError('invalid service subscription')
        listeners = self._listeners.setdefault(owner, {})
        if len(listeners) >= 8:
            raise ValueError('service subscription limit')
        if self._subscription_id >= 2**64-1:
            raise ValueError("subscription identity exhausted")
        self._subscription_id += 1
        key = self._subscription_id
        listeners[key] = (topics, callback)
        return lambda: listeners.pop(key, None)

    def publish(self, topic, key, data, *, received_ns=None, submit=None):
        # Production publishers supply allowlisted numeric/identity records only;
        # raw LOG, exception text, credentials and mutable domain objects never enter.

        targets = [(listeners, ident, callback) for listeners in self._listeners.values()
                   for ident, (topics, callback) in listeners.items() if topic in topics]
        if not targets or self._closed:
            return
        if self._publishing:
            raise RuntimeError('reentrant service publication')
        try:
            event = ServiceEvent(topic, key, time.monotonic_ns() if received_ns is None else received_ns, data())
        except (ValueError, TypeError):
            self._failure('service event rejected')
            return
        self._publishing = True
        try:
            for listeners, ident, callback in targets:
                if ident not in listeners:
                    continue
                try:
                    if submit is not None and topic in DEFERRED_TOPICS:
                        try:
                            admission = submit(service_value(event, ident), ident)
                        except Exception:
                            admission = None
                        if type(admission) is not Submit or not admission.accepted:
                            self.delivery_dropped = min(2**64-1, self.delivery_dropped+1)
                            self._failure('optional service delivery rejected')
                        continue
                    result = callback(event)
                    if inspect.isawaitable(result):
                        if inspect.iscoroutine(result):
                            result.close()
                        raise TypeError('service listener must be synchronous')
                except Exception:
                    listeners.pop(ident, None)
                    self._failure('service subscriber failed; subscription cancelled')
        finally:
            self._publishing = False

    def deliver_consumer(self, value, subscription):
        """Owner-loop, once-only runtime guard calls this; cancellation stays local."""
        try:
            consumer_bytes(value)
            if value[0] != 'service' or self._closed:
                return Error(Code.CLOSED if self._closed else Code.INVALID)
            body = json.loads(value[1])
            if type(body) is not dict or set(body) != {'subscription', 'topic', 'robot_key', 'received_ns', 'data'}:
                return Error(Code.INVALID)
            if body['subscription'] != subscription:
                return Error(Code.STALE)
            event = ServiceEvent(body['topic'], body['robot_key'], body['received_ns'], body['data'])
            if service_value(event, subscription) != value:
                return Error(Code.INVALID)
            for listeners in self._listeners.values():
                entry = listeners.get(subscription)
                if entry is None:
                    continue
                topics, callback = entry
                if event.topic not in topics or self._publishing:
                    return Error(Code.STALE if event.topic not in topics else Code.BUSY)
                self._publishing = True
                try:
                    result = callback(event)
                    if inspect.isawaitable(result):
                        if inspect.iscoroutine(result):
                            result.close()
                        raise TypeError('service listener must be synchronous')
                    return Ok(None)
                except Exception:
                    listeners.pop(subscription, None)
                    self._failure('service subscriber failed; subscription cancelled')
                    return Error(Code.FAILED)
                finally:
                    self._publishing = False
            return Error(Code.STALE)
        except (ValueError, TypeError, RecursionError, OverflowError):
            return Error(Code.INVALID)

    async def start(self, client, config, command, map_query=None, reads=None):
        from rrv2.navigation import service as navigation
        from rrv2.camera import service as camera
        from rrv2.api import service as api
        for owner in (navigation, camera, api):
            ports = RuntimePorts(client, config, command,
                                 lambda topics, callback, owner=owner: self.subscribe(owner, topics, callback),
                                 map_query, reads)
            service = owner.create_runtime_service(ports)
            if owner is navigation:
                self._navigation = service
            self._started.append(service)  # close even when start only partially succeeds
            await service.start()

    async def receive_feature(self, event):
        from rrv2.protocol.types import Code, Error
        if self._closed or self._navigation is None:
            return Error(Code.CLOSED)
        return await self._navigation.receive_feature(event)

    async def dispatch_feature(self, request):
        from rrv2.protocol.types import Code, Error
        if self._closed or self._navigation is None:
            return Error(Code.CLOSED)
        return await self._navigation.dispatch_feature(request)

    async def close(self):
        self._closed = True
        for listeners in self._listeners.values():
            listeners.clear()
        self._listeners.clear()
        errors = []
        while self._started:
            try:
                await self._started.pop().close()
            except BaseException as exc:
                errors.append(exc)
        if errors:
            raise errors[0]
