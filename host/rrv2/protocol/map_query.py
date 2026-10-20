"""Bounded in-process numeric map query values; no maps, rendering or wire codec."""
from dataclasses import dataclass
from typing import Callable

from .types import Code, Error, Result, finite, identifier, octets, require, sint, uint


def robot_key(value):
    require(type(value) is str and 12 <= len(value) <= 16)
    require(all(c in '0123456789abcdef' for c in value))
    require(int(value, 16) != 0 and format(int(value, 16), '012x') == value)


@dataclass(frozen=True, slots=True)
class Readiness:
    ready: bool
    reason: Code | None
    revision: int
    frame: str
    age_ms: int
    available: bool = False
    historical: bool = False

    def __post_init__(self):
        require(type(self.ready) is bool)
        require(self.reason is None if self.ready else type(self.reason) is Code)
        uint(self.revision, 64); identifier(self.frame); uint(self.age_ms, 32)
        require(type(self.available) is bool and type(self.historical) is bool)
        require(not self.historical or not self.ready)


@dataclass(frozen=True, slots=True)
class Query:
    frame: str
    revision: int
    x0_m: float
    y0_m: float
    width: int
    height: int
    resolution_m: float

    def __post_init__(self):
        identifier(self.frame); uint(self.revision, 64)
        finite(self.x0_m); finite(self.y0_m); finite(self.resolution_m)
        uint(self.width, 16); uint(self.height, 16)
        require(1 <= self.width <= 256 and 1 <= self.height <= 256 and self.resolution_m > 0)


@dataclass(frozen=True, slots=True)
class Occupancy:
    query: Query
    cells: bytes
    transform_revision: int

    def __post_init__(self):
        require(type(self.query) is Query)
        self.query.__post_init__()
        octets(self.cells, 65536, self.query.width * self.query.height)
        require(all(c <= 100 or c == 255 for c in self.cells))  # signed int8 -1 is unknown
        uint(self.transform_revision, 64)


@dataclass(frozen=True, slots=True)
class TileRequest:
    frame: str
    revision: int
    x: int
    y: int
    size_px: int

    def __post_init__(self):
        identifier(self.frame); uint(self.revision, 64)
        sint(self.x, 32); sint(self.y, 32); uint(self.size_px, 16)
        require(1 <= self.size_px <= 512)


@dataclass(frozen=True, slots=True)
class Tile:
    request: TileRequest
    content_type: str
    bytes: bytes

    def __post_init__(self):
        require(type(self.request) is TileRequest)
        self.request.__post_init__()
        require(type(self.content_type) is str and self.content_type == 'image/png')
        octets(self.bytes, 96 * 1024)
        require(len(self.bytes) > 0)


@dataclass(frozen=True, slots=True)
class CostQuery:
    query: Query
    inflation_m: float
    occupied_percent: int = 65
    historical: bool = False

    def __post_init__(self):
        require(type(self.query) is Query)
        self.query.__post_init__()
        finite(self.inflation_m)
        require(0 <= self.inflation_m <= 5)
        require(type(self.occupied_percent) is int and 1 <= self.occupied_percent <= 100)
        require(type(self.historical) is bool)


@dataclass(frozen=True, slots=True)
class Cost:
    request: CostQuery
    cells: bytes
    transform_revision: int

    def __post_init__(self):
        require(type(self.request) is CostQuery)
        self.request.__post_init__()
        octets(self.cells, 65536, self.request.query.width * self.request.query.height)
        uint(self.transform_revision, 64)


def unsupported_cost(*args):
    return Error(Code.UNSUPPORTED)


@dataclass(frozen=True, slots=True)
class MapQueryPort:
    readiness: Callable[[str], Result[Readiness]]
    occupancy: Callable[[str, Query], Result[Occupancy]]
    tile: Callable[[str, TileRequest], Result[Tile]]
    cost: Callable[[str, CostQuery], Result[Cost]] = unsupported_cost

    def __post_init__(self):
        require(all(callable(fn) for fn in (self.readiness, self.occupancy, self.tile, self.cost)))
