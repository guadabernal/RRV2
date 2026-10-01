"""Real resolver, loader/migration and existing composition boundary checks."""
from copy import deepcopy
from dataclasses import FrozenInstanceError, asdict
import hashlib
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from rrv2.config.loader import ConfigLoader, _merge, parse_json, profile_for, read_json
from rrv2.config.migration import migrate_profile
from rrv2.config.profiles import Profile, load_profiles
from rrv2.config.runtime import snapshot_for
from rrv2.config.schema import ConfigValidationError, canonical_bytes, validate_document
from rrv2.protocol.types import thaw_json

ROOT = Path(__file__).resolve().parents[3]


def layers(variant='cam'):
    return [read_json(ROOT / path) for path in (
        f'configs/hardware/{variant}.example.json', f'configs/robots/examples/{variant}.json',
        f'configs/experiments/examples/{variant}.json')]


@pytest.mark.parametrize('variant', ['cam', 'cam-nocam', 'plus-bno085', 'plus-wt901'])
def test_fixed_resolution_hashes_and_detached_immutable_provenance(variant):
    inputs = layers(variant)
    before = deepcopy(inputs)
    result = ConfigLoader().resolve(*inputs)
    fixed = read_json(ROOT / f'host/tests/fixtures/config/{variant}.resolved.json')
    assert result.snapshot.canonical == canonical_bytes(fixed)
    assert result.snapshot.revision.active_hash == hashlib.sha256(canonical_bytes(fixed)).digest()
    assert inputs == before
    assert result.sources == tuple(canonical_bytes(v) for v in before)
    inputs[1]['identity']['name'] = 'changed'
    assert result.snapshot.resolved['identity']['name'] == before[1]['identity']['name']
    assert json.loads(result.sources[1])['identity'] == before[1]['identity']
    with pytest.raises(FrozenInstanceError):
        result.snapshot.readiness = 'active'
    with pytest.raises(TypeError):
        result.snapshot.resolved['calibration']['drive']['left']['diameter_m'] = 1
    with pytest.raises(TypeError):
        result.calibration_status['hardware'] = 'validated'
    assert result.snapshot.readiness == 'staged'
    assert all(status == 'unvalidated' for status in result.calibration_status.values())
    assert not profile_for(result).calibrated


def test_precedence_atomic_radio_and_whole_arrays():
    h, r, e = layers()
    h['defaults']['radio'].update(address_mode='static', bssid='02:00:00:00:00:01',
        static_ipv4=dict(address='192.0.2.2', gateway='192.0.2.1', netmask='255.255.255.0'))
    r['overrides']['controller'] = {'heading_gain': 3}
    e['overrides']['radio'] = layers()[0]['defaults']['radio']
    result = ConfigLoader().resolve(h, r, e).snapshot.resolved
    assert result['policy']['motion']['max_speed_mps'] == .15
    assert result['policy']['controller']['heading_gain'] == 3
    assert result['policy']['controller']['cruise_speed_mps'] == .1
    assert 'bssid' not in result['policy']['radio'] and 'static_ipv4' not in result['policy']['radio']
    assert _merge({'a': [1, 2], 'b': {'x': 1}}, {'a': [3], 'b': {}}) == {'a': [3], 'b': {'x': 1}}


@pytest.mark.parametrize('override', [
    {'radio': {'channel': 1}}, {'motion': {'max_speed_mps': None}}, {'sensors': []},
    {'motion': {'remote_lease_ms': 50}}, {'controller': {'cruise_speed_mps': .3}},
    {'streams': {'imu_hz': 1}}, {'memory': {'internal_bytes': 999999}},
    {'/policy/motion': {}}, {'motion': {'unknown': 1}},
])
def test_reject_invalid_overrides_and_cross_layer_constraints(override):
    h, r, e = layers()
    e['overrides'] = override
    with pytest.raises(ConfigValidationError):
        ConfigLoader().resolve(h, r, e)


