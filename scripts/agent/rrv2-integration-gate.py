#!/usr/bin/env python3
"""Integrator's exact post-rebase regression gate; never uploads hardware."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

ENVS = ('rrv2', 'rrv2_wt901', 'rrv2_cam', 'rrv2_cam_nocam', 'rrv2_ota',
        'rrv2_wt901_ota', 'rrv2_cam_ota', 'rrv2_cam_nocam_ota',
        'bringup', 'conntest', 'tofinit', 'camtest')
LOG_ROOT = Path(tempfile.gettempdir()) / 'rrv2-integration'


def ensure(condition, message):
    if not condition:
        raise AssertionError(message)


def git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args], text=True).strip()


def commands(task):
    return [('pytest', ['host/.venv/bin/python', '-m', 'pytest', '-q', '-p',
                       'no:cacheprovider', '--disable-warnings', 'host/tests'])] + [
        (env, ['pio', 'run', '-e', env]) for env in ENVS] + [
        ('ownership', ['scripts/agent/check-ownership.sh', task])]


def run_gate(root, task, log_root=LOG_ROOT, runner=None):
    runner = runner or subprocess.run
    root = Path(root).resolve()
    ensure(root.name == 'RRV2-' + task, 'Wrong task worktree')
    ensure(git(root, 'branch', '--show-current') == 'task/' + task, 'Wrong task branch')
    ensure(not git(root, 'status', '--porcelain'), 'Task worktree must be clean')
    for private in ('include/robot_local.h', 'configs/fleet.local.json'):
        ensure(not (root / private).exists(), 'Private file present; refuse gate')
    head, base = git(root, 'rev-parse', 'HEAD'), git(root, 'rev-parse', 'main')
    ensure(git(root, 'merge-base', 'main', 'HEAD') == base, 'Rebase on current main first')
    out = Path(log_root) / task / head
    out.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    env['RRV2_OTA_PASSWORD'] = 'rrv2-build-check-only'
    env['PLATFORMIO_BUILD_FLAGS'] = '-DRRV2_WIFI_SSID=\\"rrv2-build-check\\" -DRRV2_FLEET_TOKEN=\\"00000000000000000000000000000000\\" -DRRV2_OTA_PASSWORD=\\"rrv2-build-check-only\\"'
    report = {'task': task, 'head': head, 'main': base, 'stable': False, 'results': []}
    for name, command in commands(task):
        print('START', task, name, flush=True)
        started = time.monotonic()
        with (out / (name + '.log')).open('w') as log:
            result = runner(command, cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT)
        row = {'check': name, 'command': command, 'exit': result.returncode,
               'seconds': round(time.monotonic() - started, 2)}
        report['results'].append(row)
        (out / 'results.json').write_text(json.dumps(report, indent=2) + '\n')
        print(json.dumps(row), flush=True)
        print('\n'.join((out / (name + '.log')).read_text(errors='replace').splitlines()[-8:]), flush=True)
    report['stable'] = (head == git(root, 'rev-parse', 'HEAD') and
                        base == git(root, 'rev-parse', 'main') and
                        not git(root, 'status', '--porcelain'))
    (out / 'results.json').write_text(json.dumps(report, indent=2) + '\n')
    print('LOGS', out, flush=True)
    return 0 if report['stable'] and all(row['exit'] == 0 for row in report['results']) else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('worktree', type=Path)
    parser.add_argument('task')
    args = parser.parse_args()
    raise SystemExit(run_gate(args.worktree, args.task))
