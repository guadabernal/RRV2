"""Async API-v1 client for independent clients, including standalone teleop.

Only connects to the authenticated host endpoint, never to a robot. All methods
return Ok/Error; a Grant is evidence, not an automatic renewal instruction.
"""
import asyncio
from collections import OrderedDict

from rrv2.protocol.types import Code, Error, Ok, Velocity
from .framing import MAX_REQUEST, MAX_RESPONSE, encode, read, write
from .service import Endpoint
from .grants import ClientGrant, decode as grant

REPLY_TIMEOUT = 2.
CONFIG_TIMEOUT = 15.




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
        self.sensor_loss = OrderedDict()
        self.archived_sensor_loss = OrderedDict()
        self.unattributed_sensor_loss = dict(replaced=0, evicted=0, rejected=0)
        self.wake = asyncio.Event()
        self.reader_task = asyncio.create_task(self._read())
        self.heartbeat_task = asyncio.create_task(self._heartbeat(heartbeat_s/3))

    async def _read(self):
        try:
            while not self.closed:
                result = await read(self.reader, MAX_RESPONSE)
                if 'event' in result:
                    snapshot = result['snapshot']
                    data = snapshot['data']
                    key = ((result['event'], data['generation'], data['stream'])
                           if isinstance(data, dict) and data.get('schema') == 'rrv2.observation.v1'
                           else (result['event'], snapshot['topic']))
                    size = len(encode(result))
                    previous = self.events.pop(key, None)
                    if previous:
                        self.event_bytes -= previous[1]; self.dropped += 1
                        if len(key) == 3:
                            counts = self._sensor_counts(key)
                            counts['replaced'] = min(2**64-1, counts['replaced']+1)
                    while self.events and (len(self.events)>=64 or self.event_bytes+size>262144):
                        old_key, removed=self.events.popitem(last=False);self.event_bytes-=removed[1];self.dropped+=1
                        if len(old_key) == 3:
                            counts = self._sensor_counts(old_key)
                            counts['evicted'] = min(2**64-1, counts['evicted']+1)
                    if size<=262144:
                        self.events[key]=(result,size);self.event_bytes+=size;self.wake.set()
                    elif len(key) == 3:
                        counts = self._sensor_counts(key)
                        counts['rejected'] = min(2**64-1, counts['rejected']+1)
                else:
                    future = self.pending.pop(result['id'], None)
                    self.operations.pop(result['id'], None)
                    if future and not future.done():
                        future.set_result(Ok(result['value']) if result['ok'] else Error(Code(result['code'])))
        except (ValueError, KeyError, TypeError, OSError, asyncio.IncompleteReadError):
            pass
        finally:
            self._shutdown()

    def _sensor_counts(self, key):
        counts = self.sensor_loss.get(key)
        if counts is None:
            if len(self.sensor_loss) >= 128:
                old_key, old_counts = self.sensor_loss.popitem(last=False)
                archived = self.archived_sensor_loss.get(old_key[0])
                if archived is None:
                    if len(self.archived_sensor_loss) >= 128:
                        _, oldest = self.archived_sensor_loss.popitem(last=False)
                        for name, value in oldest.items():
                            self.unattributed_sensor_loss[name] = min(
                                2**64-1, self.unattributed_sensor_loss[name]+value)
                    archived = self.archived_sensor_loss[old_key[0]] = dict(
                        replaced=0, evicted=0, rejected=0)
                for name, value in old_counts.items():
                    archived[name] = min(2**64-1, archived[name]+value)
                self.archived_sensor_loss.move_to_end(old_key[0])
            counts = self.sensor_loss[key] = dict(replaced=0, evicted=0, rejected=0)
        self.sensor_loss.move_to_end(key)
        return counts

    def _shutdown(self):
        self.closed = True;self.writer.close();self.wake.set()
        self.events.clear();self.event_bytes=0
        self.sensor_loss.clear();self.archived_sensor_loss.clear()
        self.unattributed_sensor_loss=dict(replaced=0, evicted=0, rejected=0)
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
    async def navigation_readiness(self, robot_id):
        return await self.request('navigation_readiness', robot_id=str(robot_id))

    async def navigate(self, robot_id, operation_id, expected_source, goal, *, expected_context=None):
        from dataclasses import asdict
        try:
            values = dict(expected_source), asdict(goal)
        except (ValueError, TypeError):
            return Error(Code.INVALID)
        extra = {} if expected_context is None else dict(expected_context=expected_context)
        return await self.request('navigate', robot_id=str(robot_id), operation_id=operation_id,
                                  expected_source=values[0], goal=values[1], **extra)

    async def navigation_status(self, robot_id, operation_id):
        import uuid
        return await self.request('navigation_status', robot_id=str(robot_id), operation_id=operation_id,
                                  query_id=uuid.uuid4().hex)

    async def navigation_cancel(self, robot_id, operation_id):
        return await self.request('navigation_cancel', robot_id=str(robot_id), operation_id=operation_id)

    async def assign(self, robots, required=('path',)):
        return await self.request('assign', robots=[str(robot) for robot in robots], required=list(required))
    async def robot_views(self):
        from .views import robot_batch
        return robot_batch(await self.request('robot_views'))
    async def active_configuration(self, robot_id, expected_scope):
        from .views import detached, scope_read
        try:
            scope = scope_read(expected_scope)
        except (ValueError, TypeError):
            return Error(Code.INVALID)
        return detached(await self.request('active_configuration', robot_id=robot_id,
                                           expected_scope=scope), 16384)
    async def graph_catalog(self):
        from .views import detached
        return detached(await self.request('graph_catalog'))
    async def optimize_graph(self, snapshot, pairs=(), *, expected):
        from rrv2.mapping.shared_values import graph_plan
        try:
            raw = graph_plan(snapshot, pairs)
        except (ValueError, TypeError, KeyError, AttributeError):
            return Error(Code.INVALID)
        return await self.request('optimize_graph', expected=expected, plan=raw.hex())
    async def subscribe(self,robot_id,topics):return await self.request('subscribe',robot_id=robot_id,topics=list(topics))
    async def unsubscribe(self,subscription):
        result = await self.request('unsubscribe',subscription=subscription)
        if isinstance(result,Ok):
            for key in tuple(self.events):
                if str(key[0]) == str(subscription):
                    _, size = self.events.pop(key)
                    self.event_bytes -= size
                    if len(key) == 3:
                        counts = self._sensor_counts(key)
                        counts['evicted'] = min(2**64-1, counts['evicted']+1)
            local = {f'{generation}:{stream}': {name: str(count) for name, count in counts.items()}
                     for (sid, generation, stream), counts in self.sensor_loss.items()
                     if str(sid) == str(subscription)}
            archived = self.archived_sensor_loss.pop(str(subscription), None)
            if archived is not None:
                local['archived'] = {name: str(count) for name, count in archived.items()}
            if any(self.unattributed_sensor_loss.values()):
                local['unattributed'] = {name: str(count) for name, count in
                                         self.unattributed_sensor_loss.items()}
            for key in tuple(self.sensor_loss):
                if str(key[0]) == str(subscription):
                    self.sensor_loss.pop(key)
            if result.value is None and not local:
                return result
            value = result.value or dict(loss={})
            value.setdefault('loss', {})['client'] = local
            return Ok(value)
        return result
    async def next_event(self):
        while not self.events and not self.closed:
            self.wake.clear();await self.wake.wait()
        if self.closed:return Error(Code.CLOSED)
        key,(event,size)=self.events.popitem(last=False);self.event_bytes-=size
        if len(key) == 3:
            counts = self.sensor_loss.get(key, dict(replaced=0, evicted=0, rejected=0))
            return Ok(dict(event,client_dropped=str(self.dropped),
                           client_loss={name: str(count) for name, count in counts.items()},
                           client_archived={name: str(count) for name, count in
                                            self.archived_sensor_loss.get(key[0], {}).items()}))
        return Ok(dict(event,client_dropped=self.dropped))
    async def acquire(self,robot_id,mode='manual',lease_ms=300,*,takeover=False,expected_scope=None):
        if mode!='manual':return Error(Code.UNSUPPORTED)
        args = dict(robot_id=robot_id,lease_ms=lease_ms,takeover=takeover)
        if expected_scope is not None:
            from .views import scope_read
            try:
                args['expected_scope'] = scope_read(expected_scope)
            except (ValueError, TypeError):
                return Error(Code.INVALID)
        result=await self.request('acquire', **args)
        return Ok(grant(result.value)) if isinstance(result,Ok) else result
    async def renew(self,robot_id,authority,lease_ms=300):
        if type(authority) is not ClientGrant or authority.identity.robot_id!=robot_id:return Error(Code.INVALID)
        result=await self.request('renew',robot_id=robot_id,authority=authority,lease_ms=lease_ms)
        return Ok(grant(result.value)) if isinstance(result,Ok) else result
    async def drive(self,robot_id,authority,velocity,lease_ms=300):
        if type(authority) is not ClientGrant or authority.identity.robot_id!=robot_id or type(velocity) is not Velocity:return Error(Code.INVALID)
        return await self.request('drive',robot_id=robot_id,authority=authority,v_mps=velocity.v_mps,w_radps=velocity.w_radps,lease_ms=lease_ms)
    async def stop(self,robot_id):return await self.request('stop',robot_id=robot_id)
    async def release(self,robot_id,authority):
        if type(authority) is not ClientGrant or authority.identity.robot_id!=robot_id:return Error(Code.INVALID)
        return await self.request('release',robot_id=robot_id,authority=authority)
    async def demand(self,robot_id,ttl_ms=1000):return await self.request('demand',robot_id=robot_id,ttl_ms=ttl_ms)
    async def configure(self,robot_id,canonical,hash,*,transaction=1):
        if type(canonical) is not bytes or type(hash) is not bytes or len(hash)!=32:return Error(Code.INVALID)
        return await self.request('configure',robot_id=robot_id,canonical=canonical.hex(),hash=hash.hex(),transaction=transaction)
    async def configuration_result(self,ticket):return await self.request('configuration_result',ticket=ticket)
    async def reset(self,robot_id):return await self.request('reset',robot_id=robot_id)
    async def reset_status(self,robot_id,operation_id):
        return await self.request('reset_status',robot_id=robot_id,operation_id=operation_id)
    async def _map(self, kind, robot, request=None):
        from .maps import query_value, response_read
        try:
            args = dict(robot=robot)
            if request is not None:
                args["request"] = query_value(request)
            result = await self.request(kind, **args)
            return Ok(response_read(kind, result.value)) if type(result) is Ok else result
        except (ValueError, TypeError, KeyError):
            return Error(Code.INVALID)
    async def map_readiness(self, robot): return await self._map('map_readiness', robot)
    async def occupancy(self, robot, request): return await self._map('occupancy', robot, request)
    async def cost(self, robot, request): return await self._map('cost', robot, request)
    async def tile(self, robot, request): return await self._map('tile', robot, request)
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