def test_exact_references_required_and_source_revision_conflicts_transactional():
    loader = ConfigLoader()
    original = layers()
    result = loader.resolve(*original)
    for index, key in ((1, 'hardware'), (2, 'hardware'), (2, 'robot')):
        inputs = deepcopy(original)
        inputs[index][key]['revision'] += 1
        with pytest.raises(ConfigValidationError):
            ConfigLoader().resolve(*inputs)
    changed = deepcopy(original)
    changed[1]['identity']['name'] = 'altered'
    with pytest.raises(ConfigValidationError, match='revision content conflict'):
        loader.resolve(*changed)
    changed[1]['revision'] = changed[2]['robot']['revision'] = 2
    changed[2]['revision'] = 2
    newer = loader.resolve(*changed)
    assert newer.snapshot.canonical != result.snapshot.canonical
    assert ConfigLoader().resolve(*original[::-1][::-1]).snapshot.canonical == result.snapshot.canonical


@pytest.mark.parametrize('raw', [b'{"a":1,"a":2}', b'{"a":{"b":1,"b":2}}', b'\xef\xbb\xbf{}',
    b'\xff', b'{"a":NaN}', b'{"a":Infinity}', b'{"a":1e999}', b'{"a":9007199254740992}',
    b'{"a":"\\ud800"}', b'[' * 34 + b'0' + b']' * 34, b' ' * 65537, b'{', b'{"x":0} trailing'])
def test_parser_rejects_unsafe_or_ambiguous_json(raw):
    with pytest.raises(ConfigValidationError):
        parse_json(raw)


def test_parser_unicode_escaped_braces_and_integral_float_hash_stability():
    assert parse_json(' {"name":"☃ [{ \\\"", "v":-0.0} '.encode())['v'] == 0
    h, r, e = layers()
    before = ConfigLoader().resolve(h, r, e)
    h['defaults']['fleet']['capacity'] = 4.0
    assert ConfigLoader().resolve(h, r, e).snapshot.canonical == before.snapshot.canonical


def write_manifest(tmp_path, entries=None):
    for name, doc in zip(('hardware', 'robot', 'experiment'), layers()):
        (tmp_path / f'{name}.json').write_bytes(canonical_bytes(doc))
    entry = {k: f'{k}.json' for k in ('hardware', 'robot', 'experiment')}
    path = tmp_path / 'fleet.json'
    path.write_text(json.dumps({'schema_version': 1, 'kind': 'fleet', 'robots': entries or [entry]}))
    return path


def test_actual_loader_binds_before_owners_and_stays_telemetry_only(tmp_path, monkeypatch):
    from rrv2.runtime.session import Session
    from rrv2.mapping.state import MappingState
    profile = load_profiles(write_manifest(tmp_path))['000000000001']
    cfg = snapshot_for(profile)
    original = MappingState.initialize
    calls = []
    def initialize(owner, calibrated):
        assert owner.config_snapshot is cfg and calibrated is False
        calls.append('map')
        return original(owner, calibrated)
    monkeypatch.setattr(MappingState, 'initialize', initialize)
    session = Session(1, 10, None, profile, 0, 'fake', 'loopback', 1, 100)
    assert session.config_snapshot is session.estimation.config_snapshot is session.mapping.config_snapshot is cfg
    assert calls == ['map'] and session.map is None
    assert cfg.revision.config_epoch == 0
    assert profile.camera_url == '' and profile.tof_left == 1 and profile.tof_center == -1


@pytest.mark.parametrize('manifest', [
    {'schema_version': True, 'kind': 'fleet', 'robots': []},
    {'schema_version': 2, 'kind': 'fleet', 'robots': []},
    {'schema_version': 1, 'kind': 'fleet', 'robots': [], 'extra': 1},
    {'schema_version': 1, 'kind': 'fleet', 'robots': [{}]},
    {'schema_version': 1, 'kind': 'fleet', 'robots': [{}] * 17},
])
def test_manifest_strict_shape(manifest):
    with pytest.raises(ConfigValidationError):
        ConfigLoader().load_profiles(manifest)


