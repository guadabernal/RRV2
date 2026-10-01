"""Camera-owned bounded body/value/storage tests; runtime tests join on activation."""
import asyncio
import base64
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
import sys
import time

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from rrv2.camera.frames import Jpeg, MAX_JPEG_BYTES, U64_MAX, dimensions
from rrv2.camera.http_body import MAX_HEADER_BYTES, read_response
from rrv2.camera.fanout import LatestFrames
from rrv2.protocol.types import Code, Error, Identity, LegacyIdentity, Ok

# Complete 4x3 grayscale baseline JPEG, independent of optional image libraries.
JPEG = base64.b64decode('/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/wAALCAADAAQBAREA/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/9oACAEBAAA/AMOv/9k=')
IDENTITY = LegacyIdentity(1, 7)


def deadline(seconds=1):
    return time.monotonic_ns() + int(seconds * 1e9)


def frame(number=1, identity=IDENTITY):
    return Jpeg(identity, number, time.monotonic_ns(), 4, 3, JPEG)


def response(body=JPEG, frame_id='1', extra=b'', status=b'200 OK'):
    return (b'HTTP/1.1 ' + status + b'\r\nContent-Type: image/jpeg\r\nContent-Length: '
            + str(len(body)).encode() + b'\r\nX-Camera-Frame-Id: ' + frame_id.encode()
            + b'\r\n' + extra + b'\r\n' + body)


async def parse(data, max_bytes=MAX_JPEG_BYTES):
    reader = asyncio.StreamReader(limit=MAX_HEADER_BYTES)
    reader.feed_data(data)
    reader.feed_eof()
    return await read_response(reader, deadline(), max_bytes)


def test_valid_value_preserves_truthful_identity_and_is_immutable():
    for identity in (IDENTITY, Identity(1, 2, 7)):
        f = frame(identity=identity)
        assert f.identity is identity and f.content is JPEG
        assert dimensions(f.content) == (4, 3)
        with pytest.raises(FrozenInstanceError):
            f.width = 9
    assert not hasattr(frame().identity, 'boot_id')


@pytest.mark.parametrize('changes', [
    {'identity': None}, {'identity': 1}, {'frame_id': 0}, {'frame_id': True},
    {'frame_id': 1 << 64}, {'received_ns': -1}, {'received_ns': 1 << 64},
    {'width': 5}, {'height': 4}, {'width': True}, {'content': bytearray(JPEG)},
    {'content': b'\xff\xd8\xff\xd9'}, {'content': JPEG[:-1]},
    {'content': JPEG + b'trailing'}, {'content': bytes(MAX_JPEG_BYTES + 1)},
])
def test_value_rejects_invalid_or_incomplete_frame(changes):
    with pytest.raises(ValueError):
        replace(frame(), **changes)


@pytest.mark.parametrize('offset,value', [(0, 0), (1, 0), (4, 255), (5, 255)])
def test_jpeg_header_damage_is_rejected(offset, value):
    corrupted = bytearray(JPEG)
    corrupted[offset] = value
    with pytest.raises(ValueError):
        dimensions(bytes(corrupted))


def test_dimension_bomb_and_nonbaseline_encoding_rejected():
    start = JPEG.index(b'\xff\xc0')
    for change in (b'\xff\xff', b'\x02\x81'):
        damaged = JPEG[:start + 7] + change + JPEG[start + 9:]
        with pytest.raises(ValueError):
            dimensions(damaged)
    with pytest.raises(ValueError):
        dimensions(JPEG.replace(b'\xff\xc0', b'\xff\xc2', 1))


def test_http_complete_body_metadata_and_payload_are_preserved():
    result = asyncio.run(parse(response(frame_id=str(U64_MAX))))
    assert isinstance(result, Ok)
    assert (result.value.frame_id, result.value.width, result.value.height, result.value.content) == (U64_MAX, 4, 3, JPEG)
    assert not hasattr(result.value, 'identity')
    assert not hasattr(result.value, 'acquired_us')


@pytest.mark.parametrize('data, code', [
    (response()[:-1], Code.INVALID),
    (response(body=JPEG[:-2]), Code.INVALID),
    (response(body=JPEG + b'junk'), Code.INVALID),
    (response().replace(b'Content-Length:', b'Other-Length:'), Code.INVALID),
    (response(extra=b'Content-Length: 4\r\n'), Code.INVALID),
    (response(extra=b'X-Camera-Frame-Id: 2\r\n'), Code.INVALID),
    (response(extra=b'Transfer-Encoding: chunked\r\n'), Code.UNSUPPORTED),
    (response(extra=b'Content-Encoding: gzip\r\n'), Code.UNSUPPORTED),
    (response(extra=b'X-Secret: bad\x00text\r\n'), Code.INVALID),
    (response(extra=b' folded: value\r\n'), Code.INVALID),
    (response().replace(b'image/jpeg', b'text/html'), Code.INVALID),
    (response(status=b'302 Redirect'), Code.NOT_READY),
    (response(status=b'503 Unavailable'), Code.NOT_READY),
    (response().replace(b'HTTP/1.1', b'HTTP/2'), Code.INVALID),
    (response(frame_id='0'), Code.INVALID),
    (response(frame_id='-1'), Code.INVALID),
    (response(frame_id=str(1 << 64)), Code.INVALID),
    (response(frame_id='1e4'), Code.INVALID),
    (b'HTTP/1.1 200 OK\r\nX: ' + b'A' * MAX_HEADER_BYTES + b'\r\n\r\n', Code.FULL),
])
def test_http_rejects_whole_response_without_partial_output(data, code):
    assert asyncio.run(parse(data)) == Error(code)


