"""TCP liveness and bounded per-connection writes, independent of motion validity."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
import hmac
import inspect
import socket
import time
from typing import Awaitable, Callable, Mapping

import fleet_protocol as wire
from rrv2.registry import RobotRegistry, TransportSession
from rrv2.transport.diagnostics import create_diagnostics
from . import recovery
from .backpressure import AdmissionRejected
from .consumers import ConsumerQueues
from .liveness import Freshness, Link, Slot, AdmissionError
from rrv2.protocol import session as protocol
from rrv2.protocol.contracts import Frame, HEADER, decode_frame
from rrv2.protocol.feature_wire import MEASUREMENT, MOTION
from rrv2.protocol.features import Disposition, FeatureHooks, FeatureReplyBuffer, RequestMeta, MotionRequest
from rrv2.protocol.types import Code, Error, Ok, LegacyIdentity, Identity


HOST_DEADLINES_VERSION = 1
SESSION_REPLACEMENT_VERSION = 1
HELLO_SECONDS = 5.0
WRITE_SECONDS = 5.0
IDLE_SECONDS = 10.0
HEARTBEAT_SECONDS = 1.0
MAX_WRITERS = 8


@dataclass
class TransportHooks:
    create_session: Callable[[wire.Packet, asyncio.StreamWriter, int, str], TransportSession]
    prepare_session: Callable[[TransportSession, TransportSession | None, wire.Packet], bool]
    registered: Callable[[TransportSession, wire.Packet, bool], None]
    started: Callable[[TransportSession], Awaitable[None]]
    disconnect: Callable[[TransportSession], Awaitable[None]]
    error: Callable[[TransportSession | None, Exception], None]
    packet_handlers: Mapping[int, Callable[[TransportSession, wire.Packet, float], Awaitable[dict]]]
    received: Callable[[TransportSession, wire.Packet, dict], None]
    stop: Callable[[], Awaitable[None]]
    closed: Callable[[], None | Awaitable[None]]
    context: Callable | None = None
    effect: Callable | None = None
    features: Callable | None = None
    prepare_recovery: Callable | None = None
    recovered: Callable | None = None


class ConnectionServer:
    def __init__(self, token: bytes, registry: RobotRegistry, hooks: TransportHooks, *, policy_factory=None):
        self.token = token
        self.registry = registry
        self.hooks = hooks
        self.listener = None
        self.handlers = set()
        self.closing = False
        self.address = ""
        self._policies = {}
        self._policy_factory = policy_factory
        self.diagnostics = create_diagnostics()
        self._diagnostic_epochs = {}
        self._slots = {}
        self._links = {}
        self._generation = 0
        self._admissions = {}
        self._retiring = {}
        self.consumers = ConsumerQueues(self._consumer_current, max_connections=registry.max_robots)

    async def start(self, bind: str = "0.0.0.0", port: int = 7447, accept=None):
        self.listener = await asyncio.start_server(accept or self.accept, bind, port, limit=8192, backlog=max(8, self.registry.max_robots*2))
        try:
            self.port = self.listener.sockets[0].getsockname()[1]
            self.address = f"{bind}:{self.port}"
            self._value(self.diagnostics.start_probe())
        except BaseException:
            self.listener.close()
            await self.listener.wait_closed()
            await self.diagnostics.stop_probe()
            raise

    def _new_policy(self, credentials):
        return (protocol.create_policy if self._policy_factory is None else self._policy_factory)(credentials)

    def diagnostic_epoch(self, s):
        """Read-only immutable epoch handle; queries stay on the owner loop."""
        return self._diagnostic_epochs.get(id(s))

    def _open_diagnostics(self, s, identity):
        old = self._diagnostic_epochs.pop(id(s), None)
        if old is not None:
            self.diagnostics.disconnect(old)
        result = self.diagnostics.open(identity)
        if isinstance(result, Ok):
            self._diagnostic_epochs[id(s)] = result.value

    def _reject_frame(self, frame, receipt):
        if receipt is not None:
            ack = wire.ACK_DATA.unpack(frame.payload)[0] if frame.kind == wire.ACK and len(frame.payload) == wire.ACK_DATA.size else None
            self.diagnostics.rejected(receipt[0], ack, observed_ns=receipt[2], measurement_epoch=receipt[1])

    def _observe_frame(self, s, frame, receipt=None):
        epoch = receipt[0] if receipt is not None else self.diagnostic_epoch(s)
        if epoch is not None:
            ack = wire.ACK_DATA.unpack(frame.payload)[0] if frame.kind == wire.ACK and len(frame.payload) == wire.ACK_DATA.size else None
            self.diagnostics.received(epoch, frame.seq, (26 if frame.version == 1 else 34) + len(frame.payload), ack,
                observed_ns=receipt[2] if receipt is not None else None,
                measurement_epoch=receipt[1] if receipt is not None else None)

    def _network_seconds(self, s, field, maximum):
        _, config = self.hooks.context(s) if self.hooks.context else (False, None)
        return min(maximum, config.resolved['policy']['network'][field] / 1000) if config else maximum

    @staticmethod
    def _teardown_writer(s):
        # The once-only captured owner cleanup may issue its existing final
        # STOP. This task-scoped exception never admits another caller or drive.
        return getattr(s, '_transport_cleanup', None) is asyncio.current_task()

    def _slot_current(self, s, binding):
        # Unbound legacy adapters remain usable, but never target a replacement.
        return (s.connected and (not getattr(s, '_transport_retiring', False) or self._teardown_writer(s))
                and self.registry.sessions.get(s.key, s) is s
                and self._policies.get(id(s)) is binding
                and not (binding is not None and binding[2]))

    @asynccontextmanager
    async def command_slot(self, s: TransportSession, *, command_op=None):
        """Bounded priority admission, at most eight callers per connection.

        Waiting and admitted operation each have a bounded write budget. An
        owning task may recurse through inline effects; another task must wait
        before any sequence/correlation mutation. There is no background queue.
        """
        binding = self._policies.get(id(s))
        if not self._slot_current(s, binding):
            raise ConnectionError('robot disconnected' if not s.connected else 'stale connection')
        slot = self._slots.setdefault(id(s), Slot())
        task = asyncio.current_task()
        if slot.callback_blocked:
            raise AdmissionError('policy batch has later reserved sends')
        if slot.owner is task:
            yield
            return
        priority = (command_op == wire.STOP and type(command_op) is int) or slot.preparing is task
        if slot.contenders >= MAX_WRITERS or not priority and slot.ordinary >= MAX_WRITERS-1:
            raise AdmissionError('writer admission full')
        slot.contenders += 1
        slot.ordinary += not priority
        acquired = False
        turn = None
        try:
            try:
                async with asyncio.timeout(self._network_seconds(s, 'write_timeout_ms', WRITE_SECONDS)):
                    while True:
                        turn = slot.admission.enter(priority=priority, payload_bytes=4130,
                            deadline_ns=time.monotonic_ns()+int(self._network_seconds(s, 'write_timeout_ms', WRITE_SECONDS)*1e9))
                        try:
                            await turn.__aenter__()
                        except AdmissionRejected as exc:
                            turn = None
                            raise AdmissionError('writer admission '+exc.code.value) from None
                        if slot.callback_blocked:
                            await turn.__aexit__(None, None, None)
                            turn = None
                            raise AdmissionError('policy batch has later reserved sends')
                        if slot.preparing in (None, task):
                            acquired = True
                            slot.preparing = task
                            break
                        # A reader has constructed a disposition while the old
                        # writer drained. Let it take the next reservation before
                        # a queued sender can construct another frame.
                        await turn.__aexit__(None, None, None)
                        turn = None
                        slot.changed.clear()
                        await slot.changed.wait()
            except TimeoutError:
                raise AdmissionError('writer admission expired') from None
            if not self._slot_current(s, binding):
                raise ConnectionError('robot disconnected' if not s.connected else 'stale connection')
            slot.owner = task
            async with asyncio.timeout(self._network_seconds(s, 'write_timeout_ms', WRITE_SECONDS)):
                yield
        except (OSError, TimeoutError) as exc:
            if acquired and not isinstance(exc, AdmissionError):
                self._disconnect_cause(s, 3 if isinstance(exc, TimeoutError) else 8,
                                       'write timeout' if isinstance(exc, TimeoutError) else 'write failed')
                s.writer.close()
            raise
        finally:
            slot.contenders -= 1
            slot.ordinary -= not priority
            if acquired:
                slot.owner = None
                self._release_preparation(s, slot)
            if turn is not None:
                await turn.__aexit__(None, None, None)
            if not slot.contenders and not slot.readers and slot.preparing is None and self._slots.get(id(s)) is slot:
                self._slots.pop(id(s), None)

    def _release_preparation(self, s, slot=None, *, force=False):
        slot = slot or self._slots.get(id(s))
        if slot and (force or not slot.retain) and slot.preparing is asyncio.current_task():
            slot.retain = 0
            slot.preparing = None
            slot.changed.set()
            if not slot.contenders and not slot.readers:
                self._slots.pop(id(s), None)

    async def _policy_step(self, s, callback, *args, receipt=None):
        """Serialize policy-produced sequences against an earlier paused seal.

        Sealing releases preparation at first handoff, while its command slot
        remains held through drain. This lets receipt/HEALTH dispatch continue.
        A generated send retains preparation until its bounded batch completes;
        waiting command slots yield to that already-constructed disposition.
        Owner deliveries release preparation only after the final generated send.
        Earlier deliveries reject nested sends before reservation instead of
        awaiting their own unfinished batch.
        """
        slot = self._slots.setdefault(id(s), Slot())
        slot.readers += 1  # pin the same slot even while waiting for an old seal
        task = asyncio.current_task()
        try:
            try:
                async with asyncio.timeout(self._network_seconds(s, 'write_timeout_ms', WRITE_SECONDS)):
                    while slot.preparing not in (None, task):
                        slot.changed.clear()
                        await slot.changed.wait()
                    slot.preparing = task
                    slot.retain = 1
                    binding = self._policies[id(s)]
                    if getattr(s, '_transport_retiring', False) or not self.current(s, binding[1]):
                        raise ConnectionError('stale policy operation')
                    context = self._context(s, received_ns=receipt[1] if receipt is not None else None)
                    result = await self._policy_call(callback, context, *args)
                    if type(result) is not Disposition:
                        raise wire.WireError('invalid protocol disposition')
                    link = self._links.get(id(s))
                    if link is not None and result.mode == 'negotiating' and link.negotiation_deadline_ns is None:
                        link.negotiation_deadline_ns = (context.now_us + context.connect_timeout_ms * 1000) * 1000
                    self._check_negotiation(s)
                    if receipt is not None and result.mode != 'closed' and not any(a.kind == 'close' for a in result.actions):
                        self._validated_receipt(s, *receipt)
                    if not any(a.kind in ('send', 'set_version') for a in result.actions):
                        self._release_preparation(s, slot, force=True)
                dispatch = await self._execute(s, result)
                if result.mode == 'active' and self.current(s, binding[1]):
                    confirmed = binding[0].active_identity()
                    if type(confirmed) is Identity and confirmed == binding[1]:
                        s.recovery_identity = confirmed
                if link is not None and result.mode in ('active', 'legacy') and self.current(s, binding[1]):
                    link.negotiation_deadline_ns = None
                return dispatch
            finally:
                self._release_preparation(s, slot, force=True)
                slot.readers -= 1
                if not slot.contenders and not slot.readers and slot.preparing is None:
                    self._slots.pop(id(s), None)
        except Exception as exc:
            if getattr(s, '_transport_retiring', False):
                raise
            self._disconnect_cause(s, 3 if isinstance(exc, TimeoutError) else 4,
                                   'policy operation timeout' if isinstance(exc, TimeoutError) else 'protocol rejected')
            await self._failed(s)
            raise

    def _check_negotiation(self, s):
        link = self._links.get(id(s))
        if link is not None and link.negotiation_deadline_ns is not None and time.monotonic_ns() >= link.negotiation_deadline_ns:
            raise TimeoutError('negotiation timeout')

    def _disconnect_cause(self, s, reason, message):
        binding = self._policies.get(id(s))
        link = self._links.get(id(s))
        if binding is not None and link is not None and self.current(s, binding[1]):
            if link.reason == 5:
                link.reason = reason
                self.hooks.error(s, TimeoutError(message) if reason == 3 else ConnectionError(message))

    def freshness(self, s):
        """Detached host receipt clocks for this exact current connection only."""
        binding, link = self._policies.get(id(s)), self._links.get(id(s))
        if binding is None or link is None or not self.current(s, binding[1]):
            return Error(Code.STALE)
        return Ok(Freshness(binding[1], link.generation, time.monotonic_ns(), link.last_rx_ns,
                            link.last_state_ns, link.last_imu_ns, tuple(link.last_tof_ns)))

    def _validated_receipt(self, s, frame, received_ns):
        """Link proof precedes response drain; owner/stream admission stays later.

        Selected policy validates v2 payloads. Legacy policy delegates payload
        decoding, so use the same public decoders without moving owner effects
        or changing their rejection behavior. Raw protocol validity establishes
        link activity only, never readiness, localization or diagnostic admission.
        """
        if frame.version == 1:
            decoder = {wire.STATE: wire.unpack_state, wire.IMU: wire.unpack_imu,
                       wire.TOF: wire.unpack_tof}.get(frame.kind)
            try:
                if decoder is not None:
                    decoder(frame.payload)
                elif frame.kind == wire.ACK:
                    if len(frame.payload) != wire.ACK_DATA.size:
                        return
                elif frame.kind != wire.LOG:
                    return
            except ValueError:
                return  # Existing dispatch retains the actual rejection/effects.
        link, binding = self._links.get(id(s)), self._policies.get(id(s))
        if link is not None and binding is not None and self.current(s, binding[1]):
            link.last_rx_ns = max(link.last_rx_ns, received_ns)

    def _accepted_activity(self, s, frame, received_ns):
        link = self._links.get(id(s))
        binding = self._policies.get(id(s))
        if link is None or binding is None or not self.current(s, binding[1]):
            return
        link.last_rx_ns = max(link.last_rx_ns, received_ns)
        if frame.kind == wire.STATE:
            link.last_state_ns = received_ns
        elif frame.kind == wire.IMU:
            link.last_imu_ns = received_ns
        elif frame.kind == wire.TOF:
            # Selected typed measurements use the public 56-byte MEASUREMENT prefix.
            offset = MEASUREMENT.size if frame.version == 2 else 0
            if len(frame.payload) > offset and frame.payload[offset] < 3:
                link.last_tof_ns[frame.payload[offset]] = received_ns

    async def _heartbeat(self, s):
        binding = self._policies[id(s)]
        identity = binding[1]
        reserved = False
        try:
            async with self.command_slot(s):
                if not self.current(s, identity):
                    return
                seq = (s.tx_seq + 1) & 0xffffffff
                result = await self._policy_call(binding[0].heartbeat, self._context(s, identity), seq)
                if isinstance(result, Error) and result.code in (Code.UNSUPPORTED, Code.NOT_READY, Code.BUSY):
                    return
                frame = self._value(result)
                reserved = True
                if not self.current(s, identity):
                    raise ConnectionError('stale heartbeat')
                if type(frame) is not Frame or frame.seq != seq:
                    raise wire.WireError('invalid heartbeat')
                s.tx_seq = seq
                await self._write_frame(s, frame, fence=identity)
        except asyncio.CancelledError:
            if reserved:
                s.writer.close()
            raise
        except AdmissionError:
            pass  # no reservation; next cadence may try once, never catch up
        except Exception as exc:
            self._disconnect_cause(s, 3 if isinstance(exc, TimeoutError) else 8,
                                   'heartbeat timeout' if isinstance(exc, TimeoutError) else 'heartbeat failed')
            await self._failed(s)

    async def _maintain(self, s):
        link = self._links[id(s)]
        try:
            while not self.closing:
                await asyncio.sleep(self._network_seconds(s, 'heartbeat_ms', HEARTBEAT_SECONDS))
                binding = self._policies.get(id(s))
                if binding is None or getattr(s, '_transport_retiring', False) or not self.current(s, binding[1]):
                    return
                try:
                    self._check_negotiation(s)
                except TimeoutError:
                    self._disconnect_cause(s, 3, 'negotiation timeout')
                    binding[2] = True
                    s.writer.close()
                    return
                idle = self._network_seconds(s, 'transport_idle_ms', IDLE_SECONDS)
                if time.monotonic_ns() - link.last_rx_ns >= idle * 1e9:
                    self._disconnect_cause(s, 3, 'peer silence timeout')
                    binding[2] = True
                    s.writer.close()
                    return
                # One task/exchange and no waiting heartbeat behind application
                # traffic. Shared policy separately bounds pending/retired ACKs.
                slot = self._slots.get(id(s))
                if (link.heartbeat is None or link.heartbeat.done()) and not (slot and slot.contenders):
                    link.heartbeat = asyncio.create_task(self._heartbeat(s))
        finally:
            if link.heartbeat is not None:
                link.heartbeat.cancel()
                await asyncio.gather(link.heartbeat, return_exceptions=True)

    def begin_command(self, s: TransportSession, *, command_op=None):
        if not s.connected or getattr(s, '_transport_retiring', False) and not self._teardown_writer(s):
            raise ConnectionError("robot disconnected")
        limit = 8 if command_op is None or command_op == wire.STOP else 7
        if len(s.pending) >= limit:
            raise AdmissionError("command acknowledgment backlog")
        s.tx_seq = (s.tx_seq + 1) & 0xFFFFFFFF

    def _consumer_current(self, s, generation):
        binding = self._policies.get(id(s))
        return (not self.closing and not getattr(s, '_transport_retiring', False)
                and binding is not None and self.current(s, binding[1])
                and not s.writer.is_closing() and self.connection_generation(s) == Ok(generation))

    def submit_consumer(self, s, *, topic, received_ns, value, deliver):
        generation = self.connection_generation(s)
        if type(generation) is not Ok or not self._consumer_current(s, generation.value):
            from rrv2.protocol.types import Submit
            return Submit(False, 0, 1, Code.STALE)
        return self.consumers.submit(s, generation.value, topic, received_ns, value, deliver)

    def _credentials(self):
        def authenticate(frame):
            span = protocol.credential_field(frame)
            return span is None or hmac.compare_digest(frame.payload[span], self.token)
        def seal(frame):
            span = protocol.credential_field(frame)
            if span is None:
                return Ok(frame)
            return Ok(replace(frame, payload=frame.payload[:span.start] + self.token + frame.payload[span.stop:]))
        return protocol.Credentials(authenticate, seal)

    @staticmethod
    def _value(result):
        if not isinstance(result, Ok):
            raise wire.WireError('protocol operation rejected')
        return result.value

    async def _policy_call(self, callback, *args):
        try:
            result = callback(*args)
            return await result if inspect.isawaitable(result) else result
        except Exception:
            raise wire.WireError('protocol policy failed') from None

    def _context(self, s, identity=None, *, received_ns=None):
        stopped, config = self.hooks.context(s) if self.hooks.context else (False, None)
        return protocol.ProtocolContext(identity or self._policies[id(s)][1], True, stopped,
                                        time.monotonic_ns() // 1000,
                                        config.resolved['policy']['network']['connect_timeout_ms'] if config else 5000,
                                        config, s.capabilities, received_ns)

    async def read_frame(self, reader, policy, timeout=HELLO_SECONDS, on_timeout=None):
        async def read():
            prefix = await reader.readexactly(26)
            size = self._value(await self._policy_call(policy.header_size, prefix))
            if type(size) is not int or not 26 <= size <= 34:
                raise wire.WireError('invalid selected header size')
            payload_size = HEADER.unpack(prefix)[3]
            if payload_size > 4096:
                raise wire.WireError('invalid fleet length')
            raw = prefix + await reader.readexactly(size - 26 + payload_size)
            frame = self._value(await self._policy_call(policy.decode, raw))
            if type(frame) is not Frame:
                raise wire.WireError('invalid decoded frame')
            return frame
        if on_timeout is None:
            return await asyncio.wait_for(read(), timeout)
        pending = asyncio.create_task(read())
        try:
            while True:
                try:
                    return await asyncio.wait_for(asyncio.shield(pending), timeout)
                except asyncio.TimeoutError:
                    if not await on_timeout():
                        raise
        finally:
            if not pending.done():
                pending.cancel()
            await asyncio.gather(pending, return_exceptions=True)

    @staticmethod
    def _safe_teardown_stop(frame):
        if frame.kind != wire.COMMAND:
            return False
        if frame.version == 1 and len(frame.payload) == wire.COMMAND_DATA.size:
            expected = wire.COMMAND_DATA.pack(wire.STOP, 0, 0, 300, bytes(32))
            return frame.payload[:-32] + bytes(32) == expected
        if frame.version == 2 and len(frame.payload) == MOTION.size:
            expected = MOTION.pack(wire.STOP, bytes(32), 0, 0, 0, 0, bytes(32))
            return frame.payload[:1] + bytes(32) + frame.payload[33:] == expected
        return False

    async def _write_frame(self, s, frame, *, fence=None, budget=4130, assigned=None):
        if getattr(s, '_transport_retiring', False) and not (
                self._teardown_writer(s) and assigned is None and frame.version == 1
                and (frame.robot_id, frame.session_id) == (s.robot_id, s.session_id) and self._safe_teardown_stop(frame)):
            raise wire.WireError('retired write rejected')
        binding = self._policies.get(id(s))
        policy = binding[0] if binding else self._new_policy(self._credentials())
        raw = self._value(await self._policy_call(policy.encode, frame))
        if type(raw) is not bytes or len(raw) > budget:
            raise wire.WireError('invalid encoded frame')
        if getattr(s, '_transport_retiring', False):
            if not (self._teardown_writer(s) and assigned is None and frame.version == 1
                and (frame.robot_id, frame.session_id) == (s.robot_id, s.session_id) and self._safe_teardown_stop(frame)):
                raise wire.WireError('stale feature completion')
            encoded = decode_frame(raw, allow_v2=True)
            expected = frame
            if encoded.version == 2:
                identity = binding[1] if binding else None
                if type(identity) is not Identity or policy.version != 2:
                    raise wire.WireError('unsafe teardown version')
                expected = replace(frame, version=2, boot_id=identity.boot_id)
            if (not self._safe_teardown_stop(encoded) or not self._credentials().authenticate(encoded)
                    or replace(encoded, payload=expected.payload) != expected):
                raise wire.WireError('unsafe teardown encoding')
        if fence is not None and not self.current(s, fence):
            raise wire.WireError('stale feature completion')
        if assigned is not None:
            try:
                result = assigned(RequestMeta(fence, frame.seq))
                if inspect.isawaitable(result):
                    if inspect.iscoroutine(result):
                        result.close()
                    result = Error(Code.FAILED)
            except Exception:
                result = Error(Code.FAILED)
            if getattr(s, '_transport_retiring', False) or not self.current(s, fence):
                return Error(Code.STALE)
            if type(result) is Error:
                return result
            if type(result) is not Ok or result.value is not None:
                return Error(Code.FAILED)
        observation = self.diagnostics.begin_write(self.diagnostic_epoch(s), len(raw), frame.seq if frame.kind == wire.COMMAND else None)
        failed = True
        try:
            s.writer.write(raw)
            self._release_preparation(s)
            if isinstance(observation, Ok):
                self.diagnostics.handed(observation.value)
            await asyncio.wait_for(s.writer.drain(), self._network_seconds(s, 'write_timeout_ms', WRITE_SECONDS))
            if fence is not None and not self.current(s, fence):
                raise ConnectionError('stale write completion')
            failed = False
            return len(raw)
        except TimeoutError:
            raise
        except OSError:
            raise ConnectionError('transport write failed') from None
        finally:
            if isinstance(observation, Ok):
                self.diagnostics.end_write(observation.value, failed=failed)

    async def write_command(self, s: TransportSession, packet: wire.Packet):
        if type(packet.payload) is not bytes or len(packet.payload) > 4096:
            raise AdmissionError('invalid command byte budget')
        async with self.command_slot(s):
            binding = self._policies.get(id(s))
            await self._write_frame(s, Frame(packet.kind, packet.robot_id, packet.session_id,
                packet.seq, packet.uptime_ms, packet.payload), fence=binding[1] if binding else None)

    def current(self, s, identity):
        binding = self._policies.get(id(s))
        return (s.connected and self.registry.sessions.get(s.key) is s and binding is not None
                and binding[1] == identity and not binding[2])

    def connection_generation(self, s):
        """Retained current-object ownership only, including terminal cleanup.

        This is not authentication, readiness, liveness or send permission.
        """
        link = self._links.get(id(s))
        if (self.registry.sessions.get(s.key) is not s or id(s) not in self._policies
                or link is None or type(link.generation) is not int
                or not 0 < link.generation < 2**64):
            return Error(Code.STALE)
        return Ok(link.generation)

    def negotiated_identity(self, s):
        """Detached completion evidence for this exact current connection."""
        binding = self._policies.get(id(s))
        if self.closing or binding is None or binding[0].version != 2:
            return None
        try:
            identity = binding[0].active_identity()
            closing = getattr(s.writer, 'is_closing', lambda: False)()
        except Exception:
            return None
        if closing or type(identity) is not Identity or not self.current(s, identity):
            return None
        return identity

    def negotiated_features(self, s):
        if self.negotiated_identity(s) is None:
            return 0
        selected = getattr(self._policies[id(s)][0], 'selected', None)
        return selected.supported if selected is not None else 0

    @staticmethod
    def _feature_identity(value):
        from rrv2.protocol.replay import ReplayObservation, ReplayGap
        if type(value) in (ReplayObservation, ReplayGap):
            return value.delivery
        return (getattr(getattr(value, 'meta', None), 'identity', None)
                or getattr(getattr(value, 'stamp', None), 'identity', None)
                or getattr(value, 'identity', None))

    async def _feature_call(self, s, callback, value, *, replies=False):
        identity = self._policies[id(s)][1]
        supplied = self._feature_identity(value)
        if getattr(s, '_transport_retiring', False) or not self.current(s, identity) or supplied != identity:
            return Error(Code.STALE)
        result = callback(value)
        if inspect.isawaitable(result):
            result = await result
        if getattr(s, '_transport_retiring', False) or not self.current(s, identity):
            return Error(Code.STALE)
        if not isinstance(result, (Ok, Error)):
            raise wire.WireError('invalid feature result')
        if isinstance(result, Ok):
            if replies:
                FeatureReplyBuffer(result.value)
            elif result.value is not None:
                raise wire.WireError('invalid feature result')
        return result

    async def submit_feature(self, s, value, *, completion=False, assigned=None):
        if assigned is not None and (completion or not callable(assigned)):
            return Error(Code.INVALID)
        did_assign = False
        reserved = False
        def register(meta):
            nonlocal did_assign
            did_assign = True
            return assigned(meta)
        binding = self._policies.get(id(s))
        identity = binding[1] if binding else None
        meta_identity = self._feature_identity(value)
        if getattr(s, '_transport_retiring', False) or not self.current(s, identity) or meta_identity != identity:
            return Error(Code.STALE)
        policy = binding[0]
        try:
            priority_op = wire.STOP if type(value) is MotionRequest and value.opcode == 'stop' else None
            async with self.command_slot(s, command_op=priority_op):
                result = await self._policy_call(policy.encode_event if completion else policy.encode_request, value)
                if not self.current(s, identity):
                    return Error(Code.STALE)
                if isinstance(result, Error):
                    return result
                frame = self._value(result)
                if type(frame) is not Frame:
                    raise wire.WireError('invalid outgoing frame')
                if (frame.robot_id, frame.session_id, frame.boot_id) != (identity.robot_id, identity.session_id, getattr(identity, 'boot_id', 0)):
                    return Error(Code.STALE)
                if not wire.newer(frame.seq, s.tx_seq):
                    return Error(Code.STALE)
                s.tx_seq = frame.seq
                reserved = True
                written = await self._write_frame(s, frame, fence=identity,
                                                 assigned=register if assigned is not None else None)
                if type(written) is Error:
                    return written
        except asyncio.CancelledError:
            if reserved and assigned is not None:
                try:
                    if self.current(s, identity):
                        if did_assign:
                            await self._failed(s)
                        else:
                            binding[2] = True  # sealing was cancelled before any handoff
                finally:
                    s.writer.close()  # captured connection only, never its successor
            raise
        except AdmissionError:
            return Error(Code.BUSY)
        except Exception as exc:
            self._disconnect_cause(s, 3 if isinstance(exc, TimeoutError) else 8,
                                   'write timeout' if isinstance(exc, TimeoutError) else 'write failed')
            if not self.current(s, identity):
                if did_assign:
                    s.writer.close()
                return Error(Code.STALE)
            await self._failed(s)
            return Error(Code.FAILED)
        return Ok(None)

    async def _failed(self, s):
        if getattr(s, '_transport_retiring', False):
            return  # Retained cleanup owns terminal effects; no duplicate STOP.
        binding = self._policies.get(id(s))
        was_current = binding is not None and self.current(s, binding[1])
        if binding is not None:
            binding[2] = True
        try:
            if was_current and self.hooks.effect:
                await self.hooks.effect(s, 'stop')
        except Exception:
            pass  # Closing is mandatory even when the best-effort control STOP fails.
        finally:
            s.writer.close()

    @asynccontextmanager
    async def _owner_delivery(self, s, remaining):
        slot = self._slots.get(id(s))
        reserved = any(a.kind in ('send', 'set_version') for a in remaining)
        if not reserved:
            self._release_preparation(s, force=True)
        elif slot is not None:
            # Preserve inline action order and the policy's preconstructed
            # sequences. Nested callers receive BUSY, never reserve or wait on
            # this callback. Already queued waiters receive the same rejection.
            slot.callback_blocked = True
            slot.changed.set()
        try:
            if reserved:
                async with asyncio.timeout(self._network_seconds(s, 'write_timeout_ms', WRITE_SECONDS)):
                    yield
            else:
                yield
        finally:
            if reserved and slot is not None:
                slot.callback_blocked = False

    async def _execute(self, s, disposition):
        if type(disposition) is not Disposition:
            raise wire.WireError('invalid protocol disposition')
        binding = self._policies[id(s)]
        used_bytes = 0
        try:
            for index, action in enumerate(disposition.actions):
                self._check_negotiation(s)
                if binding[2]:
                    break
                if getattr(s, '_transport_retiring', False) or not self.current(s, binding[1]):
                    raise wire.WireError('stale protocol action')
                if action.kind == 'send':
                    async with self.command_slot(s):
                        frame = action.frame
                        if frame.robot_id != s.robot_id or frame.session_id != s.session_id:
                            raise wire.WireError('outgoing identity changed')
                        if not wire.newer(frame.seq, s.tx_seq):
                            raise wire.WireError('outgoing sequence reused')
                        s.tx_seq = frame.seq
                        if frame.version == 1 and frame.kind == wire.COMMAND and frame.payload and frame.payload[0] <= wire.SENSORS:
                            if len(s.pending) >= 8:
                                raise wire.WireError('command acknowledgment backlog')
                            s.pending[frame.seq] = (frame.payload[0], time.monotonic(), 'protocol')
                        used_bytes += await self._write_frame(s, frame, fence=binding[1], budget=4096 - used_bytes)
                elif action.kind == 'set_version':
                    used_bytes += action.encoded_bytes
                    if used_bytes > 4096:
                        raise wire.WireError('protocol action byte limit')
                    if (action.frame.robot_id, action.frame.session_id) != (s.robot_id, s.session_id):
                        raise wire.WireError('selected identity changed')
                    self._value(await self._policy_call(binding[0].select_version, action.frame))
                    binding[1] = Identity(s.robot_id, action.frame.boot_id, s.session_id)
                    link = self._links.get(id(s))
                    if link is not None:
                        # Legacy receipts have no boot/acquisition provenance;
                        # never relabel them as selected-v2 stream evidence.
                        link.last_state_ns = link.last_imu_ns = None
                        link.last_tof_ns = [None, None, None]
                    self._open_diagnostics(s, binding[1])
                elif action.kind == 'deliver':
                    used_bytes += action.encoded_bytes
                    if used_bytes > 4096:
                        raise wire.WireError('protocol action byte limit')
                    async with self._owner_delivery(s, disposition.actions[index + 1:]):
                        result = binding[0].features.received(action.event)
                        if inspect.isawaitable(result):
                            result = await result
                    if not isinstance(result, (Ok, Error)) or isinstance(result, Error) and result.code != Code.UNSUPPORTED:
                        raise wire.WireError('feature delivery failed')
                elif action.kind == 'close':
                    self._disconnect_cause(s, 4, 'protocol rejected')
                    binding[2] = True
                    s.writer.close()
                elif self.hooks.effect:
                    async with self._owner_delivery(s, disposition.actions[index + 1:]):
                        await self.hooks.effect(s, action.kind)
                else:
                    raise wire.WireError('missing protocol effect')
        except TimeoutError:
            raise  # Preserve the independent total deadline's typed cause.
        except Exception:
            # Outer policy_step releases its reservation before STOP cleanup.
            raise wire.WireError('protocol action failed') from None
        self._check_negotiation(s)
        if disposition.mode == 'closed':
            self._disconnect_cause(s, 4, 'protocol rejected')
            binding[2] = True
            s.writer.close()
        return disposition.dispatch_legacy and not binding[2]

    async def dispatch(self, s: TransportSession, packet: wire.Packet, *, received_ns=None):
        now = time.monotonic() if received_ns is None else received_ns / 1e9
        s._consumer_receipt = (packet.kind, packet.seq, received_ns)
        handler = self.hooks.packet_handlers.get(packet.kind)
        if handler is None:
            raise wire.WireError("unexpected device packet type")
        data = await handler(s, packet, now)
        self.hooks.received(s, packet, data)

    def _next_generation(self):
        if self._generation >= 2**64 - 1:
            raise wire.WireError('connection generation exhausted')
        self._generation += 1
        return self._generation

    async def _cleanup_session(self, s):
        """Captured teardown must settle before any successor can publish."""
        try:
            # The receive task signals only after every inline domain callback
            # has unwound. It can then join this cleanup without a circular wait.
            await s._transport_receive_done.wait()
            await self.consumers.quiesce(s)
            maintenance = s._transport_maintenance
            if maintenance is not None:
                maintenance.cancel()
                await asyncio.gather(maintenance, return_exceptions=True)
            await self.hooks.disconnect(s)
        finally:
            s.connected = False
            epoch = self._diagnostic_epochs.pop(id(s), None)
            link = self._links.pop(id(s), None)
            if epoch is not None:
                self.diagnostics.disconnect(epoch, reason=link.reason if link else 5)
            binding = self._policies.pop(id(s), None)
            if binding:
                try:
                    binding[0].close()
                except Exception:
                    self.hooks.error(s, wire.WireError('protocol cleanup failed'))
            s.writer.close()
            try:
                await asyncio.wait_for(s.writer.wait_closed(), .3)
            except (OSError, TimeoutError):
                pass

    def _cleanup_once(self, s):
        s._transport_retiring = True
        self.consumers.retire(s)
        if s._transport_cleanup is None:
            cleanup = asyncio.create_task(self._cleanup_session(s))
            s._transport_cleanup = cleanup
            self._retiring[s.key] = cleanup
            def settled(task):
                # Consume exceptions even when the candidate timed out. The
                # captured task still retains its outcome for joining callers.
                if not task.cancelled():
                    task.exception()
                if self._retiring.get(s.key) is task:
                    self._retiring.pop(s.key, None)
            cleanup.add_done_callback(settled)
        return s._transport_cleanup

    async def _retire(self, old, reader, writer):
        old._transport_retiring = True
        if old._transport_task is not None and not old._transport_task.done():
            old._transport_task.cancel()
        cleanup = self._cleanup_once(old)
        # Shield owner cleanup: candidate cancellation/timeout may not turn a
        # still-running authority retirement into permission to publish around it.
        try:
            async with asyncio.timeout(WRITE_SECONDS):
                await asyncio.shield(cleanup)
                if old._transport_task is not None:
                    await asyncio.shield(asyncio.gather(old._transport_task, return_exceptions=True))
        except TimeoutError:
            raise
        except Exception:
            raise wire.WireError('predecessor cleanup failed') from None
        if reader.at_eof() or writer.is_closing() or self.closing:
            raise ConnectionError('candidate lost during retirement')

    async def accept(self, reader, writer):
        task = asyncio.current_task()
        s = None
        policy = None
        maintenance = None
        published = False
        admission_key = None
        if self.closing or len(self.handlers) + len(self._retiring) >= max(8, self.registry.max_robots*2):
            writer.close()
            return
        self.handlers.add(task)
        try:
            credentials = self._credentials()
            policy = self._new_policy(credentials)
            first = await self.read_frame(reader, policy, HELLO_SECONDS)
            if first.kind != wire.HELLO or len(first.payload) != wire.HELLO_DATA.size:
                raise wire.WireError("expected HELLO")
            capabilities, token, firmware = wire.HELLO_DATA.unpack(first.payload)
            if not credentials.authenticate(first):
                raise wire.WireError("invalid fleet token")
            received_ns = time.monotonic_ns()
            key = wire.robot_key(first.robot_id)
            if key in self._admissions or key in self._retiring:
                raise wire.WireError('robot admission busy')
            old = self.registry.sessions.get(key)
            replacing = old is not None and old.connected
            if replacing:
                if self.negotiated_identity(old) is None or not capabilities & (1 << 31):
                    raise wire.WireError(f'duplicate active robot ID {key}')
            else:
                old = self.registry.admit(first.robot_id)
            self._admissions[key] = task
            admission_key = key
            s = self.hooks.create_session(first, writer, capabilities,
                                          firmware.rstrip(b"\0").decode("utf-8", errors="replace"))
            s.recovery_identity = None
            s.recovery_generation = 0
            s._transport_task = s._transport_cleanup = s._transport_maintenance = None
            s._transport_receive_done = asyncio.Event()
            s._transport_retiring = False
            self._policies[id(s)] = [policy, LegacyIdentity(s.robot_id, s.session_id), False]
            hooks = self.hooks.features(s) if self.hooks.features else FeatureHooks()
            policy.bind_features(replace(hooks,
                control=lambda value: self._feature_call(s, hooks.control, value, replies=True),
                navigation=lambda value: self._feature_call(s, hooks.navigation, value, replies=True),
                received=lambda value: self._feature_call(s, hooks.received, value)))
            writer.get_extra_info("socket").setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            last_rx_ns = received_ns
            if replacing:
                identity, last_rx_ns = await recovery.negotiate(self, s, reader, policy, HELLO_SECONDS)
                self._policies[id(s)][1] = identity
            else:
                identity = self._policies[id(s)][1]
            generation = self._next_generation()
            evidence = None
            carried = False
            if old is None:
                carried = self.hooks.prepare_session(s, None, first)  # unchanged initial composition
            else:
                evidence = recovery.evidence(s, old, identity, generation, received_ns)
                recovery.notify(self.hooks.prepare_recovery, s, old, first, evidence)
            # Validation/preparation above is reversible. Retirement below is
            # not: any failure closes the candidate, never resurrects old owners.
            if old is not None and (old.connected or getattr(old, "_transport_cleanup", None) is not None):
                await self._retire(old, reader, writer)
            if self.registry.sessions.get(s.key) is not old:
                raise wire.WireError('candidate predecessor changed')
            s.recovery_identity, s.recovery_generation = identity, generation
            s._transport_task = task
            self.registry.register(s)
            published = True
            self._links[id(s)] = Link(generation, last_rx_ns)
            self._open_diagnostics(s, identity)
            self._observe_frame(s, first)
            self.hooks.registered(s, first, carried)
            if evidence is not None:
                recovery.notify(self.hooks.recovered, s, evidence)
            self._admissions.pop(key, None)
            admission_key = None
            if not replacing:
                await self._policy_step(s, policy.begin)
                if not self._policies[id(s)][2]:
                    await self.hooks.started(s)
            maintenance = asyncio.create_task(self._maintain(s))
            s._transport_maintenance = maintenance
            while not self.closing and not s._transport_retiring and not self._policies[id(s)][2]:
                await self._policy_step(s, policy.tick)
                if self._policies[id(s)][2]:
                    break
                async def on_timeout():
                    await self._policy_step(s, policy.tick)
                    return not self._policies[id(s)][2]
                packet = await self.read_frame(reader, policy, 1.0, on_timeout)
                received_ns = time.monotonic_ns()
                link = self._links[id(s)]
                if received_ns - link.last_rx_ns >= self._network_seconds(s, 'transport_idle_ms', IDLE_SECONDS) * 1e9:
                    raise TimeoutError('peer silence')
                epoch = self.diagnostic_epoch(s)
                snapshot = self.diagnostics.host_snapshot(epoch)
                receipt = (epoch, snapshot.value.measurement_epoch, snapshot.value.observed_ns) if isinstance(snapshot, Ok) else None
                if packet.robot_id != s.robot_id or packet.session_id != s.session_id:
                    raise wire.WireError("packet identity/session changed")
                identity = self._policies[id(s)][1]
                if isinstance(identity, Identity) and packet.boot_id != identity.boot_id:
                    raise wire.WireError('packet boot identity changed')
                if not wire.newer(packet.seq, s.rx_seq):
                    raise wire.WireError("replayed/out-of-order packet")
                gap = ((packet.seq - s.rx_seq) & 0xFFFFFFFF) - 1
                s.sequence_gaps += gap
                s.rx_seq = packet.seq
                s.packets += 1
                if not credentials.authenticate(packet):
                    raise wire.WireError('invalid fleet token')
                try:
                    if await self._policy_step(s, policy.received, packet, receipt=(packet, received_ns)):
                        await self.dispatch(s, packet, received_ns=received_ns)
                except Exception:
                    self._reject_frame(packet, receipt)
                    raise
                if self._policies[id(s)][2]:
                    self._reject_frame(packet, receipt)
                else:
                    self._accepted_activity(s, packet, received_ns)
                    if receipt is not None:
                        self._observe_frame(s, packet, receipt)
        except (OSError, ValueError, asyncio.TimeoutError, asyncio.IncompleteReadError) as exc:
            if s is not None and not isinstance(exc, asyncio.IncompleteReadError):
                self._disconnect_cause(s, 3 if isinstance(exc, TimeoutError) else 4 if isinstance(exc, ValueError) else 8,
                                       'peer timeout' if isinstance(exc, TimeoutError) else 'transport receive failed')
            self.hooks.error(s, exc)
        finally:
            try:
                if published:
                    s._transport_receive_done.set()
                    await asyncio.shield(self._cleanup_once(s))
                else:
                    # Unpublished candidates never touch application teardown,
                    # particularly wire-identity-keyed authority retirement.
                    if policy is not None:
                        policy.close()
                    if s is not None:
                        self._policies.pop(id(s), None)
                    writer.close()
                    try:
                        await asyncio.wait_for(writer.wait_closed(), .3)
                    except (OSError, TimeoutError):
                        pass
            except Exception:
                self.hooks.error(s, wire.WireError('disconnect cleanup failed'))
            finally:
                if admission_key is not None and self._admissions.get(admission_key) is task:
                    self._admissions.pop(admission_key, None)
                self.handlers.discard(task)

    async def close(self):
        if self.closing:
            return
        self.closing = True
        self.consumers.close()
        try:
            await self.diagnostics.stop_probe()
            if self.listener:
                self.listener.close()
                await self.listener.wait_closed()
            await self.hooks.stop()
            for s in self.registry.sessions.values():
                s.writer.close()
            if self.handlers:
                await asyncio.gather(*list(self.handlers), return_exceptions=True)
            if self._retiring:
                await asyncio.gather(*list(self._retiring.values()), return_exceptions=True)
            await self.consumers.aclose()
            result = self.hooks.closed()
            if inspect.isawaitable(result):
                await result
        finally:
            await self.diagnostics.close()