def test_duplicate_fleet_identity_rejected(tmp_path):
    entry = {k: f'{k}.json' for k in ('hardware', 'robot', 'experiment')}
    with pytest.raises(ConfigValidationError, match='duplicate normalized'):
        load_profiles(write_manifest(tmp_path, [entry, entry]))


def test_manifest_mismatch_and_claimed_evidence_never_arm():
    h, r, e = layers()
    compiled = deepcopy(h['compiled']); compiled['manifest_revision'] = 'different'
    result = ConfigLoader().resolve(h, r, e, compiled=compiled)
    assert result.snapshot.readiness == 'mismatch'
    assert not profile_for(result).calibrated
    for value in (h['evidence'], r['calibration']['evidence'],
                  *(s['evidence'] for s in r['calibration']['sensors']),
                  *(h['defaults'][k]['evidence'] for k in ('motion', 'memory', 'camera', 'radio'))):
        value['status'] = 'validated'
    result = ConfigLoader().resolve(h, r, e)
    assert all(s == 'validated' for s in result.calibration_status.values())
    assert not profile_for(result).calibrated
    assert 'activation' in result.diagnostics[-1]


def test_missing_calibration_rejected_and_migration_admits_read_only_telemetry():
    from rrv2.runtime.session import Session
    h, r, e = layers('plus-bno085')
    del r['calibration']['sensors']
    with pytest.raises(ConfigValidationError):
        ConfigLoader().resolve(h, r, e)
    legacy = Profile(name='Imported', calibrated=True, camera_url='http://192.0.2.1:81/stream')
    migration = migrate_profile('ABCDEF123456', legacy, h, document_id='imported', revision=1)
    profile = migration.telemetry_profile()
    session = Session(int('abcdef123456', 16), 10, None, profile, 0, 'fake', 'loopback', 1, 100)
    assert session.connected and session.config_snapshot is None and session.map is None
    assert not profile.calibrated and profile.camera_url == legacy.camera_url
    assert len(migration.diagnostics) == 5
    with pytest.raises(ConfigValidationError):
        validate_document(thaw_json(migration.robot_draft), 'robot')


def test_every_legacy_field_explicitly_migrates_without_invented_calibration():
    h, _, _ = layers('plus-bno085')
    p = Profile(name='Migrated', calibrated=True, swap_sides=True, encoder_sign_left=-1,
                tof_left=2, tof_center=-1, tof_right=0, camera_url='http://192.0.2.1:81/stream')
    before = asdict(p)
    result = migrate_profile('ABCDEF123456', p, h, document_id='legacy-robot', revision=3)
    draft = thaw_json(result.robot_draft)
    assert asdict(p) == before and draft['identity'] == {'name': 'Migrated', 'robot_key': 'abcdef123456'}
    assert draft['calibration']['drive']['left']['encoder_sign'] == -1
    assert draft['calibration']['drive']['swap_sides'] is True
    assert draft['calibration']['sensor_roles'] == {'left': 'C', 'right': 'A'}
    assert set(draft['calibration']) == {'drive', 'sensor_roles'}
    assert set(draft['overrides']['controller']) == set(h['defaults']['controller'])
    assert result.camera_url == p.camera_url
    for side in ('left', 'right'):
        assert draft['calibration']['drive'][side]['diameter_m'] == getattr(p, f'wheel_diameter_{side}_m')
    assert draft['overrides']['motion'] == {'min_pwm': p.min_pwm, 'max_pwm': p.max_pwm}
    assert snapshot_for(p) is None  # Migration does not mutate the original legacy mode.


def test_legacy_loader_compatibility_and_normalized_duplicates(tmp_path):
    path = tmp_path / 'legacy.json'
    original = {'name': 'Legacy', 'calibrated': True, 'camera_url': 'http://192.0.2.1:81/stream'}
    path.write_text(json.dumps({'robots': {'ABCDEF123456': original}}))
    profile = load_profiles(path)['abcdef123456']
    assert profile.calibrated and profile.camera_url == original['camera_url'] and snapshot_for(profile) is None
    path.write_text(json.dumps({'robots': {'ABCDEF123456': {}, 'abcdef123456': {}}}))
    with pytest.raises(ValueError, match='duplicate robot ID'):
        load_profiles(path)
    assert load_profiles(None) == {}


