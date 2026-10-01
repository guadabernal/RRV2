"""Bounded loop-owned transport state; receive times are not acquisition times."""
import asyncio
from dataclasses import dataclass, field
from rrv2.protocol.types import Identity, LegacyIdentity
from .backpressure import PriorityAdmission


@dataclass(frozen=True, slots=True)
class Freshness:
    identity: Identity | LegacyIdentity
    generation: int
    observed_ns: int
    last_rx_ns: int
    last_state_ns: int | None
    last_imu_ns: int | None
    last_tof_ns: tuple[int | None, int | None, int | None]
    # These timestamps deliberately make no acquisition freshness/pose claim.


@dataclass
class Link:
    generation: int
    last_rx_ns: int
    last_state_ns: int | None = None
    last_imu_ns: int | None = None
    last_tof_ns: list = field(default_factory=lambda: [None, None, None])
    heartbeat: asyncio.Task | None = None
    reason: int = 5
    negotiation_deadline_ns: int | None = None


@dataclass
class Slot:
    admission: PriorityAdmission = field(default_factory=lambda: PriorityAdmission(8, 8*4642, priority_bytes=4642))
    owner: asyncio.Task | None = None
    contenders: int = 0
    ordinary: int = 0
    preparing: asyncio.Task | None = None
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    retain: int = 0
    readers: int = 0
    callback_blocked: bool = False



class AdmissionError(ConnectionError):
    """No reservation occurred; a bounded queue was full or its waiter expired."""