def test_oversize_declared_body_rejected_before_body_wait():
    async def run():
        reader = asyncio.StreamReader(limit=MAX_HEADER_BYTES)
        reader.feed_data(response().split(b'\r\n\r\n')[0] + b'\r\n\r\n')
        assert await read_response(reader, deadline(), len(JPEG) - 1) == Error(Code.FULL)
        # No EOF and no body: returning immediately demonstrates allocation gate.
    asyncio.run(run())


def test_one_absolute_deadline_covers_headers_and_body():
    async def run():
        reader = asyncio.StreamReader(limit=MAX_HEADER_BYTES)
        expires = deadline(.03)
        task = asyncio.create_task(read_response(reader, expires, MAX_JPEG_BYTES))
        await asyncio.sleep(.02)
        reader.feed_data(response()[:-3])
        assert await task == Error(Code.TIMEOUT)
        reader.feed_data(response()[-3:])
        reader.feed_eof()
        assert task.result() == Error(Code.TIMEOUT)
        assert await read_response(reader, deadline(-1), MAX_JPEG_BYTES) == Error(Code.TIMEOUT)
        assert await read_response(reader, deadline(6), MAX_JPEG_BYTES) == Error(Code.INVALID)
    asyncio.run(run())


def test_parser_cancellation_propagates_no_partial_success():
    async def run():
        reader = asyncio.StreamReader(limit=MAX_HEADER_BYTES)
        reader.feed_data(response()[:-3])
        task = asyncio.create_task(read_response(reader, deadline(), MAX_JPEG_BYTES))
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    asyncio.run(run())


def test_fragmented_loopback_response_and_interrupted_body():
    async def run():
        writers = set()
        async def serve(reader, writer):
            writers.add(writer)
            try:
                request = await reader.readline()
                payload = response() if b'complete' in request else response()[:-2]
                for offset in range(0, len(payload), 13):
                    writer.write(payload[offset:offset + 13])
                    await writer.drain()
                    await asyncio.sleep(0)
            finally:
                writer.close()
                await writer.wait_closed()
                writers.remove(writer)
        server = await asyncio.start_server(serve, '127.0.0.1', 0)
        try:
            for path, expected in ((b'/complete', Ok), (b'/interrupted', Error)):
                reader, writer = await asyncio.open_connection('127.0.0.1', server.sockets[0].getsockname()[1], limit=MAX_HEADER_BYTES)
                try:
                    writer.write(b'GET ' + path + b' HTTP/1.1\r\n\r\n')
                    result = await read_response(reader, deadline(), MAX_JPEG_BYTES)
                    assert isinstance(result, expected)
                    if isinstance(result, Ok):
                        assert result.value.content == JPEG
                finally:
                    writer.close()
                    await writer.wait_closed()
        finally:
            server.close()
            await server.wait_closed()
            for writer in tuple(writers):
                writer.close()
    asyncio.run(run())


def test_slow_subscriber_latest_only_bounded_memory_and_whole_frame_loss():
    async def run():
        store = LatestFrames(max_clients=2)
        fast, slow = store.subscribe(), store.subscribe()
        for number in range(1, 501):
            f = frame(number)
            assert store.publish(f) == Ok(None)
            assert (await fast.next(deadline())).value is f
            assert store.retained_bytes <= 3 * len(JPEG)
        assert slow.dropped == store.dropped == 499
        assert (await slow.next(deadline())).value is f
        assert store.latest is f
        assert store.retained_bytes == len(JPEG)
        store.close()
        assert store.retained_bytes == 0 and store.subscribers == 0
    asyncio.run(run())


def test_subscription_cap_churn_releases_ownership_and_no_background_tasks():
    async def run():
        before = set(asyncio.all_tasks())
        store = LatestFrames(max_clients=2)
        store.publish(frame())
        kept = store.subscribe()
        for _ in range(500):
            sub = store.subscribe()
            assert (await sub.next(deadline())).value is store.latest
            rejected = store.subscribe()
            assert await rejected.next(deadline()) == Error(Code.FULL)
            rejected.close()
            sub.close(); sub.close()
            assert store.subscribers == 1
        assert set(asyncio.all_tasks()) == before
        kept.close()
        store.close()
        assert await store.subscribe().next(deadline()) == Error(Code.CLOSED)
        assert store.publish(frame()) == Error(Code.CLOSED)
    asyncio.run(run())


def test_one_waiter_timeout_cancellation_and_closed_wakeup():
    async def run():
        store = LatestFrames()
        sub = store.subscribe()
        waiting = asyncio.create_task(sub.next(deadline()))
        await asyncio.sleep(0)
        assert await sub.next(deadline()) == Error(Code.BUSY)
        waiting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiting
        assert await sub.next(deadline(.002)) == Error(Code.TIMEOUT)
        waiting = asyncio.create_task(sub.next(deadline()))
        await asyncio.sleep(0)
        sub.close()
        assert await waiting == Error(Code.CLOSED)
        store.close()
    asyncio.run(run())


def test_generation_clear_does_not_deliver_old_or_none_after_waiter_wakeup():
    async def run():
        store = LatestFrames()
        sub = store.subscribe()
        waiting = asyncio.create_task(sub.next(deadline()))
        await asyncio.sleep(0)
        store.publish(frame(1))
        store.clear()  # Waiter is already runnable: must recheck slot after wakeup.
        await asyncio.sleep(0)
        assert not waiting.done()
        fresh = frame(2, LegacyIdentity(1, 8))
        store.publish(fresh)
        assert await waiting == Ok(fresh)
        store.close()
    asyncio.run(run())


