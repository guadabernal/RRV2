#!/usr/bin/env python3
"""LAN fleet server, capture recorder and waypoint controller (1–16 robots).

Run `python host/fleet_server.py --demo` for the native live GUI with two
simulated TCP robots, or see docs/control/persistent-client-api.md for physical robots.
"""
from __future__ import annotations

import asyncio
from collections import deque
from copy import copy, deepcopy
from types import MappingProxyType
from dataclasses import asdict, replace
from pathlib import Path
import inspect
import hashlib
import json
import weakref
import re
import time
import uuid

import fleet_protocol as wire
from rrv2.registry import RobotRegistry
from rrv2.transport import ConnectionServer, TransportHooks
from rrv2.config import ExploreConfig, Profile, config_for, load_profiles
from rrv2.control.exploration import Explorer, sector_ranges_mm
from rrv2.control.commands import OP_NAMES, command_payload
from rrv2.control.handles import ControlHandle
from rrv2.control.mission import MissionControl
from rrv2.estimation.odometry import PoseReader
from rrv2.mapping.live_map import LiveMap, MapConfig
from rrv2.control.channels import counts_per_second, to_channels, to_chassis
from rrv2.estimation import Odometry, yaw_from_quat
from rrv2.navigation import Waypoint, guide, wheel_speeds

from rrv2.storage.recorder import Recorder
from rrv2.runtime.session import Session
from rrv2.runtime.services import Services, redact, consumer_bytes
from rrv2.api.client import ClientReads, RobotSummary
from rrv2.transport.diagnostics import HostEpoch
from rrv2.runtime.map_queries import bind_queries
from rrv2.mapping.query import MapInput
from rrv2.mapping.state import MappingWork
from rrv2.workers import MapperSlots
from rrv2.mapping.values import StructuredRecord, CloseResult
from rrv2.protocol.types import LegacyIdentity, Identity
from rrv2.protocol.negotiation import PolicyOptions
from rrv2.protocol.session import create_policy
from rrv2.config.snapshot import ConfigSnapshot
from rrv2.config import runtime as config_runtime
from rrv2.protocol.types import Code, Error, Ok, Submit, freeze_json, uint
from rrv2.protocol.features import (FeatureHooks, Sample, CommandResult, ConfigResult,
                                    Event, WireReservation, Estimate, Record)
from rrv2.runtime.paths import ROOT, DEMO_TOKEN
from rrv2.api.client import ClientAPI, ClientProfile, ClientRobot, MapReader, ServiceEvent
from rrv2.api.observations import from_sample, from_legacy


class _ConsumerDelivery:
    """Fixed metadata/weakrefs only; all frame/event/pose bytes stay in the envelope."""
    __slots__ = ('runtime', 'session', 'owner', 'config', 'had_config', 'epoch',
                 'generation', 'kind', 'subscription', 'digest', 'armed', 'used',
                 'stream', 'robot_key', 'discarded')

    def __init__(self, runtime, session, owner, value, generation, subscription):
        self.runtime, self.session, self.owner = weakref.ref(runtime), weakref.ref(session), weakref.ref(owner)
        self.had_config = session.config_snapshot is not None
        self.config = weakref.ref(session.config_snapshot) if self.had_config else None
        self.epoch = getattr(session, '_consumer_epoch', 0)
        self.generation, self.kind, self.subscription = generation, value[0], subscription
        self.digest = hashlib.sha256(value[1]).digest()
        self.armed = self.used = False
        self.stream = self.robot_key = None
        self.discarded = False
        if value[0] == 'service':
            body = json.loads(value[1])
            if type(body['data']) is dict and body['data'].get('schema') == 'rrv2.observation.v1':
                self.stream = body['data']['stream']
                self.robot_key = body['robot_key']

    def discard(self, reason):
        if self.discarded or self.stream is None:
            return
        self.discarded = True
        runtime = self.runtime()
        if runtime is not None:
            runtime._services.note_discard(self.subscription, self.generation,
                                           self.robot_key, self.stream, reason)

    def current(self):
        runtime, session, owner = self.runtime(), self.session(), self.owner()
        if (runtime is None or session is None or owner is None or runtime.closing
                or runtime._services._closed or not session.connected
                or runtime.sessions.get(session.key) is not session
                or getattr(session.writer, 'is_closing', lambda: False)()
                or getattr(session, '_consumer_epoch', 0) != self.epoch):
            return False
        evidence = runtime.transport.connection_generation(session)
        if type(evidence) is not Ok or type(evidence.value) is not int or evidence.value != self.generation:
            return False
        if self.had_config:
            if self.config() is None or session.config_snapshot is not self.config():
                return False
        elif session.config_snapshot is not None:
            return False
        return owner is (session.mapping if self.kind == 'mapping' else runtime._services)

    def __call__(self, value):
        if not self.armed:
            return Error(Code.BUSY)
        if self.used or not self.current():
            return Error(Code.STALE)
        try:
            consumer_bytes(value)
            if value[0] != self.kind or hashlib.sha256(value[1]).digest() != self.digest:
                return Error(Code.INVALID)
        except (ValueError, TypeError):
            return Error(Code.INVALID)
        self.used = True
        owner = self.owner()
        if self.kind == 'mapping':
            if self.runtime()._legacy_motion_unknown(self.session()):
                return Error(Code.NOT_READY)
            return owner.apply_frame(MappingWork(value[1]))
        return owner.deliver_consumer(value, self.subscription)


