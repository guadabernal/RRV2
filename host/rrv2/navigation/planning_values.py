"""Immutable historical search inputs. None of these values authorizes motion."""
from dataclasses import asdict, dataclass
import hashlib

from rrv2.protocol.map_query import Query
from rrv2.protocol.types import Code, Identity, Pose2, Revision, finite, identifier, require, uint
from rrv2.storage.codec import decode, encode

MAX_CELLS = 65536
MAX_BYTES = 1024 * 1024
MAX_NODES = 16384
MAX_REPLY_BYTES = 65536


def fixed_bytes(value, size):
    require(type(value) is bytes and len(value) == size and any(value))


@dataclass(frozen=True, slots=True)
class OriginScope:
    runtime_instance: bytes
    connection_generation: int
    host_origin_generation: int
    host_odom_epoch: int
    native_reset_epoch: int
    revision: Revision

    def __post_init__(self):
        fixed_bytes(self.runtime_instance, 16)
        for value in (self.connection_generation, self.host_origin_generation,
                      self.host_odom_epoch, self.native_reset_epoch):
            uint(value, 64)
            require(value > 0)
        require(type(self.revision) is Revision)


@dataclass(frozen=True, slots=True)
class TransformProof:
    """Source-to-target rigid pose with target-frame translation and yaw error bounds.

    Translation error bounds the pose origin; yaw error rotates about that origin.
    Errors may be correlated. Captured cells use the nominal transform chain.
    """
    source: str
    target: str
    generation: int
    pose: Pose2
    position_error_m: float
    yaw_error_rad: float
    evidence: bytes

    def __post_init__(self):
        identifier(self.source)
        identifier(self.target)
        uint(self.generation, 64)
        require(self.generation > 0 and type(self.pose) is Pose2)
        for value in (self.position_error_m, self.yaw_error_rad):
            finite(value)
            require(0 <= value <= 1000000)
        require(type(self.evidence) is bytes and 1 <= len(self.evidence) <= 4096)


@dataclass(frozen=True, slots=True)
class MapIdentity:
    workspace: str
    revision: int
    selection: bytes
    manifest: bytes
    transforms: bytes

    def __post_init__(self):
        identifier(self.workspace)
        uint(self.revision, 64)
        require(self.revision > 0)
        for value in (self.selection, self.manifest, self.transforms):
            fixed_bytes(value, 32)


@dataclass(frozen=True, slots=True)
class CapturedMap:
    """One nominal query with a single transform chain ending in its frame, or none.

    Search refuses disconnected, branching or cyclic proof sets. The map owner
    binds every full nominal cell to this chain, including its evidence and bounds.
    Search bounds inverse rotations by norm invariance and translations by the
    triangle inequality, using exact rational arithmetic before rounding upward.
    Long translated chains can therefore refuse even when their nominal poses
    cancel. Bounds beyond finite float range also refuse.
    """
    identity: MapIdentity
    query: Query
    cells: bytes
    conflicts: bytes
    manifest: bytes
    transforms: tuple[TransformProof, ...]

    def __post_init__(self):
        require(type(self.identity) is MapIdentity and type(self.query) is Query)
        require(self.query.revision == self.identity.revision)
        require(.005 <= self.query.resolution_m <= 1)
        require(abs(self.query.x0_m) <= 1000000 and abs(self.query.y0_m) <= 1000000)
        size = self.query.width * self.query.height
        require(type(self.cells) is bytes and len(self.cells) == size)
        require(type(self.conflicts) is bytes and len(self.conflicts) == size)
        require(all(c <= 100 or c == 255 for c in self.cells))
        require(all(c <= 1 for c in self.conflicts))
        require(type(self.manifest) is bytes and 1 <= len(self.manifest) <= 262144)
        require(type(self.transforms) is tuple and len(self.transforms) <= 64)
        require(all(type(p) is TransformProof for p in self.transforms))
        require(len({(p.source, p.target) for p in self.transforms}) == len(self.transforms))
        require(self.byte_bound <= MAX_BYTES)
        require(hashlib.sha256(self.manifest).digest() == self.identity.manifest)
        require(proof_digest(self.transforms) == self.identity.transforms)

    @property
    def byte_bound(self):
        return 8192 + len(self.cells) + len(self.conflicts) + len(self.manifest) + sum(
            1024 + len(proof.evidence) for proof in self.transforms)


def proof_digest(proofs):
    require(type(proofs) is tuple and len(proofs) <= 64)
    require(all(type(proof) is TransformProof for proof in proofs))
    return hashlib.sha256(encode(tuple(asdict(p) for p in proofs), MAX_BYTES, MAX_NODES)).digest()


@dataclass(frozen=True, slots=True)
class FootprintPolicy:
    radius_m: float
    position_error_m: float
    clearance_m: float
    stopping_m: float
    evidence: bytes

    def __post_init__(self):
        for value in (self.radius_m, self.position_error_m, self.clearance_m, self.stopping_m):
            finite(value)
            require(0 <= value <= 5)
        require(self.radius_m > 0 and self.inflation_m <= 5)
        fixed_bytes(self.evidence, 32)

    @property
    def inflation_m(self):
        return self.radius_m + self.position_error_m + self.clearance_m + self.stopping_m