def test_loss_counters_saturate_and_rejected_oversize_does_not_mutate_cache():
    async def run():
        store = LatestFrames(max_bytes=len(JPEG))
        sub = store.subscribe()
        store.publish(frame())
        store.dropped = sub.dropped = U64_MAX
        store.publish(frame(2))
        assert store.dropped == sub.dropped == U64_MAX
        extra = JPEG[:2] + b'\xff\xfe\x00\x04hi' + JPEG[2:]
        large = replace(frame(3), content=extra)
        assert store.publish(large) == Error(Code.FULL)
        assert store.latest.frame_id == 2
        assert (await sub.next(deadline())).value.frame_id == 2
        store.close()
    asyncio.run(run())


def test_every_truncated_prefix_is_rejected_and_complete_frame_survives():
    for length in range(len(JPEG)):
        with pytest.raises(ValueError):
            dimensions(JPEG[:length])
    assert dimensions(JPEG) == (4, 3)


@pytest.mark.parametrize('kwargs', [
    {'max_clients': 0}, {'max_clients': 17}, {'max_clients': True},
    {'max_bytes': 0}, {'max_bytes': MAX_JPEG_BYTES + 1}, {'max_bytes': True},
])
def test_storage_limits_checked_before_subscription_allocation(kwargs):
    with pytest.raises(ValueError):
        LatestFrames(**kwargs)


def test_reader_bad_limits_and_deadlines_never_wait():
    async def run():
        reader = asyncio.StreamReader(limit=MAX_HEADER_BYTES)
        for expires, cap in ((-1, 1000), (True, 1000), (deadline(), True),
                             (deadline(), MAX_JPEG_BYTES + 1), (deadline(), 0)):
            assert await read_response(reader, expires, cap) == Error(Code.INVALID)
    asyncio.run(run())

from rrv2.camera.capture import HttpCaptureClient, capture_address
from rrv2.camera.worker import CameraConfig, CameraWorker, HostCameraHealth, create_camera_worker
from rrv2.camera.service import RuntimeOptions, RuntimeService
from rrv2.api.client import ClientAPI, ClientProfile, RuntimePorts, ServiceEvent
from rrv2.runtime.services import Services
from rrv2.camera.http_service import Viewer


async def turns(count=8):
    for _ in range(count):
        await asyncio.sleep(0)


class FastTime:
    def __init__(self):
        self.now = 1_000_000_000
        self.delays = []
        self.release = asyncio.Event()

    def __call__(self):
        return self.now

    async def sleep(self, seconds):
        self.delays.append(seconds)
        await self.release.wait()
        self.release.clear()
        self.now += int(seconds * 1e9)

    async def step(self):
        self.release.set()
        await turns()


class FakeCapture:
    def __init__(self, clock=time.monotonic_ns):
        self.clock = clock
        self.calls = []
        self.active = self.maximum = 0
        self.action = None

    async def capture(self, identity, url, expires, cap):
        self.calls.append((identity, url, expires, cap))
        self.active += 1
        self.maximum = max(self.maximum, self.active)
        try:
            if self.action:
                return await self.action(identity, url, expires, cap)
            return Ok(Jpeg(identity, len(self.calls), self.clock(), 4, 3, JPEG))
        finally:
            self.active -= 1


def worker_fixture(**config):
    clock = FastTime()
    request = FakeCapture(clock)
    worker = CameraWorker(CameraConfig(**config), request, clock=clock, sleep=clock.sleep)
    return worker, request, clock


def test_worker_factory_inert_and_no_viewer_means_no_capture():
    async def run():
        before = set(asyncio.all_tasks())
        worker, request, clock = worker_fixture()
        assert set(asyncio.all_tasks()) == before
        assert worker.health(1) == HostCameraHealth(None, 0, 'offline', False, 0, 0, 0, 0, None, None, Code.NOT_READY)
        assert worker.update_address(IDENTITY, 'http://127.0.0.1/capture') == Ok(None)
        await turns()
        assert request.calls == []
        subscribers = [worker.subscribe(1) for _ in range(8)]
        await turns()
        assert len(request.calls) == 1
        values = [await sub.next(deadline()) for sub in subscribers]
        assert all(v == values[0] for v in values)
        assert request.maximum == 1 and worker.health(1).subscribers == 8
        for sub in subscribers:
            sub.close()
        await clock.step()
        assert len(request.calls) == 1
        await worker.close()
        await turns()
        assert set(asyncio.all_tasks()) == before
    asyncio.run(run())


def test_worker_repeated_no_yield_binding_disconnect_and_never_started_close():
    async def run():
        worker, request, clock = worker_fixture()
        for _ in range(20):
            assert worker.update_address(IDENTITY, 'http://127.0.0.1/capture') == Ok(None)
        sub = worker.subscribe(1)
        await turns(20)
        assert len(request.calls) == 1 and worker.health(1).generation == 20
        assert isinstance(await sub.next(deadline()), Ok)
        await worker.close()
        worker, request, _ = worker_fixture()
        worker.update_address(IDENTITY, 'http://127.0.0.1/capture')
        worker.disconnect(1)
        await turns()
        assert not request.calls and worker.health(1).state == 'offline'
        assert worker.health(1).last_reason == Code.NOT_READY
        worker.update_address(IDENTITY, 'http://127.0.0.2/capture')
        sub = worker.subscribe(1)
        await turns()
        assert len(request.calls) == 1 and request.calls[0][1] == 'http://127.0.0.2/capture'
        await worker.close()
        worker, request, _ = worker_fixture()
        worker.update_address(IDENTITY, 'http://127.0.0.1/capture')
        worker.subscribe(1)
        await worker.close()
        assert not request.calls and worker.health(1).state == 'closed'
        assert all(r.task is None for r in worker._robots.values())
    asyncio.run(run())


