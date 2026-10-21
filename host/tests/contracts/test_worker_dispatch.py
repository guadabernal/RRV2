from collections import deque
import socket
import struct
import time
from types import SimpleNamespace

import pytest

from rrv2.protocol.types import Code, Ok
from rrv2.workers import FRAME_BYTES, TURN_BYTES, Grants, Worker


def frame(raw):
    return struct.pack('>I', len(raw)) + raw


@pytest.fixture
def peers():
    sockets = []

    def create(*, grants=None, ready=True):
        owner = Worker.__new__(Worker)
        owner.queue = deque()
        owner.queued_bytes = 0
        owner.entries, owner.byte_limit = 3, FRAME_BYTES
        owner.result = lambda raw: None
        owner.timeout = owner.startup_timeout = 10
        owner.grants = grants
        owner.sent, owner.offset = b'', 0
        owner.incoming = bytearray()
        owner.incoming_limit = FRAME_BYTES
        owner.expected = None
        owner.ready = ready
        owner.busy = owner.failed = owner.retired = False
        owner.dropped = 0
        owner.started = owner.dispatched = time.monotonic()
        owner.process = SimpleNamespace(exitcode=None)
        owner.parent, peer = socket.socketpair()
        owner.parent.setblocking(False)
        peer.setblocking(False)
        sockets.extend((owner.parent, peer))
        return owner, peer

    yield create
    for sock in sockets:
        sock.close()


def empty(peer):
    with pytest.raises(BlockingIOError):
        peer.recv(TURN_BYTES)


def test_partial_readiness_never_dispatches_before_complete_frame(peers):
    owner, peer = peers(ready=False)
    assert type(owner.submit(b'first')) is Ok
    for value in frame(b'R')[:-1]:
        peer.sendall(bytes([value]))
        owner._pump()
        empty(peer)
    peer.sendall(b'R')
    owner._pump()
    assert peer.recv(TURN_BYTES) == frame(b'first')


@pytest.mark.parametrize('action', ('submit', 'retire', 'drain', 'raise'))
def test_response_callback_controls_successor_and_accounting(peers, action):
    owner, peer = peers()
    owner.byte_limit = len(frame(b'first')) + len(frame(b'second'))
    assert type(owner.submit(b'first')) is Ok
    assert type(owner.submit(b'second')) is Ok
    assert owner.submit(b'next').code is Code.FULL
    owner._pump()
    assert peer.recv(TURN_BYTES) == frame(b'first')
    callback = []

    def received(raw):
        callback.append(raw)
        assert owner.inventory['entries'] == 1
        assert owner.inventory['bytes'] == len(frame(b'second'))
        if action == 'submit':
            assert type(owner.submit(b'next')) is Ok
            assert owner.submit(b'large').code is Code.FULL
        elif action == 'raise':
            raise RuntimeError('callback failed')
        else:
            owner.retire(drain=action == 'drain')
            assert owner.submit(b'next').code is Code.CLOSED

    owner.result = received
    peer.sendall(frame(b'done'))
    if action == 'raise':
        with pytest.raises(RuntimeError, match='callback failed'):
            owner._pump()
    else:
        owner._pump()
    assert callback == [b'done']
    if action in ('retire', 'raise'):
        empty(peer)
        assert owner.inventory['entries'] == (action == 'raise')
    else:
        assert peer.recv(TURN_BYTES) == frame(b'second')
        assert owner.inventory['entries'] == (2 if action == 'submit' else 1)
        assert owner.inventory['bytes'] == len(frame(b'second')) + (8 if action == 'submit' else 0)
        owner.result = callback.append
        peer.sendall(frame(b'done2'))
        owner._pump()
        if action == 'submit':
            assert peer.recv(TURN_BYTES) == frame(b'next')
        else:
            empty(peer)
            assert owner.inventory['bytes'] == 0


def test_partial_response_holds_grant_and_queued_successor(peers):
    grants = Grants(1)
    first, first_peer = peers(grants=grants)
    second, second_peer = peers(grants=grants)
    for owner in (first, second):
        owner.submit(b'one')
        owner.submit(b'two')
        owner._pump()
    assert first_peer.recv(TURN_BYTES) == frame(b'one')
    empty(second_peer)
    first_peer.sendall(frame(b'done')[:-1])
    first._pump()
    second._pump()
    empty(first_peer)
    empty(second_peer)
    assert grants.active == {first}
    first_peer.sendall(b'e')
    first._pump()
    empty(first_peer)
    second._pump()
    assert second_peer.recv(TURN_BYTES) == frame(b'one')
    assert grants.active == {second}
    second_peer.sendall(frame(b'done'))
    second._pump()
    empty(second_peer)
    first._pump()
    assert first_peer.recv(TURN_BYTES) == frame(b'two')
    assert grants.active == {first}


def test_large_successor_sends_one_budget_and_retains_charge(peers):
    owner, peer = peers()
    large = b'x' * (TURN_BYTES + 17)
    owner.submit(b'first')
    owner.submit(large)
    owner._pump()
    assert peer.recv(TURN_BYTES) == frame(b'first')
    peer.sendall(frame(b'done'))
    owner._pump()
    received = bytearray()
    for _ in range(32):
        part = peer.recv(TURN_BYTES * 2)
        assert 0 < len(part) <= TURN_BYTES
        received.extend(part)
        empty(peer)
        assert owner.inventory['bytes'] == len(frame(large))
        if len(received) == len(frame(large)):
            break
        owner._pump()
    assert bytes(received) == frame(large)
    assert owner.inventory['bytes'] == len(frame(large))
    peer.sendall(frame(b'done'))
    owner._pump()
    assert owner.inventory['bytes'] == owner.inventory['entries'] == 0


@pytest.mark.parametrize('ready', (False, True))
def test_startup_and_partial_operation_keep_deadlines(peers, ready):
    owner, peer = peers(ready=ready)
    owner.submit(b'first')
    owner._pump()
    if ready:
        assert peer.recv(TURN_BYTES) == frame(b'first')
        peer.sendall(frame(b'done')[:-1])
        owner.dispatched -= owner.timeout + 1
    else:
        peer.sendall(frame(b'R')[:-1])
        owner.started -= owner.startup_timeout + 1
    with pytest.raises(TimeoutError):
        owner._pump()
    empty(peer)
