"""Authenticated peer driving the actual app, network, control, sensors and grid."""
import subprocess
import pytest
from test_native_capture import build_composed


@pytest.fixture(scope='module', params=['bno085', 'wt901'])
def native(request, tmp_path_factory):
    return build_composed(request.param, 2, tmp_path_factory, lifecycle=True)


@pytest.mark.parametrize('scenario', [
    'complete', 'epoch_exhausted', 'state_exhausted', 'time_held', 'local', 'configuration', 'cleanup', 'partial', 'queue_full',
    'pending_tof', 'pending_imu', 'failure', 'duplicate', 'conflict', 'eviction', 'reconnect', 'repeated_identity',
    'bad_token', 'malformed', 'aliased_status', 'configuration_pending', 'reserved',
])
def test_authenticated_lifecycle(native, scenario):
    result = subprocess.run([str(native[0]), str(native[1]), scenario,
                             str(native[1].with_name('replacement.json'))],
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