def test_replacement_fences_cancellation_suppressing_old_completion_and_resets_freshness():
    async def run():
        worker, request, clock = worker_fixture()
        gate = asyncio.Event()
        async def delayed(identity, url, expires, cap):
            if url.endswith('1/capture'):
                try:
                    await gate.wait()
                except asyncio.CancelledError:
                    return Ok(Jpeg(identity, 999, clock(), 4, 3, JPEG))
            return Ok(Jpeg(identity, 1, clock(), 4, 3, JPEG))
        request.action = delayed
        worker.update_address(IDENTITY, 'http://127.0.0.1/capture')
        sub = worker.subscribe(1)
        await turns()
        assert worker.health(1).inflight
        worker.update_address(IDENTITY, 'http://127.0.0.2/capture')
        await turns()
        value = await sub.next(deadline())
        assert value.value.frame_id == 1
        assert worker.health(1).generation == 2 and worker.health(1).frames == 1
        assert worker.health(1).failures == 0 and request.maximum == 1
        worker.disconnect(1)
        assert worker._robots[1].store.latest is None
        assert await sub.next(deadline(.002)) == Error(Code.TIMEOUT)
        await worker.close()
    asyncio.run(run())


def test_independent_robot_retry_backoff_caps_and_success_resets():
    async def run():
        clock = FastTime()
        request = FakeCapture(clock)
        worker = CameraWorker(CameraConfig(), request, clock=clock, sleep=clock.sleep)
        failures = 0
        async def fail(identity, url, expires, cap):
            nonlocal failures
            if identity.robot_id == 1 and failures < 8:
                failures += 1
                return Error(Code.TIMEOUT)
            return Ok(Jpeg(identity, len(request.calls), clock(), 4, 3, JPEG))
        request.action = fail
        worker.update_address(IDENTITY, 'http://127.0.0.1/capture')
        slow = worker.subscribe(1)
        await turns()
        assert clock.delays == [1]
        for _ in range(7):
            await clock.step()
        assert clock.delays == [1, 2, 4, 8, 30, 30, 30, 30]
        assert worker.health(1).failures == 8 and worker._robots[1].streak == 5
        worker.update_address(LegacyIdentity(2, 8), 'http://127.0.0.2/capture')
        good = worker.subscribe(2)
        await turns()
        assert isinstance(await good.next(deadline()), Ok)
        assert worker.health(1).frames == 0 and worker.health(2).frames == 1
        await clock.step()
        assert isinstance(await slow.next(deadline()), Ok)
        assert worker.health(1).last_reason is None and worker._robots[1].streak == 0
        assert clock.delays[-1] == 1
        await worker.close()
    asyncio.run(run())


@pytest.mark.parametrize('bad', ['mismatch', 'old-id', 'future-time', 'late', 'malformed', 'exception'])
def test_worker_rejects_bad_capture_results_without_changing_latest(bad):
    async def run():
        worker, request, clock = worker_fixture()
        worker.update_address(IDENTITY, 'http://127.0.0.1/capture')
        sub = worker.subscribe(1)
        await turns()
        latest = worker._robots[1].store.latest
        async def fault(identity, url, expires, cap):
            if bad == 'exception':
                raise ValueError('unredacted-secret')
            if bad == 'malformed':
                return object()
            if bad == 'late':
                clock.now = expires + 1
            return Ok(Jpeg(LegacyIdentity(2, 9) if bad == 'mismatch' else identity,
                           1 if bad == 'old-id' else 2,
                           clock() + (1 if bad == 'future-time' else 0), 4, 3, JPEG))
        request.action = fault
        await clock.step()
        assert worker._robots[1].store.latest is latest
        health = worker.health(1)
        assert health.frames == 1 and health.failures == 1
        assert 'secret' not in repr(health)
        await worker.close()
    asyncio.run(run())


def test_worker_bounds_health_saturation_generation_exhaustion_and_closed_admission():
    async def run():
        worker, request, clock = worker_fixture(max_robots=1, max_clients=1)
        worker.update_address(IDENTITY, 'http://127.0.0.1/capture')
        sub = worker.subscribe(1)
        assert await worker.subscribe(1).next(deadline()) == Error(Code.FULL)
        assert worker.update_address(LegacyIdentity(2, 8), 'http://127.0.0.2/capture') == Error(Code.FULL)
        worker._robots[1].frames = U64_MAX
        await turns()
        health = worker.health(1)
        assert health.frames == U64_MAX
        with pytest.raises(FrozenInstanceError):
            health.frames = 0
        assert not any(hasattr(health, x) for x in ('powered', 'detected', 'acquired_us', 'temperature'))
        worker._robots[1].failures = U64_MAX
        async def failure(*args): return Error(Code.FAILED)
        request.action = failure
        await clock.step()
        assert worker.health(1).failures == U64_MAX
        worker._generation = U64_MAX
        assert worker.update_address(IDENTITY, 'http://127.0.0.2/capture') == Error(Code.FULL)
        assert worker.health(1).state == 'offline' and worker._robots[1].store.latest is None
        await worker.close()
        assert worker.update_address(IDENTITY, 'http://127.0.0.1/capture') == Error(Code.CLOSED)
        assert await worker.subscribe(1).next(deadline()) == Error(Code.CLOSED)
    asyncio.run(run())


