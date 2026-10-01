"""Actual runtime publication adapter; no unmerged control implementation."""
import asyncio
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import time
import pytest
from test_negotiated_runtime import (ROOT,Peer,Writer,Profile,Session,FleetServer,DEMO_TOKEN,
    PolicyOptions,connect,finish_upgrade,V)
from rrv2.config import runtime as config_runtime
from rrv2.config.snapshot import ConfigSnapshot
from rrv2.config.schema import canonical_bytes
from rrv2.protocol.types import Revision,Identity,Code,Error,Ok

def snapshot(epoch=0,robot=1):
    doc=json.loads((ROOT/'host/tests/fixtures/config/plus-bno085.resolved.json').read_text())
    doc['identity']['robot_key']=f'{robot:012x}'
    raw=canonical_bytes(doc)
    return ConfigSnapshot(robot,Revision(epoch,doc['calibration']['revision'],hashlib.sha256(raw).digest()),
                          raw,doc,'active' if epoch else 'validated')

def test_atomic_typed_publication_without_legacy_ready_and_reentrancy(tmp_path,monkeypatch):
    first,active=snapshot(),snapshot(1)
    monkeypatch.setattr(config_runtime,'snapshot_for',lambda _:first)
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path,protocol_options=PolicyOptions('prefer_v2'))
        reader,writer,task=await connect(server)
        try:
            s=await finish_upgrade(server,reader,writer)
            callback=server._control_handle(s).activate_config
            assert not s.ready and s.config_snapshot is first
            # Preparation reentrancy is rejected before any nested binding.
            prepare=s.mapping.prepare_config;observed=[]
            def reenter(value):
                observed.append(callback(active,V.identity))
                assert s.config_snapshot is s.estimation.config_snapshot is s.mapping.config_snapshot is first
                return prepare(value)
            monkeypatch.setattr(s.mapping,'prepare_config',reenter)
            assert callback(active,V.identity)==Ok(None)
            assert observed==[Error(Code.BUSY)]
            assert s.config_snapshot is s.estimation.config_snapshot is s.mapping.config_snapshot is active
            assert not s.ready and s.controller is None
            server._control_handle(s).mark_ready()
            assert server._control_handle(s).ready
            # No-argument path still reloads the source and keeps its old barrier.
            monkeypatch.setattr(s.mapping,'prepare_config',prepare)
            assert callback()==Ok(None)
            assert s.config_snapshot is first
        finally:
            reader.feed_eof();await task;await server.close()
    asyncio.run(run())

@pytest.mark.parametrize('case',['missing','wrong_robot','wrong_boot','staged','identity_only','moving','stale_state','pending','prepare','publishing','replaced','disconnected'])
def test_failed_publication_leaves_all_owners_unchanged(tmp_path,monkeypatch,case):
    first,active=snapshot(),snapshot(1)
    monkeypatch.setattr(config_runtime,'snapshot_for',lambda _:first)
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path,protocol_options=PolicyOptions('prefer_v2'))
        reader,writer,task=await connect(server)
        try:
            s=await finish_upgrade(server,reader,writer)
            callback=server._control_handle(s).activate_config
            cfg,identity=active,V.identity
            expected=Code.INVALID
            if case=='missing':identity=None
            elif case=='wrong_robot':cfg=snapshot(1,2)
            elif case=='wrong_boot':identity=Identity(1,100,10);expected=Code.STALE
            elif case=='staged':cfg=first
            elif case=='identity_only':cfg=None
            elif case=='moving':s.state['pwm_left']=1;expected=Code.NOT_READY
            elif case=='stale_state':s.last_state_at-=1;expected=Code.NOT_READY
            elif case=='pending':s.pending[99]=(1,time.monotonic(),'test');expected=Code.NOT_READY
            elif case=='prepare':
                def fail(_):raise ValueError('private failure')
                monkeypatch.setattr(s.mapping,'prepare_config',fail);expected=Code.FAILED
            elif case=='publishing':server._services._publishing=True;expected=Code.BUSY
            elif case=='replaced':server.registry.register(Session(1,11,Writer(),Profile(),3,'replacement','fake',1,0));expected=Code.STALE
            elif case=='disconnected':s.connected=False;expected=Code.STALE
            assert callback(cfg,identity)==Error(expected)
            assert s.config_snapshot is s.estimation.config_snapshot is s.mapping.config_snapshot is first
            assert not server._config_publication
            if case=='replaced':assert server.sessions[s.key].config_snapshot is first
        finally:
            server._services._publishing=False
            reader.feed_eof();await task;await server.close()
    asyncio.run(run())

def test_delayed_completion_cannot_publish_to_replacement(tmp_path,monkeypatch):
    first,active=snapshot(),snapshot(1)
    monkeypatch.setattr(config_runtime,'snapshot_for',lambda _:first)
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path,protocol_options=PolicyOptions('prefer_v2'))
        reader,writer,task=await connect(server)
        try:
            s=await finish_upgrade(server,reader,writer)
            callback=server._control_handle(s).activate_config;identity=V.identity
            gate=asyncio.Event()
            async def late():await gate.wait();return callback(active,identity)
            completion=asyncio.create_task(late())
            replacement=Session(1,10,Writer(),Profile(),3,'reused-session','fake',1,0)
            server.registry.register(replacement)
            gate.set();assert await completion==Error(Code.STALE)
            assert replacement.config_snapshot is s.config_snapshot is first
        finally:
            reader.feed_eof();await task;await server.close()
    asyncio.run(run())
