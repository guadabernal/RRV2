from dataclasses import asdict, dataclass
import hashlib
from pathlib import Path

from rrv2.protocol.types import finite, identifier, require, uint
from rrv2.storage.codec import encode
from .values import STATE_BYTES

ALGORITHM = "rrv2-shared-rays-2"
PAGE_BYTES = 256 * 1024
PAGE_ROWS = 128
MAX_PAGES = 4096


def validate_membership(members):
    require(type(members) is tuple and 1 <= len(members) <= PAGE_ROWS)
    last = b""
    for member in members:
        require(type(member) is tuple and len(member) == 7)
        key, digest, outcome, segment, ordinal, pose, geometry = member
        require(type(key) is bytes and last < key and len(key) <= 1024)
        last = key
        require(type(digest) is bytes and len(digest) == 32)
        require(type(geometry) is bytes and len(geometry) == 32)
        require(outcome in ("integrated", "pending_replaced", "pose_settle", "frozen",
                            "keyframe_skip", "no_rays", "projection_rejected", "unprojected",
                            "missing_alignment", "conflict", "projection_conflict", "non_occupancy",
                            "late", "source_limit"))
        require(type(segment) is bytes and len(segment) <= 1024)
        uint(ordinal, 64)
        require(pose is None or type(pose) is tuple and len(pose) == 3)
        if pose is not None:
            for value in pose:
                finite(value)
    encode(members, PAGE_BYTES, 4096)


@dataclass(frozen=True, slots=True)
class Limits:
    observations: int = PAGE_ROWS
    source_bytes: int = 1024 * 1024
    ray_bytes: int = 1024 * 1024
    scratch_bytes: int = 64 * 1024 * 1024
    pending_queries: int = 16
    cache_entries: int = 64
    cache_bytes: int = 16 * 1024 * 1024
    slice_timeout: float = 2.
    build_timeout: float = 60.

    def __post_init__(self):
        for name, maximum in (("observations", PAGE_ROWS), ("source_bytes", 1024 * 1024),
                              ("ray_bytes", 1024 * 1024), ("scratch_bytes", 64 * 1024 * 1024),
                              ("pending_queries", 16),
                              ("cache_entries", 64), ("cache_bytes", 16 * 1024 * 1024)):
            value = getattr(self, name)
            require(type(value) is int and 1 <= value <= maximum)
        finite(self.slice_timeout)
        finite(self.build_timeout)
        require(self.scratch_bytes >= 32768)
        require(.05 <= self.slice_timeout <= 2 and .1 <= self.build_timeout <= 60)


@dataclass(frozen=True, slots=True)
class Source:
    name: str
    directory: str
    capture: str
    watermark: int

    def __post_init__(self):
        identifier(self.name)
        require(type(self.directory) is str and 1 <= len(self.directory) <= 4096)
        require(type(self.capture) is str and len(self.capture) == 32
                and all(c in "0123456789abcdef" for c in self.capture))
        uint(self.watermark, 64)


@dataclass(frozen=True, slots=True)
class Alignment:
    robot: int
    source_frame: str
    target_frame: str
    pose: tuple
    authority: str

    def __post_init__(self):
        uint(self.robot, 64)
        require(self.robot > 0)
        identifier(self.source_frame)
        identifier(self.target_frame)
        identifier(self.authority)
        require(type(self.pose) is tuple and len(self.pose) == 3)
        for value in self.pose:
            finite(value)


