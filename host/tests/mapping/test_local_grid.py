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
from types import SimpleNamespace

import pytest

from rrv2.config.schema import canonical_bytes
from rrv2.config.snapshot import ConfigSnapshot
from rrv2.estimation.odometry import Odometry
from rrv2.mapping.geometry import geometry_from_snapshot
from rrv2.protocol.types import Revision

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope='module')
def kernel(tmp_path_factory):
    compiler = shutil.which('clang++')
    assert compiler, 'clang++ is required for native sanitizer tests'
    binary = tmp_path_factory.mktemp('local-grid') / 'grid'
    subprocess.run([compiler, '-std=c++17', '-Wall', '-Wextra', '-Werror',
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
                                 'odom_wrap', 'odom_invalid', 'project_atomic'])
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
