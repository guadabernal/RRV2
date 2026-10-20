from contextlib import contextmanager
from dataclasses import asdict, replace
import errno
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import time

import pytest

from rrv2.simulation import process_metrics as metrics


def test_inventory_validation_and_bounded_consumption():
    sampler = metrics.ProcessSampler()
    for pid in (True, 0, -1, 2**31, 1.5, '1'):
        with pytest.raises(ValueError):
            metrics.OwnedProcess(pid, 'worker')
    for role in ('', 'x' * 65, 'worker argv', 'é'):
        with pytest.raises(ValueError):
            metrics.OwnedProcess(1, role)
    owned = metrics.OwnedProcess(1, 'worker')
    with pytest.raises(ValueError):
        sampler.collect([owned, owned])
    consumed = []

    def inventory():
        while True:
            consumed.append(1)
            yield owned

    with pytest.raises(ValueError):
        sampler.collect(inventory())
    assert len(consumed) == metrics.MAX_PROCESSES + 1
    for stamp in (True, -1, 1.5):
        with pytest.raises(ValueError):
            sampler.collect([], deadline_ns=stamp)


def test_delta_guards_and_inventory_discard(monkeypatch):
    sampler = metrics.ProcessSampler()
    values = metrics.ProcessCounters(123, 2**60 + 10, 20, 4096, 125, 3, 0)
    monkeypatch.setattr(sampler, '_read', lambda pid: values)
    ticks = iter(range(0, 100000, 100))
    monkeypatch.setattr(metrics.time, 'monotonic_ns', lambda: next(ticks))
    owned = metrics.OwnedProcess(17, 'mapper')
    first = sampler.collect([owned]).readings[0]
    assert first.delta_error == 'first_sample' and first.cpu_fraction is None
    values = replace(values, user_ticks=2**60 + 40)
    second = sampler.collect([owned]).readings[0]
    assert second.cpu_delta_ticks == 30 and second.wall_delta_ns == 400
    assert second.cpu_fraction == pytest.approx(3.125)
    assert second.counters.cpu_ticks == 2**60 + 60
    assert asdict(second)['counters']['user_ticks'] == 2**60 + 40
    values = replace(values, start_ticks=124)
    reused = sampler.collect([owned]).readings[0]
    assert reused.delta_error == 'incarnation_changed' and reused.cpu_fraction is None
    values = replace(values, user_ticks=2**60 + 1)
    regressed = sampler.collect([owned]).readings[0]
    assert regressed.delta_error == 'counter_regression' and regressed.cpu_delta_ticks is None
    values = replace(values, timebase_numer=1)
    assert sampler.collect([owned]).readings[0].delta_error == 'timebase_changed'
    sampler.collect([])
    assert sampler.collect([owned]).readings[0].delta_error == 'first_sample'
    sampler.reset()
    assert sampler.collect([owned]).readings[0].delta_error == 'first_sample'
    sampler.collect([metrics.OwnedProcess(18, 'replacement')])
    assert sampler.collect([owned]).readings[0].delta_error == 'first_sample'
    def missing(pid):
        raise OSError(errno.ESRCH, 'absent')

    monkeypatch.setattr(sampler, '_read', missing)
    assert sampler.collect([owned]).readings[0].error == 'absent'
    monkeypatch.setattr(sampler, '_read', lambda pid: values)
    assert sampler.collect([owned]).readings[0].delta_error == 'first_sample'
    monkeypatch.setattr(metrics.time, 'monotonic_ns', lambda: 100)
    assert sampler.collect([owned]).readings[0].delta_error == 'invalid_interval'


def test_missing_unavailable_exited_and_deadline(monkeypatch):
    monkeypatch.setattr(metrics.sys, 'platform', 'unsupported')
    sampler = metrics.ProcessSampler()
    owned = metrics.OwnedProcess(17, 'recorder')
    missing = sampler.collect([owned]).readings[0]
    assert missing.error == 'unavailable' and missing.counters is None
    assert missing.cpu_fraction is None

    def absent(pid):
        raise OSError(errno.ESRCH, 'absent')

    monkeypatch.setattr(sampler, '_read', absent)
    missing = sampler.collect([owned]).readings[0]
    assert missing.error == 'absent' and missing.error_number == errno.ESRCH

    def denied(pid):
        raise OSError(errno.EPERM, 'denied')

    monkeypatch.setattr(sampler, '_read', denied)
    assert sampler.collect([owned]).readings[0].error == 'read_failed'
    values = metrics.ProcessCounters(123, 10, 20, 4096, 125, 3, 200)
    monkeypatch.setattr(sampler, '_read', lambda pid: values)
    exited = sampler.collect([owned]).readings[0]
    assert exited.error == 'exited' and exited.counters.rss_bytes is None
    assert exited.cpu_fraction is None
    expired = sampler.collect([owned], deadline_ns=0).readings[0]
    assert expired.error == 'deadline' and expired.counters is None
    calls = iter((100, 110, 130, 140))
    monkeypatch.setattr(metrics.time, 'monotonic_ns', lambda: next(calls))
    monkeypatch.setattr(sampler, '_read', lambda pid: replace(values, exit_ticks=0))
    batch = sampler.collect([owned], expected_ns=90, deadline_ns=120)
    assert batch.lateness_ns == 10 and batch.collection_ns == 40
    assert batch.readings[0].error == 'deadline'


