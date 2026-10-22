import asyncio
from dataclasses import dataclass, replace
import json
import pickle
import sys

from .evidence import EvidencePolicy, read_evidence_bytes, read_evidence_file


@dataclass(frozen=True, slots=True)
class EvidenceRequest:
    path: str
    target_digest: str | None = None
    target_token: str | None = None
    previous_expiry: int | None = None


@dataclass(frozen=True, slots=True)
class EvidenceResult:
    original: EvidencePolicy
    policy: EvidencePolicy
    document: dict | None


def prepare(request):
    raw = read_evidence_file(request.path)
    original = read_evidence_bytes(raw)
    if request.target_digest is None:
        return EvidenceResult(original, original, None)
    value = json.loads(raw)
    for row in value['maps']:
        row['revision_digest'] = request.target_digest
    value['enrollment'] = dict(previous_digest=original.digest.hex(), target=request.target_token)
    updated = json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    policy = read_evidence_bytes(updated)
    if request.previous_expiry is not None:
        policy = replace(policy, expires_ns=min(policy.expires_ns, request.previous_expiry))
    return EvidenceResult(original, policy, value)


class EvidenceFileOwner:
    def __init__(self):
        self.processes = set()
        self.spawns = set()

    async def read(self, request, deadline):
        spawn = asyncio.create_task(asyncio.create_subprocess_exec(
            sys.executable, '-B', '-m', 'rrv2.navigation.evidence_io',
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL))
        self.spawns.add(spawn)
        process = None
        try:
            async with asyncio.timeout_at(deadline):
                process = await asyncio.shield(spawn)
                self.processes.add(process)
                raw, _ = await process.communicate(pickle.dumps(request))
            if process.returncode != 0 or not 0 < len(raw) <= 262144:
                raise ValueError('evidence reader failed')
            result = pickle.loads(raw)
            if type(result) is not EvidenceResult:
                raise ValueError('invalid evidence result')
            return result
        finally:
            async def retire():
                try:
                    child = process if process is not None else await spawn
                    if child.returncode is None:
                        child.kill()
                    await child.communicate()
                    self.processes.discard(child)
                finally:
                    self.spawns.discard(spawn)
            cleanup = asyncio.create_task(retire())
            cancelled = None
            while not cleanup.done():
                try:
                    await asyncio.shield(cleanup)
                except asyncio.CancelledError as error:
                    cancelled = error
            cleanup.result()
            if cancelled is not None:
                raise cancelled


def main():
    request = pickle.loads(sys.stdin.buffer.read(16385))
    result = prepare(request)
    raw = pickle.dumps(result)
    if len(raw) > 262144:
        raise ValueError('evidence result too large')
    sys.stdout.buffer.write(raw)


if __name__ == '__main__':
    from rrv2.navigation.evidence_io import main
    main()
