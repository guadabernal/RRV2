#!/usr/bin/env python3
"""Camera qualification observations; no motion, reset, upload or network setup.

Use the locked host environment. Network I/O starts only through explicit run/CLI.
Physical temperature/current/device memory remain unknown until human evidence.
"""
from __future__ import annotations

import argparse
import asyncio
from dataclasses import asdict, dataclass
import ipaddress
import itertools
import json
from pathlib import Path
import resource
import sys
import time

from rrv2.camera.capture import capture_address
from rrv2.camera.frames import MAX_JPEG_BYTES
from rrv2.camera.http_body import MAX_HEADER_BYTES, decimal, read_response
from rrv2.protocol.types import Error


@dataclass(frozen=True, slots=True)
class Settings:
    mode: str = 'interrupt'
    requests: int = 100
    fps: int = 2
    timeout_ms: int = 2000
    recovery_attempts: int = 3
    cut_bytes: int = 16
    max_bytes: int = MAX_JPEG_BYTES
    physical: bool = False
    fast_fake: bool = False

    def __post_init__(self):
        if self.mode not in ('interrupt', 'sustain'):
            raise ValueError('invalid qualification mode')
        for value, low, high in ((self.requests, 1, 10000), (self.fps, 1, 2),
                                 (self.timeout_ms, 500, 5000), (self.recovery_attempts, 1, 10),
                                 (self.cut_bytes, 1, 65536), (self.max_bytes, 4, MAX_JPEG_BYTES)):
            if type(value) is not int or not low <= value <= high:
                raise ValueError('invalid qualification setting')
        if type(self.physical) is not bool or type(self.fast_fake) is not bool or self.physical and self.fast_fake:
            raise ValueError('invalid qualification setting')


def memory_bytes():
    """Process lifetime RSS high-water mark, not current/device heap or a leak test."""
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(value if sys.platform == 'darwin' else value * 1024)


def physical_unknowns():
    return dict(ambient_c=None, camera_c=None, board_c=None, supply_v=None,
                current_a=None, device_free_heap_bytes=None, device_min_heap_bytes=None)


