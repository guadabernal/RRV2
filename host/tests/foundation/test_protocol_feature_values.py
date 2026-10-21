"""Bounded dormant values, with paired native validation (no network/hardware)."""
from dataclasses import FrozenInstanceError, replace
from fractions import Fraction
from pathlib import Path
import math
import random
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT/'host'))

from rrv2.protocol import types as t
from rrv2.protocol import features as f
from rrv2.protocol.contracts import Frame, Offer

ROOT = Path(__file__).resolve().parents[3]
IDENTITY = t.Identity(2**64-1, 2**63+1, 2**32-1)
REVISION = t.Revision(7, 9, b'h' * 32)
META = f.RequestMeta(IDENTITY, 2**32-1)
STAMP = t.Stamp(IDENTITY, 'state', 2**64-1, 2**63+3, 2**32-1, None, None, None, REVISION)


def covariance_estimate(values):
    return f.Estimate(STAMP, 1, t.Pose2(0., 0., 0.), t.Velocity(0., 0.), values, 'ready')


def test_identities_revision_identity_and_unknown_time_fields():
    assert f.Revision is t.Revision
    assert META.identity is IDENTITY and STAMP.revision is REVISION
    assert STAMP.acquisition_id == 2**64-1 and STAMP.acquired_us == 2**63+3
    assert STAMP.received_ns is STAMP.utc_ns is STAMP.uncertainty_us is None
    assert not hasattr(t.LegacyIdentity(1, 2), 'boot_id')
    assert not hasattr(t.BootIdentity(1, 2), 'session_id')
    legacy = replace(STAMP, identity=t.LegacyIdentity(1, 2), acquisition_id=0, acquired_us=None, revision=None)
    assert f.Sample(legacy, 0, 'state', bytes(20)).stamp is legacy
    with pytest.raises(ValueError): f.event_size(f.Sample(legacy, 0, 'state', bytes(20)))
    for changes in ({'acquisition_id': 0}, {'identity': t.BootIdentity(1, 2)}, {'stream': ''}, {'stream': 'é'}, {'stream': 'x'*65}):
        with pytest.raises(ValueError): replace(STAMP, **changes)


@pytest.mark.parametrize('bad', [True, False, -1, 2**64, 1., '1', None])
def test_u64_domains_reject_coercion(bad):
    with pytest.raises(ValueError): t.Identity(bad, 1, 1)
    with pytest.raises(ValueError): f.SampleStamp(bad, 0, REVISION)
    with pytest.raises(ValueError): f.RequestMeta(IDENTITY, bad)


@pytest.mark.parametrize('factory', [lambda: t.Identity(0, 1, 1), lambda: t.Identity(1, 0, 1),
    lambda: t.Identity(1, 1, 0), lambda: t.Identity(1, 1, 2**32), lambda: t.LegacyIdentity(0, 1),
    lambda: t.BootIdentity(0, 1), lambda: t.Revision(True, 0, bytes(32)),
    lambda: t.Revision(0, 0, bytearray(32)), lambda: t.Revision(0, 0, bytes(31)),
    lambda: t.Submit(1, 0, 0, None), lambda: t.Submit(True, -1, 0, None),
    lambda: t.Submit(False, 0, 0, 'full'), lambda: t.Pose2(math.inf, 0, 0),
    lambda: t.Velocity(0, math.nan), lambda: t.Pose2(True, 0, 0), lambda: t.Pose2(10**1000, 0, 0)])
def test_invalid_common_values(factory):
    with pytest.raises(ValueError): factory()


