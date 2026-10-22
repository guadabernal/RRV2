from dataclasses import asdict, dataclass
import hashlib
import json
from fractions import Fraction
import os
import stat
import time

from rrv2.api.framing import unique
from rrv2.api.maps import decimal
from rrv2.protocol.types import Identity, Pose2, Revision, finite, identifier, require, uint
from rrv2.storage.codec import encode
from .planning_values import OriginScope, TransformProof, fixed_bytes


@dataclass(frozen=True, slots=True)
class CoveragePolicy:
    revision: Revision
    evidence: bytes
    beam_radius_m: float
    range_margin_m: float
    position_error_m: float
    yaw_error_rad: float
    max_age_ns: int

    def __post_init__(self):
        require(type(self.revision) is Revision)
        require(self.revision.config_epoch > 0 and self.revision.calibration_revision > 0)
        fixed_bytes(self.evidence, 32)
        for number in (self.beam_radius_m, self.range_margin_m, self.position_error_m, self.yaw_error_rad):
            finite(number)
            require(0 <= number <= 1)
        require(self.beam_radius_m > 0)
        require(type(self.max_age_ns) is int and 0 < self.max_age_ns <= 350_000_000)


@dataclass(frozen=True, slots=True)
class CertificateSource:
    kind: str
    key: str
    node_revision: bytes | None = None
    identity: Identity | None = None
    origin: OriginScope | None = None

    def __post_init__(self):
        require(self.kind in ('alignment', 'graph', 'live'))
        identifier(self.key)
        if self.kind == 'live':
            require(type(self.identity) is Identity and type(self.origin) is OriginScope)
            require(self.node_revision is None)
        else:
            require(self.identity is None and self.origin is None)
            if self.kind == 'graph':
                fixed_bytes(self.node_revision, 32)
            else:
                require(self.node_revision is None)

    def public(self):
        result = dict(kind=self.kind, key=self.key)
        if self.kind == 'graph':
            result['node_revision'] = self.node_revision.hex()
        if self.kind == 'live':
            result['identity'] = {k: str(v) for k, v in asdict(self.identity).items()}
            result['origin'] = dict(runtime_instance=self.origin.runtime_instance.hex(),
                **{k: str(getattr(self.origin, k)) for k in ('connection_generation',
                    'host_origin_generation', 'host_odom_epoch', 'native_reset_epoch')},
                revision=revision_public(self.origin.revision))
        return result


def revision_public(revision):
    return dict(config_epoch=revision.config_epoch, calibration_revision=revision.calibration_revision,
                active_hash=revision.active_hash.hex())


def source_read(value):
    require(type(value) is dict)
    kind = value.get('kind')
    fields = {'kind', 'key'} | ({'identity', 'origin'} if kind == 'live' else
                              {'node_revision'} if kind == 'graph' else set())
    require(set(value) == fields)
    if kind == 'live':
        require(type(value['identity']) is dict and set(value['identity']) == {'robot_id', 'boot_id', 'session_id'})
        require(type(value['origin']) is dict and set(value['origin']) == {'runtime_instance',
            'connection_generation', 'host_origin_generation', 'host_odom_epoch', 'native_reset_epoch', 'revision'})
        require(type(value['origin']['revision']) is dict and set(value['origin']['revision']) ==
                {'config_epoch', 'calibration_revision', 'active_hash'})
        identity = Identity(**{k: decimal(v) for k, v in value['identity'].items()})
        origin = dict(value['origin'])
        origin['runtime_instance'] = bytes.fromhex(origin['runtime_instance'])
        origin['revision'] = Revision(**{**origin['revision'],
            'active_hash': bytes.fromhex(origin['revision']['active_hash'])})
        for key in ('connection_generation', 'host_origin_generation', 'host_odom_epoch', 'native_reset_epoch'):
            origin[key] = decimal(origin[key])
        return CertificateSource(kind, value['key'], identity=identity, origin=OriginScope(**origin))
    return CertificateSource(kind, value['key'],
        bytes.fromhex(value['node_revision']) if kind == 'graph' else None)


@dataclass(frozen=True, slots=True)
class MapCertificate:
    workspace: str
    revision_digest: bytes
    source_frame: str
    target_frame: str
    pose: Pose2
    covariance: tuple
    position_error_m: float
    yaw_error_rad: float
    provenance: bytes
    source: CertificateSource

    def __post_init__(self):
        from rrv2.mapping.graph import covariance
        require(type(self.source) is CertificateSource)
        if self.source.kind in ('alignment', 'live'):
            require(self.source.key == self.source_frame)
        for value in (self.workspace, self.source_frame, self.target_frame):
            identifier(value)
        fixed_bytes(self.revision_digest, 32)
        require(type(self.pose) is Pose2)
        covariance(self.covariance)
        for number in (self.position_error_m, self.yaw_error_rad):
            finite(number)
            require(0 <= number <= 5)
        require(type(self.provenance) is bytes and 1 <= len(self.provenance) <= 1024)

    @property
    def digest(self):
        return hashlib.sha256(encode(asdict(self), 8192)).digest()

    def proof(self, generation):
        evidence = encode(dict(covariance=self.covariance, provenance=self.provenance,
                               revision=self.revision_digest, source=asdict(self.source),
                               certificate=self.digest), 4096)
        return TransformProof(self.source_frame, self.target_frame, generation, self.pose,
                              self.position_error_m, self.yaw_error_rad, evidence)


