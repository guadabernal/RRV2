import argparse
import asyncio
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import stat
import struct
import time

from rrv2.api.framing import unique
from rrv2.mapping.navigation import certificate_requirements
from rrv2.mapping.shared_values import Alignment, Source, Workspace
from rrv2.navigation.evidence import CertificateSource, read_evidence, revision_public
from rrv2.navigation.evidence_io import EvidenceFileOwner, EvidenceRequest, prepare
from rrv2.navigation.planning_values import OriginScope
from rrv2.protocol.types import Code, Error, Ok, require
from rrv2.storage.codec import encode

LIMIT = 65536


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def bounded_read(path):
    with Path(path).open('rb') as stream:
        raw = stream.read(LIMIT + 1)
    require(0 < len(raw) <= LIMIT)
    return raw


def parse(raw):
    require(0 < len(raw) <= LIMIT)
    return json.loads(raw, object_pairs_hook=unique,
        parse_constant=lambda _: (_ for _ in ()).throw(ValueError('nonfinite input')))


@dataclass(frozen=True, slots=True)
class EnrollmentTarget:
    facts: bytes
    applicability: bytes

    @property
    def token(self):
        return hashlib.sha256(self.facts).hexdigest()

    def public(self):
        return dict(token=self.token, **json.loads(self.facts))


def inspect(server):
    if server.closing:
        return Error(Code.CLOSED)
    owner = server.shared_maps
    if owner is None or owner.published is None:
        return Error(Code.NOT_READY, 'missing_map')
    revision = owner.published
    if not owner._revision_current(revision):
        return Error(Code.STALE, 'source_retracted')
    requirements = certificate_requirements(revision)
    if type(requirements) is Error:
        return requirements
    robots = []
    for session in server.sessions.values():
        peer = server.lifecycle.peer(session)
        if peer is None or not peer.current() or not peer.open or peer.origin is None:
            robots.append(dict(robot_id=str(session.robot_id), source=None, reason='missing_origin'))
            continue
        origin = peer.origin
        scope = OriginScope(bytes.fromhex(peer.source.runtime), peer.source.generation,
            origin.host_origin_generation, origin.host_odom_epoch, origin.native.epoch, origin.native.revision)
        frame = f'odom/{session.mapping._source}/{scope.host_odom_epoch}'
        source = CertificateSource('live', frame, identity=peer.source.identity, origin=scope)
        robots.append(dict(robot_id=str(peer.source.identity.robot_id), source=source.public(),
            revision=revision_public(session.config_snapshot.revision), frame=frame))
    required = [dict(source=source.public(), source_frame=frame, target_frame=target,
        pose=dict(x_m=pose[0], y_m=pose[1], yaw_rad=pose[2]), covariance=covariance)
        for source, frame, target, pose, covariance in requirements.value]
    if len(robots) > 16 or len(required) + sum(r['source'] is not None for r in robots) > 64:
        return Error(Code.FULL)
    applicability = dict(workspace=revision.workspace, frame=revision.frame,
        sources=[dict(name=s.name, capture=s.capture, directory=s.directory) for s in owner.workspace.sources],
        transforms=revision.transforms, required=required, robots=sorted(robots, key=lambda r: r['robot_id']))
    timing = server.lifecycle.policy
    timing_value = None if timing is None else dict(
        min_rate=[timing.min_rate.numerator, timing.min_rate.denominator],
        max_rate=[timing.max_rate.numerator, timing.max_rate.denominator],
        **{k: str(getattr(timing, k)) for k in ('horizon_ns', 'quantization_us',
            'capture_uncertainty_us', 'scheduling_margin_ns')})
    facts = dict(workspace=revision.workspace, selection=revision.selection.hex(),
        generation=str(owner.generation), published_revision=str(revision.number),
        digest=revision.digest.hex(), frame=revision.frame,
        source_facts_digest=hashlib.sha256(encode(revision.source_facts)).hexdigest(),
        graph_digest=hashlib.sha256(revision.graph).hexdigest() if revision.graph else None,
        applicability=applicability, timing=timing_value)
    raw = canonical(facts)
    if len(raw) > LIMIT - 1024:
        return Error(Code.FULL)
    return Ok(EnrollmentTarget(raw, canonical(applicability)))


def status(server):
    result = inspect(server)
    if type(result) is Error:
        return result
    policy = server.navigation_runtime.policy
    target = result.value
    reasons = []
    if policy is None:
        reasons.append('missing_policy')
    elif time.monotonic_ns() >= policy.expires_ns:
        reasons.append('expired_policy')
    else:
        validated = validate_policy(policy, target)
        if type(validated) is Error:
            reasons.append(validated.detail or validated.code.value)
    result = dict(target=target.public(), evidence_digest=None if policy is None else policy.digest.hex(),
        expires_ns=None if policy is None else str(policy.expires_ns), missing=reasons)
    return Ok(result) if len(canonical(result)) <= LIMIT - 128 else Error(Code.FULL)