@pytest.mark.parametrize('url', ['https://127.0.0.1/capture', 'http://name/capture',
    'http://user:password@127.0.0.1/capture', 'http://127.0.0.1:0/capture',
    'http://127.0.0.1/stream', 'http://127.0.0.1/capture?q=1', 'http://127.0.0.1/capture#x'])
def test_capture_address_rejects_unbounded_discovery_or_nonindependent_route(url):
    with pytest.raises(ValueError):
        capture_address(url)


def test_http_client_association_is_explicit_and_socket_retires_after_cancel():
    async def run():
        requests, closed = [], asyncio.Event()
        async def serve(reader, writer):
            try:
                requests.append(await reader.readuntil(b'\r\n\r\n'))
                if len(requests) == 1:
                    writer.write(response(extra=b'X-Robot-Boot: 999\r\n'))
                    await writer.drain()
                else:
                    writer.write(response()[:-2])
                    await writer.drain()
                await reader.read()
            except OSError:
                pass
            finally:
                closed.set()
                writer.close()
                try:
                    await writer.wait_closed()
                except OSError:
                    pass
        server = await asyncio.start_server(serve, '127.0.0.1', 0)
        url = f'http://127.0.0.1:{server.sockets[0].getsockname()[1]}/capture'
        try:
            client = HttpCaptureClient()
            result = await client.capture(IDENTITY, url, deadline(), MAX_JPEG_BYTES)
            assert result.value.identity is IDENTITY and not hasattr(result.value.identity, 'boot_id')
            assert result.value.content == JPEG and b'GET /capture ' in requests[0]
            await asyncio.wait_for(closed.wait(), 1)
            closed.clear()
            pending = asyncio.create_task(client.capture(IDENTITY, url, deadline(), MAX_JPEG_BYTES))
            while len(requests) < 2:
                await asyncio.sleep(0)
            pending.cancel()
            with pytest.raises(asyncio.CancelledError):
                await pending
            await asyncio.wait_for(closed.wait(), 1)
        finally:
            server.close()
            await server.wait_closed()
    asyncio.run(run())


def runtime_ports(rows, profiles=None):
    bus = Services(lambda _: None)
    profiles = profiles or {}
    async def forbidden(*args): raise AssertionError('camera must not command robot')
    client = ClientAPI(lambda: {'robots': rows}, lambda key: None, lambda: profiles,
                       *([forbidden] * 7))
    return RuntimePorts(client, lambda key: None, forbidden,
                        lambda topics, callback: bus.subscribe('camera-test', topics, callback)), bus


def registry_event(ns, connected=True, session=7, key='000000000001'):
    return ServiceEvent('registry', key, ns, {'connected': connected, 'session_id': session, 'capabilities': 16})


def test_runtime_current_registry_ip_repeated_session_and_stale_disconnect_fences():
    async def run():
        rows = [dict(robot_id='000000000001', session_id=7, connected=True, peer='127.0.0.1', capabilities=16)]
        profiles = {'000000000001': ClientProfile('Camera', False, 'http://192.0.2.99:81/stream')}
        ports, bus = runtime_ports(rows, profiles)
        request = FakeCapture()
        service = RuntimeService(ports, RuntimeOptions(True, 0, 12345), request)
        try:
            await service.start()
            first = service.worker.health(1).generation
            sub = service.worker.subscribe(1)
            await turns()
            assert request.calls[0][0] == IDENTITY
            assert request.calls[0][1] == 'http://127.0.0.1:12345/capture'
            rows[0]['peer'] = '127.0.0.2'
            service._event(registry_event(10))
            second = service.worker.health(1).generation
            assert second > first and service.worker._robots[1].store.latest is None
            service._event(registry_event(11, connected=False))
            assert service.worker.health(1).generation == second
            assert service.worker._robots[1].binding.url == 'http://127.0.0.2:12345/capture'
            service._event(registry_event(10))  # equal time, repeated wire identity AND same address
            assert service.worker.health(1).generation > second
            service._event(registry_event(9))  # clocks cannot authorize/reject current registry state
            assert service.worker._robots[1].binding.url == 'http://127.0.0.2:12345/capture'
            await turns()
            assert request.maximum == 1 and request.calls[-1][1] == 'http://127.0.0.2:12345/capture'
            rows[0]['connected'] = False
            service._event(registry_event(13, connected=False))
            await turns()
            assert service.worker.health(1).state == 'offline'
            assert service.worker._robots[1].store.latest is None
            assert service.worker.health(1).last_frame_ns is None
            rows[0]['connected'] = True
            rows[0]['session_id'] = 8
            service._event(registry_event(14, session=8))
            await turns()
            assert request.calls[-1][0] == LegacyIdentity(1, 8)
            assert not hasattr(service.worker.health(1).identity, 'boot_id')
        finally:
            await service.close()
            await bus.close()
        assert all(not listeners for listeners in bus._listeners.values())
    asyncio.run(run())


def test_default_runtime_activation_is_inert_and_explicit_options_validated(monkeypatch):
    async def run():
        ports, bus = runtime_ports([])
        from dataclasses import replace
        def forbidden(): raise AssertionError('default service must not read registry')
        ports = replace(ports, client=replace(ports.client, snapshot=forbidden))
        monkeypatch.delenv('RRV2_CAMERA_FANOUT', raising=False)
        service = RuntimeService(ports)
        await service.start()
        assert service.worker is None and service.viewer is None and not bus._listeners
        await service.close()
    asyncio.run(run())
    with pytest.raises(ValueError): RuntimeOptions(True, -1)
    with pytest.raises(ValueError): RuntimeOptions(True, 8081, 0)
    monkeypatch.setenv('RRV2_CAMERA_FANOUT', 'yes')
    with pytest.raises(ValueError): RuntimeOptions.environment()
    monkeypatch.setenv('RRV2_CAMERA_FANOUT', '1')
    monkeypatch.setenv('RRV2_CAMERA_VIEWER_PORT', '0.0.0.0:8081')
    with pytest.raises(ValueError): RuntimeOptions.environment()


