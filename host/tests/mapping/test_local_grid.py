"""Pure native kernel with ASan/UBSan and unchanged Python math oracles.

No firmware service activation, hardware or physical-calibration evidence.
"""
import hashlib
import json
import math
from pathlib import Path
import random
import shutil
import subprocess
import struct
from types import SimpleNamespace

import pytest

from rrv2.config.schema import canonical_bytes
from rrv2.config.snapshot import ConfigSnapshot
from rrv2.estimation.odometry import Odometry
from rrv2.mapping.geometry import Geometry, SensorGeometry, geometry_from_snapshot
from rrv2.protocol.types import Revision
import fleet_protocol

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope='module')
def kernel(tmp_path_factory):
    compiler = shutil.which('clang++')
    assert compiler, 'clang++ is required for native sanitizer tests'
    binary = tmp_path_factory.mktemp('local-grid') / 'grid'
    subprocess.run([compiler, '-std=c++11', '-Wall', '-Wextra', '-Werror',
                    '-fsanitize=address,undefined', '-fno-omit-frame-pointer', '-g',
                    '-I', str(ROOT / 'include'), str(ROOT / 'src/estimation/local_grid.cpp'),
                    str(Path(__file__).with_name('grid_harness.cpp')), '-o', str(binary)],
                   check=True, capture_output=True, text=True)
    return binary


def run(kernel, case, text=''):
    return subprocess.run([str(kernel), case], input=text, text=True, capture_output=True,
                          check=True, timeout=10).stdout


@pytest.mark.parametrize('case', ['unknown', 'rays', 'roll', 'clipped', 'aging',
                                 'batch_atomic', 'fences', 'memory', 'config_reset', 'maximum', 'exhaustion',
                                 'odom_gap', 'odom_jump', 'odom_half', 'odom_history',
                                 'odom_wrap', 'odom_invalid', 'project_atomic', 'decode_bounds', 'metadata'])
def test_native_sanitized_boundaries(kernel, case):
    run(kernel, case)


@pytest.mark.parametrize('seed', range(8))
def test_native_encoder_replay_matches_actual_host_odometry(kernel, seed):
    rng = random.Random(seed)
    profile = SimpleNamespace(imu_heading=False, encoder_sign_left=1, encoder_sign_right=1,
                              wheel_diameter_left_m=1/math.pi, wheel_diameter_right_m=1/math.pi,
                              counts_per_rev_left=1000, counts_per_rev_right=1000,
                              track_width_m=.1, wheel_speed_at_full_pwm_mps=10)
    oracle = Odometry(profile)
    l = r = 0
    data, expected = [], []
    for i in range(1, 61):
        l += rng.randint(-10, 10)
        r += rng.randint(-10, 10)
        oracle.update(l, r, i*20)
        data.append(f'{i} {i*20000} {l} {r}')
        expected.append((oracle.pose.x_m, oracle.pose.y_m, oracle.pose.heading_rad))
    actual = [tuple(map(float, row.split())) for row in run(kernel, 'odom', '\n'.join(data)).splitlines()]
    assert len(actual) == len(expected)
    for got, want in zip(actual, expected):
        assert got == pytest.approx(want, abs=2e-13)


@pytest.mark.parametrize('rows', [4, 8])
@pytest.mark.parametrize('axis', ['row', 'column'])
@pytest.mark.parametrize('sign', [-1, 1])
@pytest.mark.parametrize('layout', ['plus-bno085', 'cam'])
def test_native_projection_replays_actual_calibrated_host_geometry(kernel, rows, axis, sign, layout):
    doc = json.loads((ROOT / f'host/tests/fixtures/config/{layout}.resolved.json').read_text())
    for sensor in doc['calibration']['sensors']:
        if sensor['kind'] == 'tof':
            sensor['tof'].update(rows=rows, columns=rows, horizontal_axis=axis,
                                 horizontal_sign=sign, vertical_sign=-sign, exclude_bottom_rows=1)
    raw = canonical_bytes(doc)
    snapshot = ConfigSnapshot(int(doc['identity']['robot_key'], 16),
                              Revision(1, doc['calibration']['revision'], hashlib.sha256(raw).digest()),
                              raw, doc, 'active')
    geometry = geometry_from_snapshot(snapshot)
    for sensor in geometry.sensors:
        distances = [600+(i%4)*100 for i in range(rows*rows)]
        statuses = [5 if i%3 == 0 else 9 if i%3 == 1 else 0 for i in range(rows*rows)]
        frame = dict(sensor=sensor.slot, dist=distances, status=statuses)
        expected = geometry.project(frame)
        values = [rows, sensor.exclude_bottom_rows, int(axis == 'row'), sign, -sign,
                  *sensor.origin, *(x for row in sensor.rotation for x in row),
                  sensor.horizontal_fov_rad, sensor.vertical_fov_rad, sensor.min_range_m,
                  sensor.max_range_m, sensor.range_scale, sensor.range_offset_m,
                  *(x for pair in zip(distances, statuses) for x in pair)]
        result = run(kernel, 'project', ' '.join(map(str, values))).splitlines()
        assert int(result[0]) == len(expected)
        for row, ray in zip(result[1:], expected):
            assert list(map(float, row.split())) == pytest.approx(
                [*ray.origin[:2], *ray.hit[:2], ray.weight*10], abs=2e-13)