CHILD = r'''
import json, mmap, sys, time
deadline = time.monotonic() + 6
allocation = None
print(json.dumps({'phase': 'ready'}), flush=True)
for command in sys.stdin:
    if time.monotonic() >= deadline:
        raise SystemExit(2)
    command = command.strip()
    started = time.process_time_ns()
    if command == 'allocate':
        allocation = mmap.mmap(-1, 32 * 1024 * 1024)
        for offset in range(0, len(allocation), 4096):
            allocation[offset] = 73
    elif command == 'free':
        allocation.close()
        allocation = None
    elif command == 'sleep':
        time.sleep(.2)
    elif command == 'work':
        target = time.process_time_ns() + 80000000
        result = 1
        while time.process_time_ns() < target and time.monotonic() < deadline:
            result = (result * 17 + 3) % 1000000007
        assert time.process_time_ns() >= target
    elif command == 'exit':
        break
    else:
        raise ValueError(command)
    print(json.dumps({'phase': command, 'cpu_ns': time.process_time_ns() - started}), flush=True)
'''


@contextmanager
def child_process():
    deadline = time.monotonic() + 8
    child = subprocess.Popen([sys.executable, '-u', '-c', CHILD],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True)

    def receive():
        assert select.select([child.stdout], [], [], max(0, deadline - time.monotonic() - 1))[0]
        line = child.stdout.readline()
        assert line, 'child ended before receipt'
        return json.loads(line)

    def command(value):
        child.stdin.write(value + '\n')
        child.stdin.flush()
        return receive()

    try:
        assert receive()['phase'] == 'ready'
        yield child, command, deadline
    finally:
        if child.poll() is None:
            child.terminate()
        try:
            child.wait(timeout=max(.01, deadline - time.monotonic() - .2))
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=max(.01, deadline - time.monotonic()))
        child.stdin.close()
        child.stdout.close()
        child.stderr.close()
        assert child.poll() is not None
        assert time.monotonic() < deadline, 'owned child cleanup exceeded absolute deadline'


def retain_receipt(name, data):
    print(json.dumps(data, sort_keys=True))
    destination = os.environ.get('RRV2_METRICS_RECEIPTS')
    if destination:
        path = Path(destination)
        path.mkdir(parents=True, exist_ok=True)
        (path / (name + '.json')).write_text(json.dumps(data, sort_keys=True) + '\n')


@pytest.mark.skipif(sys.platform != 'darwin', reason='public macOS libproc measurements')
def test_owned_child_current_rss_sleep_and_exit():
    sampler = metrics.ProcessSampler()
    samples = []
    with child_process() as (child, command, deadline):
        owned = metrics.OwnedProcess(child.pid, 'owned-memory-sleep')

        def sample():
            batch = sampler.collect([owned], expected_ns=time.monotonic_ns(),
                                    deadline_ns=int(deadline * 1e9))
            samples.append(asdict(batch))
            reading = batch.readings[0]
            assert reading.error is None
            return reading

        baseline = sample()
        command('allocate')
        allocated = sample()
        assert allocated.counters.rss_bytes - baseline.counters.rss_bytes >= 16 * 1024 * 1024
        command('free')
        freed = sample()
        assert allocated.counters.rss_bytes - freed.counters.rss_bytes >= 16 * 1024 * 1024
        receipt = command('sleep')
        sleeping = sample()
        assert sleeping.counters.start_ticks == baseline.counters.start_ticks
        assert sleeping.cpu_delta_ticks >= 0 and sleeping.cpu_fraction < .25
        assert receipt['cpu_ns'] < 50_000_000
        child.stdin.write('exit\n')
        child.stdin.flush()
        assert child.wait(timeout=max(.01, deadline - time.monotonic() - 1)) == 0
        absent = sampler.collect([owned]).readings[0]
        assert absent.error == 'absent' and absent.counters is None
        samples.append(asdict(absent))
    retain_receipt('memory-sleep', {'samples': samples, 'sleep': receipt,
                                   'pid': owned.pid, 'returncode': child.returncode})


@pytest.mark.skipif(sys.platform != 'darwin', reason='public macOS libproc measurements')
def test_owned_child_cpu_counters():
    sampler = metrics.ProcessSampler()
    with child_process() as (child, command, deadline):
        owned = metrics.OwnedProcess(child.pid, 'owned-cpu')

        def sample():
            return sampler.collect([owned], expected_ns=time.monotonic_ns(),
                                   deadline_ns=int(deadline * 1e9)).readings[0]

        before = sample()
        receipt = command('work')
        working = sample()
        assert before.error is working.error is None
        assert working.counters.start_ticks == before.counters.start_ticks
        assert working.counters.user_ticks >= before.counters.user_ticks
        assert working.counters.system_ticks >= before.counters.system_ticks
        cpu_ns = working.cpu_delta_ticks * working.counters.timebase_numer / working.counters.timebase_denom
        assert receipt['cpu_ns'] >= 80_000_000
        assert abs(cpu_ns - receipt['cpu_ns']) < receipt['cpu_ns'] * .2 + 5_000_000
        command('sleep')
        sleeping = sample()
        assert sleeping.cpu_delta_ticks < working.cpu_delta_ticks / 2
        child.stdin.write('exit\n')
        child.stdin.flush()
        assert child.wait(timeout=max(.01, deadline - time.monotonic() - 1)) == 0
    retain_receipt('cpu', {'before': asdict(before), 'working': asdict(working),
                           'sleeping': asdict(sleeping), 'work': receipt,
                           'pid': owned.pid, 'returncode': child.returncode})