def test_config_subtypes_enforce_unused_fields_and_chunks():
    valid = [f.ConfigRequest(META, 'begin', 1, 65536, 1, bytes(32)),
             f.ConfigRequest(META, 'chunk', 2, offset=65535, data=b'x'),
             f.ConfigRequest(META, 'chunk', 3, data=bytes(4051)),
             f.ConfigRequest(META, 'commit', 4, hash=b'h'*32), f.ConfigRequest(META, 'abort', 5)]
    invalid = [(0, {'total_bytes': 0}), (0, {'total_bytes': 65537}), (0, {'schema_version': 2}),
               (0, {'offset': 1}), (0, {'data': b'x'}), (1, {'offset': 65536}), (1, {'data': b''}),
               (1, {'total_bytes': 1}), (1, {'hash': b'h'*32}), (1, {'data': bytes(4052)}),
               (3, {'schema_version': 1}), (3, {'data': b'x'}), (4, {'hash': b'h'*32}),
               (4, {'transaction_id': 0}), (4, {'transaction_id': True}), (4, {'action': 'unknown'})]
    for i, changes in invalid:
        with pytest.raises(ValueError): replace(valid[i], **changes)
    for item in valid:
        assert not hasattr(item, 'token')
        with pytest.raises(FrozenInstanceError): item.transaction_id = 9
    with pytest.raises(ValueError): replace(valid[2], data=bytearray(1))


def test_authority_and_motion_closed_domains():
    acquire = f.AuthorityRequest(META, 'acquire', 1, 0, 1, 65535, bytes(32))
    renew = replace(acquire, action='renew', authority_epoch=2**64-1)
    assert replace(renew, action='release').authority_epoch == 2**64-1
    for changes in ({'owner_id': 0}, {'config_epoch': 0}, {'authority_epoch': 1}, {'lease_ms': 65536}, {'action': 'drive'}):
        with pytest.raises(ValueError): replace(acquire, **changes)
    with pytest.raises(ValueError): replace(renew, authority_epoch=0)
    drive = f.MotionRequest(META, 'drive', 1, 2, 3, 4, bytes(32), -128, 127, 350)
    assert replace(drive, opcode='drive_speed', left=-32768, right=32767)
    for changes in ({'left': -129}, {'right': 128}, {'left': True}, {'demand': True}, {'opcode': 'config'}, {'lease_ms': 65536}):
        with pytest.raises(ValueError): replace(drive, **changes)
    for op in ('welcome', 'stop'):
        assert replace(drive, opcode=op, left=0, right=0, lease_ms=0)
        with pytest.raises(ValueError): replace(drive, opcode=op)
    assert replace(drive, opcode='sensors', left=0, right=0, demand=True)
    with pytest.raises(ValueError): replace(drive, opcode='sensors', left=0, right=0, demand=1)


def test_reservation_detaches_collections_and_rejects_invalid_ids():
    zones = ['a', 'b']
    request = f.WireReservation(META, 'request', 1, 0, 2, 0, 'path', zones)
    zones[0] = 'changed'
    assert request.zones == ('a', 'b') and f.event_size(request) == 81
    assert replace(request, action='grant', grant_id=3, expires_us=2**64-1)
    assert replace(request, action='release', grant_id=3)
    assert replace(request, action='deny', zones=())
    for changes in ({'zones': ['a', 'a']}, {'zones': ['a']*17}, {'zones': [['nested']]}, {'zones': ['é']},
                    {'zones': ['x'*65]}, {'path_id': ''}, {'action': 'deny'}, {'grant_id': 1},
                    {'expires_us': 1}, {'owner_id': 0}, {'coordinator_epoch': 0}, {'action': 'grant'}):
        with pytest.raises(ValueError): replace(request, **changes)
    cyclic = []; cyclic.append(cyclic)
    with pytest.raises(ValueError): replace(request, zones=cyclic)
    with pytest.raises(ValueError): t.freeze_json(cyclic)


@pytest.mark.parametrize('kind,sensor,stream,length', [('state',0,'state',20), ('imu',0,'imu',45),
    ('tof',0,'tof:0',1), ('tof',1,'tof:1',4096), ('tof',2,'tof:2',64)])
