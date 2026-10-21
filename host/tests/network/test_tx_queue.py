"""Actual firmware queue/replay callers with SDK-only fakes and decoded wire bytes."""
import importlib.util
from pathlib import Path
import subprocess
import pytest

HERE = Path(__file__).parent
spec = importlib.util.spec_from_file_location('queue_sdk', HERE/'test_host_heartbeat_native.py')
SDK = importlib.util.module_from_spec(spec)
spec.loader.exec_module(SDK)


@pytest.fixture(scope='module')
def binary(tmp_path_factory):
    # Reuse the SDK/compiler adapter, retaining real production protocol/network.
    SDK.HARNESS = (HERE/'queue_harness.cpp').read_text()
    return SDK.binary.__wrapped__(tmp_path_factory)


@pytest.mark.parametrize('scenario', ['retained-replay', 'retained-batch', 'imu-batch', 'imu-pressure', 'metadata', 'partial', 'pressure', 'state', 'typed-gaps',
    'reconnect', 'replay', 'overflow', 'slow-replay', 'reserved-sequence', 'sustained', 'rejected-replacement', 'control-full', 'valid-reserved', 'diagnostic-bounds'])
def test_actual_queue(binary, scenario):
    result = subprocess.run([str(binary), scenario], capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stdout + result.stderr
