"""Narrow in-process client reads and commands, wired only by runtime.

This is the legacy embedded-client adapter, not the future persistent client
service. Snapshot shapes and synchronous map reads retain their legacy format.
"""
from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class MapReader:
    snapshot: Callable
    render_png: Callable


@dataclass(frozen=True)
class ClientProfile:
    name: str
    calibrated: bool
    camera_url: str


@dataclass(frozen=True)
class ClientRobot:
    key: str
    camera_url: str
    map: MapReader | None


@dataclass(frozen=True)
class ClientAPI:
    snapshot: Callable
    robot: Callable
    read_profiles: Callable
    explore: Callable
    stop: Callable
    reset_map: Callable
    reset_maps: Callable
    forward: Callable
    waypoint: Callable
    sensors: Callable

    @property
    def profiles(self):
        return self.read_profiles()


# Optional owner services use these immutable in-process ports, never a Session.
from typing import Awaitable, Protocol
from rrv2.config.snapshot import ConfigSnapshot
from rrv2.protocol.types import Identity, LegacyIdentity, Revision, ReadOnlyJSON, Result, freeze_json, uint
from rrv2.protocol.map_query import MapQueryPort

SERVICE_TOPICS = frozenset(('registry', 'state', 'imu', 'tof', 'health', 'map_revision', 'config', 'reset'))


@dataclass(frozen=True)
class ServiceEvent:
    topic: str
    robot_key: str | None
    received_ns: int | None
    data: ReadOnlyJSON

    def __post_init__(self):
        if self.topic not in SERVICE_TOPICS:
            raise ValueError('invalid service topic')
        if self.received_ns is not None:
            uint(self.received_ns, 64)
        if self.robot_key is not None and (type(self.robot_key) is not str or
                not 12 <= len(self.robot_key) <= 16 or any(c not in '0123456789abcdef' for c in self.robot_key)):
            raise ValueError('invalid robot key')
        envelope = freeze_json(dict(topic=self.topic, robot_key=self.robot_key,
                                    received_ns=self.received_ns, data=self.data))
        object.__setattr__(self, 'data', envelope['data'])


@dataclass(frozen=True, slots=True)
class RobotSummary:
    """Detached owner-loop facts, never motion permission or a live session handle."""
    robot_id: int
    name: str
    identity: Identity | LegacyIdentity | None
    generation: int | None
    connected: bool
    ready: bool
    revision: Revision | None
    capabilities: int
    configuration: str


@dataclass(frozen=True, slots=True)
class ClientReads:
    """Optional synchronous owner-loop reads; every call returns a Result.

    Inventory <=16; replay <=128 numeric events. Epochs are opaque historical
    handles, never robot-key aliases. Calls remain CLOSED after service shutdown.
    """
    list_robots: Callable
    diagnostic_epochs: Callable
    diagnostic_snapshot: Callable
    diagnostic_replay: Callable
    diagnostic_usage: Callable
    robot_views: Callable | None = None
    active_configuration: Callable | None = None
    check_scope: Callable | None = None
    graph_catalog: Callable | None = None
    optimize_graph: Callable | None = None


@dataclass(frozen=True)
class RuntimePorts:
    client: ClientAPI
    config: Callable[[str], ConfigSnapshot | None]
    command: Callable[..., Awaitable[Result]]
    subscribe: Callable[[tuple[str, ...], Callable[[ServiceEvent], None]], Callable[[], None]]
    map_query: MapQueryPort | None = None  # four/five-argument construction remains valid
    reads: ClientReads | None = None
    loss: Callable | None = None
    resets: object | None = None
    navigation: object | None = None


class RuntimeService(Protocol):
    async def start(self) -> None: ...
    async def close(self) -> None: ...
