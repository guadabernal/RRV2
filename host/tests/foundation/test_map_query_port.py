"""Real runtime/factory proof for the inert numeric map-query boundary."""
import asyncio
from dataclasses import FrozenInstanceError, replace
import importlib
import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

HOST = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(HOST))
from rrv2.config import Profile
from rrv2.mapping import query as mapping_query
from rrv2.protocol.map_query import MapQueryPort, Readiness, Query, Occupancy, TileRequest, Tile
from rrv2.protocol.types import Code, Error, Ok
from rrv2.runtime.server import FleetServer, Session, DEMO_TOKEN

KEY = '000000000001'
QUERY = Query('map/one', 7, -1.0, 2.0, 2, 1, .02)
TILE = TileRequest('map/one', 7, -1, 2, 32)


class Writer:
    def close(self): pass
    async def wait_closed(self): pass
    def is_closing(self): return False
    def write(self, data): pass
    async def drain(self): pass


def add_robot(server, marker=1, mapped=True, robot_id=1):
    s = Session(robot_id, 7, Writer(), Profile(), 0, 'fake', '127.0.0.1', 1, 10)
    if mapped:
        s.map = SimpleNamespace(marker=marker)
    server.sessions[s.key] = s
    return s


def capture_services(monkeypatch):
    captured = []
    for name in ('navigation', 'camera', 'api'):
        module = importlib.import_module('rrv2.' + name + '.service')
        original = module.create_runtime_service
        def factory(ports, original=original, name=name):
            captured.append((name, ports))
            return original(ports)
        monkeypatch.setattr(module, 'create_runtime_service', factory)
    return captured


@pytest.mark.parametrize('kind,changes', [
    ('query', {'frame': ''}), ('query', {'frame': 'é'}), ('query', {'frame': 'a' * 65}),
    ('query', {'revision': True}), ('query', {'revision': 1 << 64}),
    ('query', {'width': 0}), ('query', {'height': 257}), ('query', {'width': 1.2}),
    ('query', {'resolution_m': 0}), ('query', {'resolution_m': float('inf')}),
    ('query', {'x0_m': float('nan')}), ('query', {'y0_m': 10 ** 400}),
    ('tile', {'x': 1 << 31}), ('tile', {'y': -(1 << 31) - 1}),
    ('tile', {'size_px': 0}), ('tile', {'size_px': 513}),
])
def test_query_inputs_reject_invalid_bounds(kind, changes):
    with pytest.raises(ValueError):
        replace(QUERY if kind == 'query' else TILE, **changes)


def test_values_are_bounded_immutable_and_preserve_exact_revisions():
    q = replace(QUERY, width=256, height=256, revision=(1 << 64) - 1)
    cells = b'\xff' * 65536
    value = Occupancy(q, cells, (1 << 64) - 1)
    assert value.query is q and value.cells is cells
    assert value.query.revision == value.transform_revision == (1 << 64) - 1
    with pytest.raises(FrozenInstanceError): value.transform_revision = 1
    with pytest.raises(FrozenInstanceError): value.query.width = 1
    for data in (bytearray(cells), cells + b'\xff', b'', b'\x65' * 65536):
        with pytest.raises(ValueError): Occupancy(q, data, 0)
    assert Occupancy(QUERY, b'\x00\x64', 0).cells == b'\x00\x64'
    t = Tile(replace(TILE, size_px=512), 'image/png', b'x' * (96 * 1024))
    with pytest.raises(FrozenInstanceError): t.request.x = 0
    for data in (b'', bytearray(b'x'), b'x' * (96 * 1024 + 1)):
        with pytest.raises(ValueError): Tile(TILE, 'image/png', data)
    with pytest.raises(ValueError): Tile(TILE, 'image/jpeg', b'x')
    class PretendsPng:
        def __eq__(self, value): return True
    with pytest.raises(ValueError): Tile(TILE, PretendsPng(), b'x')
    with pytest.raises(ValueError): Readiness(True, Code.NOT_READY, 0, 'map/one', 0)
    with pytest.raises(ValueError): Readiness(False, None, 0, 'map/one', 0)
    with pytest.raises(ValueError): Readiness(False, Code.NOT_READY, 0, 'map/one', 1 << 32)
    with pytest.raises(ValueError): MapQueryPort(None, lambda *a: None, lambda *a: None)


