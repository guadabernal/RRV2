"""Persistent authenticated loopback API, composed only through RuntimePorts.

One service subscription; bounded per-client telemetry and command slots. No
robot socket is created here. Slow clients cannot stall owner callbacks.
"""
import asyncio
from collections import OrderedDict, deque
from collections.abc import Mapping
from dataclasses import dataclass, field
import hmac
import os
import secrets
import time

import fleet_protocol as wire
from rrv2.api.client import RuntimePorts, SERVICE_TOPICS
from rrv2.control.client_commands import ClientOperation, validated_candidate
from rrv2.protocol.types import Code, Error, Ok, uint
from .framing import encode, read, write
from .grants import ClientGrant, decode as decode_grant

PUBLIC_TOPICS = frozenset(('registry', 'health', 'config', 'state', 'imu', 'tof'))
MAX_U64 = 2**64-1
UPSTREAM_LOSS_NAMES = ('replaced', 'evicted', 'rejected', 'stale', 'failed', 'retired')


@dataclass(frozen=True, slots=True)
class SensorPending:
    subscription: int
    event: object
    charge: int


def queued_size(value):
    return value.charge if type(value) is SensorPending else len(value)


@dataclass(frozen=True, slots=True)
class Endpoint:
    scheme: str
    address: str
    api_version: int = 1


@dataclass(frozen=True, slots=True)
class Settings:
    credential: str = field(repr=False)
    port: int = 8765
    max_clients: int = 8
    heartbeat_s: float = .6
    telemetry_bytes: int = 262144

    def __post_init__(self):
        if (type(self.credential) is not str or not 32 <= len(self.credential) <= 256
                or not self.credential.isascii()):
            raise ValueError('API credential must be 32..256 ASCII characters')
        if type(self.port) is not int or not 0 <= self.port <= 65535:
            raise ValueError('invalid API port')
        if type(self.max_clients) is not int or not 1 <= self.max_clients <= 16:
            raise ValueError('invalid client capacity')
        if type(self.heartbeat_s) not in (int, float) or not .2 <= self.heartbeat_s <= 2:
            raise ValueError('invalid heartbeat deadline')
        if type(self.telemetry_bytes) is not int or not 1024 <= self.telemetry_bytes <= 262144:
            raise ValueError('invalid telemetry capacity')


class RuntimeService:
    def __init__(self, ports: RuntimePorts, settings=None):
        self.ports, self.settings = ports, settings
        self.listener = None
        self.endpoint = None
        self.closed = False
        self.clients = set()
        self.serial = secrets.randbits(63) or 1
        self.unsubscribe = None

    def next_id(self):
        if self.serial == 2**64-1:
            raise ValueError('API identifier exhausted')
        self.serial += 1
        return self.serial

    async def start(self):
        if self.closed:
            raise RuntimeError('API closed')
        if self.settings is None or self.listener is not None:
            return self.endpoint
        self.unsubscribe = self.ports.subscribe(tuple(sorted(PUBLIC_TOPICS)), self.publish)
        try:
            self.listener = await asyncio.start_server(self.accept, '127.0.0.1', self.settings.port,
                                                       limit=16388)
        except BaseException:
            self.unsubscribe(); self.unsubscribe = None
            raise
        self.endpoint = Endpoint('rrv2-json', f'127.0.0.1:{self.listener.sockets[0].getsockname()[1]}')
        return self.endpoint

    def accept(self, reader, writer):
        if self.closed or len(self.clients) >= self.settings.max_clients:
            writer.close()
            return
        try:
            peer = Peer(self, reader, writer)
        except ValueError:
            writer.close()
            return
        self.clients.add(peer)
        peer.task = asyncio.create_task(peer.run())

    def publish(self, event):
        if not self.closed:
            for peer in tuple(self.clients):
                peer.publish(event)

    async def close(self):
        self.closed = True
        if self.unsubscribe:
            self.unsubscribe(); self.unsubscribe = None
        if self.listener:
            self.listener.close()
        peers = tuple(self.clients)
        for peer in peers:
            peer.shutdown()
        if peers:
            await asyncio.gather(*(p.task for p in peers), return_exceptions=True)
        if self.listener:
            await self.listener.wait_closed()