def test_sample_labels_and_exact_metadata(kind, sensor, stream, length):
    stamp = replace(STAMP, stream=stream)
    payload = bytes([sensor]) + bytes(length-1) if kind == 'tof' else bytes(length)
    sample = f.Sample(stamp, sensor, kind, payload)
    assert sample.stamp is stamp and sample.stamp.acquired_us == 2**63+3
    assert sample.stamp.revision is REVISION
    for changes in ({'sensor_id': 3}, {'kind': 'health'}, {'payload': bytes(4097)},
                    {'stamp': replace(stamp, stream='tof')}, {'stamp': replace(stamp, stream='tof:9')}):
        with pytest.raises(ValueError): replace(sample, **changes)
    if kind != 'tof':
        with pytest.raises(ValueError): replace(sample, sensor_id=1)
        with pytest.raises(ValueError): replace(sample, payload=bytes(length-1))
    else:
        with pytest.raises(ValueError): replace(sample, sensor_id=(sensor+1)%3)
        with pytest.raises(ValueError): replace(sample, payload=bytes([(sensor+1)%3])+payload[1:])


def test_three_tof_streams_have_distinct_acquisition_keys():
    samples = [f.Sample(replace(STAMP, stream=f'tof:{i}'), i, 'tof', bytes([i])) for i in range(3)]
    assert len({(s.stamp.identity, s.stamp.stream, s.stamp.acquisition_id) for s in samples}) == 3
    assert {s.stamp.acquisition_id for s in samples} == {2**64-1}
    with pytest.raises(ValueError): f.StateSample(2**31, 0, 0, 0, f.SampleStamp(1, 0, REVISION))
    assert f.StateSample(-2**31, 2**31-1, -100, 100, f.SampleStamp(1, 0, REVISION))


def diagnostic(identity=IDENTITY, metrics=None):
    return f.Event(identity, 1, 0, None, None, 0, 0, 3, None, -2**31,
                   [f.Metric(16, 3)] if metrics is None else metrics)


def test_diagnostics_pre_session_and_unsigned_authority_bits():
    boot = diagnostic(t.BootIdentity(1, 2), [])
    assert boot.received_ns is None and boot.metrics == ()
    with pytest.raises(ValueError): f.event_size(boot)
    assert f.event_size(diagnostic()) == 73
    grant = replace(diagnostic(), category=5, reason=9,
        metrics=[f.Metric(i, 2**64-1 if i in (11,12,13) else 1) for i in (11,12,13,14,15)] + [f.Metric(16, 3)])
    assert f.event_size(grant) == 123 and grant.metrics[0].value == 2**64-1
    with pytest.raises(ValueError): f.event_size(replace(grant, metrics=grant.metrics[1:]))
    for changes in ({'identity': t.LegacyIdentity(1,2)}, {'event_id': 0}, {'category': 8}, {'reason': 11},
                    {'source': 9}, {'source': 2}, {'metrics': [f.Metric(16,3)]*2},
                    {'metrics': [f.Metric(17,1)]}, {'received_ns': True}, {'sdk_code': 2**31}):
        with pytest.raises(ValueError): replace(diagnostic(), **changes)
    assert replace(diagnostic(), source=7, reset_reason=-1, metrics=[f.Metric(16,7), f.Metric(17,-1)])
    for args in ((18,0), (0,0), (1,2**63), (11,-1), (11,True)):
        with pytest.raises(ValueError): f.Metric(*args)


def test_reply_limits_include_envelope_prefixes_and_publish_atomically():
    reply = f.CommandResult(META, 255)
    assert f.FeatureReplyBuffer([reply]*8).used_bytes == 8*39
    with pytest.raises(ValueError): f.FeatureReplyBuffer([reply]*9)
    state = f.Sample(STAMP, 0, 'state', bytes(20))
    config = f.ConfigResult(META, 1, 0, REVISION, REVISION.active_hash)
    assert f.FeatureReplyBuffer([reply, state, config]).used_bytes == 39+110+116
    for changes in ({'transaction_id': 0}, {'result': 9}, {'revision': t.Revision(0,0,bytes(32))}, {'requested_hash': bytes(32)}, {'revision': t.Revision(1,0,bytes(32)), 'requested_hash': bytes(32)}):
        with pytest.raises(ValueError): replace(config, **changes)
    large = f.Sample(replace(STAMP, stream='tof:0'), 0, 'tof', bytes(4006))
    published = f.FeatureReplyBuffer([large])
    assert published.count == 1 and published.used_bytes == 4096
    original = published
    for events in ([replace(large, payload=bytes(4007))], [large, reply], [object()], [replace(large, payload=bytes(4041))]):
        with pytest.raises(ValueError): published = f.FeatureReplyBuffer(events)
        assert published is original
    with pytest.raises(ValueError): f.FeatureReplyBuffer([replace(state, stamp=replace(STAMP, acquired_us=None))])