def validate_policy(policy, target):
    facts = json.loads(target.facts)
    rows = facts['applicability']['required']
    certificates = policy.certificates(facts['workspace'], bytes.fromhex(facts['digest']), time.monotonic_ns())
    historical = [c for c in certificates if c.source.kind != 'live']
    if len(historical) != len(rows):
        return Error(Code.NOT_READY, 'missing_map_proof')
    for row in rows:
        matches = [c for c in historical if c.source.public() == row['source']]
        if len(matches) != 1:
            return Error(Code.NOT_READY, 'missing_map_proof')
        c = matches[0]
        if (c.source_frame != row['source_frame'] or c.target_frame != row['target_frame']
                or dict(x_m=c.pose.x_m, y_m=c.pose.y_m, yaw_rad=c.pose.yaw_rad) != row['pose']
                or row['covariance'] is not None and canonical(c.covariance) != canonical(row['covariance'])):
            return Error(Code.STALE, 'transform_replaced')
    live_rows = [r for r in facts['applicability']['robots'] if r['source'] is not None]
    live = [c for c in certificates if c.source.kind == 'live']
    if len(live) != len(live_rows) or len(certificates) != len(policy.maps):
        return Error(Code.NOT_READY, 'missing_live_proof')
    for row in live_rows:
        matches = [c for c in live if c.source.public() == row['source']]
        if len(matches) != 1 or matches[0].target_frame != facts['frame']:
            return Error(Code.NOT_READY, 'missing_live_proof')
        if policy.coverage(int(row['robot_id']), matches[0].source.origin.revision, time.monotonic_ns()) is None:
            return Error(Code.NOT_READY, 'missing_coverage')
    return Ok(None)


def reload(server, path, expected=None, *, prepared=None):
    server.navigation_runtime.policy = None
    server.navigation_runtime.enrollment_target = None
    try:
        policy = read_evidence(path) if prepared is None else prepared
        current = server.lifecycle.policy
        fields = ('min_rate', 'max_rate', 'horizon_ns', 'quantization_us',
                  'capture_uncertainty_us', 'scheduling_margin_ns')
        if current is None or any(getattr(current, k) != getattr(policy.timing, k) for k in fields):
            return Error(Code.CONFLICT, 'timing_policy_changed')
        target = inspect(server)
        if type(target) is Error:
            return target
        if expected is None or expected != target.value.token:
            return Error(Code.STALE, 'target_replaced')
        valid = validate_policy(policy, target.value)
        if type(valid) is Error:
            return valid
        server.navigation_runtime.policy = policy
        server.navigation_runtime.enrollment_target = target.value
        return Ok(dict(evidence_digest=policy.digest.hex(), target=target.value.token))
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        return Error(Code.INVALID)


def reenroll_unchanged(server, path, expected, *, prepared=None):
    previous = server.navigation_runtime.policy
    enrolled = getattr(server.navigation_runtime, 'enrollment_target', None)
    try:
        target = inspect(server)
        if type(target) is Error:
            return target
        if prepared is None:
            facts = json.loads(target.value.facts)
            prepared = prepare(EvidenceRequest(str(path), facts['digest'], expected,
                None if previous is None else previous.expires_ns))
        original = prepared.original
        if previous is None or enrolled is None or previous.digest != original.digest:
            return Error(Code.NOT_READY, 'missing_previous_enrollment')
        if time.monotonic_ns() >= previous.expires_ns:
            return Error(Code.STALE, 'expired_policy')
        target = inspect(server)
        if type(target) is Error:
            return target
        if expected != target.value.token:
            return Error(Code.STALE, 'target_replaced')
        if target.value.applicability != enrolled.applicability:
            return Error(Code.NOT_READY, 'physical_applicability_changed')
        value, policy = prepared.document, prepared.policy
        result = reload(server, None, expected, prepared=policy)
        if type(result) is Error:
            return result
        return Ok(dict(**result.value, evidence=value))
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        server.navigation_runtime.policy = None
        server.navigation_runtime.enrollment_target = None
        return Error(Code.INVALID)


def workspace_read(path):
    value = parse(bounded_read(path))
    require(type(value) is dict)
    value['sources'] = tuple(Source(**{**v, 'watermark': int(v['watermark'])}) for v in value['sources'])
    value['alignments'] = tuple(Alignment(**{**v, 'robot': int(v['robot']), 'pose': tuple(v['pose'])})
                                for v in value['alignments'])
    if 'graph_plan' in value:
        value['graph_plan'] = bytes.fromhex(value['graph_plan'])
    return Workspace(**value)


