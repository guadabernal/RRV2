"""Bounded inline service lifecycle composition; no queues or background work."""
import inspect
import re
import time

from rrv2.api.client import RuntimePorts, SERVICE_TOPICS, ServiceEvent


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

    def subscribe(self, owner, topics, callback):
        if self._closed or self._publishing:
            raise RuntimeError('subscriptions closed or delivery in progress')
        if type(topics) is not tuple or not topics or len(topics) > len(SERVICE_TOPICS) or not all(t in SERVICE_TOPICS for t in topics) or not callable(callback):
            raise ValueError('invalid service subscription')
        listeners = self._listeners.setdefault(owner, {})
        if len(listeners) >= 8:
            raise ValueError('service subscription limit')
        key = object()
        listeners[key] = (topics, callback)
        return lambda: listeners.pop(key, None)

    def publish(self, topic, key, data):
        # Production publishers supply allowlisted numeric/identity records only;
        # raw LOG, exception text, credentials and mutable domain objects never enter.

        targets = [(listeners, ident, callback) for listeners in self._listeners.values()
                   for ident, (topics, callback) in listeners.items() if topic in topics]
        if not targets or self._closed:
            return
        if self._publishing:
            raise RuntimeError('reentrant service publication')
        try:
            event = ServiceEvent(topic, key, time.monotonic_ns(), data())
        except (ValueError, TypeError):
            self._failure('service event rejected')
            return
        self._publishing = True
        try:
            for listeners, ident, callback in targets:
                if ident not in listeners:
                    continue
                try:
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

    async def start(self, client, config, command, map_query=None):
        from rrv2.navigation import service as navigation
        from rrv2.camera import service as camera
        from rrv2.api import service as api
        for owner in (navigation, camera, api):
            ports = RuntimePorts(client, config, command,
                                 lambda topics, callback, owner=owner: self.subscribe(owner, topics, callback),
                                 map_query)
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
