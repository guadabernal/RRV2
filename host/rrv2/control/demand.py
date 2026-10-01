"""Finite acquisition leases, owned by the control loop independently of motion."""
import asyncio
from dataclasses import dataclass, field
import time

import fleet_protocol as wire
from rrv2.protocol.features import MotionRequest, RequestMeta
from rrv2.protocol.types import Identity, Ok, Error, Code

KINDS = ('safety', 'mapping', 'recording', 'calibration', 'viewer')


@dataclass
class Peer:
    handle: object
    legacy: bool
    entries: dict = field(default_factory=dict)
    busy: bool = False
    task: object = None


class Demands:
    def __init__(self, owner):
        self.owner = owner
        self.peers = {}

    def current(self, peer):
        s = peer.handle
        live = self.owner.sessions.get(s.key)
        return (not self.owner.closing and live is not None and live.connected
                and live.control is s.control and live.protocol_identity == s.protocol_identity)

    def peer(self, s):
        peer = self.peers.get(s.key)
        if peer is not None and peer.handle.control is not s.control:
            self.retire(peer.handle)
            peer = None
        if peer is None:
            if len(self.peers) >= 16:
                return None
            peer = self.peers[s.key] = Peer(s, s.control.sensors_on)
        return peer

    def retire(self, s):
        peer = self.peers.get(s.key)
        if peer is not None and peer.handle.control is s.control:
            self.peers.pop(s.key)
            if peer.task is not None and peer.task is not asyncio.current_task():
                peer.task.cancel()

    @staticmethod
    def expire(peer):
        now = time.monotonic_ns()
        peer.entries = {k: v for k, v in peer.entries.items() if v[1] > now}

    async def project(self, peer):
        if not self.current(peer):
            return Error(Code.STALE)
        self.expire(peer)
        s = peer.handle
        legacy = peer.legacy
        on = legacy or bool(peer.entries)
        identity = s.protocol_identity
        if type(identity) is Identity:
            # Each lease is finite. No renewal timer manufactures a consumer.
            remaining = max((v[1] - time.monotonic_ns() for v in peer.entries.values()), default=0)
            ttl = max(1, min(5000, (remaining + 999_999) // 1_000_000)) if on else 0
            if peer.legacy:
                return Error(Code.UNSUPPORTED)  # legacy mission input is not a typed infinite lease
            request = MotionRequest(RequestMeta(identity, 0), 'sensors', 0, 0, 0, 0,
                                    bytes(32), lease_ms=ttl, demand=on)
            result = await self.owner.feature_sender(identity)(request)
            if isinstance(result, Error):
                return result
        else:
            if not s.ready or not s.control.sensors_control:
                return Error(Code.NOT_READY)
            if s.control.sensors_on != on:
                s.control.sensors_on = on
                await self.owner._send(s, wire.SENSORS, int(on), purpose='sensors on' if on else 'sensors off')
        if not self.current(peer):
            return Error(Code.STALE)
        if peer.legacy != legacy:
            return await self.project(peer)
        s.control.sensors_on = on
        return Ok(None)

    async def set(self, s, consumer_id, kind, ttl_ms, min_rate_hz):
        if (type(consumer_id) is not int or not 0 < consumer_id < 2**64 or kind not in KINDS
                or type(ttl_ms) is not int or not 1 <= ttl_ms <= 5000
                or type(min_rate_hz) is not int or not 0 <= min_rate_hz <= 65535):
            return Error(Code.INVALID)
        if min_rate_hz:
            snapshot = s.config_snapshot
            if snapshot is None:
                return Error(Code.NOT_READY)  # legacy Profile declares no acquisition rate
            rate = snapshot.resolved['policy']['streams']['tof_hz']
            if min_rate_hz > rate:
                return Error(Code.INVALID)
        peer = self.peer(s)
        if peer is None:
            return Error(Code.FULL)
        if peer.busy:
            return Error(Code.BUSY)
        self.expire(peer)
        if consumer_id not in peer.entries and len(peer.entries) >= 8:
            return Error(Code.FULL)
        previous = dict(peer.entries)
        peer.entries[consumer_id] = (kind, time.monotonic_ns() + ttl_ms * 1_000_000, min_rate_hz)
        peer.busy = True
        try:
            result = await self.project(peer)
            if isinstance(result, Error):
                peer.entries = previous
            return result
        finally:
            peer.busy = False
            if self.current(peer) and peer.entries and (peer.task is None or peer.task.done()):
                peer.task = asyncio.create_task(self.run(peer))
            elif not peer.entries:
                self.retire(s)

    async def release(self, s, consumer_id):
        if type(consumer_id) is not int or not 0 < consumer_id < 2**64:
            return Error(Code.INVALID)
        peer = self.peers.get(s.key)
        if peer is None:
            return Ok(None)
        if peer.handle.control is not s.control or not self.current(peer):
            return Error(Code.STALE)
        if peer.busy:
            return Error(Code.BUSY)
        peer.entries.pop(consumer_id, None)
        peer.busy = True
        try:
            return await self.project(peer)
        finally:
            peer.busy = False
            if not peer.entries:
                self.retire(s)

    async def mission(self, s, on):
        peer = self.peers.get(s.key)
        if peer is None:
            return False
        if peer.handle.control is not s.control or not self.current(peer):
            raise ValueError('stale acquisition demand')
        # Motion release never waits for or clears independent consumers.
        if peer.busy and on:
            raise ValueError('acquisition update busy')
        peer.legacy = on
        if not peer.busy:
            peer.busy = True
            try:
                result = await self.project(peer)
                if isinstance(result, Error):
                    raise ValueError('acquisition demand rejected')
            finally:
                peer.busy = False
        return True

    async def run(self, peer):
        try:
            while self.current(peer) and peer.entries:
                await asyncio.sleep(.05)
                if peer.busy:
                    continue
                before = len(peer.entries)
                self.expire(peer)
                if len(peer.entries) != before:
                    peer.busy = True
                    try:
                        await self.project(peer)
                    finally:
                        peer.busy = False
        except (OSError, ValueError, TimeoutError):
            pass  # native TTL still bounds typed demand; transport owns failure
        finally:
            self.retire(peer.handle)