@dataclass(frozen=True, slots=True)
class SearchLimits:
    cells: int = MAX_CELLS
    expansions: int = MAX_CELLS
    waypoints: int = 256
    timeout_ns: int = 250000000
    max_age_ns: int = 1000000000
    occupied_percent: int = 50

    def __post_init__(self):
        for value, maximum in ((self.cells, MAX_CELLS), (self.expansions, MAX_CELLS),
                               (self.waypoints, 256), (self.timeout_ns, 1000000000),
                               (self.max_age_ns, 10000000000), (self.occupied_percent, 100)):
            require(type(value) is int and 1 <= value <= maximum)


@dataclass(frozen=True, slots=True)
class SearchRequest:
    request_id: bytes
    source: Identity
    origin: OriginScope
    capture_key: bytes
    captured: CapturedMap
    start: Pose2
    goal: Pose2
    footprint: FootprintPolicy
    admitted_ns: int
    limits: SearchLimits = SearchLimits()

    def __post_init__(self):
        fixed_bytes(self.request_id, 16)
        fixed_bytes(self.capture_key, 32)
        require(type(self.source) is Identity and type(self.origin) is OriginScope)
        require(type(self.captured) is CapturedMap)
        require(type(self.start) is Pose2 and type(self.goal) is Pose2)
        require(type(self.footprint) is FootprintPolicy and type(self.limits) is SearchLimits)
        uint(self.admitted_ns, 64)
        require(self.captured.byte_bound + 4096 <= MAX_BYTES)
        for pose in (self.start, self.goal):
            require(abs(pose.x_m) <= 1000000 and abs(pose.y_m) <= 1000000)

    def encode(self):
        return encode(asdict(self), MAX_BYTES, MAX_NODES)

    @property
    def digest(self):
        return hashlib.sha256(self.encode()).digest()

    @classmethod
    def read(cls, raw):
        row = decode(raw, MAX_BYTES, MAX_NODES)
        captured = row['captured']
        proofs = tuple(TransformProof(**{**p, 'pose': Pose2(**p['pose'])})
                       for p in captured['transforms'])
        return cls(**{**row, 'source': Identity(**row['source']),
            'origin': OriginScope(**{**row['origin'], 'revision': Revision(**row['origin']['revision'])}),
            'captured': CapturedMap(**{**captured, 'identity': MapIdentity(**captured['identity']),
                'query': Query(**captured['query']), 'transforms': proofs}),
            'start': Pose2(**row['start']), 'goal': Pose2(**row['goal']),
            'footprint': FootprintPolicy(**row['footprint']), 'limits': SearchLimits(**row['limits'])})


@dataclass(frozen=True, slots=True)
class RouteProposal:
    request_id: bytes
    request_digest: bytes
    capture_key: bytes
    map: MapIdentity
    points: tuple[Pose2, ...]
    length_m: float

    def __post_init__(self):
        fixed_bytes(self.request_id, 16)
        fixed_bytes(self.request_digest, 32)
        fixed_bytes(self.capture_key, 32)
        require(type(self.map) is MapIdentity)
        require(type(self.points) is tuple and 1 <= len(self.points) <= 256)
        require(all(type(p) is Pose2 for p in self.points))
        finite(self.length_m)
        require(self.length_m >= 0)


@dataclass(frozen=True, slots=True)
class SearchResult:
    request_id: bytes
    request_digest: bytes
    code: Code | None
    reason: str
    expanded: int
    proposal: RouteProposal | None = None

    def __post_init__(self):
        fixed_bytes(self.request_id, 16)
        fixed_bytes(self.request_digest, 32)
        require(self.code is None or type(self.code) is Code)
        require(self.reason in ('route', 'no_path', 'blocked_endpoint', 'region_limit',
            'cell_limit', 'search_limit', 'path_limit', 'stale_query', 'cancelled', 'worker_failed',
            'transform_uncertainty'))
        uint(self.expanded, 32)
        require(self.expanded <= MAX_CELLS)
        require((self.code is None) == (self.proposal is not None))
        if self.proposal is not None:
            require(type(self.proposal) is RouteProposal and self.reason == 'route')
            require(self.proposal.request_id == self.request_id)
            require(self.proposal.request_digest == self.request_digest)

    def encode(self):
        row = asdict(self)
        row['code'] = None if self.code is None else self.code.value
        return encode(row, MAX_REPLY_BYTES, MAX_NODES)

    @classmethod
    def read(cls, raw):
        row = decode(raw, MAX_REPLY_BYTES, MAX_NODES)
        proposal = row['proposal']
        if proposal is not None:
            proposal = RouteProposal(**{**proposal, 'map': MapIdentity(**proposal['map']),
                'points': tuple(Pose2(**p) for p in proposal['points'])})
        return cls(**{**row, 'proposal': proposal,
            'code': None if row['code'] is None else Code(row['code'])})