def test_actions_dispositions_defaults_bounds_and_sensitive_repr():
    packet = Frame(5, 1, 1, 1, 0, b'synthetic-credential')
    assert 'synthetic-credential' not in repr(f.Action('send', packet))
    assert f.Disposition().mode == 'legacy' and f.Disposition().dispatch_legacy
    actions = [f.Action(k) for k in ('stop', 'defer_start', 'resume_start', 'close')]
    disposition = f.Disposition('negotiating', actions, False)
    actions.clear()
    assert len(disposition.actions) == 4
    assert f.Action('set_version', Frame(8,1,1,1,0,Offer(2,2,0).encode(),2,2)).encoded_bytes == 54
    for action in (lambda: f.Action('unknown'), lambda: f.Action('send'),
                   lambda: f.Action('stop',packet), lambda: f.Action('deliver', event=object()),
                   lambda: f.Action('set_version', Frame(8,1,1,1,0,Offer(1,2,0).encode(),2,2)),
                   lambda: f.Action('set_version', Frame(1,1,1,1,0,Offer(2,2,0).encode()))):
        with pytest.raises(ValueError): action()
    for n, expected in ((4070,True),(4071,False)):
        action=f.Action('send',replace(packet,payload=bytes(n)))
        if expected: assert f.Disposition(actions=[action]).actions[0].encoded_bytes == 4096
        else:
            with pytest.raises(ValueError): f.Disposition(actions=[action])
    v2 = replace(packet, version=2, boot_id=2, payload=bytes(4062))
    assert f.Disposition(actions=[f.Action('send',v2)]).actions[0].encoded_bytes == 4096
    with pytest.raises(ValueError): f.Disposition(actions=[f.Action('send',replace(v2,payload=bytes(4063)))])
    with pytest.raises(ValueError): f.Disposition(actions=[f.Action('stop')]*9)
    with pytest.raises(ValueError): f.Disposition(mode='surprise')
    with pytest.raises(ValueError): f.Disposition(dispatch_legacy=1)
    hooks=f.FeatureHooks()
    assert hooks.control(None) == hooks.navigation(None) == hooks.received(None) == hooks.capture_state() == t.Error(t.Code.UNSUPPORTED)
    assert hooks.read_revision() is hooks.sample_stamp(3,0,1) is None
    with pytest.raises(FrozenInstanceError): hooks.control = None
    with pytest.raises(ValueError): f.FeatureHooks(control=None)


COVARIANCES = [
    (True, [1.,0.,0.,0.,1.,0.,0.,0.,1.]),
    (True, [0.]*9), (True, [1.,1.,0.,1.,1.,0.,0.,0.,0.]),
    (False, [1.,2.,0.,2.,1.,0.,0.,0.,1.]),
    (False, [1.,.9,.9,.9,1.,-.9,.9,-.9,1.]),
    (False, [1e308,1e100,0.,1e100,1e-300,0.,0.,0.,1.]),
    (True, [1e308,0.,0.,0.,1e-300,0.,0.,0.,1.]),
    (False, [1e308,1e-300,0.,0.,1e-300,0.,0.,0.,1.]),
    (False, [1e308,0.,0.,0.,-1e-300,0.,0.,0.,1.]),
    (False, [0.,1e-300,0.,1e-300,1e308,0.,0.,0.,1.]),
    (False, [1.,1.,0.,1.,1.,1e-300,0.,1e-300,1.]),
    (True, [1.,1.,1e-300,1.,1.,1e-300,1e-300,1e-300,1.]),
    (True, [1.,-1.,1e-300,-1.,1.,-1e-300,1e-300,-1e-300,1.]),
    (False, [1.,1.,1e-300,1.,1.,2e-300,1e-300,2e-300,1.]),
    (False, [1e308,1e308,5e-324,1e308,1e308,0.,5e-324,0.,1e308]),
    (True, [1e308,1e308,5e-324,1e308,1e308,5e-324,5e-324,5e-324,1e308]),
]


