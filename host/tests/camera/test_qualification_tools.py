"""Qualification tooling is exercised solely against bounded loopback fakes."""
import asyncio
import base64
from collections import deque
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location('camera_qualify', ROOT / 'scripts/camera/qualify.py')
qualify = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = qualify
SPEC.loader.exec_module(qualify)
JPEG = base64.b64decode('/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/wAALCAADAAQBAREA/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/9oACAEBAAA/AMOv/9k=')


def header(number, length=len(JPEG)):
    return (f'HTTP/1.1 200 OK\r\nContent-Type: image/jpeg\r\nContent-Length: {length}\r\n'
            f'X-Camera-Frame-Id: {number}\r\n\r\n').encode()


class FakeCamera:
    def __init__(self, schedule):
        self.schedule = deque(schedule)
        self.aborts = self.requests = self.active = self.peak = 0
        self.handlers = set()
        self.listener = None

    async def start(self):
        self.listener = await asyncio.start_server(self.serve, '127.0.0.1', 0, limit=8192)
        return f'http://127.0.0.1:{self.listener.sockets[0].getsockname()[1]}/capture'

    async def serve(self, reader, writer):
        task = asyncio.current_task(); self.handlers.add(task)
        self.active += 1; self.peak = max(self.peak, self.active)
        try:
            await reader.readuntil(b'\r\n\r\n')
            self.requests += 1
            mode = self.schedule.popleft()
            if mode == 'headers':
                writer.write(b'H'); await writer.drain()
                assert await reader.read(1) == b''; self.aborts += 1
            elif mode == 'body':
                writer.write(header(self.requests) + JPEG[:16]); await writer.drain()
                assert await reader.read(1) == b''; self.aborts += 1
            elif mode == 'hang':
                assert await reader.read(1) == b''
            elif mode == 'status':
                writer.write(b'HTTP/1.1 503 Unavailable\r\nContent-Length: 0\r\n\r\n')
            elif mode == 'truncated':
                writer.write(header(self.requests) + JPEG[:-10])
            elif mode == 'oversize':
                writer.write(header(self.requests, 262145))
            elif mode == 'malformed':
                writer.write(header(self.requests) + b'bad' + JPEG[3:])
            else:
                assert mode in ('good', 'stale')
                writer.write(header(1 if mode == 'stale' else self.requests) + JPEG)
            await writer.drain()
        except (OSError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()
            try: await writer.wait_closed()
            except OSError: pass
            self.active -= 1; self.handlers.discard(task)

    async def close(self):
        self.listener.close()
        tasks = tuple(self.handlers)
        for task in tasks: task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self.listener.wait_closed()


@pytest.mark.parametrize('recovery', ['good', 'truncated', 'retry'])
def test_one_hundred_real_client_interruptions_report_exact_recovery(recovery):
    async def run():
        schedule = ['good']
        for cycle in range(1, 101):
            schedule.append('headers' if cycle % 2 else 'body')
            schedule.extend(['truncated', 'good'] if recovery == 'retry' else [recovery])
        server = FakeCamera(schedule)
        rows = []
        try:
            url = await server.start()
            settings = qualify.Settings(fast_fake=True, recovery_attempts=2 if recovery == 'retry' else 1)
            summary = await qualify.run(url, settings, rows.append)
            await asyncio.sleep(0)
            assert server.aborts == summary['interrupted'] == 100
            assert summary['injection_not_reached'] == 0
            assert summary['recovered'] == (0 if recovery == 'truncated' else 100)
            assert summary['recovery_failed'] == (100 if recovery == 'truncated' else 0)
            assert summary['passed_http_checks'] == (recovery != 'truncated')
            assert summary['failed'] == (100 if recovery != 'good' else 0)
            assert summary['qualification'] == 'physical_pending'
            assert all(v is None for v in summary['physical_measurements'].values())
            assert len([r for r in rows if r['kind'] == 'cycle']) == 100
            assert not server.schedule and server.requests == summary['attempts']
            # Every interruption actually reached a partial response and EOF.
            assert {r['interruption_stage'] for r in rows if r.get('outcome') == 'client_aborted'} == {'headers', 'body'}
            assert all(r.get('bytes_read', 0) < len(JPEG) for r in rows if r.get('outcome') == 'client_aborted')
        finally:
            await server.close()
        assert not server.handlers and server.active == 0
    asyncio.run(run())


def test_injection_not_reached_is_not_counted_as_recovered():
    async def run():
        server = FakeCamera(['good', 'status', 'good'])
        try:
            url = await server.start()
            rows = []
            # Body-stage request needs a valid header, unlike first-byte abort.
            settings = qualify.Settings(requests=1, fast_fake=True, recovery_attempts=1)
            original = qualify.request
            async def body_only(*args, **kwargs):
                if kwargs.get('interrupt'): kwargs['stage'] = 'body'
                return await original(*args, **kwargs)
            qualify.request = body_only
            try: summary = await qualify.run(url, settings, rows.append)
            finally: qualify.request = original
            assert summary['injection_not_reached'] == 1 and summary['recovered'] == 0
            assert summary['interrupted'] == server.aborts == 0
            assert not summary['passed_http_checks']
            assert next(r for r in rows if r['kind'] == 'cycle')['result'] == 'not_exercised'
        finally: await server.close()
    asyncio.run(run())


def test_stale_body_cannot_claim_recovery_or_reboot():
    async def run():
        server = FakeCamera(['good', 'headers', 'stale'])
        try:
            url = await server.start()
            summary = await qualify.run(url, qualify.Settings(requests=1, recovery_attempts=1, fast_fake=True), lambda _: None)
            assert summary['stale'] == summary['recovery_failed'] == 1
            assert not summary['passed_http_checks']
        finally: await server.close()
    asyncio.run(run())


@pytest.mark.parametrize('mode,reason', [('hang', 'timeout'), ('truncated', 'invalid'), ('status', 'not_ready'), ('oversize', 'invalid'), ('malformed', 'invalid')])
def test_capture_errors_never_publish_partial_success(mode, reason):
    async def run():
        server = FakeCamera([mode])
        try:
            result = await qualify.request(await server.start(), qualify.Settings(timeout_ms=500))
            assert result['outcome'] == 'failed' and result['reason'] == reason
            assert result['frame_id'] is None and result['bytes_read'] == 0
        finally: await server.close()
    asyncio.run(run())


def test_cancellation_aborts_owned_socket_without_success_row():
    async def run():
        server = FakeCamera(['hang'])
        try:
            task = asyncio.create_task(qualify.request(await server.start(), qualify.Settings()))
            for _ in range(100):
                if server.requests: break
                await asyncio.sleep(.001)
            assert server.requests == 1
            task.cancel()
            with pytest.raises(asyncio.CancelledError): await task
            for _ in range(100):
                if server.active == 0: break
                await asyncio.sleep(.001)
            assert server.active == 0
        finally: await server.close()
    asyncio.run(run())


@pytest.mark.parametrize('fps', [1, 2])
def test_sustained_pacing_has_no_overlap_or_catchup_and_records_unknowns(monkeypatch, fps):
    now, starts = 0, []
    async def sleep(seconds):
        nonlocal now
        now += round(seconds * 1e9)
    async def request(*args, **kwargs):
        nonlocal now
        starts.append(now)
        if len(starts) == 2: now += 3_000_000_000
        return dict(outcome='complete', frame_id=len(starts), elapsed_ns=0, host_maxrss_bytes=100,
                    started_ns=now, started_utc_ns=0, bytes_read=10, width=4, height=3, reason=None)
    monkeypatch.setattr(qualify, 'request', request)
    rows = []
    summary = asyncio.run(qualify.run('http://127.0.0.1/capture', qualify.Settings(mode='sustain', requests=4, fps=fps), rows.append, sleep=sleep, clock=lambda: now))
    period = 1_000_000_000 // fps
    assert starts == [0, period, 2 * period + 3_000_000_000, 3 * period + 3_000_000_000]
    assert summary['complete'] == 4 and summary['passed_http_checks']
    assert summary['qualification'] == 'physical_pending'


@pytest.mark.parametrize('kwargs', [dict(requests=0), dict(requests=10001), dict(fps=3), dict(fps=True),
    dict(timeout_ms=499), dict(recovery_attempts=11), dict(cut_bytes=0), dict(max_bytes=262145),
    dict(physical=True, fast_fake=True), dict(mode='motion')])
def test_settings_reject_unbounded_or_invalid_values(kwargs):
    with pytest.raises(ValueError): qualify.Settings(**kwargs)


@pytest.mark.parametrize('url', ['http://192.0.2.1/capture', 'http://example.com/capture', 'http://u:secret@127.0.0.1/capture', 'http://127.0.0.1/reset'])
def test_no_implicit_external_or_control_endpoint_requests(url, monkeypatch):
    async def forbidden(*_args, **_kwargs): pytest.fail('unexpected network call')
    monkeypatch.setattr(asyncio, 'open_connection', forbidden)
    with pytest.raises(ValueError): asyncio.run(qualify.run(url, qualify.Settings(), lambda _: None))


def test_physical_matrix_is_complete_and_every_measurement_is_pending(tmp_path):
    out = tmp_path / 'matrix.json'
    assert qualify.main(['matrix', '--output', str(out)]) == 0
    report = json.loads(out.read_text())
    assert len(report['cases']) == 96
    assert {r['fps'] for r in report['cases']} == {1, 2}
    assert {r['frame_size'] for r in report['cases']} == {'320x240', '640x480'}
    assert {r['jpeg_quality'] for r in report['cases']} == {12, 20}
    assert len({r['buffer_mode'] for r in report['cases']}) == 3
    for row in report['cases']:
        assert row['status'] == 'pending_human_evidence'
        assert row['evidence'] is row['firmware_sha'] is row['applied_settings_evidence'] is None
        assert all(v is None for v in row['measurements'].values())
    assert qualify.main(['matrix', '--output', str(out)]) == 2  # never overwrite evidence
    assert json.loads(out.read_text()) == report


def test_cli_import_help_and_partial_report_failure(tmp_path, monkeypatch):
    result = subprocess.run([sys.executable, str(ROOT / 'scripts/camera/qualify.py'), '--help'], capture_output=True, text=True)
    assert result.returncode == 0 and 'sustain' in result.stdout
    calls = 0
    async def request(*args, **kwargs):
        nonlocal calls
        calls += 1
        return dict(outcome='failed', reason='timeout', frame_id=None)
    monkeypatch.setattr(qualify, 'request', request)
    out = tmp_path / 'report.jsonl'
    assert qualify.main(['sustain', '--url', 'http://127.0.0.1/capture', '--requests', '2', '--fast-fake', '--output', str(out)]) == 2
    rows = [json.loads(line) for line in out.read_text().splitlines()]
    assert calls == 2 and rows[-1]['failed'] == 2 and not rows[-1]['passed_http_checks']
    assert '127.0.0.1' not in out.read_text() and 'physical_pending' in out.read_text()


def test_partial_body_id_is_a_recovery_freshness_floor(monkeypatch):
    rows = iter([
        dict(outcome='complete', frame_id=1),
        dict(outcome='client_aborted', frame_id=10),
        dict(outcome='complete', frame_id=9),
    ])
    async def request(*args, **kwargs): return next(rows)
    monkeypatch.setattr(qualify, 'request', request)
    summary = asyncio.run(qualify.run('http://127.0.0.1/capture', qualify.Settings(requests=1, recovery_attempts=1, fast_fake=True), lambda _: None))
    assert summary['stale'] == summary['recovery_failed'] == 1
    assert not summary['passed_http_checks']


def test_failed_baseline_and_incomplete_writer_never_claim_full_pass(monkeypatch):
    rows = iter([dict(outcome='failed', reason='timeout', frame_id=None),
                 dict(outcome='client_aborted', frame_id=None),
                 dict(outcome='complete', frame_id=1)])
    async def request(*args, **kwargs): return next(rows)
    monkeypatch.setattr(qualify, 'request', request)
    summary = asyncio.run(qualify.run('http://127.0.0.1/capture', qualify.Settings(requests=1, fast_fake=True), lambda _: None))
    assert summary['recovered'] == 1 and summary['baseline_complete'] is False
    assert not summary['passed_http_checks']
    def bad_emit(row): raise OSError('synthetic disk full')
    with pytest.raises(OSError):
        asyncio.run(qualify.run('http://127.0.0.1/capture', qualify.Settings(), bad_emit))
