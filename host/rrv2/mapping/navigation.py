from dataclasses import asdict, dataclass
import hashlib
import math

from rrv2.navigation.coordination import Envelope
from rrv2.navigation.evidence import CertificateSource, CoveragePolicy, MapCertificate
from rrv2.navigation.planning_values import CapturedMap, MapIdentity, TransformProof, proof_digest
from rrv2.protocol.map_query import Query
from rrv2.protocol.types import Code, Error, Ok, Pose2
from rrv2.storage.codec import decode, encode
from .geometry import geometry_from_snapshot


@dataclass(frozen=True, slots=True)
class CurrentCoverage:
    envelope: Envelope
    sources: tuple
    transform: TransformProof
    policy_digest: bytes
    origin: object
    evaluated_ns: int
    estimates: tuple
    valid_until_ns: int


def certificate_requirements(revision):
    if not revision.graph:
        return Ok(tuple((CertificateSource('alignment', frame), frame, target, pose, None)
                        for _, frame, target, pose, _ in revision.transforms))
    from rrv2.mapping.graph import read_snapshot
    graph = decode(revision.graph, 512 * 1024, 32768)
    nodes = {n.key: n for n in read_snapshot(graph['snapshot']).nodes}
    result = graph['result']
    marginals = dict(result.get('marginals', ()))
    if set(marginals) != set(nodes):
        return Error(Code.NOT_READY, 'missing_posterior')
    return Ok(tuple((CertificateSource('graph', key, nodes[key].revision), nodes[key].source_frame,
                     frame, pose, marginals[key]) for key, frame, pose in result['poses']))


def planning_capture(owner, key, policy, now_ns):
    if owner.closed:
        return Error(Code.CLOSED)
    revision = owner.published
    if revision is None or key not in revision.robots or policy is None:
        return Error(Code.NOT_READY)
    if not owner._revision_current(revision):
        return Error(Code.STALE)
    certificates = policy.certificates(owner.workspace.name, revision.digest, now_ns)
    required = certificate_requirements(revision)
    if type(required) is Error:
        return required
    historical = tuple(c for c in certificates if c.source.kind != 'live')
    if len(historical) != len(required.value):
        return Error(Code.NOT_READY)
    for source, frame, target, pose, covariance in required.value:
        matches = [c for c in historical if c.source == source]
        if len(matches) != 1:
            return Error(Code.NOT_READY)
        c = matches[0]
        if (c.source_frame != frame or c.target_frame != target or c.pose != Pose2(*pose)
                or covariance is not None and c.covariance != covariance):
            return Error(Code.STALE)
    x, y, width, height, resolution = revision.region
    if width > 256 or height > 256:
        return Error(Code.FULL)
    proofs = tuple(c.proof(revision.number) for c in certificates)
    try:
        details = encode(tuple(asdict(p) for p in proofs), 4096)
        position = max(p.position_error_m + math.hypot(p.pose.x_m, p.pose.y_m) * p.yaw_error_rad for p in proofs)
        yaw = max(p.yaw_error_rad for p in proofs)
        aggregate = TransformProof('capture/' + owner.workspace.name, revision.frame, revision.number,
                                  Pose2(0., 0., 0.), position, yaw, details)
        manifest = asdict(revision)
        for name in ('occupancy', 'occupied', 'conflicts'):
            manifest[name] = hashlib.sha256(manifest[name]).digest()
        manifest = encode(manifest, 262144, 16384)
        identity = MapIdentity(revision.workspace, revision.number, revision.selection,
                               hashlib.sha256(manifest).digest(), proof_digest((aggregate,)))
        captured = CapturedMap(identity, Query(revision.frame, revision.number, x, y,
            width, height, resolution), revision.occupancy, revision.conflicts, manifest, (aggregate,))
        if owner.published is not revision or not owner._revision_current(revision):
            return Error(Code.STALE)
        return Ok(captured)
    except (ValueError, TypeError, OverflowError):
        return Error(Code.FULL)


def _point(pose, point):
    c, s = math.cos(pose.yaw_rad), math.sin(pose.yaw_rad)
    return (pose.x_m + c * point[0] - s * point[1],
            pose.y_m + s * point[0] + c * point[1])