def test_wire_slot_mapping_independent_of_inventory_order():
    h, r, e = layers('plus-bno085')
    h['compiled']['sensors'].reverse()
    profile = profile_for(ConfigLoader().resolve(h, r, e))
    assert (profile.tof_left, profile.tof_center, profile.tof_right) == (0, 1, 2)
    migration = migrate_profile('000000000001', Profile(), h, document_id='imported', revision=1)
    assert migration.robot_draft['calibration']['sensor_roles'] == {'left': 'A', 'center': 'B', 'right': 'C'}
    h['compiled']['sensors'][0]['id'] = 'opaque'  # IMU identity does not affect ToF slots.
    r['calibration']['sensors'][-1]['id'] = 'opaque'
    assert profile_for(ConfigLoader().resolve(h, r, e)).tof_left == 0


def test_unknown_sensor_id_cannot_invent_a_wire_slot():
    h, r, e = layers()
    h['compiled']['sensors'][0]['id'] = 'other'
    r['calibration']['sensors'][0]['id'] = 'other'
    r['calibration']['sensor_roles']['right'] = 'other'
    result = ConfigLoader().resolve(h, r, e)
    profile = profile_for(result)
    assert result.snapshot.readiness == 'failed' and profile.tof_right == -1
    assert not profile.calibrated and any('wire slot' in d for d in result.diagnostics)
    migration = migrate_profile('000000000001', Profile(), h, document_id='imported', revision=1)
    assert any('unavailable' in d for d in migration.diagnostics)


def test_failed_load_does_not_pollute_revision_catalog(tmp_path):
    loader = ConfigLoader()
    path = write_manifest(tmp_path)
    manifest = read_json(path)
    manifest['robots'].append(manifest['robots'][0])
    with pytest.raises(ConfigValidationError):
        loader.load_profiles(manifest, base=tmp_path)
    h, r, e = layers()
    r['identity']['name'] = 'new content after failed transaction'
    loader.resolve(h, r, e)  # Failed admission reserved no source revision.


def test_motion_admission_rejects_layered_and_incomplete_migration():
    import time
    from rrv2.control.mission import MissionControl
    from rrv2.runtime.session import Session
    h, r, e = layers()
    profiles = [profile_for(ConfigLoader().resolve(h, r, e)),
                migrate_profile('000000000001', Profile(calibrated=True), h,
                                document_id='imported', revision=1).telemetry_profile()]
    for profile in profiles:
        session = Session(1, 10, None, profile, 3, 'fake', 'loopback', 1, 100)
        session.ready, session.last_state_at = True, time.monotonic()
        with pytest.raises(ValueError, match='calibrate the profile'):
            MissionControl._can_move(None, session)


def test_cam_c_slot_and_evidence_namespace_collisions():
    h, r, e = layers()
    h['compiled']['sensors'][1]['id'] = 'C'
    r['calibration']['sensors'][1]['id'] = 'C'
    r['calibration']['sensor_roles']['left'] = 'C'
    result = ConfigLoader().resolve(h, r, e)
    assert result.snapshot.readiness == 'failed' and not profile_for(result).calibrated
    h, r, e = layers('plus-bno085')
    h['compiled']['sensors'][-1]['id'] = 'hardware'
    r['calibration']['sensors'][-1]['id'] = 'hardware'
    r['calibration']['sensors'][-1]['evidence']['status'] = 'validated'
    result = ConfigLoader().resolve(h, r, e)
    assert result.calibration_status['hardware'] == 'unvalidated'
    assert result.calibration_status['sensor.hardware'] == 'validated'
    assert 'hardware: evidence unvalidated' in result.diagnostics
