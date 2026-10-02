"""Captured, bounded client admission using the actual control owner.

Binding serials are host-local, not protocol authority or transport generations.
The control object's identity fences repeated wire identities without exposing it.
"""
from dataclasses import dataclass
from collections.abc import Mapping
import hashlib
import json
import math

from rrv2.config.snapshot import ConfigSnapshot
from rrv2.protocol.types import Code, Error, Identity, Ok, Revision, freeze_json, uint
from .configuration import MAX_DOCUMENT


@dataclass(frozen=True, slots=True)
class Binding:
    key: str
    identity: Identity
    serial: int


@dataclass(frozen=True, slots=True)
class ClientOperation:
    key: str
    kind: str
    payload: object
    binding: Binding | None = None
    request_id: int = 0

    def __post_init__(self):
        uint(self.request_id, 64)
        if type(self.key) is not str or not 12 <= len(self.key) <= 16 or any(c not in '0123456789abcdef' for c in self.key):
            raise ValueError('invalid robot key')
        if type(self.kind) is not str:
            raise ValueError('invalid operation')
        object.__setattr__(self, 'payload', freeze_json(self.payload))


class ClientCommands:
    def __init__(self, owner):
        self.owner, self.serial, self.bindings = owner, 0, {}

    def retire(self, handle):
        saved = self.bindings.get(handle.key)
        if saved is not None and saved[1] is handle.control:
            self.bindings.pop(handle.key)

    def current(self, binding):
        if type(binding) is not Binding or self.owner.closing:
            return False
        saved = self.bindings.get(binding.key)
        handle = self.owner.sessions.get(binding.key)
        return (saved is not None and saved[0] == binding and handle is not None
                and handle.connected and handle.control is saved[1]
                and handle.protocol_identity == binding.identity)

    async def execute(self, op):
        from .mission import ServiceCommand
        if self.owner.closing:
            return Error(Code.CLOSED)
        if not isinstance(op.payload, Mapping):
            return Error(Code.INVALID)
        if op.kind == 'capture':
            for key, (old, _) in tuple(self.bindings.items()):
                if not self.current(old):
                    self.bindings.pop(key)
            if op.payload or op.binding is not None:
                return Error(Code.INVALID)
            handle = self.owner.sessions.get(op.key)
            if handle is None or not handle.connected:
                return Error(Code.STALE)
            if type(handle.protocol_identity) is not Identity:
                return Error(Code.UNSUPPORTED)
            saved = self.bindings.get(op.key)
            if saved and self.current(saved[0]):
                return Ok(saved[0])
            if op.key not in self.bindings and len(self.bindings) >= 16 or self.serial == 2**64-1:
                return Error(Code.FULL)
            self.serial += 1
            binding = Binding(op.key, handle.protocol_identity, self.serial)
            self.bindings[op.key] = (binding, handle.control)
            return Ok(binding)
        if not self.current(op.binding) or op.key != op.binding.key:
            return Error(Code.STALE)
        p = dict(op.payload)
        if op.kind in ('reset', 'waypoint', 'reserve'):
            return Error(Code.UNSUPPORTED)  # no completed reset/path owner is bound
        if op.kind == 'configure' and p.get('action') == 'begin' and set(p) == {'action', 'canonical', 'hash'}:
            try:
                candidate = validated_candidate(op.binding.identity.robot_id, p['canonical'], p['hash'])
            except (ValueError, KeyError, TypeError, RecursionError, UnicodeError):
                return Error(Code.INVALID)
            handle = self.owner.sessions[op.key]
            result = await self.owner.configure(op.key, handle.session_id, op.request_id, candidate)
        else:
            if op.kind == 'velocity':
                if set(p) != {'owner_id', 'epoch', 'v_mps', 'w_radps', 'lease_ms'}:
                    return Error(Code.INVALID)
                snapshot = self.owner.sessions[op.key].config_snapshot
                if snapshot is None or snapshot.readiness != 'active':
                    return Error(Code.NOT_READY)
                v, w = p.pop('v_mps'), p.pop('w_radps')
                policy = snapshot.resolved['policy']['motion']
                if (type(v) not in (int, float) or type(w) not in (int, float)
                        or not math.isfinite(v) or not math.isfinite(w)
                        or abs(v) > policy['max_speed_mps'] or abs(w) > policy['max_yaw_rate_radps']):
                    return Error(Code.INVALID)
                drive = snapshot.resolved['calibration']['drive']
                # Canonical wheel order is chassis left/right; signs are applied
                # by firmware. Never use legacy profile swap/default geometry.
                if drive['swap_sides']:
                    return Error(Code.UNSUPPORTED)
                left = v-w*drive['track_width_m']/2
                right = v+w*drive['track_width_m']/2
                p['left'] = round(left*drive['left']['counts_per_rev']/(math.pi*drive['left']['diameter_m']))
                p['right'] = round(right*drive['right']['counts_per_rev']/(math.pi*drive['right']['diameter_m']))
            kind = 'drive' if op.kind == 'velocity' else op.kind
            try:
                command = ServiceCommand(op.key, kind, op.request_id, p)
            except (ValueError, TypeError):
                return Error(Code.INVALID)
            result = await self.owner.service_command(command)
        return result if self.current(op.binding) else Error(Code.STALE)


def validated_candidate(robot_id, canonical_hex, digest_hex):
    if type(canonical_hex) is not str or len(canonical_hex)>MAX_DOCUMENT*2 or type(digest_hex) is not str or len(digest_hex)!=64:
        raise ValueError('invalid candidate')
    raw=bytes.fromhex(canonical_hex)
    if not raw or len(raw)>MAX_DOCUMENT:
        raise ValueError('invalid candidate size')
    digest=bytes.fromhex(digest_hex)
    if hashlib.sha256(raw).digest()!=digest:
        raise ValueError('candidate hash mismatch')
    document=json.loads(raw)
    candidate=ConfigSnapshot(robot_id,Revision(0,document['calibration']['revision'],digest),raw,document,'validated')
    # Enforce existing host admission evidence/node budget before retaining a ticket.
    from .configuration import ConfigTransactions
    ConfigTransactions._charge(candidate)
    return candidate
