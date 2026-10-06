"""Version-aware, synthetic wire helpers for protocol tests; no runtime activation."""
from dataclasses import dataclass
import struct
import fleet_protocol as legacy
from rrv2.protocol.contracts import Frame, Offer, UPGRADE_CAPABILITY
from rrv2.protocol.types import Identity, LegacyIdentity

@dataclass(frozen=True)
class Peer:
    robot_id: int = 1
    session_id: int = 10
    boot_id: int = 99
    version: int = 1
    @property
    def identity(self):
        return (Identity(self.robot_id,self.boot_id,self.session_id) if self.version==2 else
                LegacyIdentity(self.robot_id,self.session_id))
    def frame(self,kind,seq,payload=b'',uptime=100):
        return Frame(kind,self.robot_id,self.session_id,seq,uptime,payload,self.version,self.boot_id if self.version==2 else 0)
    def hello(self,token=bytes(32),capabilities=3,upgrade=False):
        if self.version!=1:raise ValueError('discovery is always legacy')
        return self.frame(1,1,legacy.HELLO_DATA.pack(capabilities|(UPGRADE_CAPABILITY if upgrade else 0),token,b'synthetic-peer'))
    def ack(self,seq,command,status=0):return self.frame(4,seq,struct.pack('<IB',command,status))
    def command(self,seq,opcode,token=bytes(32)):
        if self.version!=1:raise ValueError('use typed v2 request codec')
        return self.frame(5,seq,legacy.COMMAND_DATA.pack(opcode,0,0,0,token))
    def offer(self,seq,supported=1,required=0):return self.frame(8,seq,Offer(2,2,supported,required).encode())

class Writer:
    """In-memory asyncio writer with an explicit bounded-test drain barrier."""
    def __init__(self):
        self.frames=[];self.closed=False;self.gate=None;self.trace=[]
    def get_extra_info(self,name):return self if name=='socket' else ('127.0.0.1',1234)
    def setsockopt(self,*args):pass
    def write(self,data):
        from rrv2.protocol.contracts import decode_frame
        self.frames.append(decode_frame(data,allow_v2=True));self.trace.append('write')
    async def drain(self):
        self.trace.append('drain')
        if self.gate:await self.gate.wait()
        self.trace.append('drained')
    def close(self):self.closed=True
    def is_closing(self):return self.closed
    async def wait_closed(self):pass

async def until(predicate):
    import asyncio
    async with asyncio.timeout(3):
        while not predicate():await asyncio.sleep(.001)


def assert_estimation_lifecycle(module, estimation, config, identity, acquisition_id, acquired_us):
    """Exact inert/implemented post-activation expectations, never a test skip."""
    from rrv2.protocol.features import Estimate
    version = getattr(module, 'ESTIMATION_LIFECYCLE_VERSION', 0)
    assert type(version) is int and version in (0, 1), 'unknown estimation lifecycle version'
    value = estimation.snapshot_estimate()
    if version == 0:
        assert value is None
        return
    assert type(value) is Estimate and value.__dataclass_params__.frozen
    assert estimation.config_snapshot is config and estimation.snapshot_estimate() is value
    assert value.stamp.identity == identity and value.stamp.revision == config.revision
    assert value.stamp.stream == 'state' and value.stamp.acquisition_id == acquisition_id
    assert value.stamp.acquired_us == acquired_us and value.stamp.serialized_ms == 100
    assert value.stamp.received_ns is not None and value.stamp.received_ns > 0
    assert value.status == 'uncertain' and value.odom_epoch > 0
    assert (value.pose.x_m, value.pose.y_m, value.pose.yaw_rad) == (0, 0, 0)
    assert (value.velocity.v_mps, value.velocity.w_radps) == (0, 0)
