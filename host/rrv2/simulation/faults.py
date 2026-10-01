"""Bounded application-frame faults; never OS/TCP packet shaping.

Time is caller-supplied monotonic nanoseconds. Complete frames remain immutable;
loss means dropping an application message, not emulating TCP retransmission.
"""
from dataclasses import dataclass, field
import heapq
import random

from rrv2.protocol.contracts import Frame, decode_frame
from rrv2.protocol.types import Code, Error, Ok

SECOND = 1_000_000_000
MAX_TIME = (1 << 64) - 1
DIRECTIONS = ('up', 'down')  # device -> host, host -> device


def bounded(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError('invalid fault setting')


@dataclass(frozen=True, slots=True)
class Faults:
    delay_ns: int = 0
    jitter_ns: int = 0
    loss_ppm: int = 0
    bytes_per_second: int = 0  # zero means unlimited
    ack_delay_ns: int = 0
    ack_replay_ns: int = 0  # zero disables; otherwise one exact stale copy

    def __post_init__(self):
        for value in (self.delay_ns, self.jitter_ns, self.ack_delay_ns, self.ack_replay_ns):
            bounded(value, 0, 60 * SECOND)
        bounded(self.loss_ppm, 0, 1_000_000)
        bounded(self.bytes_per_second, 0, 1_000_000_000)


@dataclass(frozen=True, slots=True)
class Delivery:
    direction: str
    due_ns: int
    raw: bytes = field(repr=False)
    replay: bool = False

    @property
    def frame(self):
        return decode_frame(self.raw, allow_v2=True)


@dataclass(frozen=True, slots=True)
class LinkStats:
    submitted: int
    delivered: int
    lost: int
    blackholed: int
    rejected: int
    queued_frames: int
    queued_bytes: int


class FaultLink:
    """One full-duplex connection, bounded FIFO per direction except ACK replay.

    Submit returns Ok('queued'|'lost'|'blackholed') or Error(FULL). Capacity
    failure never evicts another frame. close() discards pending bytes explicitly.
    Separate instances provide separate connections and deterministic RNG streams.
    """
    def __init__(self, *, seed=0, up=Faults(), down=Faults(), max_frames=128, max_bytes=262144):
        bounded(seed, 0, MAX_TIME); bounded(max_frames, 1, 1024); bounded(max_bytes, 4130, 4 * 1024 * 1024)
        if type(up) is not Faults or type(down) is not Faults:
            raise ValueError('invalid fault settings')
        self.max_frames, self.max_bytes = max_frames, max_bytes
        self._faults = dict(up=up, down=down)
        self._rng = {name: random.Random(seed + index) for index, name in enumerate(DIRECTIONS)}
        self._queue, self._bytes, self._serial = [], 0, 0
        self._clock = 0
        self._tail = dict.fromkeys(DIRECTIONS, 0)
        self._wire = dict.fromkeys(DIRECTIONS, 0)
        self._blocked = dict.fromkeys(DIRECTIONS, False)
        self._counts = dict(submitted=0, delivered=0, lost=0, blackholed=0, rejected=0)
        self._closed = False

    def _time(self, now_ns):
        bounded(now_ns, self._clock, MAX_TIME)
        self._clock = now_ns

    def _direction(self, direction):
        if type(direction) is not str or direction not in DIRECTIONS:
            raise ValueError('invalid direction')

    def _count(self, name, amount=1):
        self._counts[name] = min(MAX_TIME, self._counts[name] + amount)

    def submit(self, direction, frame, now_ns):
        self._direction(direction); self._time(now_ns)
        if type(frame) is not Frame:
            raise ValueError('invalid frame')
        raw = frame.encode()
        if self._closed:
            return Error(Code.CLOSED)
        self._count('submitted')
        if self._blocked[direction]:
            self._count('blackholed'); return Ok('blackholed')
        spec, rng = self._faults[direction], self._rng[direction]
        if rng.randrange(1_000_000) < spec.loss_ppm:
            self._count('lost'); return Ok('lost')
        copies = 2 if frame.kind == 4 and spec.ack_replay_ns else 1
        if (len(self._queue) + copies > self.max_frames or self._bytes + len(raw) * copies > self.max_bytes
                or self._serial + copies > MAX_TIME):
            self._count('rejected'); return Error(Code.FULL)
        duration = (len(raw) * SECOND + spec.bytes_per_second - 1) // spec.bytes_per_second if spec.bytes_per_second else 0
        finish = max(now_ns, self._wire[direction]) + duration
        due = max(self._tail[direction], finish + spec.delay_ns + rng.randrange(spec.jitter_ns + 1)
                  + (spec.ack_delay_ns if frame.kind == 4 else 0))
        if due + (spec.ack_replay_ns if copies == 2 else 0) > MAX_TIME:
            self._count('rejected'); return Error(Code.INVALID)
        self._wire[direction], self._tail[direction] = finish, due
        for index in range(copies):
            self._serial += 1
            delivery = Delivery(direction, due + index * spec.ack_replay_ns, raw, bool(index))
            heapq.heappush(self._queue, (delivery.due_ns, self._serial, delivery))
            self._bytes += len(raw)
        return Ok('queued')

    def take(self, now_ns, *, max_items=None):
        """Return at most max_frames due deliveries, releasing their byte charge."""
        self._time(now_ns)
        limit = self.max_frames if max_items is None else max_items
        bounded(limit, 1, self.max_frames)
        output = []
        while self._queue and self._queue[0][0] <= now_ns and len(output) < limit:
            delivery = heapq.heappop(self._queue)[2]
            self._bytes -= len(delivery.raw)
            if self._blocked[delivery.direction]:
                self._count('blackholed')
            else:
                output.append(delivery); self._count('delivered')
        return tuple(output)

    @property
    def next_due_ns(self):
        return self._queue[0][0] if self._queue else None

    @property
    def stats(self):
        return LinkStats(**self._counts, queued_frames=len(self._queue), queued_bytes=self._bytes)

    def half_open(self, direction, enabled=True):
        """Blackhole a direction without closing its connection; queued frames also drop."""
        self._direction(direction)
        if type(enabled) is not bool:
            raise ValueError('invalid half-open setting')
        self._blocked[direction] = enabled

    def close(self):
        self._count('lost', len(self._queue))
        self._queue.clear(); self._bytes = 0; self._closed = True


@dataclass(frozen=True, slots=True)
class Reconnect:
    at_ns: int
    robot_id: int
    session_id: int


def reconnect_storm(*, seed=0, robots=1, attempts=8, interval_ns=SECOND, jitter_ns=0):
    """Bounded deterministic reconnect script; never starts a socket or a device.

    Each simulated robot retains its boot while advancing nonzero session IDs.
    Consumers close/replace their connection at each event, clearing old queues.
    Deliberate stale-frame tests may retain and submit a captured Delivery instead.
    """
    bounded(seed, 0, MAX_TIME); bounded(robots, 1, 16); bounded(attempts, 1, 256)
    bounded(interval_ns, 1, 60 * SECOND); bounded(jitter_ns, 0, interval_ns)
    rng = random.Random(seed)
    return tuple(sorted((Reconnect(attempt * interval_ns + rng.randrange(jitter_ns + 1), robot, attempt + 1)
                         for attempt in range(attempts) for robot in range(1, robots + 1)),
                        key=lambda value: (value.at_ns, value.robot_id)))
