"""Actual runtime and public negotiated peers; no hardware or private policy edits."""
import asyncio
from dataclasses import replace
from pathlib import Path
import sys

import pytest
import fleet_protocol as wire
from rrv2.runtime.server import FleetServer, DEMO_TOKEN
from rrv2.protocol.negotiation import PolicyOptions
from rrv2.config import Profile
from rrv2.protocol.types import Ok, Error, Code

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'fixtures/wire'))
from peers import Peer, Writer, until


async def connect(server, peer=Peer(), *, upgrade=True, token=DEMO_TOKEN.encode(), uptime=100):
    reader, writer = asyncio.StreamReader(), Writer()
    task = asyncio.create_task(server._accept(reader, writer))
    reader.feed_data(replace(peer.hello(token, upgrade=upgrade), uptime_ms=uptime).encode())
    await until(lambda: writer.frames or writer.closed)
    return reader, writer, task


async def prove(link, peer=Peer(), *, confirm=True):
    reader, writer, _ = link
    v2 = replace(peer, version=2)
    reader.feed_data(peer.ack(2, 1).encode())
    await until(lambda: len(writer.frames) >= 2 or writer.closed)
    assert writer.frames[-1].payload[0] == wire.STOP
    reader.feed_data(peer.frame(wire.STATE, 3, bytes(20)).encode() + peer.ack(4, 2).encode())
    await until(lambda: len(writer.frames) >= 3 or writer.closed)
    assert writer.frames[-1].payload[0] == 6
    reader.feed_data(peer.ack(5, 3).encode() + v2.offer(6, 0).encode())
    await until(lambda: len(writer.frames) >= 4 or writer.closed)
    assert writer.frames[-1].kind == 8
    if confirm:
        reader.feed_data(v2.ack(7, 4).encode())


async def active(server, peer=Peer()):
    link = await connect(server, peer)
    await prove(link, peer)
    await until(lambda: server.transport.negotiated_identity(server.sessions[wire.robot_key(peer.robot_id)]) == replace(peer, version=2).identity)
    return link, server.sessions[wire.robot_key(peer.robot_id)]


async def finish(server, *links):
    for reader, writer, task in links:
        reader.feed_eof()
        if writer.gate:
            writer.gate.set()
    await asyncio.gather(*(link[2] for link in links), return_exceptions=True)
    await server.close()


@pytest.mark.parametrize('boot,session,uptime,relation', [(99, 10, 101, 'same_boot'), (99, 11, 1, 'same_boot'), (100, 10, 0, 'changed_boot')])
def test_actual_authenticated_replacement_fresh_owners_and_no_redrive(tmp_path, boot, session, uptime, relation):
    async def run():
        server = FleetServer(DEMO_TOKEN, profiles={wire.robot_key(1): Profile(calibrated=True)},
                             capture_dir=tmp_path, protocol_options=PolicyOptions('prefer_v2'))
        first, old = await active(server)
        old.odom.pose.x_m = 4
        old.map.rays = 12
        old.trajectory.append((4, 0))
        old.uptime_ms = 2**32 - 1
        generation = server.transport.connection_generation(old).value
        peer = Peer(boot_id=boot, session_id=session)
        new = await connect(server, peer, uptime=uptime)
        try:
            assert server.sessions[old.key] is old and old.connected
            await prove(new, peer)
            await until(lambda: server.sessions[old.key] is not old)
            current = server.sessions[old.key]
            assert server.transport.negotiated_identity(current) == replace(peer, version=2).identity
            assert server.transport.connection_generation(current).value > generation
            assert server.transport.connection_generation(old) == Error(Code.STALE)
            assert not old.connected and first[1].closed
            assert current.odom is not old.odom and current.map is not old.map
            assert current.odom.pose.x_m == 0 and current.map.rays == 0 and not current.trajectory
            assert current.controller is None and not current.ready and not current.speed_mode
            assert current.goal is current.explorer is current.resume_explore is None
            assert not current.resume_sensors and current.config_snapshot is None
            event = current._recovery_event.data
            assert event['boot_relation'] == relation and event['continuity'] == 'fresh'
            assert event['previous_identity']['boot_id'] == 99
            assert [frame.payload[0] for frame in new[1].frames if frame.kind == wire.COMMAND] == [wire.WELCOME, wire.STOP, 6]
        finally:
            await finish(server, first, new)
    asyncio.run(run())


@pytest.mark.parametrize('failure', ['token', 'legacy', 'nack', 'boot', 'replay', 'unconfirmed', 'prepare'])
def test_rejected_candidate_leaves_existing_connection_untouched(tmp_path, failure):
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path, protocol_options=PolicyOptions('prefer_v2'))
        first, old = await active(server)
        baseline = len(first[1].frames)
        if failure == 'prepare':
            server.transport.hooks.prepare_recovery = lambda *args: Error(Code.INVALID)
        new = await connect(server, upgrade=failure != 'legacy', token=bytes(32) if failure == 'token' else DEMO_TOKEN.encode())
        try:
            if failure in ('nack', 'replay'):
                new[0].feed_data(Peer().ack(2 if failure == 'nack' else 1, 1, 1 if failure == 'nack' else 0).encode())
            elif failure in ('unconfirmed', 'prepare', 'boot'):
                await prove(new, confirm=failure == 'prepare')
                if failure == 'boot':
                    new[0].feed_data(Peer(version=2, boot_id=123).ack(7, 4).encode())
                if failure == 'unconfirmed':
                    assert server.sessions[old.key] is old
                    new[0].feed_eof()
            await until(lambda: new[1].closed)
            assert server.sessions[old.key] is old and old.connected
            assert server.transport.negotiated_identity(old) == Peer(version=2).identity
            assert len(first[1].frames) == baseline and not first[1].closed
            assert old._transport_cleanup is None
        finally:
            await finish(server, first, new)
    asyncio.run(run())


def test_v1_active_duplicate_still_rejected(tmp_path):
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
        first = await connect(server, upgrade=False)
        old = server.sessions[wire.robot_key(1)]
        duplicate = await connect(server)
        try:
            assert duplicate[1].closed and not duplicate[1].frames
            assert server.sessions[old.key] is old and old.connected
        finally:
            await finish(server, first, duplicate)
    asyncio.run(run())


def test_default_uncalibrated_replacement_has_no_map_owner_to_alias(tmp_path):
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path, protocol_options=PolicyOptions('prefer_v2'))
        first, old = await active(server)
        new = await connect(server)
        try:
            assert old.map is None
            await prove(new)
            await until(lambda: new[1].closed or server.sessions[old.key] is not old)
            current = server.sessions[old.key]
            assert current is not old, 'REQ-T08b-2: absent optional maps must not reject recovery'
            assert current.map is None and current.mapping is not old.mapping
            assert not current.ready and current.controller is None
        finally:
            await finish(server, first, new)
    asyncio.run(run())
