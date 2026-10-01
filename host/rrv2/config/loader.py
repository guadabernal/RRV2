"""Strict source loading, policy resolution and read-only legacy projection.

A fleet manifest is a loader index (not a fifth configuration document kind):
{schema_version: 1, kind: 'fleet', robots: [{hardware, robot, experiment}]}.
Paths are relative to that manifest. Every experiment is explicit, even a no-op.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from types import MappingProxyType

from rrv2.protocol.types import Revision, freeze_json, thaw_json
from .profiles import Profile
from .schema import ConfigValidationError, MAX_DOCUMENT_BYTES, canonical_bytes, validate_document
from .snapshot import ConfigSnapshot

TOF_SLOTS = {"A": 0, "B": 1, "C": 2}


def _require(ok, message):
    if not ok:
        raise ConfigValidationError(message)


def parse_json(raw: bytes):
    """Bound bytes and lexical nesting before parsing; never expose input values."""
    _require(type(raw) is bytes and len(raw) <= MAX_DOCUMENT_BYTES, '$: input byte limit')
    try:
        text = raw.decode('utf-8')
    except UnicodeError:
        raise ConfigValidationError('$: UTF-8 required') from None
    _require(not text.startswith('\ufeff'), '$: BOM forbidden')
    depth, quoted, escaped = 0, False, False
    for char in text:
        if quoted:
            if escaped:
                escaped = False
            elif char == '\\':
                escaped = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char in '[{':
            depth += 1
            _require(depth <= 33, '$: maximum nesting exceeded')
        elif char in ']}':
            depth -= 1

    def pairs(items):
        result = {}
        for key, value in items:
            _require(key not in result, '$: duplicate object key')
            result[key] = value
        return result

    def constant(_):
        raise ConfigValidationError('$: nonstandard number')

    try:
        value = json.loads(text, object_pairs_hook=pairs, parse_constant=constant)
    except (json.JSONDecodeError, RecursionError, ValueError) as exc:
        if isinstance(exc, ConfigValidationError):
            raise
        raise ConfigValidationError('$: invalid JSON') from None
    canonical_bytes(value)
    return value


def read_json(path: Path):
    with Path(path).open('rb') as source:
        raw = source.read(MAX_DOCUMENT_BYTES + 1)
    return parse_json(raw)


def _merge(base, override):
    result = deepcopy(base)
    for key, value in override.items():
        if key not in ('radio', 'evidence') and type(value) is dict and type(result.get(key)) is dict:
            result[key] = _merge(result[key], value)
        else:
            result[key] = deepcopy(value)
    return result


@dataclass(frozen=True)
class Resolution:
    """Validated candidate and exact canonical source documents for audit.

    Evidence statuses describe declarations only, never verified physical safety.
    A disk candidate has no activation epoch and cannot authorize motion.
    """
    snapshot: ConfigSnapshot
    sources: tuple[bytes, bytes, bytes]
    calibration_status: object
    diagnostics: tuple[str, ...]

    def __post_init__(self):
        object.__setattr__(self, 'calibration_status', MappingProxyType(dict(self.calibration_status)))


class ConfigLoader:
    """An explicit catalog lifetime enforces immutable named source revisions.

    Keep this instance across reloads to detect reused revisions. There is no
    process-global cache shared across otherwise independent fleet runtimes.
    """
    def __init__(self):
        self._sources = {}

    def resolve(self, hardware, robot, experiment, *, compiled=None):
        inputs = tuple(json.loads(canonical_bytes(doc)) for doc in (hardware, robot, experiment))
        hardware, robot, experiment = inputs
        pending = {}
        for kind, doc in zip(('hardware', 'robot', 'experiment'), inputs):
            validate_document(doc, kind)
            key = (kind, doc['id'], doc['revision'])
            raw = canonical_bytes(doc)
            _require(key not in self._sources or self._sources[key] == raw, '$.sources: revision content conflict')
            pending[key] = raw
        ref = lambda doc: {'id': doc['id'], 'revision': doc['revision']}
        _require(robot['hardware'] == ref(hardware) and experiment['hardware'] == ref(hardware)
                 and experiment['robot'] == ref(robot), '$.sources: exact references required')
        policy = _merge(_merge(hardware['defaults'], robot['overrides']), experiment['overrides'])
        document = dict(schema_version=1, kind='resolved', identity=robot['identity'],
                        sources=dict(hardware=ref(hardware), robot=ref(robot), experiment=ref(experiment)),
                        hardware_evidence=hardware['evidence'], compiled=hardware['compiled'],
                        calibration=robot['calibration'], policy=policy)
        validate_document(document, 'resolved')
        mismatch = compiled is not None and canonical_bytes(compiled) != canonical_bytes(document['compiled'])
        statuses = {'hardware': hardware['evidence']['status'], 'calibration': robot['calibration']['evidence']['status']}
        statuses.update({f"sensor.{s['id']}": s['evidence']['status'] for s in robot['calibration']['sensors']})
        statuses.update({f'policy.{k}': policy[k]['evidence']['status'] for k in ('motion', 'memory', 'camera', 'radio')})
        diagnostics = tuple(f'{key}: evidence unvalidated' for key, status in statuses.items() if status != 'validated')
        expected_slots = {'A', 'B'} if hardware['compiled']['variant'].startswith('rrv2_cam') else set(TOF_SLOTS)
        unsupported = {s['id'] for s in document['compiled']['sensors'] if s['kind'] == 'tof'} != expected_slots
        if unsupported:
            diagnostics += ('calibration.sensor_roles: unsupported legacy wire slot identity',)
        if mismatch:
            diagnostics += ('compiled: manifest mismatch',)
        diagnostics += ('activation: authenticated device activation and physical evidence required',)
        raw = canonical_bytes(document)
        snapshot = ConfigSnapshot(int(robot['identity']['robot_key'], 16),
                                  Revision(0, robot['calibration']['revision'], hashlib.sha256(raw).digest()),
                                  raw, freeze_json(document), 'mismatch' if mismatch else 'failed' if unsupported else 'staged')
        result = Resolution(snapshot, tuple(pending.values()), statuses, diagnostics)
        self._sources.update(pending)  # Publish catalog only after complete validation.
        return result

    def load_profiles(self, manifest, *, base=Path('.')):
        _require(type(manifest) is dict and set(manifest) == {'schema_version', 'kind', 'robots'}
                 and type(manifest['schema_version']) is int and manifest['schema_version'] == 1
                 and manifest['kind'] == 'fleet' and type(manifest['robots']) is list,
                 '$: invalid fleet manifest')
        _require(len(manifest['robots']) <= 16, '$.robots: fleet limit exceeded')
        profiles, candidate = {}, ConfigLoader()
        candidate._sources = self._sources.copy()
        for entry in manifest['robots']:
            _require(type(entry) is dict and set(entry) == {'hardware', 'robot', 'experiment'}
                     and all(type(v) is str and v and not Path(v).is_absolute() and '\0' not in v for v in entry.values()), '$.robots: three source paths required')
            resolution = candidate.resolve(*(read_json(base / entry[k]) for k in ('hardware', 'robot', 'experiment')))
            key = resolution.snapshot.resolved['identity']['robot_key']
            _require(key not in profiles, '$.robots: duplicate normalized robot identity')
            profiles[key] = profile_for(resolution)
        self._sources = candidate._sources
        return profiles


def profile_for(resolution: Resolution):
    """Project explicit geometry into legacy readers without granting motion."""
    doc = thaw_json(resolution.snapshot.resolved)
    drive, policy = doc['calibration']['drive'], doc['policy']
    fields = dict(name=doc['identity']['name'], calibrated=False, **policy['controller'])
    for side in ('left', 'right'):
        fields[f'wheel_diameter_{side}_m'] = drive[side]['diameter_m']
        for key in ('counts_per_rev', 'encoder_sign', 'motor_sign'):
            fields[f'{key}_{side}'] = drive[side][key]
    for key in ('track_width_m', 'swap_sides', 'wheel_speed_at_full_pwm_mps', 'imu_yaw_sign'):
        fields[key] = drive[key]
    for key in ('min_pwm', 'max_pwm'):
        fields[key] = policy['motion'][key]
    for role in ('left', 'center', 'right'):
        sensor = doc['calibration']['sensor_roles'].get(role)
        fields[f'tof_{role}'] = TOF_SLOTS.get(sensor, -1)
    profile = Profile(**fields)
    profile._resolution = resolution
    return profile