def test_actual_factories_get_isolated_query_ports_for_same_robot(tmp_path, monkeypatch):
    captured = capture_services(monkeypatch)
    factories = []
    def factory(lookup, inventory):
        factories.append(lookup)
        def ready(key):
            item = lookup(key)
            assert item.identity.robot_id == 1 and item.identity.session_id == 7
            assert not hasattr(item, 'writer') and not hasattr(item, 'odom')
            assert not hasattr(item.state, 'writer')
            return Ok(Readiness(True, None, item.state.map.marker, 'map/one', 0))
        return MapQueryPort(ready,
            lambda key, q: Ok(Occupancy(q, bytes([lookup(key).state.map.marker]) * (q.width*q.height), 7)),
            lambda key, q: Ok(Tile(q, 'image/png', bytes([lookup(key).state.map.marker]))))
    monkeypatch.setattr(mapping_query, 'create_query_service', factory)
    a, b = FleetServer(DEMO_TOKEN, capture_dir=tmp_path/'a'), FleetServer(DEMO_TOKEN, capture_dir=tmp_path/'b')
    async def scenario():
        await a.start('127.0.0.1', 0)
        await b.start('127.0.0.1', 0)
        try:
            sa, sb = add_robot(a, 3), add_robot(b, 9)
            assert len(factories) == 2 and factories[0] is not factories[1]
            pa, pb = a._map_queries, b._map_queries
            assert pa is not pb
            assert [(name, p.map_query is pa) for name, p in captured[:3]] == [(n, True) for n in ('navigation','camera','api')]
            assert all(p.map_query is pb for _, p in captured[3:])
            assert pa.readiness(KEY).value.revision == 3
            assert pb.readiness(KEY).value.revision == 9
            assert pa.occupancy(KEY, QUERY).value.cells == b'\x03\x03'
            assert pb.tile(KEY, TILE).value.bytes == b'\x09'
            sa.map.marker = 4
            assert pa.readiness(KEY).value.revision == 4
            assert pb.readiness(KEY).value.revision == 9
            assert factories[0](KEY).state is sa.mapping
            assert factories[1](KEY).state is sb.mapping
        finally:
            a.sessions.clear(); b.sessions.clear()
            await a.close(); await b.close()
        assert a._map_queries.readiness(KEY) == Error(Code.CLOSED)
    asyncio.run(scenario())


@pytest.mark.parametrize('operation', ['readiness', 'occupancy', 'tile'])
@pytest.mark.parametrize('change', ['replace', 'reset', 'remove', 'disconnect', 'map_replace', 'config', 'close'])
def test_current_instance_fences_discard_owner_result(tmp_path, monkeypatch, operation, change):
    server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
    def factory(lookup, inventory):
        def action(key, request=None):
            if change == 'replace': add_robot(server)  # same IDs: distinct generation still required
            elif change == 'reset': server._control_handle(server.sessions[key]).reset()
            elif change == 'remove': server.sessions.pop(key)
            elif change == 'disconnect': server.sessions[key].connected = False
            elif change == 'map_replace': server.sessions[key].map = SimpleNamespace(marker=2)
            elif change == 'config':
                from rrv2.config.schema import canonical_bytes
                from rrv2.config.snapshot import ConfigSnapshot
                from rrv2.protocol.types import Revision
                doc = json.loads((HOST / 'tests/fixtures/config/plus-bno085.resolved.json').read_text())
                raw = canonical_bytes(doc)
                cfg = ConfigSnapshot(1, Revision(1, doc['calibration']['revision'], hashlib.sha256(raw).digest()), raw, doc, 'active')
                server.sessions[key].bind_config(cfg)
            else: server.closing = True
            if operation == 'readiness': return Ok(Readiness(True, None, 7, 'map/one', 0))
            if operation == 'occupancy': return Ok(Occupancy(request, b'\x01\x01', 7))
            return Ok(Tile(request, 'image/png', b'x'))
        return MapQueryPort(action, action, action)
    monkeypatch.setattr(mapping_query, 'create_query_service', factory)
    async def scenario():
        await server.start('127.0.0.1', 0)
        try:
            add_robot(server)
            args = () if operation == 'readiness' else (QUERY if operation == 'occupancy' else TILE,)
            assert getattr(server._map_queries, operation)(KEY, *args) == Error(Code.CLOSED if change == 'close' else Code.STALE)
        finally:
            server.closing = False  # exercise real cleanup even after artificial close flag
            server.sessions.clear()
            await server.close()
    asyncio.run(scenario())