class Peer:
    def __init__(self, service, reader, writer):
        self.service, self.reader, self.writer = service, reader, writer
        self.owner = service.next_id()
        self.authenticated = self.closed = False
        self.last_id = 0
        self.heartbeat = time.monotonic()
        self.replies = deque()
        self.telemetry = OrderedDict()
        self.telemetry_size = self.loss = 0
        self.sensor_loss = OrderedDict()
        self.archived_sensor_loss = {}
        self.wake = asyncio.Event()
        self.subscriptions = {}
        self.grants, self.demands, self.tickets = {}, {}, {}
        self.operation = self.stop_operation = None
        self.motion_version = 0
        self.task = None

    def shutdown(self):
        self.closed = True
        self.writer.close()
        self.wake.set()

    def reply(self, request_id, result):
        if self.closed:
            return
        try:
            packet = encode(dict(id=request_id, ok=isinstance(result, Ok),
                                 value=result.value if isinstance(result, Ok) else None,
                                 code=None if isinstance(result, Ok) else result.code))
            if len(self.replies) >= 4:
                self.shutdown()
                return
            self.replies.append(packet); self.wake.set()
        except (ValueError, TypeError, OverflowError):
            self.shutdown()

    def publish(self, event):
        if not self.authenticated or self.closed:
            return
        sensor = event.topic in ('state', 'imu', 'tof')
        if sensor and (not isinstance(event.data, Mapping)
                       or event.data.get('schema') != 'rrv2.observation.v1'):
            return
        for sid, (key, topics) in self.subscriptions.items():
            if event.robot_key != key or event.topic not in topics:
                continue
            if sensor:
                self._publish_sensor(sid, event)
                continue
            group = (sid, event.topic)
            previous = self.telemetry.pop(group, None)
            if previous:
                self.telemetry_size -= len(previous)
                self.loss = min(2**64-1, self.loss+1)
            try:
                packet = encode(dict(event=sid, snapshot=event, dropped=self.loss), limit=65536)
            except (ValueError, TypeError):
                self.loss = min(2**64-1, self.loss+1)
                continue
            while self.telemetry and self.telemetry_size+len(packet) > self.service.settings.telemetry_bytes:
                _, dropped = self.telemetry.popitem(last=False)
                self.telemetry_size -= queued_size(dropped)
                if type(dropped) is SensorPending:
                    old_group = (dropped.subscription, dropped.event.data['generation'],
                                 dropped.event.data['stream'])
                    counts = self._sensor_counts(old_group)
                    counts['evicted'] = min(MAX_U64, counts['evicted']+1)
                else:
                    self.loss = min(MAX_U64, self.loss+1)
            if self.telemetry_size+len(packet) > self.service.settings.telemetry_bytes:
                self.loss = min(2**64-1, self.loss+1)
                continue
            self.telemetry[group] = packet; self.telemetry_size += len(packet)
            self.wake.set()

    def _sensor_counts(self, group):
        counts = self.sensor_loss.get(group)
        if counts is None:
            if len(self.sensor_loss) >= 128:
                old_group, old_counts = self.sensor_loss.popitem(last=False)
                archived = self.archived_sensor_loss.setdefault(old_group[0],
                    dict(replaced=0, evicted=0, rejected=0))
                for name, value in old_counts.items():
                    archived[name] = min(MAX_U64, archived[name]+value)
            counts = self.sensor_loss[group] = dict(replaced=0, evicted=0, rejected=0)
        self.sensor_loss.move_to_end(group)
        return counts

    def _sensor_packet(self, pending, *, reserved=False):
        event = pending.event
        group = (pending.subscription, event.data['generation'], event.data['stream'])
        counts = self._sensor_counts(group)
        peer_loss = {name: str(MAX_U64 if reserved else count) for name, count in counts.items()}
        peer_archived = ({name: str(MAX_U64) for name in counts} if reserved else
                         {name: str(value) for name, value in
                          self.archived_sensor_loss.get(pending.subscription, {}).items()})
        data = dict(event.data)
        upstream_loss = data.pop('upstream_loss', {})
        upstream_archived = {}
        if reserved:
            upstream_loss = {name: str(MAX_U64) for name in UPSTREAM_LOSS_NAMES}
            upstream_archived = dict(upstream_loss)
        elif self.service.ports.loss is not None:
            for robot, generation, stream, values in self.service.ports.loss():
                if robot != event.robot_key:
                    continue
                if generation is None:
                    upstream_archived = {name: str(value) for name, value in values.items()}
                elif str(generation) == event.data['generation'] and stream == event.data['stream']:
                    upstream_loss = {name: str(value) for name, value in values.items()}
        snapshot = dict(topic=event.topic, robot_key=event.robot_key,
                        received_ns=None if event.received_ns is None else str(event.received_ns), data=data)
        return encode(dict(event=str(pending.subscription), snapshot=snapshot,
                           loss=dict(upstream=upstream_loss, upstream_archived=upstream_archived,
                                     peer=peer_loss, peer_archived=peer_archived)), limit=65536)

    def _publish_sensor(self, sid, event):
        group = (sid, event.data['generation'], event.data['stream'])
        counts = self._sensor_counts(group)
        try:
            pending = SensorPending(sid, event, 0)
            charge = len(self._sensor_packet(pending, reserved=True))
            pending = SensorPending(sid, event, charge)
        except (ValueError, TypeError):
            counts['rejected'] = min(MAX_U64, counts['rejected']+1)
            return
        previous = self.telemetry.pop(group, None)
        if previous is not None:
            self.telemetry_size -= queued_size(previous)
            counts['replaced'] = min(MAX_U64, counts['replaced']+1)
        while self.telemetry and self.telemetry_size+charge > self.service.settings.telemetry_bytes:
            old_group, dropped = self.telemetry.popitem(last=False)
            self.telemetry_size -= queued_size(dropped)
            if type(dropped) is SensorPending:
                old_counts = self._sensor_counts(old_group)
                old_counts['evicted'] = min(MAX_U64, old_counts['evicted']+1)
            else:
                self.loss = min(MAX_U64, self.loss+1)
        if self.telemetry_size+charge > self.service.settings.telemetry_bytes:
            counts['rejected'] = min(MAX_U64, counts['rejected']+1)
            return
        self.telemetry[group] = pending
        self.telemetry_size += charge
        self.wake.set()

    async def output(self):
        try:
            while not self.closed:
                await self.wake.wait()
                if self.replies:
                    packet = self.replies.popleft()
                elif self.telemetry:
                    _, packet = self.telemetry.popitem(last=False)
                    self.telemetry_size -= queued_size(packet)
                    if type(packet) is SensorPending:
                        packet = self._sensor_packet(packet)
                else:
                    self.wake.clear(); continue
                # One immutable active frame, accounted separately (<=262148).
                await write(self.writer, packet)
        except (OSError, TimeoutError, ConnectionError):
            self.shutdown()

    async def watch(self):
        while not self.closed:
            await asyncio.sleep(.05)
            if time.monotonic()-self.heartbeat > self.service.settings.heartbeat_s:
                self.shutdown()

    async def command(self, binding, kind, payload, request=0):
        return await self.service.ports.command(ClientOperation(binding.key, kind, payload, binding, request))

    async def capture(self, robot):
        uint(robot, 64)
        if not robot:
            raise ValueError('invalid robot')
        return await self.service.ports.command(ClientOperation(wire.robot_key(robot), 'capture', {}))

    async def cleanup(self):
        # Do not cancel assigned robot writes because a client disappeared.
        # Slots remain charged until their bounded owner operations finish.
        await asyncio.gather(*(t for t in (self.operation, self.stop_operation) if t), return_exceptions=True)
        for binding, grant in tuple(self.grants.values()):
            try:await self.command(binding, 'release', dict(owner_id=self.owner, epoch=grant.epoch))
            except Exception:pass  # native lease still bounds failed cleanup
        for binding, consumer in tuple(self.demands.values()):
            try:await self.command(binding, 'demand', dict(action='release', consumer_id=consumer))
            except Exception:pass  # finite acquisition TTL remains authoritative
        self.grants.clear(); self.demands.clear(); self.tickets.clear()

    async def run(self):
        output = watch = None
        try:
            request = await asyncio.wait_for(read(self.reader), 2.)
            if (type(request) is not dict or set(request) != {'id','op','args'} or type(request['id']) is not int or request['id'] != 0
                    or request['op'] != 'auth' or type(request['args']) is not dict
                    or set(request['args']) != {'credential'} or type(request['args']['credential']) is not str
                    or not request['args']['credential'].isascii()
                    or not hmac.compare_digest(request['args']['credential'], self.service.settings.credential)):
                await write(self.writer, encode(dict(id=0, ok=False, value=None, code='unauthorized')))
                return
            self.authenticated = True; self.heartbeat = time.monotonic()
            output = asyncio.create_task(self.output()); watch = asyncio.create_task(self.watch())
            self.reply(0, Ok(dict(api_version=1, heartbeat_s=self.service.settings.heartbeat_s)))
            while not self.closed:
                request = await read(self.reader)
                if type(request) is not dict or set(request) != {'id','op','args'} or type(request['args']) is not dict:
                    raise ValueError('invalid request')
                rid, op, args = request['id'], request['op'], request['args']
                if type(op) is not str:
                    raise ValueError('invalid operation')
                if op == 'heartbeat' and type(rid) is int and rid == 0 and not args:
                    self.heartbeat = time.monotonic(); continue
                uint(rid, 64)
                if rid <= self.last_id:
                    raise ValueError('request replay')
                self.last_id = rid
                slot = 'stop_operation' if op == 'stop' else 'operation'
                previous = getattr(self, slot)
                if previous and not previous.done():
                    self.reply(rid, Error(Code.BUSY)); continue
                if op == 'stop':
                    self.motion_version += 1
                setattr(self, slot, asyncio.create_task(self.perform(rid, op, args, self.motion_version)))
        except (ValueError, TypeError, KeyError, RecursionError, UnicodeError, OSError, TimeoutError, asyncio.IncompleteReadError):
            pass  # fixed errors only; credential/request contents never logged
        finally:
            self.shutdown()
            for task in (output, watch):
                if task: task.cancel()
            await asyncio.gather(*(t for t in (output, watch) if t), return_exceptions=True)
            try:
                await self.cleanup()
            finally:
                self.service.clients.discard(self)
                try:await self.writer.wait_closed()
                except OSError:pass

    async def perform(self, rid, op, args, version):
        try:
            result = await self.dispatch(op, args, version)
        except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
            result = Error(Code.INVALID)
        except Exception:
            result = Error(Code.FAILED)
        self.reply(rid, result)

    async def dispatch(self, op, a, version):
        reads = self.service.ports.reads
        if op in ('navigate', 'navigation_readiness', 'navigation_status', 'navigation_cancel', 'assign'):
            from .navigation import dispatch
            return await dispatch(self.service.ports.navigation, op, a)
        if op in ('robot_views', 'graph_catalog'):
            if a:
                return Error(Code.INVALID)
            provider = getattr(reads, op, None)
            if provider is None:
                return Error(Code.UNSUPPORTED)
            from .views import detached, robot_batch
            return (robot_batch if op == 'robot_views' else detached)(provider())
        if op == 'active_configuration':
            if set(a) != {'robot_id', 'expected_scope'}:
                return Error(Code.INVALID)
            uint(a['robot_id'], 64)
            from .views import detached, scope_read
            scope = scope_read(a['expected_scope'])
            provider = getattr(reads, op, None)
            return detached(provider(a['robot_id'], scope), 16384) if provider else Error(Code.UNSUPPORTED)
        if op == 'optimize_graph':
            from .graphs import dispatch
            return dispatch(getattr(reads, op, None), a)
        if op == 'list_robots' and not a:
            return reads.list_robots() if reads else Error(Code.UNSUPPORTED)
        if op == 'diagnostic_epochs' and not a:
            return reads.diagnostic_epochs() if reads else Error(Code.UNSUPPORTED)
        if op == 'diagnostic_usage' and not a:
            return reads.diagnostic_usage() if reads else Error(Code.UNSUPPORTED)
        if op in ('diagnostic_snapshot','diagnostic_replay'):
            expected = {'epoch'} if op == 'diagnostic_snapshot' else {'epoch','after_id','limit'}
            if set(a) != expected or not reads:
                return Error(Code.INVALID if reads else Code.UNSUPPORTED)
            uint(a['epoch'],64)
            inventory = reads.diagnostic_epochs()
            if isinstance(inventory,Error):return inventory
            epoch = next((e for e in inventory.value if e.generation == a['epoch']),None)
            if epoch is None:return Error(Code.STALE)
            return (reads.diagnostic_snapshot(epoch) if op=='diagnostic_snapshot' else
                    reads.diagnostic_replay(epoch,a['after_id'],a['limit']))
        if op == 'unsubscribe' and set(a) == {'subscription'}:
            sid = a['subscription']; uint(sid,64)
            if sid not in self.subscriptions:return Error(Code.STALE)
            robot_key, topics = self.subscriptions[sid]
            self.subscriptions.pop(sid)
            for key in tuple(self.telemetry):
                if key[0] == sid:
                    dropped = self.telemetry.pop(key)
                    self.telemetry_size -= queued_size(dropped)
                    if type(dropped) is SensorPending:
                        counts = self._sensor_counts(key)
                        counts['evicted'] = min(MAX_U64, counts['evicted']+1)
            losses = {f'{generation}:{stream}': {name: str(count) for name, count in counts.items()}
                      for (subscription, generation, stream), counts in self.sensor_loss.items()
                      if subscription == sid}
            archived = self.archived_sensor_loss.pop(sid, None)
            if archived is not None:
                losses['archived'] = {name: str(count) for name, count in archived.items()}
            upstream = {}
            if self.service.ports.loss is not None:
                for robot, generation, stream, counts in self.service.ports.loss():
                    if robot is None:
                        upstream['unattributed'] = {name: str(count) for name, count in counts.items()}
                    elif robot == robot_key and (stream is None or stream.split(':')[0] in topics):
                        upstream[f'{generation}:{stream}' if stream else 'archived'] = {
                            name: str(count) for name, count in counts.items()}
            for key in tuple(self.sensor_loss):
                if key[0] == sid:
                    self.sensor_loss.pop(key)
            return Ok(dict(loss=dict(peer=losses, upstream=upstream))) if losses or upstream else Ok(None)
        if op in ('map_readiness', 'occupancy', 'cost', 'tile'):
            from .maps import dispatch
            return dispatch(self.service.ports.map_query, op, a)
        if op in ('reset', 'reset_status'):
            ports = self.service.ports.resets
            if ports is None: return Error(Code.UNSUPPORTED)
            expected = {'robot_id'} if op == 'reset' else {'robot_id', 'operation_id'}
            if set(a) != expected: return Error(Code.INVALID)
            uint(a['robot_id'], 64)
            if not a['robot_id']: return Error(Code.INVALID)
            return await (ports.begin(a['robot_id']) if op == 'reset' else
                          ports.status(a['robot_id'], a['operation_id']))
        if op in ('waypoint','reserve'):
            return Error(Code.UNSUPPORTED)
        if op == 'configuration_result' and set(a) == {'ticket'}:
            uint(a['ticket'],64)
            saved = self.tickets.get(a['ticket'])
            if saved is None:return Error(Code.STALE)
            binding, transaction, _, _ = saved
            result = await self.command(binding,'configure',dict(action='status'),transaction)
            return (Ok(result.value.revision if result.value else None) if isinstance(result,Ok) else result)
        robot = a.get('robot_id'); uint(robot,64)
        if not robot:return Error(Code.INVALID)
        if op == 'subscribe':
            if set(a) != {'robot_id','topics'} or type(a['topics']) is not list or not 1<=len(a['topics'])<=8 or len(set(a['topics']))!=len(a['topics']) or not set(a['topics'])<=SERVICE_TOPICS:
                return Error(Code.INVALID)
            if not set(a['topics'])<=PUBLIC_TOPICS:return Error(Code.UNSUPPORTED)
            if len(self.subscriptions)>=16:return Error(Code.FULL)
            sid=self.service.next_id();self.subscriptions[sid]=(wire.robot_key(robot),tuple(a['topics']))
            return Ok(sid)
        if op == 'configure':
            if set(a) != {'robot_id','canonical','hash','transaction'}:return Error(Code.INVALID)
            uint(a['transaction'],64)
            if not a['transaction'] or len(self.tickets)>=16 and a['transaction'] not in self.tickets:return Error(Code.FULL)
            validated_candidate(robot,a['canonical'],a['hash'])
            saved=self.tickets.get(a['transaction'])
            if saved:
                binding,transaction,raw,digest=saved
                if raw!=a['canonical'] or digest!=a['hash'] or binding.identity.robot_id!=robot:return Error(Code.CONFLICT)
            else:
                captured=await self.capture(robot)
                if isinstance(captured,Error):return captured
                binding,transaction=captured.value,self.service.next_id()
            self.tickets[a['transaction']]=(binding,transaction,a['canonical'],a['hash'])
            result=await self.command(binding,'configure',dict(action='begin',canonical=a['canonical'],hash=a['hash']),transaction)
            if isinstance(result,Error):return result
            return Ok(dict(ticket=a['transaction'],revision=result.value.revision if result.value else None))
        if op == 'demand':
            if set(a) != {'robot_id','ttl_ms'}:return Error(Code.INVALID)
            uint(a['ttl_ms'],16)
            if a['ttl_ms']>5000:return Error(Code.INVALID)
            saved=self.demands.get(robot)
            if saved:binding,consumer=saved
            else:
                if not a['ttl_ms']:return Ok(None)
                if len(self.demands)>=16:return Error(Code.FULL)
                captured=await self.capture(robot)
                if isinstance(captured,Error):return captured
                binding,consumer=captured.value,self.service.next_id()
            result=await self.command(binding,'demand',dict(action='set',consumer_id=consumer,kind='viewer',ttl_ms=a['ttl_ms']) if a['ttl_ms'] else dict(action='release',consumer_id=consumer))
            if isinstance(result,Ok) and a['ttl_ms']:self.demands[robot]=(binding,consumer)
            elif not a['ttl_ms']:self.demands.pop(robot,None)
            return result
        if op in ('acquire','stop'):
            if op=='stop' and set(a)!={'robot_id'}:return Error(Code.INVALID)
            if op=='acquire' and (set(a) not in ({'robot_id','lease_ms','takeover'},
                    {'robot_id','lease_ms','takeover','expected_scope'}) or type(a['takeover']) is not bool):return Error(Code.INVALID)
            if op=='acquire' and len(self.grants)>=16 and robot not in self.grants:return Error(Code.FULL)
            captured=await self.capture(robot)
            if isinstance(captured,Error):return captured
            binding=captured.value
            if op == 'acquire' and 'expected_scope' in a:
                from .views import scope_read
                expected = scope_read(a['expected_scope'])
                if reads is None or reads.check_scope is None:
                    return Error(Code.UNSUPPORTED)
                checked = reads.check_scope(binding, expected)
                if type(checked) is Error:
                    return checked
            handle=self.service.next_id() if op=='acquire' else None
            payload=dict(action='begin') if op=='stop' else dict(owner_id=self.owner,mode='manual',lease_ms=a['lease_ms'],takeover=a['takeover'])
            result=await self.command(binding,op,payload)
            if op=='stop':self.grants.pop(robot,None)
            elif isinstance(result,Ok):
                self.grants[robot]=(binding,ClientGrant(handle,result.value))
                if self.closed or version!=self.motion_version:
                    await self.command(binding,'release',dict(owner_id=self.owner,epoch=result.value.epoch))
                    self.grants.pop(robot,None);return Error(Code.CLOSED if self.closed else Code.STALE)
                return Ok(self.grants[robot][1])
            return result
        saved=self.grants.get(robot)
        if saved is None:return Error(Code.UNAUTHORIZED)
        binding,grant=saved
        required={'robot_id','authority'} | ({'lease_ms'} if op=='renew' else {'v_mps','w_radps','lease_ms'} if op=='drive' else set())
        if op not in ('renew','drive','release') or set(a)!=required:return Error(Code.INVALID)
        if decode_grant(a['authority'])!=grant:return Error(Code.STALE)
        p={k:v for k,v in a.items() if k not in ('robot_id','authority')};p['owner_id']=self.owner;p['epoch']=grant.epoch
        result=await self.command(binding,'velocity' if op=='drive' else op,p)
        if op=='renew' and isinstance(result,Ok):
            self.grants[robot]=(binding,ClientGrant(grant.handle,result.value))
            return Ok(self.grants[robot][1])
        if op=='release':self.grants.pop(robot,None)
        return result


def create_runtime_service(ports: RuntimePorts) -> RuntimeService:
    enabled=os.environ.get('RRV2_CLIENT_API','0')
    if enabled not in ('0','1'):
        raise ValueError('RRV2_CLIENT_API must be 0 or 1')
    settings=None
    if enabled=='1':
        settings=Settings(os.environ.get('RRV2_CLIENT_TOKEN',''),int(os.environ.get('RRV2_CLIENT_PORT','8765')))
    return RuntimeService(ports,settings)