def test_memory_accounting_includes_owner_and_both_backings(kernel):
    owner, odometry, total = map(int, run(kernel, 'maximum').split())
    print(f'grid owner={owner}, odometry history owner={odometry}, max grid+two buffers={total} bytes')
    assert total == owner + 2*256*256
    assert owner < 1024 and odometry < 2048


def ranging_body(rows=8, targets=4, tag=b'calibrated-test'):
    zones = rows*rows
    header = struct.pack('<BBIIbBBBBBBBBBBB', 1, 1, 2**32-1, 23, -128,
                         zones, targets, 0, 255, 1, 4, 1, 0, 10, 10, len(tag))
    zone_bytes = b''.join(struct.pack('<IIB', 2**32-1-z, 0x10203040+z, z % (targets+1))
                          for z in range(zones))
    target_bytes = b''.join(struct.pack('<IHhBB', 0xfedcba98-z*targets-t, 65535-z,
                                       (700+z*5 if t == 0 else -32768 if t == 1 else 32767),
                                       (5 if z % 3 == 0 else 9 if z % 3 == 1 else 0) if t == 0 else 5,
                                       (z+t)%256)
                            for z in range(zones) for t in range(targets))
    return header + tag + zone_bytes + target_bytes


def decoded(kernel, body, slot=0, rows=8, mode='decode'):
    return run(kernel, mode, f'{slot} {rows}\n'+body.hex(' ')).splitlines()


@pytest.mark.parametrize('rows', [4, 8])
@pytest.mark.parametrize('targets', [1, 2, 3, 4])
@pytest.mark.parametrize('slot', [0, 1, 2])
def test_full_native_body_matches_actual_host_decoder(kernel, rows, targets, slot):
    body = ranging_body(rows, targets, b'\xc2\xb5-case')
    expected = fleet_protocol.unpack_tof(bytes([slot])+body)
    result = decoded(kernel, body, slot, rows)
    header = list(map(int, result[0].split()))
    fields = ['seq', 'esp_millis', 'silicon_temp', 'resolution', 'targets_per_zone', 'led_state',
              'led_duty', 'led_transition', 'sharpener', 'target_order', 'ranging_mode',
              'integration_ms', 'ranging_freq']
    assert header == [slot, *(expected[k] for k in fields), len(expected['tag'].encode())]
    assert bytes.fromhex(result[1]).decode() == expected['tag']
    for z, line in enumerate(result[2:]):
        assert list(map(int, line.split())) == [expected[k][z] for k in ('amb', 'spads', 'ntgt')] + [
            expected[k][z][t] for t in range(targets) for k in ('sig', 'sigma', 'dist', 'status', 'refl')]
    sensor = SensorGeometry('A', slot, (0, 0, 0), ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
                            rows, 'column', 1, 1, .8, .4, 0, 4, 1, 0, 0)
    rays = Geometry(None, (sensor,)).project(expected)  # pure oracle, no config/readiness claim
    projected = decoded(kernel, body, slot, rows, 'decoded_project')
    assert int(projected[0]) == len(rays)
    for line, ray in zip(projected[1:], rays):
        assert list(map(float, line.split())) == pytest.approx([*ray.origin[:2], *ray.hit[:2], ray.weight*10], abs=2e-13)


@pytest.mark.parametrize('change', [lambda b: b[:21], lambda b: b[:-1], lambda b: b+b'\0',
                                  lambda b: b'\2'+b[1:], lambda b: b[:1]+b'\2'+b[2:],
                                  lambda b: b[:11]+b'\x20'+b[12:], lambda b: b[:12]+b'\0'+b[13:],
                                  lambda b: b[:12]+b'\5'+b[13:], lambda b: b[:21]+b'\x21'+b[22:]])
def test_malformed_native_body_rejected_like_host_unchanged(kernel, change):
    body = change(ranging_body())
    with pytest.raises(fleet_protocol.WireError):
        fleet_protocol.unpack_tof(b'\0'+body)
    assert decoded(kernel, body) == ['invalid']


def test_native_slot_shape_and_opaque_tag_semantics(kernel):
    body = ranging_body(tag=b'\xff\x00'+b'a'*30)
    expected = fleet_protocol.unpack_tof(b'\2'+body)
    assert expected['tag'].startswith('\ufffd\x00')
    assert bytes.fromhex(decoded(kernel, body, 2)[1]) == body[22:54]
    with pytest.raises(fleet_protocol.WireError):
        fleet_protocol.unpack_tof(b'\3'+body)
    assert decoded(kernel, body, 3) == ['invalid']
    assert decoded(kernel, body, rows=4, mode='decoded_project') == ['invalid']