def test_reset_absent_map_fences_none_to_none_and_fresh_query_can_follow(tmp_path, monkeypatch):
    server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
    counter = []
    def factory(lookup, inventory):
        def ready(key):
            source = lookup(key)
            assert source.state.map is None
            if not counter:
                server._control_handle(server.sessions[key]).reset()
            counter.append(source.generation)
            return Ok(Readiness(False, Code.NOT_READY, 0, 'map/one', 0))
        return MapQueryPort(ready, lambda *a: None, lambda *a: None)
    monkeypatch.setattr(mapping_query, 'create_query_service', factory)
    async def scenario():
        await server.start('127.0.0.1', 0)
        try:
            s = add_robot(server, mapped=False)
            assert server._map_queries.readiness(KEY) == Error(Code.STALE)
            assert s.map is None
            assert server._map_queries.readiness(KEY).value.ready is False
            assert counter[0] is not counter[1]
        finally:
            server.sessions.clear(); await server.close()
    asyncio.run(scenario())


def test_defaults_unsupported_no_input_read_and_legacy_ports_compatible(tmp_path, monkeypatch):
    from rrv2.api.client import RuntimePorts, MapReader
    def unexpected(*a): raise AssertionError('inert factory read/rendered map')
    direct = mapping_query.create_query_service(unexpected, unexpected)
    assert direct.readiness(KEY) == direct.occupancy(KEY, QUERY) == direct.tile(KEY, TILE) == Error(Code.UNSUPPORTED)
    assert RuntimePorts(None, unexpected, unexpected, unexpected).map_query is None
    assert len(MapReader.__dataclass_fields__) == 2
    captured = capture_services(monkeypatch)
    server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
    async def scenario():
        await server.start('127.0.0.1', 0)
        try:
            assert server._map_queries.readiness(KEY) == Error(Code.NOT_READY)
            s = add_robot(server, mapped=False)
            before = dict(s.mapping.__dict__)
            assert server._map_queries.readiness(KEY) == Error(Code.UNSUPPORTED)
            assert server._map_queries.occupancy(KEY, QUERY) == Error(Code.UNSUPPORTED)
            assert server._map_queries.tile(KEY, TILE) == Error(Code.UNSUPPORTED)
            assert s.mapping.__dict__ == before and s.map is None
            assert all(p.map_query is server._map_queries for _, p in captured)
            assert len(server._services._listeners) == 0
        finally:
            server.sessions.clear(); await server.close()
    asyncio.run(scenario())


@pytest.mark.parametrize('bad', ['wrong_type', 'wrong_query', 'invalid_cells', 'exception', 'async', 'reentrant', 'detail', 'no_map'])
def test_malformed_failed_and_reentrant_callbacks_are_typed_redacted(tmp_path, monkeypatch, bad):
    server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
    def factory(lookup, inventory):
        def occupancy(key, q):
            if bad == 'wrong_type': return Ok({'grid': [1, 2]})
            if bad == 'wrong_query': return Ok(Occupancy(replace(q, revision=8), b'\0\0', 8))
            if bad == 'invalid_cells':
                result = Occupancy(q, b'\0\0', 7)
                object.__setattr__(result, 'cells', bytearray(b'\0\0'))
                return Ok(result)
            if bad == 'exception': raise RuntimeError('sensitive owner details')
            if bad == 'async':
                async def work(): raise AssertionError('must never run')
                return work()
            if bad == 'reentrant': return server._map_queries.occupancy(key, q)
            if bad == 'detail': return Error(Code.NOT_READY, 'sensitive owner details')
            return Ok(Occupancy(q, b'\0\0', 7))
        return MapQueryPort(lambda key: None, occupancy, lambda *a: None)
    monkeypatch.setattr(mapping_query, 'create_query_service', factory)
    async def scenario():
        await server.start('127.0.0.1', 0)
        try:
            add_robot(server, mapped=bad != 'no_map')
            result = server._map_queries.occupancy(KEY, QUERY)
            expected = {'reentrant': Code.BUSY, 'detail': Code.NOT_READY, 'no_map': Code.NOT_READY}.get(bad, Code.FAILED)
            assert result == Error(expected)
            assert 'sensitive' not in repr(result)
            for key in ('0'*12, '0000000000001', 'A'*12, '', 1):
                assert server._map_queries.occupancy(key, QUERY) == Error(Code.INVALID)
            assert server._map_queries.occupancy(KEY, {}) == Error(Code.INVALID)
        finally:
            server.sessions.clear(); await server.close()
    asyncio.run(scenario())


