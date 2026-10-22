from dataclasses import asdict, dataclass
import hashlib
import json

from rrv2.protocol.types import Code, Error, Pose2, Stamp
from rrv2.storage.codec import encode
from rrv2.navigation.evidence import revision_public
from .maps import decimal


@dataclass(frozen=True, slots=True)
class NavigationContext:
    source: bytes
    revision: object
    workspace: str
    selection: bytes
    map_revision: int
    map_digest: bytes
    frame: str
    manifest_digest: bytes
    transform_digest: bytes
    certificate_digest: bytes
    evidence_digest: bytes
    stamp: Stamp
    mapped_pose: Pose2
    valid_until_ns: int

    def public(self):
        stamp = self.stamp
        original = dict(identity={k: str(v) for k, v in asdict(stamp.identity).items()},
            stream=stamp.stream, acquisition_id=str(stamp.acquisition_id),
            acquired_us=None if stamp.acquired_us is None else str(stamp.acquired_us),
            serialized_ms=stamp.serialized_ms,
            received_ns=None if stamp.received_ns is None else str(stamp.received_ns),
            utc_ns=None if stamp.utc_ns is None else str(stamp.utc_ns),
            uncertainty_us=stamp.uncertainty_us, revision=revision_public(stamp.revision),
            native_epoch=None if stamp.native_epoch is None else str(stamp.native_epoch))
        pose = asdict(self.mapped_pose)
        return dict(source=json.loads(self.source), revision=revision_public(self.revision),
            workspace=self.workspace, selection=self.selection.hex(), map_revision=str(self.map_revision),
            map_digest=self.map_digest.hex(), frame=self.frame, manifest_digest=self.manifest_digest.hex(),
            transform_digest=self.transform_digest.hex(), certificate_digest=self.certificate_digest.hex(),
            evidence_digest=self.evidence_digest.hex(), stamp=original, mapped_pose=pose,
            valid_until_ns=str(self.valid_until_ns),
            mapped_pose_digest=hashlib.sha256(encode((asdict(stamp), pose))).hexdigest())


@dataclass(frozen=True, slots=True)
class MappedPose:
    context: NavigationContext
    evaluated_ns: int
    acquisition_age_upper_ns: int
    receipt_age_ns: int
    valid_until_ns: int

    def public(self):
        context = self.context.public()
        return dict(pose=context['mapped_pose'], frame=context['frame'], context=context,
            stamp=context['stamp'], identity=context['mapped_pose_digest'],
            evaluated_ns=str(self.evaluated_ns),
            acquisition_age_upper_ns=str(self.acquisition_age_upper_ns),
            receipt_age_ns=str(self.receipt_age_ns), valid_until_ns=str(self.valid_until_ns))


def context_read(value):
    if type(value) is not dict:
        raise ValueError('invalid navigation context')
    fields = {'source', 'revision', 'workspace', 'selection', 'map_revision', 'map_digest',
        'frame', 'manifest_digest', 'transform_digest', 'certificate_digest', 'evidence_digest',
        'stamp', 'mapped_pose', 'mapped_pose_digest', 'valid_until_ns'}
    if set(value) != fields or len(json.dumps(value, allow_nan=False).encode()) > 8192:
        raise ValueError('invalid navigation context')
    decimal(value['map_revision'])
    decimal(value['valid_until_ns'])
    for key in ('selection', 'map_digest', 'manifest_digest', 'transform_digest',
                'certificate_digest', 'evidence_digest', 'mapped_pose_digest'):
        raw = bytes.fromhex(value[key])
        if len(raw) != 32 or raw.hex() != value[key]:
            raise ValueError('invalid navigation context digest')
    return json.loads(json.dumps(value, allow_nan=False))


def operation_id(value):
    if type(value) is not str or len(value) != 32:
        raise ValueError('invalid operation identity')
    raw = bytes.fromhex(value)
    if raw.hex() != value or not any(raw):
        raise ValueError('invalid operation identity')
    return raw


async def dispatch(owner, action, args):
    if owner is None:
        return Error(Code.NOT_READY)
    if action == 'assign':
        if set(args) != {'robots', 'required'} or type(args['robots']) is not list or not 1 <= len(args['robots']) <= 16:
            return Error(Code.INVALID)
        robots = tuple(decimal(value) for value in args['robots'])
        if len(set(robots)) != len(robots) or not all(robots) or type(args['required']) is not list:
            return Error(Code.INVALID)
        return owner.assign(robots, tuple(args['required']))
    robot = decimal(args.get('robot_id'))
    if not robot:
        return Error(Code.INVALID)
    if action == 'navigation_readiness':
        if set(args) != {'robot_id'}:
            return Error(Code.INVALID)
        return owner.readiness(robot)
    ident = operation_id(args.get('operation_id'))
    if action == 'navigate':
        if set(args) not in ({'robot_id', 'operation_id', 'expected_source', 'goal'},
                             {'robot_id', 'operation_id', 'expected_source', 'goal', 'expected_context'}):
            return Error(Code.INVALID)
        if type(args['expected_source']) is not dict or type(args['goal']) is not dict:
            return Error(Code.INVALID)
        context = None if 'expected_context' not in args else context_read(args['expected_context'])
        return owner.begin(robot, ident, args['expected_source'], Pose2(**args['goal']), context)
    if action == 'navigation_status':
        if set(args) != {'robot_id', 'operation_id', 'query_id'}:
            return Error(Code.INVALID)
        query = operation_id(args['query_id'])
        if query == ident:
            return Error(Code.INVALID)
        return await owner.status(robot, ident, query)
    if action == 'navigation_cancel' and set(args) == {'robot_id', 'operation_id'}:
        return await owner.cancel(robot, ident)
    return Error(Code.INVALID)