async def request(url, settings, *, interrupt=False, stage='body'):
    """Observe one independent response; always synchronously retire its socket.

    client_aborted means bytes were received, then the client closed before reading
    the whole response. It does not prove whether the server already sent it all.
    """
    host, port, authority = capture_address(url)
    writer = None
    started = time.monotonic_ns()
    started_utc = time.time_ns()
    deadline = started + settings.timeout_ms * 1_000_000
    outcome = dict(outcome='failed', reason='io', frame_id=None, bytes_read=0,
                   width=None, height=None, interruption_stage=stage if interrupt else None)
    try:
        async with asyncio.timeout(settings.timeout_ms / 1000):
            reader, writer = await asyncio.open_connection(host, port, limit=MAX_HEADER_BYTES)
            writer.transport.set_write_buffer_limits(high=16384, low=8192)
            writer.write((f'GET /capture HTTP/1.1\r\nHost: {authority}\r\nConnection: close\r\n'
                          f'X-Camera-Timeout-Ms: {settings.timeout_ms}\r\n\r\n').encode('ascii'))
            await writer.drain()
            if not interrupt:
                result = await read_response(reader, deadline, settings.max_bytes)
                if isinstance(result, Error):
                    outcome['reason'] = result.code.value
                else:
                    body = result.value
                    outcome.update(outcome='complete', reason=None, frame_id=body.frame_id,
                                   bytes_read=len(body.content), width=body.width, height=body.height)
            elif stage == 'headers':
                await reader.readexactly(1)
                outcome.update(outcome='client_aborted', reason=None, bytes_read=1)
            elif stage == 'body':
                headers = await reader.readuntil(b'\r\n\r\n')
                if len(headers) > MAX_HEADER_BYTES:
                    raise ValueError('headers')
                lines = headers[:-4].split(b'\r\n')
                fields = {}
                if lines[0].split(b' ')[:2] not in ([b'HTTP/1.1', b'200'], [b'HTTP/1.0', b'200']):
                    raise ValueError('status')
                for line in lines[1:]:
                    key, value = line.split(b':', 1)
                    key = key.lower()
                    if key in fields:
                        raise ValueError('duplicate')
                    fields[key] = value.strip()
                if (fields.get(b'content-type', b'').lower() != b'image/jpeg'
                        or b'transfer-encoding' in fields or b'content-encoding' in fields):
                    raise ValueError('body framing')
                length = decimal(fields.get(b'content-length', b''), settings.max_bytes)
                if length < 2:
                    raise ValueError('body too short')
                observed_id = decimal(fields.get(b'x-camera-frame-id', b''), (1 << 64) - 1)
                count = min(settings.cut_bytes, length - 1)
                await reader.readexactly(count)
                outcome.update(outcome='client_aborted', reason=None, bytes_read=count, frame_id=observed_id)
            else:
                raise ValueError('invalid interrupt stage')
    except TimeoutError:
        outcome['reason'] = 'timeout'
    except (ValueError, OSError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
        outcome['reason'] = 'invalid_or_interrupted'
    finally:
        if writer is not None:
            writer.transport.abort()
    outcome.update(started_ns=started, started_utc_ns=started_utc, elapsed_ns=time.monotonic_ns() - started,
                   host_maxrss_bytes=memory_bytes())
    return outcome


async def run(url, settings, emit, *, sleep=asyncio.sleep, clock=time.monotonic_ns):
    """Stream bounded observation rows; emit failure aborts the run, no hidden queue.

    Pacing applies across interruption AND recovery requests. No catch-up bursts.
    The optional no-wait fake mode is restricted to numeric loopback addresses.
    """
    if type(settings) is not Settings:
        raise ValueError('invalid qualification settings')
    host, _, _ = capture_address(url)
    loopback = ipaddress.ip_address(host).is_loopback
    if not loopback and not settings.physical or settings.fast_fake and not loopback:
        raise ValueError('non-loopback capture requires explicit physical mode')
    summary = dict(kind='summary', mode=settings.mode, evidence='physical_http_observation' if settings.physical else 'fake_http_observation',
                   qualification='physical_pending', requested=settings.requests, interrupted=0,
                   injection_not_reached=0, recovered=0, recovery_failed=0, complete=0,
                   failed=0, stale=0, attempts=0, baseline_complete=None, physical_measurements=physical_unknowns())
    emit(dict(kind='start', settings=asdict(settings), evidence=summary['evidence'],
              qualification='physical_pending', physical_measurements=physical_unknowns()))
    last_id, next_start = None, 0

    async def observe(cycle, role, *, interrupt=False, stage='body'):
        nonlocal next_start, last_id
        now = clock()
        if not settings.fast_fake and now < next_start:
            await sleep((next_start - now) / 1e9)
        started = clock()
        row = await request(url, settings, interrupt=interrupt, stage=stage)
        # Start spacing when fast; a slow request waits a fresh interval afterward.
        period = 1_000_000_000 // settings.fps
        finished = clock()
        next_start = (finished if finished - started >= period else started) + period
        if row['outcome'] == 'complete':
            if last_id is not None and row['frame_id'] <= last_id:
                row.update(outcome='stale', reason='nonincreasing_local_frame_id')
                summary['stale'] += 1
            else:
                last_id = row['frame_id']
                summary['complete'] += 1
        elif row['outcome'] == 'client_aborted' and row['frame_id'] is not None:
            # A partial body's observed local ID is also a freshness floor. It
            # cannot authenticate origin or establish a boot, but must not be
            # followed by an older/equal frame labelled recovered.
            last_id = max(last_id or 0, row['frame_id'])
        elif row['outcome'] == 'failed':
            summary['failed'] += 1
        summary['attempts'] += 1
        emit(dict(kind='observation', cycle=cycle, role=role, **row))
        return row

    if settings.mode == 'interrupt':
        baseline = await observe(0, 'baseline')
        summary['baseline_complete'] = baseline['outcome'] == 'complete'
    for cycle in range(1, settings.requests + 1):
        if settings.mode == 'sustain':
            await observe(cycle, 'capture')
            continue
        row = await observe(cycle, 'interruption', interrupt=True,
                            stage='headers' if cycle % 2 else 'body')
        injected = row['outcome'] == 'client_aborted'
        summary['interrupted' if injected else 'injection_not_reached'] += 1
        recovered = False
        for attempt in range(settings.recovery_attempts):
            row = await observe(cycle, 'recovery')
            if row['outcome'] == 'complete':
                recovered = True
                break
        # An unavailable injection cannot be silently reported as recovered.
        result = 'recovered' if injected and recovered else 'failed' if injected else 'not_exercised'
        if injected:
            summary['recovered' if recovered else 'recovery_failed'] += 1
        emit(dict(kind='cycle', cycle=cycle, result=result, recovery_attempts=attempt + 1,
                  following_capture_complete=recovered))
    summary['passed_http_checks'] = (summary['baseline_complete'] and summary['interrupted'] == settings.requests and summary['recovered'] == settings.requests
                                     if settings.mode == 'interrupt' else summary['complete'] == settings.requests)
    emit(summary)
    return summary


def physical_matrix():
    """Plans only: exhaustive bounded factor rows, no inferred measurements."""
    rows = []
    for index, values in enumerate(itertools.product((1, 2), ('320x240', '640x480'), (12, 20),
                                                     ('default', 'single', 'single_on_demand'),
                                                     ('off', 'nominal'), ('bench_regulated', 'battery')), 1):
        fps, size, quality, buffers, tof, supply = values
        rows.append(dict(case=f'CAM-{index:03}', fps=fps, frame_size=size, jpeg_quality=quality,
                         buffer_mode=buffers, tof_load=tof, supply=supply,
                         status='pending_human_evidence', evidence=None, firmware_sha=None, applied_settings_evidence=None,
                         measurements=physical_unknowns()))
    return dict(kind='physical_matrix', qualification='physical_pending', cases=rows)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('interrupt', 'sustain', 'matrix'))
    parser.add_argument('--url')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--requests', type=int, default=100)
    parser.add_argument('--fps', type=int, default=2)
    parser.add_argument('--timeout-ms', type=int, default=2000)
    parser.add_argument('--recovery-attempts', type=int, default=3)
    parser.add_argument('--cut-bytes', type=int, default=16)
    parser.add_argument('--physical', action='store_true', help='explicit human-operated non-loopback observation; no physical pass inferred')
    parser.add_argument('--fast-fake', action='store_true', help='disable pacing only for a loopback fake')
    args = parser.parse_args(argv)
    try:
        if args.mode == 'matrix':
            if args.url or args.physical or args.fast_fake:
                raise ValueError('matrix starts no network work')
            with args.output.open('x', encoding='utf-8') as output:
                json.dump(physical_matrix(), output, indent=2, allow_nan=False)
                output.write('\n')
            return 0
        settings = Settings(args.mode, args.requests, args.fps, args.timeout_ms,
                            args.recovery_attempts, args.cut_bytes, physical=args.physical, fast_fake=args.fast_fake)
        # Validate address/scope before creating an evidence file or socket.
        host, _, _ = capture_address(args.url)
        if not ipaddress.ip_address(host).is_loopback and not args.physical:
            raise ValueError('physical mode required')
        with args.output.open('x', encoding='utf-8') as output:
            def emit(row):
                output.write(json.dumps(row, sort_keys=True, allow_nan=False) + '\n')
                output.flush()
            summary = asyncio.run(run(args.url, settings, emit))
        print(json.dumps(summary, sort_keys=True, allow_nan=False))
        return 0 if summary['passed_http_checks'] else 2
    except (ValueError, OSError, TypeError):
        print('qualification tool failed; report may be partial', file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print('qualification interrupted; report is incomplete', file=sys.stderr)
        return 130


if __name__ == '__main__':
    raise SystemExit(main())
