"""Async API-v1 client for independent clients, including standalone teleop.

Only connects to the authenticated host endpoint, never to a robot. All methods
return Ok/Error; a Grant is evidence, not an automatic renewal instruction.
"""
import asyncio
from collections import OrderedDict

from rrv2.protocol.types import Code, Error, Grant, Identity, Ok, Revision, Velocity
from .framing import MAX_REQUEST, MAX_RESPONSE, encode, read, write
from .service import Endpoint

REPLY_TIMEOUT = 2.
CONFIG_TIMEOUT = 15.


def grant(value):
    return Grant(Identity(**value['identity']), value['owner_id'], value['epoch'], value['expires_us'],
                 Revision(value['revision']['config_epoch'], value['revision']['calibration_revision'],
                          bytes.fromhex(value['revision']['active_hash'])))


class Client:
    def __init__(self, reader, writer, heartbeat_s):
        self.reader, self.writer = reader, writer
        self.closed = False
        self.serial = 0
        self.pending = {}
        self.operations = {}
        self.lock = asyncio.Lock()
        self.events = OrderedDict()
        self.event_bytes = self.dropped = 0
        self.wake = asyncio.Event()
        self.reader_task = asyncio.create_task(self._read())
        self.heartbeat_task = asyncio.create_task(self._heartbeat(heartbeat_s/3))

    async def _read(self):
        try:
            while not self.closed:
                result = await read(self.reader, MAX_RESPONSE)
                if 'event' in result:
                    key = (result['event'], result['snapshot']['topic'])
                    size = len(encode(result))
                    previous = self.events.pop(key, None)
                    if previous:
                        self.event_bytes -= previous[1]; self.dropped += 1
                    while self.events and (len(self.events)>=64 or self.event_bytes+size>262144):
                        _, removed=self.events.popitem(last=False);self.event_bytes-=removed[1];self.dropped+=1
                    if size<=262144:
                        self.events[key]=(result,size);self.event_bytes+=size;self.wake.set()
                else:
                    future = self.pending.pop(result['id'], None)
                    self.operations.pop(result['id'], None)
                    if future and not future.done():
                        future.set_result(Ok(result['value']) if result['ok'] else Error(Code(result['code'])))
        except (ValueError, KeyError, TypeError, OSError, asyncio.IncompleteReadError):
            pass
        finally:
            self._shutdown()

    def _shutdown(self):
        self.closed = True;self.writer.close();self.wake.set()
        for future in self.pending.values():
            if not future.done():future.set_result(Error(Code.CLOSED))
        self.pending.clear();self.operations.clear()

    async def _heartbeat(self, interval):
        try:
            while not self.closed:
                await asyncio.sleep(interval)
                async with self.lock:
                    await write(self.writer, encode(dict(id=0,op='heartbeat',args={})))
        except (OSError, TimeoutError):
            self._shutdown()

    async def request(self, operation, **args):
        if self.closed:return Error(Code.CLOSED)
        if any((op=='stop')==(operation=='stop') for op in self.operations.values()):return Error(Code.BUSY)
        if self.serial==2**64-1:return Error(Code.FULL)
        self.serial+=1;rid=self.serial
        try:packet=encode(dict(id=rid,op=operation,args=args),MAX_REQUEST)
        except (ValueError,TypeError,OverflowError):return Error(Code.INVALID)
        future=asyncio.get_running_loop().create_future();self.pending[rid]=future;self.operations[rid]=operation
        try:
            async with self.lock:
                await write(self.writer,packet)
            return await asyncio.wait_for(asyncio.shield(future), CONFIG_TIMEOUT if operation=='configure' else REPLY_TIMEOUT)
        except asyncio.CancelledError:
            self._shutdown();raise
        except TimeoutError:
            self._shutdown();return Error(Code.TIMEOUT)
        except OSError:
            self._shutdown();return Error(Code.CLOSED)

    async def list_robots(self):return await self.request('list_robots')
    async def subscribe(self,robot_id,topics):return await self.request('subscribe',robot_id=robot_id,topics=list(topics))
    async def unsubscribe(self,subscription):return await self.request('unsubscribe',subscription=subscription)
    async def next_event(self):
        while not self.events and not self.closed:
            self.wake.clear();await self.wake.wait()
        if not self.events:return Error(Code.CLOSED)
        _,(event,size)=self.events.popitem(last=False);self.event_bytes-=size
        return Ok(dict(event,client_dropped=self.dropped))
    async def acquire(self,robot_id,mode='manual',lease_ms=300,*,takeover=False):
        if mode!='manual':return Error(Code.UNSUPPORTED)
        result=await self.request('acquire',robot_id=robot_id,lease_ms=lease_ms,takeover=takeover)
        return Ok(grant(result.value)) if isinstance(result,Ok) else result
    async def renew(self,robot_id,authority,lease_ms=300):
        if type(authority) is not Grant or authority.identity.robot_id!=robot_id:return Error(Code.INVALID)
        result=await self.request('renew',robot_id=robot_id,epoch=authority.epoch,lease_ms=lease_ms)
        return Ok(grant(result.value)) if isinstance(result,Ok) else result
    async def drive(self,robot_id,authority,velocity,lease_ms=300):
        if type(authority) is not Grant or authority.identity.robot_id!=robot_id or type(velocity) is not Velocity:return Error(Code.INVALID)
        return await self.request('drive',robot_id=robot_id,epoch=authority.epoch,v_mps=velocity.v_mps,w_radps=velocity.w_radps,lease_ms=lease_ms)
    async def stop(self,robot_id):return await self.request('stop',robot_id=robot_id)
    async def release(self,robot_id,authority):
        if type(authority) is not Grant or authority.identity.robot_id!=robot_id:return Error(Code.INVALID)
        return await self.request('release',robot_id=robot_id,epoch=authority.epoch)
    async def demand(self,robot_id,ttl_ms=1000):return await self.request('demand',robot_id=robot_id,ttl_ms=ttl_ms)
    async def configure(self,robot_id,canonical,hash,*,transaction=1):
        if type(canonical) is not bytes or type(hash) is not bytes or len(hash)!=32:return Error(Code.INVALID)
        return await self.request('configure',robot_id=robot_id,canonical=canonical.hex(),hash=hash.hex(),transaction=transaction)
    async def configuration_result(self,ticket):return await self.request('configuration_result',ticket=ticket)
    async def reset(self,robot_id):return await self.request('reset',robot_id=robot_id)
    async def diagnostic_epochs(self):return await self.request('diagnostic_epochs')
    async def diagnostic_usage(self):return await self.request('diagnostic_usage')
    async def diagnostic_snapshot(self,epoch):return await self.request('diagnostic_snapshot',epoch=epoch)
    async def diagnostic_replay(self,epoch,after_id=0,limit=128):return await self.request('diagnostic_replay',epoch=epoch,after_id=after_id,limit=limit)
    async def close(self):
        self._shutdown()
        for task in (self.reader_task,self.heartbeat_task):task.cancel()
        await asyncio.gather(self.reader_task,self.heartbeat_task,return_exceptions=True)
        try:await self.writer.wait_closed()
        except OSError:pass


async def connect(endpoint,credential):
    if type(endpoint) is not Endpoint or endpoint.scheme!='rrv2-json' or endpoint.api_version!=1 or type(credential) is not str:
        return Error(Code.INVALID)
    writer=None
    try:
        host,port=endpoint.address.rsplit(':',1)
        if host!='127.0.0.1':return Error(Code.UNSUPPORTED)
        reader,writer=await asyncio.wait_for(asyncio.open_connection(host,int(port),limit=MAX_RESPONSE+4),2.)
        await write(writer,encode(dict(id=0,op='auth',args=dict(credential=credential)),MAX_REQUEST))
        reply=await asyncio.wait_for(read(reader,MAX_RESPONSE),2.)
        if not reply['ok']:
            writer.close();await writer.wait_closed();return Error(Code(reply['code']))
        return Ok(Client(reader,writer,reply['value']['heartbeat_s']))
    except (ValueError,TypeError,KeyError,OSError,TimeoutError,asyncio.IncompleteReadError):
        if writer:writer.close()
        return Error(Code.FAILED)
