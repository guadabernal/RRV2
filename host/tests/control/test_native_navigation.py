"""Tracker state transitions with declared synthetic policy, without motor proof."""
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope='module')
def owner(tmp_path_factory):
    compiler = shutil.which('clang++') or shutil.which('g++')
    if compiler is None:
        pytest.skip('C++ compiler unavailable')
    binary = tmp_path_factory.mktemp('navigation-owner') / 'owner'
    subprocess.run([compiler, '-std=c++11', '-Wall', '-Wextra', '-Werror',
                    '-fsanitize=address,undefined', '-I', str(ROOT / 'include'),
                    str(ROOT / 'src/navigation/owner.cpp'),
                    str(Path(__file__).with_name('native_navigation_harness.cpp')),
                    '-o', str(binary)], check=True, timeout=30)
    return binary


@pytest.mark.parametrize('scenario', [
    'policy', 'discovery', 'local', 'cache', 'anchor', 'grant', 'duplicate',
    'takeover', 'expiry', 'deviation', 'commit_refusal', 'complete', 'status_scope',
    'local_outage', 'local_reconnect', 'local_scope_fences', 'local_uncommitted', 'local_disallowed',
    'wire_rounding',
    'stale_segment_success', 'stale_segment_failure', 'no_commit', 'unacknowledged_stop', 'zero_motion',
    'decision_reordering', 'changed_decision', 'stale_stop', 'rejected_stop',
    'duplicate_stop', 'invalidated_callbacks', 'completion_evidence', 'stop_ack_scope', 'decision_exhaustion',
    'local_callbacks',
    'clock_pending', 'clock_wait', 'stale_after_moving', 'observation_order', 'duplicate_observation',
    'callback_after_observation', 'obsolete_observations', 'observation_exhaustion', 'observation_acceleration',
    'binding_observations', 'boot_pinned', 'ingress_observations',
    'terminal_observations', 'terminal_scope_observations', 'active_scope_observations',
    'terminal_request_observations', 'untrusted_observations', 'terminal_obsolete_observations',
])
def test_owner_transition(owner, scenario):
    result = subprocess.run([str(owner), scenario], capture_output=True, text=True, timeout=5)
    assert (result.returncode, result.stderr) == (0, '')
    if scenario == 'complete':
        owner.with_suffix('.sizes').write_text(result.stdout)