async def local_get(address, path, host=None):
    reader, writer = await asyncio.open_connection(*address[:2])
    try:
        writer.write(f'GET {path} HTTP/1.1\r\nHost: {host or str(address[0])+":"+str(address[1])}\r\n\r\n'.encode())
        await writer.drain()
        raw = await reader.readuntil(b'\r\n\r\n')
        lines = raw.decode().split('\r\n')
        headers = dict(line.split(': ', 1) for line in lines[1:] if ': ' in line)
        return lines[0], headers, await reader.readexactly(int(headers['Content-Length']))
    finally:
        writer.close()
        await writer.wait_closed()


def test_real_fleet_lifecycle_authenticated_registry_http_capture_and_multiple_viewers(tmp_path, monkeypatch):
    import fleet_protocol as wire
    from fleet_server import FleetServer, DEMO_TOKEN
    async def run():
        count = 0
        async def camera(reader, writer):
            nonlocal count
            try:
                await reader.readuntil(b'\r\n\r\n')
                count += 1
                writer.write(response(frame_id=str(count)))
                await writer.drain()
            finally:
                writer.close()
                await writer.wait_closed()
        device = await asyncio.start_server(camera, '127.0.0.1', 0)
        monkeypatch.setenv('RRV2_CAMERA_FANOUT', '1')
        monkeypatch.setenv('RRV2_CAMERA_VIEWER_PORT', '0')
        monkeypatch.setenv('RRV2_CAMERA_CAPTURE_PORT', str(device.sockets[0].getsockname()[1]))
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
        writer = None
        try:
            await server.start('127.0.0.1', 0)
            service = next(s for s in server._services._started if isinstance(s, RuntimeService))
            assert service.viewer.address[0] == '127.0.0.1'
            reader, writer = await asyncio.open_connection('127.0.0.1', server.port)
            hello = wire.Packet(wire.HELLO, 1, 7, 1, 100, wire.HELLO_DATA.pack(16, DEMO_TOKEN.encode(), b'camera-fake'))
            writer.write(hello.encode())
            await writer.drain()
            welcome = await wire.read_packet(reader)
            writer.write(wire.Packet(wire.ACK, 1, 7, 2, 110, wire.ACK_DATA.pack(welcome.seq, 0)).encode())
            await writer.drain()
            await turns(20)
            assert service.worker.health(1).identity == IDENTITY
            assert count == 0  # explicit activation still captures only on viewer demand
            responses = await asyncio.gather(*(local_get(service.viewer.address, '/frame/000000000001') for _ in range(8)))
            assert all(r[0] == 'HTTP/1.1 200 OK' and r[2] == JPEG for r in responses)
            assert count == 1 and service.worker.health(1).frames == 1
            assert service.worker.health(1).subscribers == 0
            roster = await local_get(service.viewer.address, '/robots')
            assert b'000000000001' in roster[2] and b'camera-fake' not in roster[2]
            denied = await local_get(service.viewer.address, '/', 'evil.example')
            assert denied[0] == 'HTTP/1.1 403 Forbidden'
            page = await local_get(service.viewer.address, '/')
            assert b'Latest complete camera frame' in page[2]
        finally:
            if writer:
                writer.close()
                await writer.wait_closed()
            await server.close()
            device.close()
            await device.wait_closed()
        assert service.worker.health(1).state == 'closed'
        assert service.viewer.address is None and not service.viewer._handlers
        assert server.recorder.file.closed
    asyncio.run(run())


def test_slow_robot_does_not_block_other_capture_or_service_publication():
    async def run():
        request = FakeCapture()
        gate = asyncio.Event()
        async def capture(identity, *_):
            if identity.robot_id == 1:
                await gate.wait()
            return Ok(Jpeg(identity, 1, time.monotonic_ns(), 4, 3, JPEG))
        request.action = capture
        worker = create_camera_worker(CameraConfig(), request)
        try:
            worker.update_address(IDENTITY, 'http://127.0.0.1/capture')
            worker.update_address(LegacyIdentity(2, 9), 'http://127.0.0.2/capture')
            slow, good = worker.subscribe(1), worker.subscribe(2)
            bus = Services(lambda _: None)
            events = []
            bus.subscribe('other', ('state',), events.append)
            await turns()
            for number in range(100):
                bus.publish('state', '000000000002', lambda: {'n': number})
            assert len(events) == 100 and not gate.is_set()
            assert isinstance(await good.next(deadline()), Ok)
            assert worker.health(1).inflight and worker.health(2).frames == 1
            assert await slow.next(deadline(.002)) == Error(Code.TIMEOUT)
            await bus.close()
        finally:
            await worker.close()
    asyncio.run(run())


def test_viewer_partial_start_and_many_stalled_connections_are_bounded():
    async def run():
        worker, request, _ = worker_fixture()
        viewer = Viewer(worker, 0)
        clients = []
        try:
            await viewer.start()
            blocker = Viewer(worker, viewer.address[1])
            with pytest.raises(OSError):
                await blocker.start()
            await blocker.close()
            for _ in range(24):
                clients.append(await asyncio.open_connection(*viewer.address[:2]))
            await turns()
            assert len(viewer._handlers) <= 16 and not request.calls
        finally:
            await viewer.close()
            for _, writer in clients:
                writer.close()
                try:
                    await writer.wait_closed()
                except OSError:
                    pass
            await worker.close()
        assert not viewer._handlers
    asyncio.run(run())


