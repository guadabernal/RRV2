"""Bounded host observations; no device clock, wire metric, socket or Session."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field, replace
from enum import IntEnum
import time

from rrv2.protocol.types import Code, Error, Ok, LegacyIdentity, Identity

U64 = (1 << 64) - 1
U32 = (1 << 32) - 1


def integer(value, maximum=U64):
    return type(value) is int and 0 <= value <= maximum


def add(value, increment, maximum=U64):
    return min(maximum, value + increment)


class HostField(IntEnum):
    packet_count = 1001
    sequence_gaps = 1002
    rx_bytes = 1003
    tx_bytes = 1004
    ack_count = 1005
    ack_unknown = 1006
    ack_correlation_lost = 1007
    ack_latency_ns = 1008
    queue_bytes = 1009
    queue_high_water_bytes = 1010
    queue_age_ns = 1011
    loop_delay_ns = 1012
    retention_dropped = 1013
    correlated_command_seq = 1014


class HostSource(IntEnum):
    transport = 101
    writer = 102
    scheduler = 103


@dataclass(frozen=True, slots=True)
class Limits:
    max_items: int = 512
    max_bytes: int = 1024 * 1024

    def __post_init__(self):
        if not integer(self.max_items, U32) or not self.max_items or not integer(self.max_bytes, U32) or not self.max_bytes:
            raise ValueError('invalid diagnostic limits')


@dataclass(frozen=True, slots=True)
class HostEpoch:
    identity: LegacyIdentity | Identity
    generation: int

    def __post_init__(self):
        if type(self.identity) not in (LegacyIdentity, Identity) or not integer(self.generation) or not self.generation:
            raise ValueError('invalid host epoch')


@dataclass(frozen=True, slots=True)
class HostEvent:
    epoch: HostEpoch
    measurement_epoch: int
    event_id: int
    observed_ns: int
    category: int
    reason: int
    source: HostSource
    metrics: tuple[tuple[HostField, int], ...]

    def __post_init__(self):
        if (type(self.epoch) is not HostEpoch or not integer(self.measurement_epoch) or not self.measurement_epoch
                or not integer(self.event_id) or not self.event_id or not integer(self.observed_ns)
                or type(self.category) is not int or self.category not in (0, 1, 2)
                or type(self.reason) is not int or self.reason not in range(11)
                or type(self.source) is not HostSource or type(self.metrics) is not tuple or len(self.metrics) > 16):
            raise ValueError('invalid host event')
        seen = set()
        for metric in self.metrics:
            if (type(metric) is not tuple or len(metric) != 2 or type(metric[0]) is not HostField
                    or metric[0] in seen or not integer(metric[1], U32 if metric[0] == HostField.correlated_command_seq else U64)):
                raise ValueError('invalid host field')
            seen.add(metric[0])


@dataclass(frozen=True, slots=True)
class HostHealth:
    epoch: HostEpoch
    measurement_epoch: int
    connected: bool
    connection_started_ns: int
    reset_at_ns: int
    observed_ns: int
    packet_count: int = 0
    sequence_gaps: int = 0
    rx_bytes: int = 0
    tx_bytes: int = 0
    rx_bytes_per_s: float | None = None
    tx_bytes_per_s: float | None = None
    ack_count: int = 0
    ack_unknown: int = 0
    ack_correlation_lost: int = 0
    last_ack_latency_ns: int | None = None
    max_ack_latency_ns: int | None = None
    queue_bytes: int = 0
    queue_high_water_bytes: int = 0
    oldest_queue_age_ns: int | None = None
    last_loop_delay_ns: int | None = None
    max_loop_delay_ns: int | None = None
    retention_dropped: int = 0


@dataclass(frozen=True, slots=True)
class Loss:
    topic: str
    first_id: int
    last_id: int
    count: int
    reason: Code


@dataclass(frozen=True, slots=True)
class Usage:
    items: int
    bytes: int
    evicted_epochs: int
    correlation_lost: int
    write_observation_lost: int


@dataclass(frozen=True, slots=True)
class WriteObservation:
    epoch: HostEpoch
    measurement_epoch: int
    token: int
    observed_ns: int
    size: int
    command_seq: int | None


@dataclass(slots=True)
class _State:
    health: HostHealth
    events: list = field(default_factory=list)
    writes: dict = field(default_factory=dict)
    handed: set = field(default_factory=set)
    correlations: dict = field(default_factory=dict)
    next_event: int = 0
    dropped_until: int = 0
    rx_seq: int | None = None
    highest_command: int = -1  # lifetime fence, deliberately survives resets


class Diagnostics:
    # Conservative charged Python storage, including scalar/container overhead.
    # Hard caps also bound scans, temporary replay tuples and integer sizes.
    BASE_BYTES, EPOCH_BYTES, EVENT_BYTES, WRITE_BYTES, ACK_BYTES = 4096, 4096, 4096, 1024, 1024
    MAX_EPOCHS, MAX_EVENTS, MAX_WRITES, MAX_ACKS = 16, 128, 16, 8

    def __init__(self, limits: Limits, *, clock=time.monotonic_ns, sleep=asyncio.sleep):
        if type(limits) is not Limits or limits.max_bytes < self.BASE_BYTES:
            raise ValueError('diagnostic budget below service overhead')
        self.limits = limits
        self._clock, self._sleep = clock, sleep
        self._states = {}
        self._generation = self._token = self._last_time = 0
        self._items, self._bytes = 0, self.BASE_BYTES
        self._evicted = self._correlation_lost = self._write_lost = 0
        self._probe = None
        self._closed = False

    def _now(self):
        value = self._clock()
        if not integer(value) or value < self._last_time:
            return None
        self._last_time = value
        return value

    def _get(self, epoch):
        if self._closed:
            return Error(Code.CLOSED)
        state = self._states.get(epoch) if type(epoch) is HostEpoch else None
        if state is None:
            return Error(Code.STALE if type(epoch) is HostEpoch and epoch.generation <= self._generation else Code.NOT_READY)
        return Ok(state)

    def _live(self, state):
        if not state.health.connected: return Error(Code.STALE)
        if state.next_event == U64: return Error(Code.FULL)
        return Ok(None)

    def _charge(self, size, sign=1):
        self._items += sign
        self._bytes += sign * size

    def _evict_event(self):
        states = [s for s in self._states.values() if s.events]
        if not states:
            return False
        state = min(states, key=lambda s: (s.events[0].observed_ns, s.health.epoch.generation, s.events[0].event_id))
        event = state.events.pop(0)
        state.dropped_until = event.event_id
        state.health = replace(state.health, retention_dropped=add(state.health.retention_dropped, 1))
        self._charge(self.EVENT_BYTES, -1)
        return True

    def _reserve(self, size):
        while self._items + 1 > min(self.limits.max_items, 512) or self._bytes + size > self.limits.max_bytes:
            if not self._evict_event():
                return False
        self._charge(size)
        return True

    def host_epochs(self):
        """Bounded retained handles in generation order; no live-state references."""
        if self._closed:
            return Error(Code.CLOSED)
        return Ok(tuple(sorted(self._states, key=lambda epoch: epoch.generation)))

    def usage(self):
        return Usage(self._items, self._bytes, self._evicted, self._correlation_lost, self._write_lost)

    def _discard_correlations(self, state):
        n = len(state.correlations)
        for _ in range(n):
            self._charge(self.ACK_BYTES, -1)
        state.correlations.clear()
        self._correlation_lost = add(self._correlation_lost, n)
        return n

    def open(self, identity):
        if self._closed:
            return Error(Code.CLOSED)
        now = self._now()
        if type(identity) not in (LegacyIdentity, Identity) or now is None:
            return Error(Code.INVALID)
        if self._generation == U64:
            return Error(Code.FULL)
        if len(self._states) == self.MAX_EPOCHS or self._bytes + self.EPOCH_BYTES > self.limits.max_bytes:
            old = next((e for e, s in self._states.items() if not s.health.connected), None)
            if old is not None:
                state = self._states.pop(old)
                for _ in state.events: self._charge(self.EVENT_BYTES, -1)
                for _ in state.writes: self._charge(self.WRITE_BYTES, -1)
                self._write_lost = add(self._write_lost, len(state.writes))
                self._discard_correlations(state)
                self._charge(self.EPOCH_BYTES, -1)
                self._evicted = add(self._evicted, 1)
        if len(self._states) == self.MAX_EPOCHS or not self._reserve(self.EPOCH_BYTES):
            return Error(Code.FULL)
        self._generation += 1
        epoch = HostEpoch(identity, self._generation)
        self._states[epoch] = _State(HostHealth(epoch, 1, True, now, now, now))
        self._event(self._states[epoch], now, 0, 1, HostSource.transport)
        return Ok(epoch)

    def _event(self, state, now, category, reason, source, metrics=()):
        if state.next_event == U64:
            return Error(Code.FULL)
        state.next_event += 1
        while sum(len(s.events) for s in self._states.values()) >= self.MAX_EVENTS:
            self._evict_event()
        if not self._reserve(self.EVENT_BYTES):
            state.dropped_until = state.next_event
            state.health = replace(state.health, retention_dropped=add(state.health.retention_dropped, 1))
            return Error(Code.FULL)
        h = state.health
        event = HostEvent(h.epoch, h.measurement_epoch, state.next_event, now, category, reason, source, tuple(metrics))
        state.events.append(event)
        return Ok(None)

    def host_snapshot(self, epoch):
        result = self._get(epoch)
        if isinstance(result, Error): return result
        now = self._now()
        if now is None: return Error(Code.INVALID)
        state = result.value
        h = state.health
        elapsed = now - h.reset_at_ns
        oldest = min((w.observed_ns for w in state.writes.values()), default=None)
        return Ok(replace(h, observed_ns=now,
            rx_bytes_per_s=h.rx_bytes * 1e9 / elapsed if elapsed else None,
            tx_bytes_per_s=h.tx_bytes * 1e9 / elapsed if elapsed else None,
            oldest_queue_age_ns=now - oldest if oldest is not None else None))

    def host_replay(self, epoch, after_id, limit):
        result = self._get(epoch)
        if isinstance(result, Error): return result
        if not integer(after_id) or not integer(limit, U32): return Error(Code.INVALID)
        state = result.value
        events = tuple(e for e in state.events if e.event_id > after_id)[:min(limit, self.MAX_EVENTS)]
        loss = Loss('host-diagnostics', after_id + 1, state.dropped_until,
                    state.dropped_until - after_id, Code.FULL) if after_id < state.dropped_until else None
        return Ok((events, loss))

    def reset(self, epoch):
        result = self._get(epoch)
        if isinstance(result, Error): return result
        now = self._now()
        state = result.value
        h = state.health
        if now is None: return Error(Code.INVALID)
        if not h.connected: return Error(Code.STALE)
        if h.measurement_epoch == U64 or state.next_event == U64: return Error(Code.FULL)
        lost = self._discard_correlations(state)
        state.health = HostHealth(epoch, h.measurement_epoch + 1, True, h.connection_started_ns, now, now,
            ack_correlation_lost=lost, queue_bytes=h.queue_bytes, queue_high_water_bytes=h.queue_bytes,
            retention_dropped=h.retention_dropped)
        state.rx_seq = None
        self._event(state, now, 0, 1, HostSource.transport, ((HostField.ack_correlation_lost, lost),))
        return Ok(None)

    def disconnect(self, epoch, *, reason=5):
        result = self._get(epoch)
        if isinstance(result, Error): return result
        now = self._now()
        if now is None or type(reason) is not int or reason not in (2, 3, 4, 5, 8): return Error(Code.INVALID)
        state = result.value
        if not state.health.connected: return Ok(None)
        lost = self._discard_correlations(state)
        state.health = replace(state.health, connected=False,
            ack_correlation_lost=add(state.health.ack_correlation_lost, lost))
        self._event(state, now, 0, reason, HostSource.transport, ((HostField.ack_correlation_lost, lost),))
        return Ok(None)

    def received(self, epoch, seq, size, ack_seq=None, *, observed_ns=None, measurement_epoch=None):
        result = self._get(epoch)
        if isinstance(result, Error): return result
        now = self._now()
        state = result.value
        if now is None or not integer(seq, U32) or not integer(size, 4130) or (ack_seq is not None and not integer(ack_seq, U32)):
            return Error(Code.INVALID)
        if isinstance(check := self._live(state), Error): return check
        if measurement_epoch is not None and state.health.measurement_epoch != measurement_epoch: return Error(Code.STALE)
        receipt = now if observed_ns is None else observed_ns
        if not integer(receipt) or not state.health.reset_at_ns <= receipt <= now: return Error(Code.INVALID)
        gap = 0
        if state.rx_seq is not None:
            delta = (seq - state.rx_seq) & U32
            if not 0 < delta < (1 << 31): return Error(Code.STALE)
            gap = delta - 1
        state.rx_seq = seq
        h = state.health
        state.health = replace(h, packet_count=add(h.packet_count, 1), sequence_gaps=add(h.sequence_gaps, gap), rx_bytes=add(h.rx_bytes, size))
        metrics = [(HostField.sequence_gaps, gap)] if gap else []
        if ack_seq is not None:
            correlation = state.correlations.get(ack_seq)
            if correlation is not None and correlation.observed_ns > receipt:
                correlation = None
            elif correlation is not None:
                del state.correlations[ack_seq]
            h = state.health
            if correlation is None:
                state.health = replace(h, ack_unknown=add(h.ack_unknown, 1))
            else:
                self._charge(self.ACK_BYTES, -1)
                latency = receipt - correlation.observed_ns
                state.health = replace(h, ack_count=add(h.ack_count, 1), last_ack_latency_ns=latency,
                                       max_ack_latency_ns=max(h.max_ack_latency_ns or 0, latency))
                metrics.append((HostField.ack_latency_ns, latency))
            metrics.append((HostField.correlated_command_seq, ack_seq))
        self._event(state, receipt, 0, 0, HostSource.transport, metrics)
        return Ok(None)

    def rejected(self, epoch, ack_seq=None, *, observed_ns, measurement_epoch):
        """Observe a rejection without admitting its bytes or sequence anchor."""
        result = self._get(epoch)
        if isinstance(result, Error): return result
        now = self._now()
        state = result.value
        if now is None or not integer(observed_ns) or observed_ns > now: return Error(Code.INVALID)
        if isinstance(check := self._live(state), Error): return check
        if measurement_epoch != state.health.measurement_epoch: return Error(Code.STALE)
        metrics = ()
        if ack_seq is not None:
            if not integer(ack_seq, U32): return Error(Code.INVALID)
            correlation = state.correlations.get(ack_seq)
            if correlation is None or correlation.observed_ns > observed_ns:
                state.health = replace(state.health, ack_unknown=add(state.health.ack_unknown, 1))
                metrics = ((HostField.ack_unknown, state.health.ack_unknown), (HostField.correlated_command_seq, ack_seq))
        return self._event(state, observed_ns, 0, 4, HostSource.transport, metrics)

    def begin_write(self, epoch, size, command_seq=None):
        result = self._get(epoch)
        if isinstance(result, Error): return result
        now = self._now()
        state = result.value
        if now is None or not integer(size, 4130) or (command_seq is not None and not integer(command_seq, U32)):
            return Error(Code.INVALID)
        if isinstance(check := self._live(state), Error): return check
        if self._token == U64 or len(state.writes) >= self.MAX_WRITES or not self._reserve(self.WRITE_BYTES):
            self._write_lost = add(self._write_lost, 1)
            if command_seq is not None:
                self._lose_command(state, command_seq)
            return Error(Code.FULL)
        self._token += 1
        h = state.health
        w = WriteObservation(epoch, h.measurement_epoch, self._token, now, size, command_seq)
        state.writes[w.token] = w
        queued = add(h.queue_bytes, size, U32)
        state.health = replace(h, queue_bytes=queued, queue_high_water_bytes=max(queued, h.queue_high_water_bytes))
        if command_seq is not None:
            if command_seq <= state.highest_command or len(state.correlations) >= self.MAX_ACKS or not self._reserve(self.ACK_BYTES):
                self._lose_command(state, command_seq)
            else:
                state.correlations[command_seq] = w
                state.highest_command = command_seq
        return Ok(w)

    def _lose_command(self, state, seq):
        old = state.correlations.pop(seq, None)
        if old is not None: self._charge(self.ACK_BYTES, -1)
        lost = 1 + (old is not None)
        state.highest_command = max(state.highest_command, seq)
        state.health = replace(state.health, ack_correlation_lost=add(state.health.ack_correlation_lost, lost))
        self._correlation_lost = add(self._correlation_lost, lost)

    def handed(self, w):
        result = self._get(w.epoch)
        if isinstance(result, Error): return result
        state = result.value
        if state.writes.get(w.token) is not w or w.token in state.handed or state.health.measurement_epoch != w.measurement_epoch or not state.health.connected:
            return Error(Code.STALE)
        state.handed.add(w.token)
        state.health = replace(state.health, tx_bytes=add(state.health.tx_bytes, w.size))
        return Ok(None)

    def end_write(self, w, *, failed=False):
        result = self._get(w.epoch)
        if isinstance(result, Error): return result
        now = self._now()
        if now is None: return Error(Code.INVALID)
        state = result.value
        if state.writes.get(w.token) is not w: return Error(Code.STALE)
        del state.writes[w.token]
        state.handed.discard(w.token)
        self._charge(self.WRITE_BYTES, -1)
        state.health = replace(state.health, queue_bytes=max(0, state.health.queue_bytes - w.size))
        if failed and state.correlations.get(w.command_seq) == w:
            del state.correlations[w.command_seq]
            self._charge(self.ACK_BYTES, -1)
            state.health = replace(state.health, ack_correlation_lost=add(state.health.ack_correlation_lost, 1))
            self._correlation_lost = add(self._correlation_lost, 1)
        if state.health.measurement_epoch != w.measurement_epoch: return Ok(None)
        return self._event(state, now, 1, 8 if failed else 10, HostSource.writer,
                           ((HostField.queue_bytes, state.health.queue_bytes),))

    def probe_sample(self, scheduled_ns):
        if self._closed: return Error(Code.CLOSED)
        now = self._now()
        if now is None or not integer(scheduled_ns) or scheduled_ns > now: return Error(Code.INVALID)
        delay = now - scheduled_ns
        for state in tuple(self._states.values()):
            if isinstance(self._live(state), Ok):
                state.health = replace(state.health, last_loop_delay_ns=delay, max_loop_delay_ns=max(state.health.max_loop_delay_ns or 0, delay))
                self._event(state, now, 2, 0, HostSource.scheduler, ((HostField.loop_delay_ns, delay),))
        return Ok(None)

    def start_probe(self, period_ns=100_000_000):
        if self._closed: return Error(Code.CLOSED)
        if not integer(period_ns) or not 1_000_000 <= period_ns <= 60_000_000_000: return Error(Code.INVALID)
        if self._probe is not None: return Ok(None)
        try: loop = asyncio.get_running_loop()
        except RuntimeError: return Error(Code.NOT_READY)
        self._probe = loop.create_task(self._run_probe(period_ns))
        return Ok(None)

    async def _run_probe(self, period):
        while True:
            start = self._now()
            if start is None or start > U64 - period: return
            deadline = start + period
            await self._sleep(period / 1e9)
            self.probe_sample(deadline)

    async def stop_probe(self):
        task, self._probe = self._probe, None
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def close(self):
        if self._closed: return
        await self.stop_probe()
        for state in self._states.values():
            self._discard_correlations(state)
            self._write_lost = add(self._write_lost, len(state.writes))
        self._closed = True
        self._states.clear()
        self._items, self._bytes = 0, self.BASE_BYTES


def create_diagnostics(limits=Limits()):
    return Diagnostics(limits)