@pytest.mark.parametrize('mode', ['raise', 'invalid'])
def test_query_factory_failure_closes_real_listener_and_recorder(tmp_path, monkeypatch, mode):
    error = RuntimeError('factory failed')
    def factory(lookup, inventory):
        if mode == 'raise': raise error
        return object()
    monkeypatch.setattr(mapping_query, 'create_query_service', factory)
    server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
    async def scenario():
        with pytest.raises(RuntimeError if mode == 'raise' else ValueError) as caught:
            await server.start('127.0.0.1', 0)
        if mode == 'raise': assert caught.value is error
        assert not server.listener.is_serving()
        assert server.recorder.file.closed and server._services._closed
    asyncio.run(scenario())


def test_bounded_inventory_is_instance_local_and_retains_offline_maps(tmp_path, monkeypatch):
    providers = []
    def factory(lookup, inventory):
        providers.append((lookup, inventory))
        def readiness(key):
            source = lookup(key)
            # Future mapping policy decides offline readiness; runtime does not
            # erase static map availability merely because this link went away.
            return Ok(Readiness(True, None, source.state.map.marker, 'map/one', 0))
        return MapQueryPort(readiness, lambda *a: Error(Code.UNSUPPORTED), lambda *a: Error(Code.UNSUPPORTED))
    monkeypatch.setattr(mapping_query, 'create_query_service', factory)
    a, b = FleetServer(DEMO_TOKEN, capture_dir=tmp_path/'a'), FleetServer(DEMO_TOKEN, capture_dir=tmp_path/'b')
    async def scenario():
        await a.start('127.0.0.1', 0); await b.start('127.0.0.1', 0)
        try:
            first = add_robot(a, marker=3)
            add_robot(a, robot_id=2)
            add_robot(b, marker=8)
            add_robot(b, robot_id=3)
            la, ia = providers[0]; lb, ib = providers[1]
            old_keys = ia().value
            assert old_keys == (KEY, '000000000002') and type(old_keys) is tuple
            assert ib() == Ok((KEY, '000000000003'))
            assert la('000000000003') is lb('000000000002') is None
            first.connected = False
            offline = la(KEY)
            assert offline.connected is False and offline.state is first.mapping
            with pytest.raises(FrozenInstanceError): offline.connected = True
            assert ia().value == old_keys
            assert a._map_queries.readiness(KEY).value.revision == 3
            assert b._map_queries.readiness(KEY).value.revision == 8
            replacement = add_robot(a, marker=5)
            assert ia().value == old_keys
            assert la(KEY).generation is not offline.generation
            before_reset = la(KEY)
            a._control_handle(replacement).reset()
            assert ia().value == old_keys
            assert la(KEY).generation is not before_reset.generation
            a.sessions.pop('000000000002')
            assert ia() == Ok((KEY,)) and old_keys == (KEY, '000000000002')
            for robot in range(2, 17): add_robot(a, robot_id=robot)
            assert len(ia().value) == 16
            add_robot(a, robot_id=17)
            assert ia() == Error(Code.FULL)
            assert ib() == Ok((KEY, '000000000003'))
        finally:
            a.sessions.clear(); b.sessions.clear()
            await a.close(); await b.close()
        assert providers[0][1]() == Error(Code.CLOSED)
        assert providers[0][0](KEY) is None
    asyncio.run(scenario())