def test_overcap_inventory_fails_closed_during_replacement_and_disconnect():
    async def run():
        rows = [dict(robot_id='000000000001', session_id=7, connected=True, peer='127.0.0.1', capabilities=16)]
        ports, bus = runtime_ports(rows)
        request = FakeCapture()
        service = RuntimeService(ports, RuntimeOptions(True, 0), request)
        try:
            await service.start()
            sub = service.worker.subscribe(1)
            await turns()
            rows.extend(dict(robot_id=format(n, '012x'), session_id=7, connected=True, peer='127.0.0.1', capabilities=16) for n in range(2, 18))
            rows[0]['peer'] = '127.0.0.2'
            service._event(registry_event(1))
            assert service.worker.health(1).state == 'offline'
            assert service.worker._robots[1].binding is None and service.worker._robots[1].store.latest is None
            rows[0]['connected'] = False
            service._event(registry_event(1, connected=False))
            await turns()
            assert len(service._known) == len(service.worker.robot_ids()) == 1
            assert request.active == 0
            del rows[1:]
            rows[0]['connected'] = True
            service._event(registry_event(1))
            await turns()
            assert service.worker._robots[1].binding.url == 'http://127.0.0.2:80/capture'
        finally:
            await service.close()
            await bus.close()
    asyncio.run(run())

PAGE_HARNESS = r'''
const vm=require('vm'),assert=require('assert'),fs=require('fs');
const input=JSON.parse(fs.readFileSync(0,'utf8'));let now=0,seq=0,timers=new Map(),requests=0,decodes=0,liveUrls=new Map(),peakUrls=0,mode=input.mode;
const jpeg=Buffer.from(input.jpeg,'base64');
class Element{
 constructor(){this.children=[];this._value='';this.src='';this.textContent='';}
 get value(){return this.children.some(x=>x.value===this._value)?this._value:(this.children[0]?.value||'');}
 set value(v){this._value=v;}
 replaceChildren(){this.children=[];this._value='';}
 append(v){this.children.push(v);}
}
const elements=Object.fromEntries(['robot','view','status','play','pause'].map(x=>[x,new Element()]));
let decodeModes=[],hangingDecode=false,fetchGate=false;
function response(bytes,type,headers={},partial=false,hang=false,signal=null){
 let read=false;return {ok:true,headers:{get:n=>({'Content-Length':String(bytes.length),'Content-Type':type,'X-Host-Viewer-Instance':(mode==='host-restart'&&requests>=1?'b':'a').repeat(32),...headers}[n]??null)},
 body:{getReader(){return {releaseLock(){},async read(){if(hang){return await new Promise((resolve,reject)=>{signal.addEventListener('abort',()=>reject(Error('aborted')),{once:true});});}if(read)return {done:true};read=true;return {done:false,value:new Uint8Array(partial?bytes.subarray(0,bytes.length-1):bytes)};}}}}};
}
const context={console,Blob,Uint8Array,AbortController,BigInt,Promise,Error,JSON,Number,Array,encodeURIComponent,
 document:{getElementById:id=>elements[id],createElement:()=>({value:'',textContent:''})},window:{addEventListener(){}},
 setTimeout(fn,ms){const id=++seq;timers.set(id,{at:now+ms,fn});return id;},clearTimeout(id){timers.delete(id);},
 URL:{createObjectURL(blob){const url='blob:'+ ++seq;liveUrls.set(url,blob);peakUrls=Math.max(peakUrls,liveUrls.size);return url;},revokeObjectURL(url){liveUrls.delete(url);}},
 Image:class {set src(v){this._src=v;}decode(){decodes++;const kind=decodeModes.shift();if(kind==='fail')return Promise.reject(Error('decode'));if(kind==='hang'){hangingDecode=true;return new Promise(()=>{});}return Promise.resolve();}},
 async fetch(url,options){
  if(url==='/robots')return response(Buffer.from(JSON.stringify(mode==='roster-switch'&&requests>=1?[{key:'000000000002',connected:true}]:[{key:'000000000001',connected:true},{key:'000000000002',connected:true}])),'application/json');
  requests++;
  if(mode==='cooldown' && now<300000)return {ok:false};
  if(mode==='body-timeout' && requests===1)return response(jpeg,'image/jpeg',{'X-Host-Camera-Generation':'1','X-Camera-Frame-Id':'1'},false,true,options.signal);
  if(mode==='decode-timeout' && requests===1)decodeModes.push('hang');
  if(mode==='pause-replace' && requests===1)decodeModes.push('hang');
  if(mode==='partial-decode' && requests===3)decodeModes.push('fail');
  return response(jpeg,'image/jpeg',{'X-Host-Viewer-Instance':(mode==='host-restart'&&requests>=2?'b':'a').repeat(32),'X-Host-Camera-Generation':'1','X-Camera-Frame-Id':String(['host-restart','roster-switch'].includes(mode)?1:requests)},mode==='partial-decode'&&requests===2,false,options.signal);
 }};
vm.createContext(context);vm.runInContext(input.script,context);
async function flush(){for(let i=0;i<12;i++)await Promise.resolve();await new Promise(setImmediate);for(let i=0;i<12;i++)await Promise.resolve();}
async function step(){await flush();assert(timers.size,'expected bounded retry timer');assert(timers.size<=2,'unbounded timers');const [id,t]=[...timers].sort((a,b)=>a[1].at-b[1].at)[0];timers.delete(id);now=t.at;t.fn();await flush();}
function live(){return elements.status.textContent.startsWith('Live');}
(async()=>{
 if(mode==='cooldown'){
  for(let i=0;i<30&&!live();i++)await step();assert(live());assert(now>=300000);assert(requests<=16);assert.equal(vm.runInContext('failures',context),0);
 }else if(mode==='partial-decode'){
  await step();assert(live());const first=elements.view.src;
  await step();assert.equal(elements.view.src,first);assert(!live());assert.equal(decodes,1);
  await step();assert.equal(elements.view.src,first);assert.equal(decodes,2);assert(!live());
  await step();assert(live());assert.notEqual(elements.view.src,first);assert.equal(liveUrls.size,1);
 }else if(mode==='host-restart'||mode==='roster-switch'){
  await step();assert(live());const first=elements.view.src;await step();assert(live());assert.notEqual(elements.view.src,first);assert.equal(vm.runInContext('last',context),'1:1');
 }else if(mode==='pause-replace'){
  await step();assert(hangingDecode);assert.equal(requests,1);
  context.document.getElementById('robot').value='000000000002';elements.robot.onchange();await flush();
  await step();assert(live());assert.equal(requests,2);assert.equal(liveUrls.size,1);
  elements.pause.onclick();await flush();assert.equal(timers.size,0);assert.equal(vm.runInContext('running',context),false);
 }else{
  await step();assert(!live());assert.equal(requests,1);
  await step();assert(!live());assert.equal(requests,1); // absolute body/decode deadline
  await step();assert(live());assert.equal(requests,2);
 }
 assert(peakUrls<=2);elements.pause.onclick();await flush();assert.equal(timers.size,0);assert.equal(vm.runInContext('active',context),null);
 process.stdout.write('viewer:'+mode+' ok\n');
})().catch(e=>{console.error(e);process.exit(1)});
'''


