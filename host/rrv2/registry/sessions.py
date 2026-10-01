"""Link-owned session fields and the legacy admission policy.

The profile is an opaque application handle: registry/transport never inspect it.
Domain state belongs to the session factory's application adapter, not this module.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Generic, TypeVar

import fleet_protocol as wire

ProfileHandle = TypeVar("ProfileHandle")


@dataclass
class TransportSession(Generic[ProfileHandle]):
    robot_id: int
    session_id: int
    writer: asyncio.StreamWriter
    profile: ProfileHandle
    capabilities: int
    firmware: str
    peer: str
    rx_seq: int
    uptime_ms: int  # application advances this on STATE only (command freshness)
    ready: bool = False
    connected: bool = True
    tx_seq: int = 0
    pending: dict = field(default_factory=dict)
    packets: int = 0
    sequence_gaps: int = 0

    @property
    def key(self):
        return wire.robot_key(self.robot_id)


SessionT = TypeVar("SessionT", bound=TransportSession)


class RobotRegistry(Generic[SessionT]):
    def __init__(self, max_robots: int):
        if type(max_robots) is not int or not 1 <= max_robots <= 16:
            raise ValueError("max_robots must be an integer from 1 to 16")
        self.max_robots = max_robots
        self.sessions: dict[str, SessionT] = {}

    def admit(self, robot_id: int) -> SessionT | None:
        """Check before session construction; retain disconnected history for carryover."""
        key = wire.robot_key(robot_id)
        if key in self.sessions and self.sessions[key].connected:
            raise wire.WireError(f"duplicate active robot ID {key}")
        if sum(x.connected for x in self.sessions.values()) >= self.max_robots:
            raise wire.WireError("fleet is full")
        # Keep bounded history even if many previously unknown IDs connect.
        if len(self.sessions) >= 16 and key not in self.sessions:
            oldest = next((k for k, value in self.sessions.items() if not value.connected), None)
            if oldest:
                del self.sessions[oldest]
        return self.sessions.get(key)

    def register(self, session: SessionT):
        self.sessions[session.key] = session