class FleetServer:
    def __init__(self, token: str, profiles: dict[str, Profile] | None = None,
                 capture_dir: Path = ROOT / "data", max_robots: int = 4, *, protocol_options=None,
                 capture_quota_bytes=1024**3, shared_workspace=None, timing_policy=None,
                 navigation_evidence=None):
        if not re.fullmatch(r"[0-9a-fA-F]{32}", token):
            raise ValueError("RRV2_FLEET_TOKEN must be exactly 32 hex characters")
        if type(max_robots) is not int or not 1 <= max_robots <= 16:
            raise ValueError("max_robots must be an integer between 1 and 16")
        if protocol_options is not None and type(protocol_options) is not PolicyOptions:
            raise ValueError('invalid protocol options')
        self._protocol_options = protocol_options
        self._observation_source = uuid.uuid4().hex
        from rrv2.navigation.evidence import read_evidence
        from rrv2.runtime.navigation import NavigationRuntime
        evidence = None if navigation_evidence is None else read_evidence(navigation_evidence)
        self.navigation_runtime = NavigationRuntime(self, evidence)
        if timing_policy is None and evidence is not None:
            timing_policy = evidence.timing
        self._config_publication = False
        self.consumer_dropped = 0
        self.profiles = profiles or {}
        self.registry = RobotRegistry[Session](max_robots)
        self.recorder = Recorder(capture_dir, quota_bytes=capture_quota_bytes)
        self.shared_maps = None
        if shared_workspace is not None:
            from rrv2.mapping.shared import SharedMaps
            self.shared_maps = SharedMaps(self.recorder, shared_workspace)
            def evidence_changed(receipt):
                if receipt.get('shared') or receipt.get('journal'):
                    return
                for source in self.shared_maps.workspace.sources:
                    from rrv2.storage.publication import object_id
                    head = self.recorder.coverage.head
                    try:
                        matches = head is not None and (source.capture, object_id(source.directory)) == (head.source, head.storage)
                    except OSError:
                        matches = False
                    if matches and receipt["ordinal"] <= source.watermark:
                        self.shared_maps.notice(source.name, source.watermark, retracted=True)
            self.recorder.evidence_changed = evidence_changed
        self._mapper_slots = MapperSlots(max_robots)
        self.events = deque(maxlen=40)
        self._services = Services(self.events.append)
        self._map_queries = None
        from rrv2.runtime.lifecycle import Lifecycle
        self.lifecycle = Lifecycle(self, timing_policy)
        self.control = MissionControl(
            lambda: {key: self._control_handle(s) for key, s in self.sessions.items()},
            lambda: self.closing)
        self.transport = ConnectionServer(token.encode("ascii"), self.registry, TransportHooks(
            create_session=self._create_session, prepare_session=self._prepare_session,
            registered=self._registered, started=self._started, disconnect=self._disconnect,
            error=self._connection_error,
            packet_handlers={wire.STATE: self._receive_state, wire.TOF: self._receive_tof,
                             wire.IMU: self._receive_imu, wire.ACK: self._receive_ack,
                             wire.LOG: self._receive_log},
            received=self._record_received, stop=self.stop, closed=self._closed,
            context=self._protocol_context, effect=self._protocol_effect, features=self._feature_hooks,
            prepare_recovery=self._prepare_recovery, recovered=self._recovered),
            policy_factory=(None if protocol_options is None else
                            lambda credentials: create_policy(credentials, protocol_options)))
        self.control.bind_features(self._feature_sender)

    def navigation_evidence_status(self):
        from .navigation_supervisor import status
        return status(self)

    def reload_navigation_evidence(self, path, *, expected=None):
        from .navigation_supervisor import reload
        return reload(self, path, expected)

    def reenroll_navigation_unchanged(self, path, *, expected):
        from .navigation_supervisor import reenroll_unchanged
        return reenroll_unchanged(self, path, expected)

    async def start(self, bind: str = "0.0.0.0", port: int = 7447):
        try:
            if type(await self.recorder.astart()) is not Ok:
                raise RuntimeError("capture writer did not open")
            if self._protocol_options is not None and self._protocol_options.supported & (1 << 11):
                if type(await self.lifecycle.start()) is not Ok:
                    raise RuntimeError("reset journal did not open")
            if self.shared_maps is not None:
                self.shared_maps.start()
            await self.transport.start(bind, port, self._accept)
            if self._map_queries is None:
                self._map_queries = (self.shared_maps.port if self.shared_maps is not None else
                    bind_queries(self._map_query_input, self._map_query_inventory, lambda: self.closing or self._services._closed))
            legacy = self.client_api
            secret = self.token.decode('ascii')
            client = replace(legacy, snapshot=lambda: redact(legacy.snapshot(), secret),
                robot=lambda key: replace(legacy.robot(key), camera_url=redact(legacy.robot(key).camera_url, secret)),
                read_profiles=lambda: MappingProxyType({key: replace(profile,
                    name=redact(profile.name, secret), camera_url=redact(profile.camera_url, secret))
                    for key, profile in legacy.profiles.items()}))
            # Legacy embedded GUI commands are not authority ports for new services.
            client = replace(client, **{name: self.control.service_command for name in
                ('explore', 'stop', 'reset_map', 'reset_maps', 'forward', 'waypoint', 'sensors')})
            from rrv2.api.resets import ResetPorts
            await self._services.start(client, self._config_for, self._service_command, self._map_queries,
                                       self._client_read_ports(), ResetPorts(self.lifecycle.begin, self.lifecycle.status),
                                       self.navigation_runtime)
        except BaseException:
            try:
                await self.close()
            except BaseException:
                self.events.append('service startup cleanup failed')
            if not self._services._closed:
                try:
                    await self._closed()
                except BaseException:
                    self.events.append('service cleanup failed')
            raise

    async def _service_command(self, command=None, *args, **kwargs):
        key = getattr(command, 'key', getattr(command, 'robot_key', None))
        session = self.sessions.get(key)
        peer = self.lifecycle.peer(session) if session is not None else None
        if peer is not None and not peer.open and getattr(command, 'kind', None) in (
                'acquire', 'renew', 'drive', 'velocity', 'waypoint', 'reserve'):
            return Error(Code.NOT_READY)
        return await self.control.service_command(command, *args, **kwargs)

    def _client_read_ports(self):
        # Bound to this runtime, not a key that can resolve to another runtime.
        return ClientReads(self._robot_summaries,
            lambda: self._diagnostic_read('epochs'),
            lambda epoch: self._diagnostic_read('snapshot', epoch),
            lambda epoch, after_id, limit: self._diagnostic_read('replay', epoch, after_id, limit),
            lambda: self._diagnostic_read('usage'),
            self._robot_views, self._active_configuration, self._check_scope,
            self._graph_catalog, self._optimize_graph)

    def _diagnostic_read(self, operation, epoch=None, after_id=None, limit=None):
        if self.closing or self._services._closed:
            return Error(Code.CLOSED)
        owner = self.transport.diagnostics
        if operation == 'epochs':
            return owner.host_epochs()
        if operation == 'usage':
            return Ok(owner.usage())
        if type(epoch) is not HostEpoch:
            return Error(Code.INVALID)
        if operation == 'snapshot':
            return owner.host_snapshot(epoch)
        if (type(after_id) is not int or not 0 <= after_id < 2**64
                or type(limit) is not int or not 0 <= limit <= 128):
            return Error(Code.INVALID)
        return owner.host_replay(epoch, after_id, limit)

    def _robot_summaries(self):
        if self.closing or self._services._closed:
            return Error(Code.CLOSED)
        if len(self.sessions) > 16:
            return Error(Code.FULL)
        values = []
        for key, session in sorted(self.sessions.items()):
            generation = self.transport.connection_generation(session)
            generation = generation.value if type(generation) is Ok else None
            identity = self.transport.negotiated_identity(session)
            connected = (session.connected and generation is not None
                         and not session.writer.is_closing())
            if identity is None and connected:
                legacy = LegacyIdentity(session.robot_id, session.session_id)
                # A negotiating v2 binding is not confirmed identity evidence.
                if self.transport.current(session, legacy):
                    identity = legacy
            snapshot = session.config_snapshot
            configuration = snapshot.readiness if snapshot is not None else 'unconfigured'
            revision = None
            if type(identity) is Identity and snapshot is not None and configuration == 'active':
                proof = self.control.configurations.status(identity)
                if type(proof) is Ok and proof.value == snapshot:
                    revision = snapshot.revision
            name = redact(session.profile.name, self.token.decode('ascii'))
            name = name.encode('utf-8', errors='replace')[:128].decode('utf-8', errors='ignore')
            peer = self.lifecycle.peer(session)
            origin_ready = peer is None or peer.current() and peer.open
            values.append(RobotSummary(session.robot_id, name, identity, generation,
                bool(connected), bool(connected and origin_ready and self._control_handle(session).ready),
                revision, session.capabilities, configuration))
        return Ok(tuple(values))

    def _client_scope(self, session, summary):
        from rrv2.api.framing import value
        from rrv2.api.views import scope_read
        peer = self.lifecycle.peer(session)
        origin = peer.origin if peer is not None and peer.current() else None
        epochs = None
        if origin is not None and origin.native.revision == summary.revision:
            epochs = dict(native_epoch=origin.native.epoch, host_odom_epoch=origin.host_odom_epoch)
        return scope_read(dict(host_scope=self._observation_source, generation=summary.generation,
            identity=value(summary.identity), revision=value(summary.revision), origin=epochs))

    def _client_source(self, robot_id):
        summaries = self._robot_summaries()
        if type(summaries) is Error:
            return summaries
        summary = next((item for item in summaries.value if item.robot_id == robot_id), None)
        if summary is None or not summary.connected:
            return Error(Code.STALE)
        session = self.sessions[wire.robot_key(robot_id)]
        return Ok((session, summary, self._client_scope(session, summary)))

    def _check_scope(self, binding, expected):
        if self.closing or self._services._closed:
            return Error(Code.CLOSED)
        if not self.control.client_commands.current(binding):
            return Error(Code.STALE)
        source = self._client_source(binding.identity.robot_id)
        if type(source) is Error:
            return source
        _, summary, scope = source.value
        return Ok(None) if summary.identity == binding.identity and scope == expected else Error(Code.STALE)

    def _active_configuration(self, robot_id, expected):
        from rrv2.api.views import configuration_projection
        source = self._client_source(robot_id)
        if type(source) is Error:
            return source
        session, summary, scope = source.value
        if scope != expected:
            return Error(Code.STALE)
        if type(summary.identity) is not Identity:
            return Error(Code.UNSUPPORTED)
        if summary.revision is None:
            return Error(Code.NOT_READY)
        return Ok(configuration_projection(session.config_snapshot, scope))

    def _client_stream_token(self, session):
        generation = self.transport.connection_generation(session)
        return (generation, session.config_snapshot, getattr(session, '_consumer_epoch', 0))

    def _robot_views(self):
        from rrv2.api.framing import value
        from rrv2.api.service import RuntimeService
        from rrv2.api.views import robot_batch
        summaries = self._robot_summaries()
        if type(summaries) is Error:
            return summaries
        evaluated_ns = time.monotonic_ns()
        losses = tuple(entry for owner in self._services._started if isinstance(owner, RuntimeService)
                       for entry in owner.ports.loss())
        views = []
        for summary in summaries.value:
            session = self.sessions[wire.robot_key(summary.robot_id)]
            scope = self._client_scope(session, summary)
            peer = self.lifecycle.peer(session)
            origin = peer.origin if peer is not None and peer.current() else None
            estimate = session.estimation.snapshot_estimate() if summary.connected else None
            if estimate is not None and (estimate.stamp.identity != summary.identity
                    or estimate.stamp.revision != summary.revision
                    or origin is not None and (estimate is not origin.estimator.snapshot()
                        or estimate.stamp.native_epoch != origin.native.epoch)):
                estimate = None
            age = Error(Code.UNSUPPORTED if peer is None else Code.NOT_READY)
            if estimate is not None and peer is not None:
                age = peer.acquisition_age_ns(estimate.stamp, evaluated_ns)
            saved = getattr(session, '_client_stream_facts', None)
            token = self._client_stream_token(session)
            if saved is None or (saved[0][0] != token[0] or saved[0][1] is not token[1] or saved[0][2] != token[2]) or not summary.connected:
                session._client_stream_facts = (token, {})
            streams = tuple(session._client_stream_facts[1][key]
                            for key in sorted(session._client_stream_facts[1]))
            receipt = estimate.stamp.received_ns if estimate is not None else None
            views.append(dict(summary=value(summary), scope=scope, evaluated_ns=evaluated_ns,
                origin=None if origin is None else dict(native=value(origin.native),
                    host_odom_epoch=origin.host_odom_epoch),
                native_status=value(peer.current_status) if peer is not None and peer.current() else None,
                estimate=value(estimate), pose_age=dict(upper_ns=age.value if type(age) is Ok else None,
                    reason=None if type(age) is Ok else age.code.value,
                    receipt_age_ns=evaluated_ns-receipt if receipt is not None and receipt <= evaluated_ns else None),
                streams=streams, upstream_loss=tuple(dict(robot_key=robot, generation=generation,
                    stream=stream, counts=counts) for robot, generation, stream, counts in losses
                    if robot in (None, session.key))))
        return robot_batch(Ok(tuple(views)))

    def _graph_catalog(self):
        from rrv2.api.views import detached
        if self.closing or self._services._closed:
            return Error(Code.CLOSED)
        owner = self.shared_maps
        if owner is None:
            return Error(Code.UNSUPPORTED)
        catalog = owner.graph_catalog()
        if type(catalog) is Error:
            return catalog
        revision = owner.published
        return detached(Ok(dict(expected=dict(workspace=owner.workspace.name,
            selection=owner.workspace.selection.hex(), published_revision=revision.number,
            source=catalog.value['source'].hex(), generation=catalog.value['generation']),
            nodes=catalog.value['nodes'], phase=owner.phase, error=owner.error,
            plan=hashlib.sha256(owner.workspace.graph_plan).hexdigest() if owner.workspace.graph_plan else None,
            publication=dict(revision=revision.number, corrected=bool(revision.graph)),
            last_request=getattr(self, '_client_graph_request', None))))

    def _optimize_graph(self, expected, snapshot, pairs):
        from rrv2.mapping.shared_values import graph_plan
        catalog = self._graph_catalog()
        if type(catalog) is Error:
            result = catalog
        elif catalog.value['expected'] != expected:
            result = Error(Code.STALE)
        else:
            result = self.shared_maps.optimize(snapshot, pairs)
        try:
            digest = hashlib.sha256(graph_plan(snapshot, pairs)).hexdigest()
        except (ValueError, TypeError, AttributeError):
            digest = None
        self._client_graph_request = freeze_json(dict(expected=expected, plan=digest,
            admitted=type(result) is Ok, reason=result.code.value if type(result) is Error else None))
        return result

    def _map_query_inventory(self):
        if self.closing or self._services._closed:
            return Error(Code.CLOSED)
        if len(self.sessions) > 16:
            return Error(Code.FULL)  # never silently truncate retained map membership
        return Ok(tuple(sorted(self.sessions)))

    def _map_query_input(self, key):
        s = self.sessions.get(key)
        if s is None or self.closing or self._services._closed:
            return None
        if not hasattr(s, "_map_query_generation"):
            s._map_query_generation = object()
        return MapInput(LegacyIdentity(s.robot_id, s.session_id), s._map_query_generation, s.connected, s.mapping)

    def _config_for(self, key):
        s = self.sessions.get(key)
        return s.config_snapshot if s else None

    async def _closed(self):
        await self.lifecycle.close()
        self._mapper_slots.retire()
        try:
            await self._services.close()
        finally:
            map_results = await asyncio.gather(self._mapper_slots.close(),
                *(() if self.shared_maps is None else (self.shared_maps.close(),)))
            maps = CloseResult(all(m.settled for m in map_results),
                tuple(pid for m in map_results for pid in m.unsettled),
                discarded=sum(m.discarded for m in map_results))
            storage = await self.recorder.aclose()
            self.close_result = CloseResult(maps.settled and storage.settled,
                maps.unsettled + storage.unsettled, storage.durable_watermark,
                maps.discarded + storage.discarded)

    def activate_config(self, key, session_id):
        return self.control.activate_config(key, session_id)


    def event(self, session: Session, text: str):
        self.events.append(f"{session.profile.name} [{session.key}]: {text}")
        self.recorder.write(session.key, "event", session_id=session.session_id, text=text)

    async def _send(self, s: Session, op: int, left=0, right=0, purpose=""):
        async with self.transport.command_slot(s, command_op=op):
            self.transport.begin_command(s, command_op=op)
            payload = command_payload(s.profile, op, left, right, self.token)
            packet = wire.Packet(wire.COMMAND, s.robot_id, s.session_id, s.tx_seq, s.uptime_ms, payload)
            s.pending[s.tx_seq] = (op, time.monotonic(), purpose)
            s.last_command = f"{OP_NAMES[op]} #{s.tx_seq} ({left}, {right}) — waiting for ACK"
            # Tokens are never written to disk or displayed in snapshots.
            self.recorder.write(s.key, "tx", session_id=s.session_id, seq=s.tx_seq,
                                uptime_ms=s.uptime_ms, op=op, left=left, right=right,
                                unit="cps" if op == wire.DRIVE_SPEED else "pwm", lease_ms=300, purpose=purpose)
            await self.transport.write_command(s, packet)

    def _consumer_loss(self):
        self.consumer_dropped = min(2**64-1, self.consumer_dropped+1)
        self.events.append('optional consumer delivery rejected')

    def _submit_consumer(self, s, *, topic, received_ns, value, subscription=0):
        # There is deliberately no queue in this provider. T09b owns bounded
        # queued+in-flight storage and cooperative owner-loop scheduling.
        deliver = None
        try:
            consumer_bytes(value)
            uint(received_ns, 64)
            evidence = self.transport.connection_generation(s)
            if type(evidence) is not Ok or type(evidence.value) is not int or not 0 < evidence.value < 2**64:
                raise ValueError('unavailable captured connection')
            generation = evidence.value
            owner = s.mapping if value[0] == 'mapping' else self._services
            deliver = _ConsumerDelivery(self, s, owner, value, generation, subscription)
            if not deliver.current():
                raise ValueError('stale consumer')
            submit = getattr(self.transport, 'submit_consumer', None)
            if not callable(submit):
                raise ValueError('invalid optional consumer port')
            group = 'mapping:tof' if value[0] == 'mapping' else f'service:{subscription}:{topic}'
            result = submit(s, topic=group, received_ns=received_ns, value=value, deliver=deliver)
            if inspect.isawaitable(result):
                if inspect.iscoroutine(result):
                    result.close()
                raise ValueError('asynchronous consumer admission')
            if type(result) is not Submit or result.accepted and result.reason is not None:
                raise ValueError('invalid consumer admission')
            deliver.armed = result.accepted
            if not result.accepted:
                deliver.discard('stale' if result.reason in (Code.STALE, Code.CLOSED)
                                else 'rejected')
                self._consumer_loss()
            return result
        except Exception:
            if deliver is not None:
                deliver.discard('rejected')
            self._consumer_loss()
            return Submit(False, 0, 1, Code.FAILED)

    def _publish_optional(self, s, topic, data, *, received_ns=None, stream=None,
                          audience='all', preserve_missing=False):
        if getattr(self.transport, 'submit_consumer', None) is None:
            return self._services.publish(topic, s.key, lambda: data,
                                          audience=audience,
                                          received_ns=received_ns,
                                          preserve_missing=preserve_missing)
        receipt = time.monotonic_ns() if received_ns is None else received_ns
        # Transient composition closure is never retained or given to networking.
        return self._services.publish(topic, s.key, lambda: data,
            received_ns=received_ns if preserve_missing else receipt,
            audience=audience,
            preserve_missing=preserve_missing,
            submit=lambda value, ident: self._submit_consumer(s, topic=stream or topic,
                received_ns=receipt, value=value, subscription=ident))

    @staticmethod
    def _observation_ordinal(s, stream):
        ordinals = getattr(s, '_observation_ordinals', None)
        if ordinals is None:
            ordinals = s._observation_ordinals = {}
        ordinal = ordinals.get(stream, 0) + 1
        uint(ordinal, 64)
        ordinals[stream] = ordinal
        return ordinal

    def _publish_observation(self, s, observation):
        if observation.provenance.get('historical') or observation.provenance.get('source') not in ('v2', 'legacy'):
            return
        token = self._client_stream_token(s)
        saved = getattr(s, '_client_stream_facts', None)
        if saved is None or (saved[0][0] != token[0] or saved[0][1] is not token[1] or saved[0][2] != token[2]):
            saved = s._client_stream_facts = (token, {})
        saved[1][observation.stream] = freeze_json(dict(stream=observation.stream,
            generation=observation.generation, ordinal=observation.ordinal,
            sensor_id=observation.sensor_id, provenance=observation.provenance))
        self._publish_optional(s, observation.topic, observation.public(),
                               received_ns=observation.provenance['received_ns'] and
                               int(observation.provenance['received_ns']),
                               stream='imu:0' if observation.topic == 'imu' else observation.stream,
                               audience='public', preserve_missing=True)

    async def _accept(self, reader, writer):
        await self.transport.accept(reader, writer)

    def _create_session(self, first, writer, capabilities, firmware):
        key = wire.robot_key(first.robot_id)
        session = Session(first.robot_id, first.session_id, writer,
                          self.profiles.get(key, Profile(name=f"Robot {key[-6:]}")), capabilities,
                          firmware, writer.get_extra_info("peername")[0], first.seq, first.uptime_ms,
                          mapping_runtime=(self._mapper_slots, self.recorder))
        for owner in (session.estimation, session.mapping):
            bind = getattr(owner, 'bind_record_sink', None)
            if callable(bind):
                bind(self._record_sink(session))
        return session

    def _record_sink(self, session):
        def write(record):
            if self.closing or self._services._closed:
                return Error(Code.CLOSED)
            if (not session.connected or self.sessions.get(session.key) is not session
                    or getattr(session.writer, 'is_closing', lambda: False)()):
                return Error(Code.STALE)
            original = record.record if type(record) is StructuredRecord else record
            if type(original) is not Record:
                return Error(Code.INVALID)
            try:
                original.__post_init__()
            except (ValueError, TypeError, AttributeError):
                return Error(Code.INVALID)
            identity = self.transport.negotiated_identity(session)
            if identity is None:
                identity = LegacyIdentity(session.robot_id, session.session_id)
            if original.identity != identity:
                return Error(Code.STALE)
            try:
                result = self.recorder.write(session.key, 'record', session_id=session.session_id, record=record)
            except Exception:
                return Error(Code.FAILED)
            return Ok(None) if type(result) is Ok else result
        write.structured_record = True
        return write

    def _prepare_session(self, s, old, first):
        # A robot back within a minute without rebooting carries its map/exploration.
        # This policy belongs to the application, never the transport registry.
        carried = old is not None and not old.connected and old.last_state_at and \
            time.monotonic() - old.last_state_at < 60 and first.uptime_ms >= old.uptime_ms
        unknown = old is not None and self._legacy_motion_unknown(old)
        if unknown:
            inherit = getattr(s.estimation, 'inherit_legacy_gap', None)
            if not callable(inherit) or self._legacy_sync(inherit, True) is not None:
                raise wire.WireError('legacy quality carry unavailable')
            if not self._legacy_motion_unknown(s):
                raise wire.WireError('legacy quality carry rejected')
        if carried:
            s.odom = old.odom
            s.mapping.carry_from(old.mapping)
            s.odom.previous = s.odom.previous_yaw = None
            if not unknown:
                self.control.prepare_reconnect(self._control_handle(s), old.control)
        return carried

    @staticmethod
    def _recovery_evidence(s, evidence):
        data = freeze_json(evidence, max_bytes=1024)
        if set(data) != {'event', 'identity', 'previous_identity', 'generation',
                         'previous_generation', 'boot_relation', 'continuity', 'received_ns'}:
            raise ValueError('invalid recovery envelope')
        if data['event'] != 'session_recovery' or data['continuity'] != 'fresh':
            raise ValueError('invalid recovery policy')
        def identity(value):
            if value['kind'] == 'legacy' and set(value) == {'kind', 'robot_id', 'session_id'}:
                return LegacyIdentity(value['robot_id'], value['session_id'])
            if value['kind'] == 'v2' and set(value) == {'kind', 'robot_id', 'boot_id', 'session_id'}:
                return Identity(value['robot_id'], value['boot_id'], value['session_id'])
            raise ValueError('invalid recovery identity')
        current = identity(data['identity'])
        previous = None if data['previous_identity'] is None else identity(data['previous_identity'])
        if (current.robot_id, current.session_id) != (s.robot_id, s.session_id):
            raise ValueError('candidate identity mismatch')
        if previous is not None and previous.robot_id != current.robot_id:
            raise ValueError('predecessor identity mismatch')
        uint(data['generation'], 64)
        if not data['generation']:
            raise ValueError('invalid recovery generation')
        prior = data['previous_generation']
        if prior is not None:
            uint(prior, 64)
            if previous is None or not 0 < prior < data['generation']:
                raise ValueError('invalid predecessor generation')
        uint(data['received_ns'], 64)
        relation = ('same_boot' if current.boot_id == previous.boot_id else 'changed_boot') \
            if type(current) is Identity and type(previous) is Identity else 'unverified'
        if data['boot_relation'] != relation:
            raise ValueError('invalid boot relation')
        return ServiceEvent('registry', s.key, data['received_ns'], data), current, previous

    def _prepare_recovery(self, s, old, first, evidence):
        """Prepare only a newly constructed candidate; never carry positive state."""
        try:
            event, identity, previous = self._recovery_evidence(s, evidence)
            if (s is old or self.sessions.get(s.key) is not old
                    or hasattr(s, '_recovery_event')):
                return Error(Code.STALE)
            if first.kind != wire.HELLO or (first.robot_id, first.session_id) != (s.robot_id, s.session_id):
                return Error(Code.INVALID)
            if (old is None) != (previous is None):
                return Error(Code.INVALID)
            if old is not None:
                if (previous.robot_id, previous.session_id) != (old.robot_id, old.session_id):
                    return Error(Code.INVALID)
                prior = self.transport.connection_generation(old)
                if isinstance(prior, Ok) and prior.value != event.data['previous_generation']:
                    return Error(Code.STALE)
                observed = self.transport.freshness(old)
                if isinstance(observed, Ok) and (observed.value.identity != previous
                        or observed.value.generation != event.data['previous_generation']):
                    return Error(Code.STALE)
                if any(getattr(s, name) is getattr(old, name) for name in
                       ('control', 'estimation', 'mapping', 'odom', 'trajectory')):
                    return Error(Code.INVALID)
                if s.map is not None and s.map is old.map:
                    return Error(Code.INVALID)
            if (s.controller is not None or s.goal is not None or s.explorer is not None
                    or s.resume_explore is not None or s.explore_faulted is not None
                    or s.resume_sensors or s.ready or s.speed_mode
                    or s.config_snapshot is not None and s.config_snapshot.readiness == 'active'):
                return Error(Code.INVALID)
            if old is not None and self._legacy_motion_unknown(old):
                inherit = getattr(s.estimation, 'inherit_legacy_gap', None)
                if not callable(inherit) or self._legacy_sync(inherit, True) is not None:
                    return Error(Code.FAILED)
                if not self._legacy_motion_unknown(s):
                    return Error(Code.FAILED)
            s._recovery_event = event
            return Ok(None)
        except (ValueError, TypeError, KeyError, AttributeError):
            return Error(Code.INVALID)
        except Exception:
            return Error(Code.FAILED)

    def _recovered(self, s, evidence):
        """Deliver optional owner notifications once, after current publication."""
        try:
            event, identity, _ = self._recovery_evidence(s, evidence)
            if (getattr(s, '_recovery_event', None) != event
                    or getattr(s, '_recovery_delivery', False)):
                return Error(Code.STALE)
            estimation = s.estimation  # never select a later owner after a callback
            def current():
                result = self.transport.freshness(s)
                return (self.sessions.get(s.key) is s and isinstance(result, Ok)
                        and result.value.identity == identity
                        and result.value.generation == event.data['generation'])
            if not current():
                return Error(Code.STALE)
            s._recovery_delivery = True  # errors cannot replay earlier notifications
            for owner in (self.control, estimation):
                if not current():
                    return Error(Code.STALE)
                absent = object()
                callback = getattr(owner, 'recovered', absent)
                if callback is absent:
                    continue  # explicitly no consumer, no notification claim
                if not callable(callback):
                    return Error(Code.INVALID)
                try:
                    result = callback(event)
                except Exception:
                    return Error(Code.FAILED)
                if inspect.isawaitable(result):
                    if inspect.iscoroutine(result):
                        result.close()
                    return Error(Code.INVALID)
                if not current():
                    return Error(Code.STALE)
                if type(result) is Error and type(result.code) is Code:
                    return result
                if type(result) is not Ok or result.value is not None:
                    return Error(Code.INVALID)
            if not current():
                return Error(Code.STALE)
            data = dict(event.data)
            data.pop('event')
            for name in ('identity', 'previous_identity'):
                if data[name] is not None:
                    data[name] = dict(data[name])
            self.recorder.write(s.key, 'session_recovery', **data)
            if not current():
                return Error(Code.STALE)
            self._services.publish('registry', s.key, lambda: event.data)
            return Ok(None)
        except (ValueError, TypeError, KeyError, AttributeError):
            return Error(Code.INVALID)
        except Exception:
            return Error(Code.FAILED)

    def _registered(self, s, first, carried):
        self.recorder.write(s.key, "hello", session_id=s.session_id, seq=first.seq,
                            uptime_ms=first.uptime_ms, capabilities=s.capabilities,
                            firmware=s.firmware, peer=s.peer, profile=asdict(s.profile))
        self.event(s, "reconnected; odometry and map carried over" + (", exploration resuming" if s.resume_explore else "")
                   if carried else "connected; local odometry origin reset")

        self._services.publish('registry', s.key, lambda: dict(session_id=s.session_id,
                               connected=s.connected, capabilities=s.capabilities))

    async def _started(self, s):
        await self.control.started(self._control_handle(s), lambda: self._controller(s),
                                   defer=getattr(s, '_protocol_deferred', False))

    def _protocol_context(self, s):
        return self.control.protocol_stopped(self._control_handle(s)), s.config_snapshot

    async def _protocol_effect(self, s, effect):
        if effect == 'stop':
            await self.control.halt(self._control_handle(s), 'protocol stop')
        elif effect == 'defer_start':
            s._protocol_deferred = True
            if s.controller:
                s.controller.cancel()
                await asyncio.gather(s.controller, return_exceptions=True)
                s.controller = None
        elif effect == 'resume_start' and getattr(s, '_protocol_deferred', False):
            identity = self.transport.negotiated_identity(s)
            if identity is not None:
                # Release the negotiation barrier, never replay legacy startup.
                s._protocol_acks = []
                s.resume_explore = s.explore_faulted = None
                s.resume_sensors = False
                s.ready = False
                s._protocol_deferred = False
                if not self.transport.negotiated_features(s) & (1 << 11):
                    raw = getattr(s, '_protocol_state', None)
                    if raw is not None:
                        s.state, s.last_state_at = raw
                s._protocol_state = None
                if self.transport.negotiated_features(s) & (1 << 11):
                    self.lifecycle.bind(s)
                return
            if self._protocol_options is not None and self._protocol_options.mode != 'legacy':
                return  # preference/obsolete callbacks are not completion evidence
            s._protocol_deferred = False
            self.control.start_controller(self._control_handle(s), lambda: self._controller(s))
            pending, s._protocol_acks = getattr(s, '_protocol_acks', []), []
            for args in pending:
                await self.control.acknowledged(self._control_handle(s), *args)

    def _feature_sender(self, identity):
        # Capture the session now: a later completion must never find its replacement.
        s = self.sessions.get(wire.robot_key(identity.robot_id))
        async def send(value, *, completion=False, assigned=None):
            if s is None or not self.transport.current(s, identity):
                return Error(Code.STALE)
            return await self.transport.submit_feature(s, value, completion=completion, assigned=assigned)
        return send

    def _feature_hooks(self, s):
        return FeatureHooks(lifecycle_ready=lambda: self.lifecycle.loaded and not self.lifecycle.closed,
                            control=self.control.dispatch_feature,
                            navigation=self._services.dispatch_feature,
                            received=lambda event: self._receive_feature(s, event))

    async def _receive_feature(self, s, event):
        from rrv2.protocol.lifecycle import LifecycleEvent, PreOriginState
        from rrv2.protocol.navigation import Event as NavigationEvent
        if type(event) is NavigationEvent:
            return await self._services.receive_feature(event)
        from rrv2.protocol.replay import ReplayObservation, ReplayGap
        if type(event) in (ReplayObservation, ReplayGap):
            identity = event.delivery
            generation = self.transport.connection_generation(s)
            if type(generation) is not Ok:
                return Error(Code.STALE)
            def current_history():
                return (self.transport.current(s, identity)
                        and self.transport.negotiated_identity(s) == identity
                        and self.transport.connection_generation(s) == generation)
            if not current_history():
                return Error(Code.STALE)
            if type(event) is ReplayGap:
                from rrv2.protocol.replay import encode as replay_bytes
                s.mapping.bind_runtime(identity, generation.value, current_history)
                def committed(receipt):
                    if current_history() and receipt.get('changed', receipt['inserted']):
                        s.mapping._start_history()
                result = self.recorder.offer_replay(dict(kind='retention_gap', payload=replay_bytes(event),
                    identity=asdict(identity), delivery=dict(session=identity.session_id,
                        generation=generation.value, arrival_ns=event.received_ns, historical=True)), committed)
                return self.recorder.optional_result(result)
            from rrv2.mapping.values import Observation, ObservationId, Delivery
            source = event.source
            kind = {2: 'state', 3: 'tof', 7: 'imu'}[source.kind]
            stream = f'tof:{source.sensor}' if kind == 'tof' else kind
            revision = None if source.revision is None else (source.revision.config_epoch,
                source.revision.calibration_revision, source.revision.active_hash)
            observation = Observation(ObservationId(source.robot, source.boot, stream, event.acquisition_id),
                revision, None, None, event.acquired_us, None, None, None, event.payload, kind,
                sensor_generation=source.generation, native_epoch=source.native_epoch)
            bound = s.mapping.bind_runtime(identity, generation.value, current_history)
            if type(bound) is Error:
                return bound
            result = s.mapping.receive_replay(observation,
                Delivery(identity.session_id, generation.value, event.received_ns or 0, historical=True))
            return self.recorder.optional_result(result)
        if type(event) is PreOriginState:
            peer = self.lifecycle.peer(s)
            if peer is None or not peer.accepts_pre_origin(event):
                return Ok(None)
            bound = self.control._bind_config(event.identity)
            return bound if type(bound) is Error else self.control.configurations.observe_pre_origin(event)
        if type(event) is LifecycleEvent:
            peer = self.lifecycle.peer(s)
            return peer.receive(event) if peer is not None else Error(Code.UNSUPPORTED)
        if isinstance(event, Sample):
            identity = event.stamp.identity
            generation_result = self.transport.connection_generation(s)
            if type(identity) is not Identity or type(generation_result) is not Ok:
                return Error(Code.STALE)
            generation = generation_result.value
            def current():
                return (self.transport.current(s, identity)
                        and self.transport.negotiated_identity(s) == identity
                        and self.transport.connection_generation(s) == Ok(generation))
            if not current():
                return Error(Code.STALE)
            def receipt(result):
                # Missing estimation/history is a domain outcome, not peer death.
                return Ok(None) if type(result) is Error and result.code in (Code.NOT_READY, Code.BUSY, Code.FULL, Code.CLOSED) else result
            peer = self.lifecycle.peer(s)
            if peer is not None and event.stamp.native_epoch is not None:
                peer.observed_origin = True
            if peer is not None and not peer.accepts(event.stamp):
                if event.kind == 'state' and peer.raw_state(event.stamp):
                    result = await self.control.receive_feature(event)
                    return result if type(result) is Ok else Ok(None)
                return Ok(None)
            origin = peer.origin if peer is not None else None
            s.mapping.bind_runtime(identity, generation, lambda: current() and
                (peer is None or peer.open and peer.origin is origin))
            control_admitted = False
            if event.kind == 'state':
                try:
                    admission = await self.control.receive_feature(event)
                except Exception:
                    admission = Error(Code.FAILED)
                if not current():
                    return Error(Code.STALE)
                if peer is not None and (peer.origin is not origin or not peer.accepts(event.stamp)):
                    return Ok(None)
                if type(admission) is Ok and admission.value is None:
                    control_admitted = True
                elif type(admission) is Error:
                    if admission.code != Code.UNSUPPORTED:
                        return admission
                else:
                    return Error(Code.FAILED)
            if event.kind == 'imu':
                s.mapping.receive_imu(event)
            if event.kind == 'tof':
                estimate = s.estimation.snapshot_estimate()
                if estimate is not None and type(estimate) is not Estimate:
                    raise ValueError('invalid detached estimate')
                result = receipt(s.mapping.receive_feature(event, estimate))
            else:
                estimate = s.estimation.receive_feature(event)
                if not isinstance(estimate, (Ok, Error)) or isinstance(estimate, Ok) and type(estimate.value) is not Estimate:
                    raise ValueError('invalid feature estimate')
                if event.kind == 'state' and isinstance(estimate, Ok):
                    if peer is not None and peer.origin is not None:
                        peer.observe_state(s.estimation.snapshot_estimate())
                    result = receipt(s.mapping.receive_feature(event, estimate.value))
                elif control_admitted and isinstance(estimate, Error) and estimate.code == Code.UNSUPPORTED:
                    result = Ok(None)  # raw control admission is not a calibrated estimate
                else:
                    result = receipt(estimate) if isinstance(estimate, Error) else Ok(None)
            if not current():
                return Error(Code.STALE)
            observation = from_sample(event, self._observation_source, generation,
                                      self._observation_ordinal(s, event.stamp.stream))
            self._publish_observation(s, observation)
            return result
        if isinstance(event, (CommandResult, ConfigResult)):
            return await self.control.receive_feature(event)
        if isinstance(event, WireReservation):
            return await self._services.receive_feature(event)
        if isinstance(event, Event):
            data = dict(identity=asdict(event.identity), received_ns=event.received_ns,
                        utc_ns=event.utc_ns, event_id=event.event_id, occurred_us=event.occurred_us,
                        category=event.category, reason=event.reason, source=event.source,
                        sdk_code=event.sdk_code, reset_reason=event.reset_reason,
                        metrics=[dict(id=m.id, value=m.value) for m in event.metrics])
            self.recorder.write(s.key, 'health', session_id=s.session_id, data=data)
            if getattr(self.transport, 'submit_consumer', None) is not None:
                result = await self.control.receive_feature(event) if event.category == 5 else Ok(None)
                self._publish_optional(s, 'health', data, received_ns=event.received_ns)
                return result
            self._services.publish('health', s.key, lambda: data)
            if event.category == 5:
                return await self.control.receive_feature(event)
            return Ok(None)
        return Error(Code.UNSUPPORTED)

    def _connection_error(self, s, exc):
        if s:
            self.event(s, f"connection closed: {str(exc) or type(exc).__name__}")
        else:
            self.events.append(f"Connection rejected: {str(exc) or type(exc).__name__}")

    async def _disconnect(self, s):
        s._client_stream_facts = None
        self.lifecycle.retire(s)
        s.mapping.retire_runtime()
        generation = self.transport.connection_generation(s)
        await self.control.disconnect(self._control_handle(s))
        s._mapping_close = await s.mapping.close_runtime()
        if (isinstance(generation, Ok) and self.sessions.get(s.key) is s
                and self.transport.connection_generation(s) == generation
                and getattr(s, '_offline_generation', None) != generation.value):
            s._offline_generation = generation.value
            self._services.publish('registry', s.key, lambda: dict(session_id=s.session_id, connected=False))

    async def _receive(self, s: Session, packet: wire.Packet):
        await self.transport.dispatch(s, packet)

    @staticmethod
    def _legacy_sync(callback, *args):
        value = callback(*args)
        if inspect.isawaitable(value):
            if inspect.iscoroutine(value):
                value.close()
            raise wire.WireError('asynchronous legacy owner port')
        return value

    @staticmethod
    def _legacy_motion_unknown(s):
        if hasattr(s.estimation, 'observe_legacy_state') and not hasattr(s.estimation, 'legacy_motion_unknown'):
            raise wire.WireError('missing legacy localization quality')
        value = getattr(s.estimation, 'legacy_motion_unknown', False)
        if type(value) is not bool:
            raise wire.WireError('invalid legacy localization quality')
        return value

    async def _receive_state(self, s: Session, packet: wire.Packet, now: float):
        if not s.ready and not getattr(s, '_protocol_welcomed', False):
            raise wire.WireError("state before welcome ACK")
        data = to_chassis(s.profile, wire.unpack_state(packet.payload))   # chassis order from here on
        if getattr(s, '_protocol_deferred', False):
            s._protocol_state = (data, now)
            return data
        self._legacy_receipt(s, packet, now)
        mapping_bound = self._bind_mapping(s)
        self.control.observe_encoders(self._control_handle(s), data, now)
        observe = getattr(s.estimation, 'observe_legacy_state', None)
        if not hasattr(s.estimation, 'observe_legacy_state'):
            s.estimation.update_odometry(s.profile, s.capabilities & wire.ENCODERS, data, packet.uptime_ms, now)
        else:
            if not callable(observe):
                raise wire.WireError('invalid legacy observation port')
            result = self._legacy_sync(observe, s.profile, s.capabilities & wire.ENCODERS,
                                       data, packet.uptime_ms, now)
            if type(result) is Error:
                if result.code != Code.NOT_READY or not self._legacy_motion_unknown(s):
                    raise wire.WireError('legacy observation rejected')
            elif type(result) is not Ok or result.value is not None:
                raise wire.WireError('invalid legacy observation result')
        unknown = self._legacy_motion_unknown(s)
        if not unknown:
            if type(mapping_bound) is Ok and s.profile.calibrated and s.capabilities & wire.ENCODERS:
                s.mapping.observe_legacy_pose(packet.uptime_ms, PoseReader(s.odom.pose), s._consumer_receipt[2])
        s.state = data
        s.uptime_ms = packet.uptime_ms  # command freshness is anchored to actual state samples
        s.estimation.record_arrival(now)
        await self.control.state_received(self._control_handle(s), data)
        return data

    async def _receive_tof(self, s: Session, packet: wire.Packet, now: float):
        if not s.capabilities & wire.TOF_SENSOR:
            raise wire.WireError("unadvertised ToF stream")
        data = wire.unpack_tof(packet.payload)
        if not s.ready:
            if getattr(s, '_protocol_deferred', False):
                return data
            raise wire.WireError("ToF before ready")
        self._legacy_receipt(s, packet, now)
        anchored = s.odom.previous is not None and not self._legacy_motion_unknown(s)
        bound = self._bind_mapping(s)
        if type(bound) is Ok:
            result = s.mapping.admit_legacy_frame(data, packet.uptime_ms, s._consumer_receipt[2], bool(anchored))
        else:
            s.mapping._latest(data, s._consumer_receipt[2])
            result = bound
        if type(result) is Error:
            self._consumer_loss()
        return data

    def _bind_mapping(self, s):
        generation = self.transport.connection_generation(s)
        if type(generation) is not Ok:
            return Error(Code.STALE)
        identity = self.transport.negotiated_identity(s) or LegacyIdentity(s.robot_id, s.session_id)
        return s.mapping.bind_runtime(identity, generation.value, lambda:
            not self.closing and s.connected and self.sessions.get(s.key) is s
            and self.transport.current(s, identity)
            and self.transport.connection_generation(s) == generation)

    def receive_history(self, s, observation, delivery):
        bound = self._bind_mapping(s)
        return s.mapping.receive_replay(observation, delivery) if type(bound) is Ok else bound

    async def _receive_imu(self, s: Session, packet: wire.Packet, now: float):
        if not s.capabilities & wire.IMU_SENSOR:
            raise wire.WireError("unadvertised IMU stream")
        data = wire.unpack_imu(packet.payload)
        if not s.ready:
            if getattr(s, '_protocol_deferred', False):
                return data
            raise wire.WireError("IMU before ready")
        self._legacy_receipt(s, packet, now)
        s.estimation.receive_imu(s.profile, data, now)
        return data

    async def _receive_ack(self, s: Session, packet: wire.Packet, now: float):
        if len(packet.payload) != wire.ACK_DATA.size:
            raise wire.WireError("invalid ACK length")
        command_seq, result = wire.ACK_DATA.unpack(packet.payload)
        data = dict(command_seq=command_seq, result=result)
        pending = s.pending.pop(command_seq, None)
        if pending is None:
            raise wire.WireError("ACK references an unknown command")
        op, _, purpose = pending
        args = (command_seq, result, op, purpose)
        if getattr(s, '_protocol_deferred', False) and result == 0 and op in (wire.WELCOME, wire.CONFIG):
            pending = getattr(s, '_protocol_acks', [])
            if len(pending) >= 8:
                raise wire.WireError('deferred ACK limit')
            s._protocol_acks = pending + [args]
            if op == wire.WELCOME:
                s._protocol_welcomed = True
        else:
            await self.control.acknowledged(self._control_handle(s), *args)
        return data

    async def _receive_log(self, s: Session, packet: wire.Packet, now: float):
        data = dict(text=packet.payload.decode("utf-8", errors="replace"))
        self.events.append(f"{s.key}: {data['text']}")
        return data

    @staticmethod
    def _legacy_receipt(s, packet, now):
        receipt = getattr(s, '_consumer_receipt', None)
        if receipt is None or receipt[:2] != (packet.kind, packet.seq):
            s._consumer_receipt = (packet.kind, packet.seq, int(now*1e9))

    def _record_received(self, s: Session, packet: wire.Packet, data: dict):
        unknown = self._legacy_motion_unknown(s)
        quality = dict(odometry_status='unknown-displacement') if unknown else {}
        self.recorder.write(s.key, "rx", session_id=s.session_id, seq=packet.seq,
                            uptime_ms=packet.uptime_ms, kind=packet.kind, data=data,
                            pose=asdict(s.odom.pose) if s.profile.calibrated and not unknown else None, **quality)
        if packet.kind in (wire.STATE, wire.IMU, wire.TOF) and not s.ready and getattr(s, '_protocol_deferred', False):
            return

        topic = {wire.STATE: 'state', wire.TOF: 'tof', wire.IMU: 'imu'}.get(packet.kind)
        if topic:
            receipt = getattr(s, '_consumer_receipt', None)
            received_ns = receipt[2] if receipt and receipt[:2] == (packet.kind, packet.seq) else None
            self._publish_optional(s, topic, data, received_ns=received_ns,
                                   audience='internal')
            generation = self.transport.connection_generation(s)
            if type(generation) is Ok and s.connected:
                identity = LegacyIdentity(s.robot_id, s.session_id)
                if self.transport.current(s, identity):
                    stream = f'tof:{packet.payload[0]}' if topic == 'tof' else topic
                    observation = from_legacy(identity, packet, received_ns,
                                              self._observation_source, generation.value,
                                              self._observation_ordinal(s, stream))
                    self._publish_observation(s, observation)

    def _can_move(self, s: Session):
        return self.control._can_move(self._control_handle(s))

    def _explore_inputs(self, s: Session, cfg: ExploreConfig, now: float):
        return self.control._explore_inputs(self._control_handle(s), cfg, now)

    async def explore(self, keys: list[str], config: ExploreConfig | None = None):
        return await self.control.explore(keys, config)

    async def waypoint(self, key: str, x_m: float, y_m: float):
        return await self.control.waypoint(key, x_m, y_m)

    async def forward(self, keys: list[str], distance: float = .5):
        return await self.control.forward(keys, distance)

    async def set_sensors(self, s: Session, on: bool):
        return await self.control.set_sensors(self._control_handle(s), on)

    async def sensors(self, keys: list[str] | None, on: bool):
        return await self.control.sensors(keys, on)

    async def reset_maps(self):
        return await self.control.reset_maps()

    async def reset_map(self, key: str):
        return await self.control.reset_map(key)

    async def halt(self, s: Session, reason="operator stop", status="stopped"):
        return await self.control.halt(self._control_handle(s), reason, status)

    async def stop(self, keys: list[str] | None = None):
        return await self.control.stop(keys)

    async def _controller(self, s: Session):
        return await self.control._controller(self._control_handle(s))

    async def _resume_explore(self, s: Session, cfg: ExploreConfig):
        return await self.control._resume_explore(self._control_handle(s), cfg)

    async def _explore_step(self, s: Session, now: float):
        return await self.control._explore_step(self._control_handle(s), now)

    def _control_handle(self, s: Session) -> ControlHandle:
        # Read just the requested input at each original read point. Lists in
        # decoded ToF frames remain lists, but are detached from mapping storage.
        readers = {
            "key": lambda: s.key, "session_id": lambda: s.session_id,
            "config_snapshot": lambda: s.config_snapshot,
            "protocol_identity": lambda: self.transport.negotiated_identity(s),
            "legacy_motion_unknown": lambda: self._legacy_motion_unknown(s),
            "profile": lambda: copy(s.profile), "connected": lambda: s.connected,
            "ready": lambda: s.ready and not getattr(s, '_protocol_deferred', False),
            "capabilities": lambda: s.capabilities,
            "pending": lambda: MappingProxyType(dict(s.pending)),
            "last_state_at": lambda: (s._protocol_state[1] if getattr(s, '_protocol_deferred', False)
                and getattr(s, '_protocol_state', None) else s.last_state_at),
            "state": lambda: MappingProxyType(dict(s._protocol_state[0] if getattr(s, '_protocol_deferred', False)
                and getattr(s, '_protocol_state', None) else s.state)),
            "pose": lambda: PoseReader(s.odom.pose),
            "imu_yaw": lambda: s.imu_yaw, "yaw_rate": lambda: s.yaw_rate,
            "last_imu_at": lambda: s.last_imu_at,
            "tofs": lambda: MappingProxyType(deepcopy(s.tofs)),
            "tof_at": lambda: MappingProxyType(dict(s.tof_at)),
        }

        def reset():
            next_consumer_epoch = getattr(s, '_consumer_epoch', 0)+1
            if next_consumer_epoch >= 2**64:
                raise ValueError('consumer epoch exhausted')
            if s.config_snapshot is not None and s.config_snapshot.readiness == 'active':
                raise ValueError('active configuration reset requires control proof')
            prepare_estimation = getattr(s.estimation, 'prepare_legacy_reset', None)
            prepare_mapping = getattr(s.mapping, 'prepare_reset', None)
            if not hasattr(s.estimation, 'prepare_legacy_reset') and not hasattr(s.mapping, 'prepare_reset'):
                if self._legacy_motion_unknown(s):
                    raise ValueError('legacy localization reset unavailable')
                s._map_query_generation = object()  # exact absent-owner legacy behavior
                s.odom = Odometry(s.profile)
                s.mapping.reset(s.profile.calibrated)
            else:
                if not callable(prepare_estimation) or not callable(prepare_mapping):
                    raise ValueError('incomplete legacy reset ports')
                def current():
                    return (not self.closing and s.connected and self.sessions.get(s.key) is s
                            and not getattr(s.writer, 'is_closing', lambda: False)())
                if not current():
                    raise ValueError('stale legacy reset')
                restoring = self._legacy_motion_unknown(s)
                if restoring and not self.control.config_stopped(self._control_handle(s)):
                    raise ValueError('legacy localization reset requires fresh stopped evidence')
                commits = (self._legacy_sync(prepare_estimation, s.profile),
                           self._legacy_sync(prepare_mapping, s.profile.calibrated))
                if not all(callable(commit) and not inspect.iscoroutinefunction(commit)
                           and not inspect.iscoroutinefunction(getattr(commit, '__call__', None))
                           for commit in commits):
                    raise ValueError('invalid legacy reset preparation')
                if not current():
                    raise ValueError('stale legacy reset')
                if restoring and not self.control.config_stopped(self._control_handle(s)):
                    raise ValueError('legacy localization reset requires fresh stopped evidence')
                for commit in commits:
                    self._legacy_sync(commit)  # prepared owner commits are synchronous/non-failing
                s._map_query_generation = object()
            s._consumer_epoch = next_consumer_epoch
            self._services.publish('reset', s.key, lambda: dict(session_id=s.session_id))

        def activate_config(snapshot=None, identity=None):
            if self._services._publishing or self._config_publication:
                return Error(Code.BUSY)
            active = snapshot is not None
            if not active and identity is not None:
                return Error(Code.INVALID)
            if active:
                if (type(snapshot) is not ConfigSnapshot or snapshot.robot_id != s.robot_id
                        or snapshot.readiness != 'active' or not snapshot.revision.config_epoch
                        or type(identity) is not Identity):
                    return Error(Code.INVALID)
                if self.transport.negotiated_identity(s) != identity or not self.transport.current(s, identity):
                    return Error(Code.STALE)
            else:
                snapshot = config_runtime.snapshot_for(s.profile)
            if self.sessions.get(s.key) is not s:
                return Error(Code.STALE)
            handle = self._control_handle(s)
            stopped = (self.control.protocol_stopped(handle) and handle.capabilities & 3 == 3
                       and not handle.pending and not handle.control.resume_explore
                       and not handle.control.explore_faulted) if active else self.control.config_stopped(handle)
            if not stopped:
                return Error(Code.NOT_READY)
            self._config_publication = True
            try:
                try:
                    peer = self.lifecycle.peer(s)
                    if peer is not None:
                        peer.close_admission()
                    s.bind_config(snapshot)  # both owner preparations precede any commit
                except Exception:
                    if active:
                        return Error(Code.FAILED)
                    raise  # unchanged no-argument compatibility behavior
                self._services.publish('config', s.key, lambda: dict(
                    readiness=snapshot.readiness if snapshot else 'unconfigured',
                    hash=snapshot.revision.active_hash.hex() if snapshot else None))
                return Ok(None)
            finally:
                self._config_publication = False

        def disconnected():
            s.connected = s.ready = False

        return ControlHandle(
            s.control, lambda name: readers[name](), lambda *a, **kw: self._send(s, *a, **kw),
            lambda text: self.event(s, text),
            lambda event, **data: self.recorder.write(s.key, event, **data),
            reset, s.writer.close, lambda: setattr(s, "ready", True), disconnected, activate_config)

    @property
    def client_api(self) -> ClientAPI:
        def robot(key):
            s = self.sessions.get(key)
            if s is None:
                raise KeyError(key)
            live = s.map
            return ClientRobot(s.key, s.profile.camera_url,
                               MapReader(live.snapshot, live.render_png) if live else None)

        def profiles():
            return MappingProxyType({key: ClientProfile(p.name, p.calibrated, p.camera_url)
                                     for key, p in self.profiles.items()})

        return ClientAPI(lambda: deepcopy(self.snapshot()), robot, profiles, self.explore, self.stop,
                         self.reset_map, self.reset_maps, self.forward, self.waypoint, self.sensors)

    def snapshot(self) -> dict:
        now = time.monotonic()
        robots = []
        for s in self.sessions.values():
            unknown = self._legacy_motion_unknown(s)
            quality = dict(odometry_status='unknown-displacement') if unknown else {}
            rate = (len(s.samples) - 1) / (s.samples[-1] - s.samples[0]) if len(s.samples) > 1 else 0
            robots.append(dict(robot_id=s.key, session_id=s.session_id, name=s.profile.name,
                               peer=s.peer, firmware=s.firmware, connected=s.connected, ready=s.ready,
                               calibrated=s.profile.calibrated, capabilities=s.capabilities,
                               age_s=now - s.last_state_at if s.last_state_at else None,
                               tof_age_s=now - s.last_tof_at if s.last_tof_at else None,
                               status=s.status, state=s.state.copy(), tof=s.tof,
                               tofs=dict(s.tofs), tof_ages_s={k: now - v for k, v in s.tof_at.items()},
                               imu=s.imu, imu_age_s=now - s.last_imu_at if s.last_imu_at else None, imu_count=s.imu_count,
                               pose=asdict(s.odom.pose) if s.profile.calibrated and not unknown else None,
                               heading_enc_rad=s.odom.enc_heading_rad, heading_imu_steps=s.odom.imu_steps,
                               heading_encoder_steps=s.odom.encoder_steps,
                               goal=asdict(s.goal) if s.goal else None,
                               goal_error_m=s.goal.error(s.odom.pose) if s.goal and not unknown else None,
                               **quality,
                               profile=asdict(s.profile), trajectory=list(s.trajectory),
                               explore=dict(state=s.explorer.state, turns=s.explorer.turns, backups=s.explorer.backups,
                                            cliffs=s.explorer.cliffs, ranges_mm=dict(s.explorer.ranges),
                                            cliff=s.explorer.cliff.snapshot() if s.explorer.cliff else None) if s.explorer else None,
                               map=s.map.snapshot() if s.map else None, sensors_on=s.sensors_on,
                               last_command=s.last_command, speed_mode=s.speed_mode, state_hz=rate, packets=s.packets,
                               sequence_gaps=s.sequence_gaps))
        return dict(address=self.address, capture=str(self.recorder.path),
                    records=self.recorder.count, durable_records=self.recorder.durable_count,
                    recording_loss=self.recorder.dropped, robots=robots, events=list(self.events))

    async def close(self):
        await self.lifecycle.close()
        self._mapper_slots.retire()
        if self.shared_maps is not None:
            self.shared_maps.retire()
        for session in self.sessions.values():
            session.mapping.retire_runtime()
        await self.transport.close()
        return getattr(self, 'close_result', None)


# Preserve the legacy public attributes as writable aliases to their single owner.
def _owned_attribute(owner, name):
    return property(lambda self: getattr(getattr(self, owner), name),
                    lambda self, value: setattr(getattr(self, owner), name, value))


for _name in ("sessions", "max_robots"):
    setattr(FleetServer, _name, _owned_attribute("registry", _name))
for _name in ("token", "listener", "handlers", "closing", "address", "port"):
    setattr(FleetServer, _name, _owned_attribute("transport", _name))