@dataclass(frozen=True, slots=True)
class Workspace:
    name: str
    directory: str
    sources: tuple[Source, ...]
    alignments: tuple[Alignment, ...]
    frame: str
    x0_m: float = -3.
    y0_m: float = -3.
    width: int = 300
    height: int = 300
    resolution_m: float = .02
    graph_plan: bytes = b""
    graph_reason: str | None = None

    def __post_init__(self):
        identifier(self.name)
        identifier(self.frame)
        require(type(self.directory) is str and 1 <= len(self.directory) <= 4096)
        require(type(self.sources) is tuple and 1 <= len(self.sources) <= 16)
        require(type(self.alignments) is tuple and 1 <= len(self.alignments) <= 64)
        require(all(type(s) is Source for s in self.sources)
                and len({s.name for s in self.sources}) == len(self.sources))
        require(all(type(a) is Alignment and a.target_frame == self.frame for a in self.alignments))
        require(len({(a.robot, a.source_frame) for a in self.alignments}) == len(self.alignments))
        require(len({a.robot for a in self.alignments}) <= 16)
        for s in self.sources:
            s.__post_init__()
            require(Path(s.directory).absolute() != Path(self.directory).absolute())
        for a in self.alignments:
            a.__post_init__()
        for v in (self.x0_m, self.y0_m, self.resolution_m):
            finite(v)
        require(.01 <= self.resolution_m <= 1)
        require(all(type(v) is int and 1 <= v <= 512 for v in (self.width, self.height)))
        require(type(self.graph_plan) is bytes)
        if self.graph_plan:
            read_plan(self.graph_plan)
        if self.graph_reason is not None:
            identifier(self.graph_reason)
        encode(asdict(self))

    @property
    def selection(self):
        value = asdict(self)
        value.pop("directory")
        value.pop("graph_plan")
        value.pop("graph_reason")
        value["sources"] = tuple((s.name, s.capture, s.directory) for s in self.sources)
        return hashlib.sha256(encode(value)).digest()


@dataclass(frozen=True, slots=True)
class SharedRevision:
    workspace: str
    number: int
    selection: bytes
    frame: str
    region: tuple
    sources: tuple
    transforms: tuple
    membership_pages: tuple
    membership_count: int
    occupancy: bytes
    occupied: bytes
    conflicts: bytes
    diagnostics: tuple
    algorithm: str = ALGORITHM
    nodes: tuple = ()
    graph: bytes = b""
    source_facts: tuple = ()

    def __post_init__(self):
        identifier(self.workspace)
        identifier(self.frame)
        uint(self.number, 64)
        require(self.number > 0 and type(self.selection) is bytes and len(self.selection) == 32)
        require(self.algorithm == ALGORITHM)
        require(type(self.region) is tuple and len(self.region) == 5)
        x, y, width, height, resolution = self.region
        for v in (x, y, resolution):
            finite(v)
        require(all(type(v) is int and 1 <= v <= 512 for v in (width, height)))
        require(.01 <= resolution <= 1)
        require(type(self.sources) is tuple and 1 <= len(self.sources) <= 16)
        for source in self.sources:
            require(type(source) is tuple and len(source) == 6)
            identifier(source[0])
            require(type(source[1]) is str and len(source[1]) == 32)
            uint(source[2], 64)
            require(source[3] in ("open", "complete", "incomplete"))
            uint(source[4], 64)
            uint(source[5], 64)
        require(type(self.transforms) is tuple and 1 <= len(self.transforms) <= 64)
        for value in self.transforms:
            require(type(value) is tuple)
            Alignment(*value)
        require(type(self.membership_pages) is tuple and len(self.membership_pages) <= MAX_PAGES)
        require(all(type(digest) is bytes and len(digest) == 32 for digest in self.membership_pages))
        require(len(set(self.membership_pages)) == len(self.membership_pages))
        uint(self.membership_count, 64)
        require(len(self.membership_pages) <= self.membership_count <= len(self.membership_pages) * PAGE_ROWS)
        for value in (self.occupancy, self.occupied, self.conflicts):
            require(type(value) is bytes and len(value) == width * height)
        require(all(v <= 100 or v == 255 for v in self.occupancy))
        require(all(v <= 1 for v in self.occupied) and all(v <= 1 for v in self.conflicts))
        require(type(self.diagnostics) is tuple and len(self.diagnostics) <= 128)
        for diagnostic in self.diagnostics:
            require(type(diagnostic) is tuple and len(diagnostic) == 2)
            require(all(type(item) is str and len(item) <= 64 for item in diagnostic))
        from .graph import GRAPH_BYTES, Node
        require(type(self.nodes) is tuple and len(self.nodes) <= 256)
        require(len({n[0] for n in self.nodes}) == len(self.nodes))
        for node in self.nodes:
            Node(*node)
        require(type(self.graph) is bytes and len(self.graph) <= GRAPH_BYTES)
        if self.graph:
            validate_graph(self.graph)
        require(type(self.source_facts) is tuple)
        if self.source_facts:
            from rrv2.storage.source_authority import SourceFact
            require(len(self.source_facts) == len(self.sources))
            for saved, raw in zip(self.sources, self.source_facts):
                require(type(raw) is tuple and len(raw) == 8)
                fact = SourceFact(*raw)
                require((fact.name, fact.capture) == saved[:2] and saved[2] <= fact.through)
        encode(asdict(self), STATE_BYTES, 32768)

    @property
    def digest(self):
        value = asdict(self)
        if not self.source_facts:
            value.pop("source_facts")
        if not self.nodes and not self.graph:
            value.pop("nodes")
            value.pop("graph")
        return hashlib.sha256(encode(value, STATE_BYTES, 32768)).digest()

    @property
    def graph_source(self):
        return hashlib.sha256(encode((self.selection, self.sources, self.nodes))).digest()

    @property
    def robots(self):
        return tuple(sorted({format(t[0], "012x") for t in self.transforms}))