def _inside(point, start, end, radius, axial_margin):
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = dx * dx + dy * dy
    if not length:
        return False
    fraction = ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy) / length
    inset = axial_margin / math.sqrt(length)
    if not inset <= fraction <= 1 - inset:
        return False
    return math.hypot(point[0] - start[0] - fraction * dx,
                      point[1] - start[1] - fraction * dy) <= radius


def _ready_pose(history, stamp):
    pose = history.at(stamp)
    if pose is None:
        return None
    values = tuple(history.values)
    for estimate in values:
        if estimate.stamp.acquired_us == stamp.acquired_us:
            return pose if estimate.status == 'ready' else None
    for left, right in zip(values, values[1:]):
        if left.stamp.acquired_us < stamp.acquired_us < right.stamp.acquired_us:
            return pose if left.status == right.status == 'ready' else None
    return None


def current_coverage(owner, envelope, certificate, policy, timing, origin, now_ns):
    import fleet_protocol as wire
    if type(envelope) is not Envelope or type(certificate) is not MapCertificate or type(policy) is not CoveragePolicy:
        return Error(Code.NOT_READY)
    if (not hasattr(owner, '_binding') or owner._binding is None or owner._retired
            or not owner._current() or owner._runtime_alignment_lost):
        return Error(Code.STALE)
    config = owner.config_snapshot
    if (config is None or config.readiness != 'active' or config.revision != policy.revision
            or config.resolved['calibration']['evidence']['status'] != 'validated'
            or certificate.source_frame != f'odom/{owner._source}/{origin.host_odom_epoch}'
            or certificate.source.kind != 'live' or certificate.source.identity != timing.source.identity
            or certificate.source.origin != origin
            or certificate.target_frame != envelope.space.frame
            or owner._runtime_history.generation != (timing.source.identity, policy.revision, origin.host_odom_epoch)
            or owner._binding != (timing.source.identity, timing.source.generation)):
        return Error(Code.NOT_READY)
    requested = tuple(i for i, selected in enumerate(envelope.cells) if selected)
    if not requested:
        return Error(Code.NOT_READY)
    if len(requested) > 256:
        return Error(Code.FULL)
    before = owner._fence
    geometry = geometry_from_snapshot(config)
    free = []
    deadlines = {}
    for sample in tuple(owner._runtime_latest.values()):
        stamp = sample.stamp
        if sample.kind != 'tof' or stamp.native_epoch != origin.native_reset_epoch:
            continue
        age = timing.acquisition_age_ns(stamp, now_ns)
        if type(age) is Error or age.value > policy.max_age_ns:
            continue
        deadlines[stamp] = now_ns + policy.max_age_ns - age.value
        pose = _ready_pose(owner._runtime_history, stamp)
        if pose is None:
            continue
        for ray in geometry.project(wire.unpack_tof(sample.payload)):
            start, end = _point(pose, ray.origin), _point(pose, ray.hit)
            length = math.dist(start, end)
            margin = policy.range_margin_m
            if length <= margin:
                continue
            fraction = (length - margin) / length
            end = (start[0] + fraction * (end[0] - start[0]),
                   start[1] + fraction * (end[1] - start[1]))
            lever = max(math.hypot(*start), math.hypot(*end))
            start, end = _point(certificate.pose, start), _point(certificate.pose, end)
            base_lever = max(math.hypot(*ray.origin[:2]), math.hypot(*ray.hit[:2]))
            inset = (policy.position_error_m + certificate.position_error_m
                     + base_lever * policy.yaw_error_rad + lever * certificate.yaw_error_rad
                     + envelope.space.resolution_m / math.sqrt(2))
            radius = policy.beam_radius_m - inset
            if radius > 0:
                free.append((start, end, radius, inset, stamp))
    sources = []
    for index in requested:
        row, column = divmod(index, envelope.space.width)
        point = (envelope.space.x0_m + (column + .5) * envelope.space.resolution_m,
                 envelope.space.y0_m + (row + .5) * envelope.space.resolution_m)
        covering = next((stamp for start, end, radius, inset, stamp in free
                         if _inside(point, start, end, radius, inset)), None)
        if covering is None:
            return Error(Code.NOT_READY)
        sources.append((index, covering))
    if owner._fence != before or not owner._current():
        return Error(Code.STALE)
    return Ok(CurrentCoverage(envelope, tuple(sources), certificate.proof(origin.host_origin_generation),
                              policy.evidence, origin, now_ns, tuple(owner._runtime_history.values),
                              min(deadlines[stamp] for _, stamp in sources)))