@pytest.mark.parametrize('mode', ['cooldown', 'partial-decode', 'pause-replace', 'body-timeout', 'decode-timeout', 'host-restart', 'roster-switch'])
def test_actual_viewer_page_automatic_recovery_and_bounded_display(mode):
    import json
    import shutil
    import subprocess
    from rrv2.camera.page import PAGE
    node = shutil.which('node')
    assert node, 'Node.js test prerequisite missing; install declared Node runner'
    script = PAGE.split('<script>', 1)[1].split('</script>', 1)[0]
    result = subprocess.run([node, '-e', PAGE_HARNESS],
                            input=json.dumps(dict(script=script, mode=mode, jpeg=base64.b64encode(JPEG).decode())),
                            text=True, capture_output=True, timeout=10)
    assert result.returncode == 0, result.stderr
    assert result.stdout == f'viewer:{mode} ok\n'


def test_viewer_close_before_handler_first_turn_retires_socket():
    async def exercise():
        class Transport:
            aborted = False

            def abort(self):
                self.aborted = True

        class Writer:
            transport = Transport()

        worker = create_camera_worker(CameraConfig(), FakeCapture())
        viewer = Viewer(worker, 0)
        writer = Writer()
        viewer._accept(None, writer)
        assert len(viewer._handlers) == 1
        await viewer.close()  # no yield between admission and cancellation
        assert writer.transport.aborted and not viewer._handlers
        await worker.close()

    asyncio.run(exercise())


def test_viewer_disconnect_releases_subscription_within_bounded_poll():
    async def run():
        worker, request, clock = worker_fixture()
        worker.update_address(IDENTITY, 'http://127.0.0.1/capture')
        viewer = Viewer(worker, 0)
        writer = None
        try:
            await viewer.start()
            first = await local_get(viewer.address, '/frame/000000000001')
            cursor = first[1]['X-Host-Camera-Generation'] + ':' + first[1]['X-Camera-Frame-Id']
            reader, writer = await asyncio.open_connection(*viewer.address[:2])
            writer.write(f'GET /frame/000000000001?after={cursor} HTTP/1.1\r\nHost: 127.0.0.1:{viewer.address[1]}\r\n\r\n'.encode())
            await writer.drain()
            await turns(20)
            assert worker.health(1).subscribers == 1
            writer.close()
            await writer.wait_closed()
            async with asyncio.timeout(5):
                while worker.health(1).subscribers:
                    await asyncio.sleep(.02)
            assert len(request.calls) == 1 and worker.health(1).subscribers == 0
        finally:
            if writer:
                writer.close()
            await viewer.close()
            await worker.close()
    asyncio.run(run())


def test_external_worker_cancel_does_not_leave_or_restart_orphan_task():
    async def run():
        worker, request, _ = worker_fixture()
        worker.update_address(IDENTITY, 'http://127.0.0.1/capture')
        await turns()
        task = worker._robots[1].task
        task.cancel()
        await turns()
        assert worker._robots[1].task is None and worker.health(1).state == 'offline'
        await worker.close()
    asyncio.run(run())


def test_explicit_browser_client_uses_loopback_service_without_importing_worker():
    from rrv2.clients.camera.viewer import main, viewer_url
    opened = []
    assert main(['--port', '12345'], open_browser=lambda url: opened.append(url) or True) == 0
    assert opened == ['http://127.0.0.1:12345/']
    assert viewer_url() == 'http://127.0.0.1:8081/'
    assert main([], open_browser=lambda _: False) == 1
    for bad in (0, -1, 65536, True, '8081'):
        with pytest.raises(ValueError):
            viewer_url(bad)
