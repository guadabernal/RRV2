import asyncio
import json
import os
import socket
import struct
import time

import pytest

import rrv2.workers as workers
from rrv2.protocol.types import Code, Ok


def receive(sock, size):
    raw = bytearray()
    while len(raw) < size:
        part = sock.recv(size - len(raw))
        if not part:
            raise EOFError
        raw.extend(part)
    return bytes(raw)


def scripted_peer(sock, factory, options, source_incarnation=None):
    mode, size = options['mode'], options['size']
    try:
        readiness = struct.pack('>I', 1) + (b'X' if mode == 'bad_readiness' else b'R')
        if mode == 'fragmented':
            for value in readiness:
                sock.sendall(bytes([value]))
                time.sleep(.005)
        else:
            sock.sendall(readiness)
        if mode == 'bad_readiness':
            time.sleep(2)
            return
        while True:
            request_size = struct.unpack('>I', receive(sock, 4))[0]
            receive(sock, request_size)
            header = struct.pack('>I', size)
            if mode in ('header_only', 'zero', 'malformed'):
                sock.sendall(header)
                time.sleep(2)
                return
            if mode == 'fragmented_header_only':
                for value in header:
                    sock.sendall(bytes([value]))
                    time.sleep(.005)
                time.sleep(2)
                return
            if mode.startswith('eof_'):
                sock.sendall(header[:2] if mode == 'eof_header' else header + b'x')
                sock.shutdown(socket.SHUT_WR)
                time.sleep(2)
                return
            if mode == 'fragmented':
                for value in header:
                    sock.sendall(bytes([value]))
                    time.sleep(.005)
                for start in range(0, size, 8192):
                    sock.sendall(b'x' * min(8192, size - start))
                    time.sleep(.005)
            else:
                sock.sendall(header + b'x' * size)
    except (EOFError, BrokenPipeError, ConnectionResetError):
        pass
    finally:
        sock.close()


class ObservedWorker(workers.Worker):
    def __init__(self, *args, **kwargs):
        self.turn = 0
        self.receive_bytes = {}
        self.send_bytes = {}
        self.complete_headers = []
        self.peak = self.payload_bytes = self.receive_calls = 0
        self.failure = None
        super().__init__(*args, **kwargs)
        self.parent = ObservedSocket(self.parent, self)

    def _pump(self):
        self.turn += 1
        try:
            return super()._pump()
        except Exception as error:
            self.failure = type(error).__name__
            raise


class ObservedSocket:
    def __init__(self, sock, owner):
        self.sock, self.owner = sock, owner

    def __getattr__(self, name):
        return getattr(self.sock, name)

    def send(self, raw):
        amount = self.sock.send(raw)
        owner = self.owner
        owner.send_bytes[owner.turn] = owner.send_bytes.get(owner.turn, 0) + amount
        return amount

    def recv(self, size):
        raw = self.sock.recv(size)
        owner = self.owner
        owner.receive_calls += 1
        owner.receive_bytes[owner.turn] = owner.receive_bytes.get(owner.turn, 0) + len(raw)
        owner.peak = max(owner.peak, len(owner.incoming) + len(raw))
        if owner.expected is None and len(owner.incoming) + len(raw) == 4:
            owner.complete_headers.append(owner.turn)
        elif owner.expected is not None:
            owner.payload_bytes += len(raw)
        return raw


@pytest.mark.parametrize('mode,size,limit,failed', (
    ('coalesced', 31, 65536, False),
    ('fragmented', 65536, 65536, False),
    ('boundary', 65536, 65536, False),
    ('default', 4 * 1024 * 1024, None, False),
    ('hostile', 262144, 65536, True),
    ('header_only', 65537, 65536, True),
    ('fragmented_header_only', 65537, 65536, True),
    ('zero', 0, 65536, True),
    ('malformed', 2**32 - 1, 65536, True),
    ('eof_header', 31, 65536, True),
    ('eof_payload', 31, 65536, True),
    ('bad_readiness', 1, 65536, True),
))
def test_actual_child_receive_boundary(monkeypatch, tmp_path, mode, size, limit, failed):
    monkeypatch.setattr(workers, 'child_loop', scripted_peer)

    async def scenario():
        results, result_turns = [], []
        grants = workers.Grants(1)

        def received(raw):
            results.append(raw)
            result_turns.append(owner.turn)

        kwargs = {} if limit is None else {'incoming_limit': limit}
        owner = ObservedWorker(None, dict(mode=mode, size=size), received, entries=2,
                               timeout=3. if mode == 'default' else 1.,
                               startup_timeout=2., grants=grants, **kwargs)
        pid = owner.process.pid
        try:
            assert type(owner.submit(b'first')) is Ok
            assert type(owner.submit(b'second')) is Ok
            assert owner.submit(b'third').code is Code.FULL
            deadline = time.monotonic() + 4
            while not owner.failed and len(results) < 2 and time.monotonic() < deadline:
                assert owner.inventory['entries'] <= 2
                assert owner.inventory['bytes'] <= owner.byte_limit
                assert len(grants.active) <= 1
                await asyncio.sleep(.001)
            assert owner.failed == failed
            assert max(owner.receive_bytes.values()) <= workers.TURN_BYTES
            assert max(owner.send_bytes.values(), default=0) <= workers.TURN_BYTES
            assert owner.peak <= max(4, limit or workers.FRAME_BYTES)
            if failed:
                assert results == []
                assert owner.failure == ('EOFError' if mode.startswith('eof_') else 'ValueError')
                assert owner.submit(b'later').code is Code.CLOSED
                if mode in ('hostile', 'header_only', 'fragmented_header_only', 'zero', 'malformed'):
                    assert owner.payload_bytes == 1
                    assert owner.peak <= 4
            else:
                assert owner.ready and not owner.busy
                assert results == [b'x' * size, b'x' * size]
                assert owner.inventory['entries'] == owner.inventory['bytes'] == 0
                assert grants.active == set()
                if mode == 'coalesced':
                    assert all(turn in owner.complete_headers for turn in result_turns)
                    assert owner.send_bytes.get(result_turns[0], 0) == len(b'second') + 4
        finally:
            owner.retire()
            settled = await owner.settle(time.monotonic() + 1.)
            assert settled.settled
            assert owner.process.exitcode is not None and owner.task.done()
            with pytest.raises(ProcessLookupError):
                os.kill(pid, 0)
            (tmp_path / 'process.json').write_text(json.dumps(dict(pid=pid,
                exitcode=owner.process.exitcode, pid_absent=True, peak_receive_bytes=owner.peak,
                failure=owner.failure,
                max_turn_bytes=max(owner.receive_bytes.values(), default=0),
                payload_bytes=owner.payload_bytes, result_turns=result_turns,
                complete_header_turns=owner.complete_headers, inventory=owner.inventory)))
    asyncio.run(scenario())


@pytest.mark.parametrize('limit', (0, -1, True, 1.5, None, 4 * 1024 * 1024 + 1))
def test_invalid_receive_policy_refuses_before_loop_or_resources(monkeypatch, limit):
    def forbidden(*args, **kwargs):
        raise AssertionError('resource creation attempted')
    monkeypatch.setattr(workers.socket, 'socketpair', forbidden)
    monkeypatch.setattr(workers.multiprocessing, 'get_context', forbidden)
    with pytest.raises(ValueError, match='incoming payload limit'):
        workers.Worker(None, {}, None, incoming_limit=limit)