def validate_source_prefix(prefix):
    require(type(prefix) is tuple and len(prefix) <= 16)
    for source in prefix:
        require(type(source) is tuple and len(source) == 6)
        identifier(source[0])
        require(type(source[1]) is str and len(source[1]) == 32)
        for number in (source[2], source[4], source[5]):
            uint(number, 64)
        require(source[3] in ("open", "complete", "incomplete"))
    require(len({source[0] for source in prefix}) == len(prefix))


def validate_graph(raw):
    from rrv2.storage.codec import decode
    from .graph import GRAPH_BYTES, covariance, pose, read_snapshot
    evidence = decode(raw, GRAPH_BYTES, 32768)
    require(type(evidence) is dict)
    try:
        snapshot = read_snapshot(evidence["snapshot"])
        require(type(evidence["plan"]) is bytes and len(evidence["plan"]) == 32)
        validate_source_prefix(evidence["source_prefix"])
        result = evidence["result"]
        require(type(result) is dict and result["status"] == "ok")
        require(type(result["digest"]) is bytes and len(result["digest"]) == 32
                and result["digest"] == snapshot.digest)
        require(type(result["poses"]) is tuple and len(result["poses"]) == len(snapshot.nodes))
        pending = {node.key for node in snapshot.nodes}
        for row in result["poses"]:
            require(type(row) is tuple and len(row) == 3)
            key, frame, value = row
            identifier(key)
            require(key in pending)
            pending.remove(key)
            identifier(frame)
            pose(value)
        marginals = result.get("marginals", ())
        require(type(marginals) is tuple)
        if marginals:
            pending = {node.key for node in snapshot.nodes}
            require(len(marginals) == len(pending))
            for key, matrix in marginals:
                require(key in pending)
                pending.remove(key)
                covariance(matrix)
    except (KeyError, TypeError, IndexError) as error:
        raise ValueError("invalid shared graph record") from error


def read_plan(raw):
    from rrv2.storage.codec import decode
    from .graph import GRAPH_BYTES, read_snapshot
    from .registration import Pair, Policy
    require(type(raw) is bytes and len(raw) <= GRAPH_BYTES)
    value = decode(raw, GRAPH_BYTES, 32768)
    require(type(value["version"]) is int and value["version"] == 1)
    snapshot = read_snapshot(value["snapshot"])
    pairs = tuple(Pair(**{**v, "policy": Policy(**v["policy"])}) for v in value["pairs"])
    require(len(pairs) <= 16 and len(pairs) + len(snapshot.constraints) <= 512)
    require(len({p.key for p in pairs} | {e.key for e in snapshot.constraints})
            == len(pairs) + len(snapshot.constraints))
    keys = {n.key for n in snapshot.nodes}
    for pair in pairs:
        require(pair.a in keys and pair.b in keys)
    require(all(sum(p.a == key or p.b == key for p in pairs) <= 4 for key in keys))
    prefix = value["source_prefix"]
    validate_source_prefix(prefix)
    return snapshot, pairs, prefix


def graph_plan(snapshot, pairs=(), *, source_prefix=()):
    from .graph import GRAPH_BYTES
    raw = encode(dict(version=1, snapshot=asdict(snapshot), source_prefix=source_prefix,
                      pairs=tuple(asdict(p) for p in pairs)), GRAPH_BYTES, 32768)
    read_plan(raw)
    return raw