class LocalControl:
    def __init__(self, server, path):
        self.server, self.path = server, Path(path)
        self.listener = None
        self.tasks = set()
        self.files = EvidenceFileOwner()
        self.generation = 0
        self.closing = False

    async def start(self):
        directory = self.path.parent.stat()
        require(directory.st_uid == os.getuid() and not stat.S_IMODE(directory.st_mode) & 0o077)
        require(not self.path.exists() and not self.path.is_symlink())
        self.listener = await asyncio.start_unix_server(self._accept, path=self.path, limit=LIMIT + 4)
        os.chmod(self.path, 0o600)

    async def _accept(self, reader, writer):
        task = asyncio.current_task()
        if self.closing or len(self.tasks) >= 4:
            writer.close()
            await writer.wait_closed()
            return
        self.tasks.add(task)
        try:
            deadline = asyncio.get_running_loop().time() + 2
            async with asyncio.timeout_at(deadline):
                size = struct.unpack('!I', await reader.readexactly(4))[0]
                require(0 < size <= LIMIT)
                request = parse(await reader.readexactly(size))
                require(type(request) is dict)
                action = request.get('action')
                if action == 'status' and set(request) == {'action'}:
                    result = self.server.navigation_evidence_status()
                elif action in ('reload', 'reenroll_unchanged') and set(request) == {'action', 'path', 'expected'}:
                    require(type(request['path']) is str and len(request['path']) <= 4096)
                    require(type(request['expected']) is str and len(request['expected']) == 64)
                    result = await self._evidence(request, deadline - .25)
                else:
                    result = Error(Code.INVALID)
                reply = dict(ok=result.value) if type(result) is Ok else dict(error=result.code.value, detail=result.detail)
                raw = canonical(reply)
                if len(raw) > LIMIT:
                    raw = canonical(dict(error=Code.FULL.value))
                writer.write(struct.pack('!I', len(raw)) + raw)
                await writer.drain()
        except (ValueError, TypeError, KeyError, OSError, TimeoutError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass
            finally:
                self.tasks.discard(task)

    async def _evidence(self, request, deadline):
        self.generation += 1
        generation = self.generation
        runtime = self.server.navigation_runtime
        previous = runtime.policy
        target = inspect(self.server)
        reenroll = request['action'] == 'reenroll_unchanged'
        if not reenroll:
            runtime.policy = runtime.enrollment_target = None
        digest = None
        if reenroll and type(target) is Ok:
            digest = json.loads(target.value.facts)['digest']
        try:
            prepared = await self.files.read(EvidenceRequest(request['path'], digest,
                request['expected'], None if previous is None else previous.expires_ns), deadline)
            if generation != self.generation or self.server.closing:
                return Error(Code.STALE, 'request_replaced')
            if reenroll:
                if runtime.policy is not previous:
                    return Error(Code.STALE, 'policy_replaced')
                if type(target) is Error:
                    return target
                return reenroll_unchanged(self.server, None, request['expected'], prepared=prepared)
            return reload(self.server, None, request['expected'], prepared=prepared.policy)
        except (ValueError, TypeError, KeyError, OSError, TimeoutError, asyncio.CancelledError) as error:
            if generation == self.generation:
                runtime.policy = runtime.enrollment_target = None
            if isinstance(error, asyncio.CancelledError):
                raise
            return Error(Code.INVALID)

    async def close(self):
        self.closing = True
        if self.listener is not None:
            self.listener.close()
            for task in tuple(self.tasks):
                task.cancel()
            await asyncio.gather(*self.tasks, return_exceptions=True)
            await self.listener.wait_closed()
            self.path.unlink(missing_ok=True)


async def command(path, request):
    async with asyncio.timeout(3):
        reader, writer = await asyncio.open_unix_connection(path, limit=LIMIT + 4)
        try:
            raw = canonical(request)
            require(len(raw) <= LIMIT)
            writer.write(struct.pack('!I', len(raw)) + raw)
            await writer.drain()
            size = struct.unpack('!I', await reader.readexactly(4))[0]
            require(0 < size <= LIMIT)
            return parse(await reader.readexactly(size))
        finally:
            writer.close()
            await writer.wait_closed()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--socket', type=Path, required=True)
    parser.add_argument('action', choices=('status', 'reload', 'reenroll_unchanged'))
    parser.add_argument('--evidence', type=Path)
    parser.add_argument('--expected')
    args = parser.parse_args()
    request = dict(action=args.action)
    if args.action != 'status':
        if args.evidence is None or args.expected is None:
            parser.error('--evidence and --expected are required')
        request.update(path=str(args.evidence.absolute()), expected=args.expected)
    print(json.dumps(asyncio.run(command(args.socket, request)), sort_keys=True))


if __name__ == '__main__':
    main()
