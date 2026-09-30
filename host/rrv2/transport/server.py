"""Behavior-preserving TCP adapter; no control, estimation or mapping imports.

Callbacks run inline at the original application invocation points. They are not
background subscriptions, new recovery policy or a concurrent snapshot API.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import hmac
import inspect
import socket
import time
from typing import Awaitable, Callable, Mapping

import fleet_protocol as wire
from rrv2.registry import RobotRegistry, TransportSession


@dataclass
class TransportHooks:
    create_session: Callable[[wire.Packet, asyncio.StreamWriter, int, str], TransportSession]
    prepare_session: Callable[[TransportSession, TransportSession | None, wire.Packet], bool]
    registered: Callable[[TransportSession, wire.Packet, bool], None]
    started: Callable[[TransportSession], Awaitable[None]]
    disconnect: Callable[[TransportSession], Awaitable[None]]
    error: Callable[[TransportSession | None, Exception], None]
    packet_handlers: Mapping[int, Callable[[TransportSession, wire.Packet, float], Awaitable[dict]]]
    received: Callable[[TransportSession, wire.Packet, dict], None]
    stop: Callable[[], Awaitable[None]]
    closed: Callable[[], None | Awaitable[None]]


class ConnectionServer:
    def __init__(self, token: bytes, registry: RobotRegistry, hooks: TransportHooks):
        self.token = token
        self.registry = registry
        self.hooks = hooks
        self.listener = None
        self.handlers = set()
        self.closing = False
        self.address = ""

    async def start(self, bind: str = "0.0.0.0", port: int = 7447, accept=None):
        self.listener = await asyncio.start_server(accept or self.accept, bind, port, limit=8192, backlog=8)
        self.port = self.listener.sockets[0].getsockname()[1]
        self.address = f"{bind}:{self.port}"

    def begin_command(self, s: TransportSession):
        if not s.connected:
            raise ConnectionError("robot disconnected")
        if len(s.pending) >= 8:
            raise ConnectionError("command acknowledgment backlog")
        s.tx_seq = (s.tx_seq + 1) & 0xFFFFFFFF

    async def write_command(self, s: TransportSession, packet: wire.Packet):
        s.writer.write(packet.encode())
        await asyncio.wait_for(s.writer.drain(), .2)

    async def dispatch(self, s: TransportSession, packet: wire.Packet):
        now = time.monotonic()
        handler = self.hooks.packet_handlers.get(packet.kind)
        if handler is None:
            raise wire.WireError("unexpected device packet type")
        data = await handler(s, packet, now)
        self.hooks.received(s, packet, data)

    async def accept(self, reader, writer):
        task = asyncio.current_task()
        s = None
        if self.closing or len(self.handlers) >= 8:
            writer.close()
            return
        self.handlers.add(task)
        try:
            first = await wire.read_packet(reader)
            if first.kind != wire.HELLO or len(first.payload) != wire.HELLO_DATA.size:
                raise wire.WireError("expected HELLO")
            capabilities, token, firmware = wire.HELLO_DATA.unpack(first.payload)
            if not hmac.compare_digest(token, self.token):
                raise wire.WireError("invalid fleet token")
            old = self.registry.admit(first.robot_id)
            s = self.hooks.create_session(first, writer, capabilities,
                                          firmware.rstrip(b"\0").decode("utf-8", errors="replace"))
            carried = self.hooks.prepare_session(s, old, first)
            self.registry.register(s)
            writer.get_extra_info("socket").setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self.hooks.registered(s, first, carried)
            await self.hooks.started(s)
            while not self.closing:
                packet = await wire.read_packet(reader, 1.0)
                if packet.robot_id != s.robot_id or packet.session_id != s.session_id:
                    raise wire.WireError("packet identity/session changed")
                if not wire.newer(packet.seq, s.rx_seq):
                    raise wire.WireError("replayed/out-of-order packet")
                gap = ((packet.seq - s.rx_seq) & 0xFFFFFFFF) - 1
                s.sequence_gaps += gap
                s.rx_seq = packet.seq
                s.packets += 1
                await self.dispatch(s, packet)
        except (OSError, ValueError, asyncio.TimeoutError, asyncio.IncompleteReadError) as exc:
            self.hooks.error(s, exc)
        finally:
            if s:
                await self.hooks.disconnect(s)
            writer.close()
            try:
                await asyncio.wait_for(writer.wait_closed(), .3)
            except (OSError, asyncio.TimeoutError):
                pass
            self.handlers.discard(task)

    async def close(self):
        if self.closing:
            return
        self.closing = True
        if self.listener:
            self.listener.close()
            await self.listener.wait_closed()
        await self.hooks.stop()
        for s in self.registry.sessions.values():
            s.writer.close()
        if self.handlers:
            await asyncio.gather(*list(self.handlers), return_exceptions=True)
        result = self.hooks.closed()
        if inspect.isawaitable(result):
            await result
