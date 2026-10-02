"""Actual native safety/authority code with synthetic observations; no hardware proof."""
from pathlib import Path
import shutil
import subprocess
import pytest

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope='module')
def safety_binary(tmp_path_factory):
    binary = tmp_path_factory.mktemp('local-safety') / 'safety'
    command = [shutil.which('clang++') or shutil.which('g++'), '-std=c++11', '-O1',
               '-Wall', '-Wextra', '-Werror', '-fsanitize=address,undefined',
               '-fno-omit-frame-pointer', '-I', str(ROOT/'include')]
    command += [str(ROOT/path) for path in [
        'host/tests/control/safety_harness.cpp', 'src/control/local_safety.cpp',
        'src/control/arbiter.cpp', 'src/estimation/local_grid.cpp']]
    result = subprocess.run(command + ['-o', str(binary)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return binary


@pytest.mark.parametrize('scenario', ['local-authority', 'positive', 'stale', 'future',
    'generation', 'revision', 'gap', 'cliff', 'unknown', 'obstacle', 'reverse'])
def test_actual_safety_and_authority(safety_binary, scenario):
    result = subprocess.run([str(safety_binary), scenario], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
