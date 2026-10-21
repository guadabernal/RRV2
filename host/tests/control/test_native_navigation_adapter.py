"""Synthetic policy through actual native owners; no physical readiness claim."""
from pathlib import Path
import subprocess
import pytest
from test_native_capture import build_composed


@pytest.fixture(scope='module', params=['bno085', 'wt901'])
def native_navigation(request, tmp_path_factory):
    harness = Path(__file__).with_name('native_navigation_adapter_harness.cpp').read_text()
    return build_composed(request.param, 2, tmp_path_factory, lifecycle=True,
                          navigation=True, harness_source=harness)


@pytest.mark.parametrize('scenario', ['anchor', 'missing_policy', 'guard', 'duplicate_time', 'delayed', 'selected',
    'grant_status', 'grant_release', 'grant_mismatch', 'path_deadline', 'path_complete', 'path_outage', 'front_coverage', 'coverage', 'obstacle',
    'takeover', 'sensor_change', 'reset', 'local_deadline', 'local_conflict', 'local_outage', 'local_reconnect',
    'moving_complete', 'path_reconnect', 'config_replace', 'motor_lock', 'motor_recovery'])
def test_native_navigation_binding(native_navigation, scenario):
    binary, configuration, _ = native_navigation
    if scenario == 'missing_policy':
        configuration = configuration.with_name('missing-navigation.json')
    elif scenario in {'path_deadline', 'path_complete', 'path_outage', 'coverage', 'obstacle',
                      'takeover', 'sensor_change', 'reset', 'moving_complete', 'path_reconnect', 'config_replace'}:
        configuration = configuration.with_name('synthetic-radial.json')
    command = [str(binary), str(configuration), scenario]
    if scenario == 'config_replace':
        command.append(str(configuration.with_name('synthetic-radial-replacement.json')))
    result = subprocess.run(command,
                            capture_output=True, text=True, timeout=15)
    (binary.parent/(scenario+'.stdout')).write_text(result.stdout)
    (binary.parent/(scenario+'.stderr')).write_text(result.stderr)
    assert result.returncode == 0, result.stderr
