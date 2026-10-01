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