@dataclass(frozen=True, slots=True)
class EvidencePolicy:
    digest: bytes
    expires_ns: int
    robots: tuple
    maps: tuple[MapCertificate, ...]
    timing: object

    def __post_init__(self):
        from rrv2.runtime.timing import TimingPolicy
        fixed_bytes(self.digest, 32)
        uint(self.expires_ns, 64)
        require(type(self.robots) is tuple and 1 <= len(self.robots) <= 16)
        for key, policy in self.robots:
            uint(key, 64)
            require(key > 0 and type(policy) is CoveragePolicy and policy.evidence == self.digest)
        require(len({key for key, _ in self.robots}) == len(self.robots))
        require(type(self.maps) is tuple and len(self.maps) <= 64
                and all(type(c) is MapCertificate for c in self.maps))
        require(len({(c.workspace, c.revision_digest, c.source) for c in self.maps}) == len(self.maps))
        require(type(self.timing) is TimingPolicy)

    def coverage(self, robot, revision, now_ns):
        if now_ns >= self.expires_ns:
            return None
        return next((policy for key, policy in self.robots
                     if key == robot and policy.revision == revision), None)

    def certificates(self, workspace, digest, now_ns):
        if now_ns >= self.expires_ns:
            return ()
        return tuple(value for value in self.maps
                     if value.workspace == workspace and value.revision_digest == digest)


def read_evidence_file(path):
    require(stat.S_ISREG(os.stat(path).st_mode))
    descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    try:
        require(stat.S_ISREG(os.fstat(descriptor).st_mode))
        with os.fdopen(descriptor, 'rb', closefd=False) as stream:
            return stream.read(65537)
    finally:
        os.close(descriptor)


def read_evidence(path, *, now_ns=None, utc_ns=None):
    return read_evidence_bytes(read_evidence_file(path), now_ns=now_ns, utc_ns=utc_ns)


def read_evidence_bytes(raw, *, now_ns=None, utc_ns=None):
    require(0 < len(raw) <= 65536)
    value = json.loads(raw, object_pairs_hook=unique,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError('nonfinite evidence')))
    require(type(value) is dict and set(value) - {'enrollment'} == {'version', 'status', 'reference', 'expires_utc_ns', 'robots', 'maps', 'timing'})
    if 'enrollment' in value:
        require(type(value['enrollment']) is dict and set(value['enrollment']) == {'previous_digest', 'target'})
        for digest in value['enrollment'].values():
            require(type(digest) is str and len(digest) == 64 and bytes.fromhex(digest).hex() == digest)
    require(value['version'] == 2 and type(value['version']) is int and value['status'] == 'validated')
    require(type(value['reference']) is str and 1 <= len(value['reference']) <= 256)
    now_ns = time.monotonic_ns() if now_ns is None else now_ns
    utc_ns = time.time_ns() if utc_ns is None else utc_ns
    uint(now_ns, 64)
    uint(utc_ns, 64)
    remaining = decimal(value['expires_utc_ns']) - utc_ns
    require(0 < remaining <= 31 * 86400 * 1_000_000_000)
    require(type(value['robots']) is list and 1 <= len(value['robots']) <= 16)
    require(type(value['maps']) is list and len(value['maps']) <= 64)
    digest = hashlib.sha256(raw).digest()
    robots, maps = [], []
    for row in value['robots']:
        require(type(row) is dict and set(row) == {'robot_id', 'revision', 'coverage'})
        robot = decimal(row['robot_id'])
        require(robot > 0 and robot not in [key for key, _ in robots])
        require(type(row['revision']) is dict and set(row['revision']) ==
                {'config_epoch', 'calibration_revision', 'active_hash'})
        require(type(row['coverage']) is dict and set(row['coverage']) ==
                {'beam_radius_m', 'range_margin_m', 'position_error_m', 'yaw_error_rad', 'max_age_ns'})
        revision = dict(row['revision'])
        revision['active_hash'] = bytes.fromhex(revision['active_hash'])
        policy = dict(row['coverage'])
        policy['max_age_ns'] = decimal(policy['max_age_ns'])
        robots.append((robot, CoveragePolicy(Revision(**revision), digest, **policy)))
    for row in value['maps']:
        require(type(row) is dict and set(row) == {'workspace', 'revision_digest', 'source_frame',
            'target_frame', 'pose', 'covariance', 'position_error_m', 'yaw_error_rad', 'reference', 'source'})
        data = {key: val for key, val in row.items() if key != 'reference'}
        require(type(row['reference']) is str and 1 <= len(row['reference']) <= 256)
        data['source'] = source_read(data['source'])
        data['revision_digest'] = bytes.fromhex(data['revision_digest'])
        data['pose'] = Pose2(**data['pose'])
        data['covariance'] = tuple(tuple(line) for line in data['covariance'])
        data['provenance'] = encode((value['reference'], row['reference'], digest))
        maps.append(MapCertificate(**data))
    require(len({(c.workspace, c.revision_digest, c.source) for c in maps}) == len(maps))
    from rrv2.runtime.timing import TimingPolicy
    require(type(value['timing']) is dict and set(value['timing']) ==
            {'min_rate', 'max_rate', 'horizon_ns', 'quantization_us',
             'capture_uncertainty_us', 'scheduling_margin_ns'})
    timing = dict(value['timing'])
    for name in ('min_rate', 'max_rate'):
        rate = timing[name]
        require(type(rate) is list and len(rate) == 2 and all(type(n) is int and n > 0 for n in rate))
        timing[name] = Fraction(*rate)
    for name in ('horizon_ns', 'quantization_us', 'capture_uncertainty_us', 'scheduling_margin_ns'):
        timing[name] = decimal(timing[name])
    timing = TimingPolicy(evidence=digest.hex(), **timing)
    return EvidencePolicy(digest, now_ns + remaining, tuple(robots), tuple(maps), timing)
