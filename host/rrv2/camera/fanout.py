"""One cached frame and bounded latest-only slots, on the owning asyncio loop."""
import asyncio
import time

from rrv2.protocol.types import Code, Error, Ok, Result, uint
from .frames import Jpeg, MAX_JPEG_BYTES, U64_MAX


class Subscription:
    def __init__(self, owner=None, reason=None):
        self._owner, self._reason = owner, reason
        self._frame = None
        self._ready = asyncio.Event()
        self._waiting = False
        self.dropped = 0

    async def next(self, deadline_ns: int) -> Result[Jpeg]:
        try:
            uint(deadline_ns, 64)
        except ValueError:
            return Error(Code.INVALID)
        if self._reason is not None:
            return Error(self._reason)
        if self._waiting:
            return Error(Code.BUSY)
        self._waiting = True
        try:
            remaining = (deadline_ns - time.monotonic_ns()) / 1e9
            if remaining <= 0:
                return Error(Code.TIMEOUT)
            async with asyncio.timeout(remaining):
                while self._frame is None and self._reason is None:
                    await self._ready.wait()
                    if self._frame is None and self._reason is None:
                        self._ready.clear()
            if self._reason is not None:
                return Error(self._reason)
            result, self._frame = self._frame, None
            self._ready.clear()
            return Ok(result)
        except TimeoutError:
            return Error(Code.TIMEOUT)
        finally:
            self._waiting = False

    def _offer(self, frame):
        replaced = self._frame is not None
        if replaced:
            self.dropped = min(U64_MAX, self.dropped + 1)
        self._frame = frame
        self._ready.set()
        return int(replaced)

    def close(self):
        if self._owner is not None:
            self._owner._subscribers.remove(self)
        self._owner, self._frame = None, None
        self._reason = self._reason or Code.CLOSED
        self._ready.set()


class LatestFrames:
    """Storage only: subscribing never opens a socket or schedules capture work."""
    def __init__(self, max_clients=8, max_bytes=MAX_JPEG_BYTES):
        if type(max_clients) is not int or not 1 <= max_clients <= 16:
            raise ValueError('invalid camera client cap')
        if type(max_bytes) is not int or not 4 <= max_bytes <= MAX_JPEG_BYTES:
            raise ValueError('invalid camera byte cap')
        self.max_clients, self.max_bytes = max_clients, max_bytes
        self._subscribers = set()
        self.latest = None
        self.closed = False
        self.dropped = 0

    @property
    def subscribers(self):
        return len(self._subscribers)

    @property
    def retained_bytes(self):
        # Conservative slot accounting even when immutable payloads share bytes.
        return sum(len(s._frame.content) for s in self._subscribers if s._frame is not None) + (len(self.latest.content) if self.latest else 0)

    def subscribe(self):
        if self.closed:
            return Subscription(reason=Code.CLOSED)
        if self.subscribers == self.max_clients:
            return Subscription(reason=Code.FULL)
        sub = Subscription(self)
        self._subscribers.add(sub)
        if self.latest is not None:
            sub._offer(self.latest)
        return sub

    def publish(self, frame: Jpeg) -> Result[None]:
        if self.closed:
            return Error(Code.CLOSED)
        if type(frame) is not Jpeg:
            return Error(Code.INVALID)
        if len(frame.content) > self.max_bytes:
            return Error(Code.FULL)
        self.latest = frame
        for sub in self._subscribers:
            self.dropped = min(U64_MAX, self.dropped + sub._offer(frame))
        return Ok(None)

    def clear(self):
        self.dropped = min(U64_MAX, self.dropped + int(self.latest is not None))
        self.latest = None
        for sub in self._subscribers:
            if sub._frame is not None:
                sub.dropped = min(U64_MAX, sub.dropped + 1)
                self.dropped = min(U64_MAX, self.dropped + 1)
            sub._frame = None
            sub._ready.clear()

    def close(self):
        self.closed = True
        self.latest = None
        for sub in tuple(self._subscribers):
            sub.close()