@pytest.fixture(scope='module')
def native(tmp_path_factory):
    compiler=shutil.which('clang++') or shutil.which('g++')
    assert compiler, 'native compiler required'
    binary=tmp_path_factory.mktemp('feature-values')/'values'
    result=subprocess.run([compiler,'-std=c++11','-Wall','-Wextra','-Werror','-pedantic',
        '-I',str(ROOT/'include'),str(Path(__file__).with_name('protocol_feature_values.cpp')),'-o',str(binary)],
        text=True,capture_output=True)
    assert result.returncode == 0, result.stderr
    return binary


def test_native_fixed_values_publication_and_no_allocation(native):
    subprocess.run([str(native)],check=True)


@pytest.mark.parametrize('expected,values', COVARIANCES)
def test_python_native_covariance_boundaries(native, expected, values):
    if expected: assert covariance_estimate(values).covariance == tuple(values)
    else:
        with pytest.raises(ValueError): covariance_estimate(values)
    output=subprocess.check_output([str(native),'covariance',*(x.hex() for x in values)],text=True).strip()
    assert output == str(int(expected))


def test_covariance_rejects_nonfinite_wrong_shape_and_detaches():
    values=[1.,0.,0.,0.,1.,0.,0.,0.,1.]
    estimate=covariance_estimate(values)
    values[0]=math.nan
    assert estimate.covariance[0] == 1
    for bad in (values, [1.]*8, [1.]*10, [True]*9, [math.inf]*9):
        with pytest.raises(ValueError): covariance_estimate(bad)


def test_psd_matches_exact_principal_minors_on_wide_finite_samples(native):
    rng=random.Random(20260930)
    for _ in range(80):
        a,b,c,d,e,h=[math.ldexp(rng.uniform(-1,1),rng.randint(-1000,1000)) for _ in range(6)]
        values=[abs(a),d,e,d,abs(b),h,e,h,abs(c)]
        a,d,e,_,b,h,_,_,c=map(Fraction,values)
        exact=a*b>=d*d and a*c>=e*e and b*c>=h*h and a*b*c+2*d*e*h-a*h*h-b*e*e-c*d*d>=0
        assert f.positive_semidefinite(values) == exact
        native_result=subprocess.check_output([str(native),'covariance',*(x.hex() for x in values)],text=True).strip()
        assert native_result == str(int(exact))


@pytest.mark.parametrize('header', ['fleet_wire.h', 'navigation_wire.h', 'contracts.h', 'features.h'])
def test_native_arduino_macro_is_preserved_across_header_include(header):
    compiler = shutil.which('clang++') or shutil.which('g++')
    source = '\n'.join(('#define DISABLED 73', f'#include "protocol/{header}"',
                       '#if !defined(DISABLED) || DISABLED != 73', '#error macro was not preserved', '#endif',
                       '#undef DISABLED', 'static_assert(fleet::DISABLED == 4, "legacy wire result changed");'))
    result = subprocess.run([compiler, '-std=c++11', '-Wall', '-Wextra', '-Werror',
                             '-I', str(ROOT/'include'), '-x', 'c++', '-fsyntax-only', '-'],
                            input=source, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr


def test_shared_error_text_budget_is_utf8_bytes():
    assert t.Error(t.Code.FAILED, '¢€𐍈').detail == '¢€𐍈'
    assert len(t.Error(t.Code.FAILED, 'é'*128).detail.encode('utf8')) == 256
    for value in ('é'*129, 'x'*257, '\ud800', b'raw'):
        with pytest.raises(ValueError): t.Error(t.Code.FAILED, value)
