"""Actual acquisition/control paths with synthetic sessions; no physical claims."""
import asyncio
import time
import pytest
import fleet_protocol as wire
from rrv2.config import Profile
from rrv2.protocol.types import Ok, Error, Code
from rrv2.runtime.server import FleetServer, DEMO_TOKEN
from rrv2.runtime.session import Session


class Writer:
    def __init__(self): self.frames=[];self.closed=False
    def write(self, value): self.frames.append(value)
    async def drain(self): pass
    def close(self): self.closed=True
    async def wait_closed(self): pass


def robot(server):
    s=Session(1,7,Writer(),Profile(calibrated=True),15,'fake','fake',1,100,ready=True)
    s.last_state_at=time.monotonic()
    server.sessions[s.key]=s
    return s


def test_independent_mapping_and_recording_survive_motion_stop_and_each_release(tmp_path):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path);s=robot(server);sent=[]
        async def send(handle,op,*args,**kwargs):sent.append((op,args))
        server._send=send
        try:
            assert await server.control.set_demand(s.key,1,'mapping',1000)==Ok(None)
            assert await server.control.set_demand(s.key,2,'recording',1000)==Ok(None)
            await server.halt(s)
            assert s.sensors_on and [op for op,_ in sent]==[wire.SENSORS,wire.STOP]
            assert await server.control.release_demand(s.key,1)==Ok(None) and s.sensors_on
            assert await server.control.release_demand(s.key,2)==Ok(None) and not s.sensors_on
            assert sent[-1]==(wire.SENSORS,(0,))
        finally:
            server.control.demands.retire(server._control_handle(s))
            await server.close()
    asyncio.run(run())


def test_demand_bounds_and_expiry_do_not_depend_on_motion_controller(tmp_path):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path);s=robot(server)
        async def send(*args,**kwargs):pass
        server._send=send
        try:
            assert await server.control.set_demand(s.key,1,'mapping',5001)==Error(Code.INVALID)
            assert await server.control.set_demand(s.key,1,'mapping',100,min_rate_hz=1)==Error(Code.NOT_READY)
            for consumer in range(1,9):
                assert await server.control.set_demand(s.key,consumer,'mapping',100)==Ok(None)
            assert await server.control.set_demand(s.key,9,'viewer',100)==Error(Code.FULL)
            s.control.acknowledgment_fault=True
            await asyncio.sleep(.16)
            assert not s.sensors_on and not server.control.demands.peers
            assert s.control.controller is None and not s.writer.closed
        finally:
            server.control.demands.retire(server._control_handle(s))
            await server.close()
    asyncio.run(run())
