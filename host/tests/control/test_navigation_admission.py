import asyncio

from test_authority_completion import Peer, IDENTITY
from rrv2.protocol.types import Code, Error


def test_navigation_busy_preserves_retained_provider_after_timeout():
    async def run():
        peer = Peer()
        peer.gate.clear()
        assert not peer.core.navigation_busy(IDENTITY, peer)
        task = asyncio.create_task(peer.core.acquire(IDENTITY, 7))
        await peer.assigned.wait()
        assert peer.core.navigation_busy(IDENTITY, peer)
        assert not peer.core.navigation_busy(IDENTITY, object())
        assert await task == Error(Code.TIMEOUT)
        assert peer.core.navigation_busy(IDENTITY, peer)
        await peer.settle()
        assert not peer.core.navigation_busy(IDENTITY, peer)
    asyncio.run(run())


def test_acquire_notifies_only_after_admission_even_when_provider_fails():
    async def run():
        peer = Peer()
        notified = []
        assert await peer.core.acquire(IDENTITY, 0, suspend=lambda: notified.append(1)) == Error(Code.INVALID)
        assert notified == []
        peer.failure = Error(Code.FAILED)
        assert await peer.core.acquire(IDENTITY, 7, suspend=lambda: notified.append(1)) == Error(Code.FAILED)
        assert notified == [1]
        await peer.settle()
    asyncio.run(run())
