"""Legacy host mission policies operating only on explicit control handles."""
from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace
import math
import time

import fleet_protocol as wire
from rrv2.config import ExploreConfig, config_for
from rrv2.navigation import Waypoint, guide, wheel_speeds
from .channels import counts_per_second
from .commands import OP_NAMES
from .exploration import Explorer, sector_ranges_mm
from .handles import ControlHandle
from .state import ControlState
from .configuration import ConfigTransactions, MAX_PEERS
from .authority import Authority
from .client_commands import ClientCommands, ClientOperation
from .demand import Demands
from rrv2.protocol.features import ConfigResult, Sample, Event, CommandResult

from rrv2.protocol.types import Code, Error, Ok, ReadOnlyJSON, freeze_json, uint, Identity, Revision

_NO_LOCALIZATION_TOKEN = object()


@dataclass(frozen=True)
class ServiceCommand:
    robot_key: str
    kind: str
    request_id: int
    payload: ReadOnlyJSON

    def __post_init__(self):
        uint(self.request_id, 64)
        if (type(self.robot_key) is not str or not 12 <= len(self.robot_key) <= 16
                or any(c not in '0123456789abcdef' for c in self.robot_key)):
            raise ValueError('invalid command robot key')
        if self.kind not in ('acquire', 'renew', 'release', 'drive', 'stop', 'reset',
                             'demand', 'configure', 'waypoint', 'reserve'):
            raise ValueError('invalid service command kind')
        envelope = freeze_json(dict(robot_key=self.robot_key, kind=self.kind,
                                    request_id=self.request_id, payload=self.payload))
        object.__setattr__(self, 'payload', envelope['payload'])


class MissionControl:
    def __init__(self, sessions, closing):
        self._sessions = sessions
        self._closing = closing
        self._config_handles = {}
        self.authority = Authority()
        self._navigation_suspend = None
        self._acquiring = set()
        self.demands = Demands(self)
        self.client_commands = ClientCommands(self)
        self.configurations = ConfigTransactions(current=self._config_current, publish=self._publish_config)

    @property
    def sessions(self):
        return self._sessions()

    @property
    def closing(self):
        return self._closing()

    async def service_command(self, command=None, *args, **kwargs):
        if type(command) is ClientOperation:
            return await self.client_commands.execute(command)
        # Reject before interpreting any future domain payload or causing effects.
        if type(command) is not ServiceCommand:
            return Error(Code.INVALID)
        if command.kind == 'demand':
            p = command.payload
            if not isinstance(p, Mapping) or not p:
                return Error(Code.UNSUPPORTED)
            if p.get('action') == 'set' and set(p) <= {'action','consumer_id','kind','ttl_ms','min_rate_hz'} and {'consumer_id','kind','ttl_ms'} <= set(p):
                return await self.set_demand(command.robot_key, p['consumer_id'], p['kind'], p['ttl_ms'], p.get('min_rate_hz',0))
            if p.get('action') == 'release' and set(p) == {'action','consumer_id'}:
                return await self.release_demand(command.robot_key,p['consumer_id'])
            return Error(Code.INVALID)
        if command.kind != 'configure':
            return await self._authority_command(command)
        if not isinstance(command.payload, Mapping):
            return Error(Code.INVALID)
        if not command.payload:
            return Error(Code.UNSUPPORTED)  # unchanged payload-less legacy seam
        if set(command.payload) != {'action'}:
            return Error(Code.INVALID)
        action = command.payload['action']
        if action not in ('begin', 'status', 'abort'):
            return Error(Code.INVALID)
        s = self.sessions.get(command.robot_key)
        if s is None or not s.connected:
            return Error(Code.STALE)
        if action == 'begin':
            return await self.configure(s.key, s.session_id, command.request_id)
        identity = getattr(s, 'protocol_identity', None)
        if type(identity) is not Identity:
            return Error(Code.UNSUPPORTED)
        if action == 'status':
            return self.configurations.status(identity, command.request_id)
        if action == 'abort':
            return await self.configurations.abort(identity, self.feature_sender(identity), command.request_id)
        return Error(Code.INVALID)

    def _authority_binding(self, key, *, stop_only=False, expected=None):
        handle=self.sessions.get(key)
        if handle is None or not handle.connected:return Error(Code.STALE)
        if expected is not None and handle.control is not expected.control:return Error(Code.STALE)
        identity=handle.protocol_identity
        if type(identity) is not Identity:return Error(Code.UNSUPPORTED)
        snapshot=handle.config_snapshot
        status=self.configurations.status(identity)
        if not stop_only and (snapshot is None or snapshot.readiness!='active' or not isinstance(status,Ok)
                or status.value!=snapshot):return Error(Code.NOT_READY)
        def current():
            live=self.sessions.get(key)
            return (not self.closing and live is not None and live.connected
                    and live.control is handle.control and live.protocol_identity==identity
                    and live.config_snapshot==snapshot)
        motion=snapshot.resolved['policy']['motion'] if snapshot is not None else {'remote_lease_ms':350,'state_freshness_ms':350}
        revision=snapshot.revision if snapshot is not None else Revision(0,0,bytes(32))
        result=self.authority.bind(identity,handle.control,revision,self.feature_sender(identity),
            current,lambda:self.configurations.raw_state(identity),lease_ms=motion['remote_lease_ms'],
            freshness_ms=motion['state_freshness_ms'])
        return result if isinstance(result,Error) else Ok(handle)

    def _pause_authority_mission(self, handle):
        if handle.control.goal:
            handle.control.goal.status='paused';handle.control.goal.reason='authority transition'
        handle.control.explorer=None;handle.control.resume_explore=None;handle.control.explore_faulted=None
        handle.control.status='paused'

    def bind_navigation_suspend(self, callback):
        self._navigation_suspend = callback

    def navigation_busy(self, identity, control):
        return (id(control) in self._acquiring
                or self.authority.navigation_busy(identity, control))

    def _suspend_navigation(self, handle):
        self._pause_authority_mission(handle)
        self._acquiring.add(id(handle.control))
        if self._navigation_suspend is not None:
            self._navigation_suspend(handle.control)

    async def _authority_command(self, command):
        payload=command.payload
        if not isinstance(payload,Mapping):return Error(Code.INVALID)
        if not payload:return Error(Code.UNSUPPORTED)  # retain the inert legacy empty-payload seam
        fields={
            'acquire':({'owner_id'},{'owner_id','mode','lease_ms','takeover'}),
            'renew':({'owner_id','epoch'},{'owner_id','epoch','lease_ms'}),
            'release':({'owner_id','epoch'},{'owner_id','epoch'}),
            'drive':({'owner_id','epoch','left','right'},{'owner_id','epoch','left','right','lease_ms'}),
            'stop':({'action'},{'action'}), 'reset':({'action'},{'action'})}
        if command.kind not in fields:return Error(Code.UNSUPPORTED)
        required,allowed=fields[command.kind]
        if not required<=set(payload)<=allowed:return Error(Code.INVALID)
        if command.kind in ('stop','reset') and payload['action']!='begin':return Error(Code.INVALID)
        if 'takeover' in payload and type(payload['takeover']) is not bool:return Error(Code.INVALID)
        bound=self._authority_binding(command.robot_key,stop_only=command.kind=='stop')
        if isinstance(bound,Error):return bound
        handle=bound.value;identity=handle.protocol_identity
        lease=payload.get('lease_ms',handle.config_snapshot.resolved['policy']['motion']['remote_lease_ms'] if handle.config_snapshot else 350)
        if command.kind=='acquire':
            suspended = False
            def suspend():
                nonlocal suspended
                suspended = True
                self._suspend_navigation(handle)
            try:
                return await self.authority.acquire(identity,payload['owner_id'],payload.get('mode','manual'),lease,
                    takeover=payload.get('takeover',False),suspend=suspend)
            finally:
                if suspended:
                    self._acquiring.discard(id(handle.control))
        if command.kind=='renew':return await self.authority.renew(identity,payload['owner_id'],payload['epoch'],lease)
        if command.kind=='release':
            self._pause_authority_mission(handle)
            return await self.authority.release(identity,payload['owner_id'],payload['epoch'])
        if command.kind=='drive':return await self.authority.drive(identity,payload['owner_id'],payload['epoch'],payload['left'],payload['right'],lease)
        self._pause_authority_mission(handle)
        return await (self.authority.stop(identity) if command.kind=='stop' else self.authority.begin_reset(identity))

    def _config_current(self, identity):
        bound = self._config_handles.get(identity.robot_id)
        current = self.sessions.get(wire.robot_key(identity.robot_id))
        return (bound is not None and current is not None and current.connected
                and current.control is bound[1].control and bound[0] == identity
                and bound[1].protocol_identity == identity
                and current.protocol_identity == identity and not self.closing)

    def _bind_config(self, identity):
        if type(identity) is not Identity:
            return Error(Code.UNSUPPORTED)
        handle = self.sessions.get(wire.robot_key(identity.robot_id))
        if handle is None or not handle.connected or handle.protocol_identity != identity:
            return Error(Code.STALE)
        prior = self._config_handles.get(identity.robot_id)
        if prior is not None and prior[1].control is not handle.control:
            # A repeated wire identity still cannot reuse a captured owner.
            self.configurations.retire(prior[0])
        if prior is None and len(self._config_handles) >= MAX_PEERS:
            return Error(Code.FULL)
        self._config_handles[identity.robot_id] = (identity, handle)
        return Ok(None)

    def _publish_config(self, snapshot, identity):
        if not self._config_current(identity):
            return Error(Code.STALE)
        handle = self._config_handles[identity.robot_id][1]
        if handle.activate_config is None:
            return Error(Code.UNSUPPORTED)
        self.authority.invalidate(identity)
        return handle.activate_config(snapshot, identity)

    async def configure(self, key, session_id, transaction_id, candidate=None):
        """Explicit caller for a validated candidate; no activation on plain ACK."""
        handle = self.sessions.get(key)
        if handle is None or handle.session_id != session_id:
            return Error(Code.STALE)
        identity = handle.protocol_identity
        bound = self._bind_config(identity)
        if isinstance(bound, Error):
            return bound
        if candidate is None:
            candidate = handle.config_snapshot
            if candidate is not None and candidate.readiness == 'active':
                candidate = replace(candidate, revision=replace(candidate.revision, config_epoch=0),
                                    readiness='validated')
        return await self.configurations.begin(identity, transaction_id, candidate, self.feature_sender(identity))

    def protocol_stopped(self, s):
        """Fresh stopped evidence, independent of held reconnect/ACK effects."""
        identity = getattr(s, 'protocol_identity', None)
        if type(identity) is Identity and self.configurations.has_observed(identity):
            return (s.connected and self.configurations.stopped(identity) and not s.control.explorer
                    and not (s.control.goal and s.control.goal.status in ('moving', 'stopping')))
        age = time.monotonic() - s.last_state_at
        return (s.connected and s.last_state_at > 0 and 0 <= age <= .35
                and not s.control.explorer
                and not (s.control.goal and s.control.goal.status in ('moving', 'stopping'))
                and all(type(s.state.get(k)) is int and s.state[k] == 0
                        for k in ('pwm_left', 'pwm_right')))

    def config_stopped(self, s):
        age = time.monotonic() - s.last_state_at
        return (s.connected and s.ready and s.last_state_at > 0 and 0 <= age <= .35
                and s.capabilities & (wire.MOTORS | wire.ENCODERS) == (wire.MOTORS | wire.ENCODERS)
                and not s.pending and not s.control.explorer
                and not s.control.resume_explore and not s.control.explore_faulted
                and not (s.control.goal and s.control.goal.status in ('moving', 'stopping'))
                and all(type(s.state.get(k)) is int and s.state[k] == 0
                        for k in ('pwm_left', 'pwm_right')))

    def activate_config(self, key, session_id):
        s = self.sessions.get(key)
        if s is None or s.session_id != session_id:
            return Error(Code.STALE)
        if not s.activate_config:
            return Error(Code.UNSUPPORTED)
        return s.activate_config()

    async def _send(self, s, *args, **kwargs):
        await s.send(*args, **kwargs)

    def event(self, s, text):
        s.event(text)

    def prepare_reconnect(self, s, previous: ControlState):
        if s.config_snapshot is not None or previous.acknowledgment_fault or s.legacy_motion_unknown or previous.localization_fault:
            s.control.resume_explore=None;s.control.resume_sensors=False
            return
        s.control.resume_explore = previous.explorer.cfg if previous.explorer else previous.explore_faulted
        s.control.resume_sensors = previous.sensors_on

    def bind_features(self, sender):
        self._feature_sender = sender

    def feature_sender(self, identity):
        """Capture an immutable identity; caller retains this callback for completion."""
        return self._feature_sender(identity)

    async def receive_feature(self, event):
        if type(event) is Sample and event.kind == 'state':
            bound = self._bind_config(event.stamp.identity)
            return bound if isinstance(bound, Error) else self.configurations.observe(event)
        if type(event) is ConfigResult:
            return self.configurations.receive_result(event)
        if type(event) in (Event,CommandResult):
            identity=event.meta.identity if type(event) is CommandResult else event.identity
            handle=self.sessions.get(wire.robot_key(identity.robot_id))
            if handle is None or handle.protocol_identity!=identity:return Error(Code.UNSUPPORTED)
            return self.authority.receive(event)
        return Error(Code.UNSUPPORTED)

    async def dispatch_feature(self, request):
        return Error(Code.UNSUPPORTED)

    def start_controller(self, s, controller):
        if s.control.controller is None:
            s.control.controller = asyncio.create_task(controller())

    async def started(self, s, controller, *, defer=False):
        await self._send(s, wire.WELCOME)
        if not defer:
            self.start_controller(s, controller)

    async def disconnect(self, s):
        self.client_commands.retire(s)
        self.demands.retire(s)
        if type(s.protocol_identity) is Identity:self.authority.retire(s.protocol_identity)
        for robot, (identity, handle) in tuple(self._config_handles.items()):
            if handle.control is s.control:
                self.configurations.retire(identity)
                del self._config_handles[robot]
        if s.control.controller:
            s.control.controller.cancel()
            await asyncio.gather(s.control.controller, return_exceptions=True)
        if s.connected:
            try:
                await self._send(s, wire.STOP, purpose="disconnect")
            except (OSError, ValueError, asyncio.TimeoutError):
                pass
        s.mark_disconnected()
        s.control.status = "offline"
        if s.control.goal and s.control.goal.status in ("moving", "stopping"):
            s.control.goal.status, s.control.goal.reason = "fault", "connection lost"
        self.event(s, "offline; a waypoint will not resume, an exploration resumes if the robot is back within a minute")

    def _check_localization(self, s, token=_NO_LOCALIZATION_TOKEN):
        current = self.sessions.get(s.key)
        if (current is None or current.control is not s.control or not s.connected
                or token is not _NO_LOCALIZATION_TOKEN and token is not s.control.localization_token):
            raise ValueError('stale localization admission')
        if s.legacy_motion_unknown:
            raise ValueError('unknown displacement; stopped origin reset required')

    async def _localization_hold(self, s):
        current = self.sessions.get(s.key)
        if current is None or current.control is not s.control or not s.connected:
            return
        s.control.resume_explore = s.control.explore_faulted = None
        s.control.resume_sensors = False
        if s.control.localization_fault:
            return
        s.control.localization_fault = True
        s.control.localization_token = object()
        moving = s.control.explorer is not None or (s.control.goal and s.control.goal.status in ('moving', 'stopping'))
        s.control.status = 'fault'
        if moving:
            try:
                await self.halt(s, 'unknown displacement; stopped origin reset required', 'fault')
            except (OSError, ValueError, asyncio.TimeoutError):
                pass  # one best-effort STOP; transport still owns connection death
            finally:
                s.control.resume_explore = s.control.explore_faulted = None
                s.control.resume_sensors = False

    def _can_move(self, s: ControlHandle):
        if s.control.motion_preflight:
            raise ValueError("motion transition in progress")
        if s.control.acknowledgment_fault:
            raise ValueError(f"{s.key}: command acknowledgment fault; motion inhibited")
        identity = getattr(s, 'protocol_identity', None)
        if type(identity) is Identity:
            if not self.configurations.matches(identity, s.config_snapshot):
                raise ValueError(f"{s.key}: waiting for matching active configuration")
            raise ValueError(f"{s.key}: negotiated motion requires authority support")
        if not s.connected or not s.ready or time.monotonic() - s.last_state_at > .35:
            raise ValueError(f"{s.key}: waiting for fresh telemetry")
        if not s.profile.calibrated:
            raise ValueError(f"{s.key}: calibrate the profile before moving")
        if s.capabilities & (wire.MOTORS | wire.ENCODERS) != (wire.MOTORS | wire.ENCODERS):
            raise ValueError(f"{s.key}: motors and encoders are required for waypoint control")
        if s.control.goal and s.control.goal.status in ("moving", "stopping"):
            raise ValueError(f"{s.key}: already executing a waypoint")
        if s.control.explorer:
            raise ValueError(f"{s.key}: already exploring")
        if s.pending:
            raise ValueError(f"{s.key}: waiting for command acknowledgment")

    def _explore_inputs(self, s: ControlHandle, cfg: ExploreConfig, now: float):
        idx = [i for i in (cfg.sensor_left, cfg.sensor_center, cfg.sensor_right) if i >= 0]   # -1 = the robot has no such sensor
        frames = dict(left=s.tofs.get(cfg.sensor_left) if cfg.sensor_left >= 0 else None,
                      center=s.tofs.get(cfg.sensor_center),
                      right=s.tofs.get(cfg.sensor_right) if cfg.sensor_right >= 0 else None)
        left = sector_ranges_mm(frames["left"], cfg)
        centre = sector_ranges_mm(frames["center"], cfg)
        right = sector_ranges_mm(frames["right"], cfg)
        if cfg.sensor_center >= 0:
            ranges = dict(front=centre[1], front_left=left[1], front_right=right[1], left=left[0], right=right[2])
        else:
            # Two angled sensors only: straight ahead is covered by their inner thirds.
            inner = [v for v in (left[2], right[0]) if v is not None]
            ranges = dict(front=min(inner) if inner else None, front_left=left[1], front_right=right[1], left=left[0], right=right[2])
        ages = tuple(now - s.tof_at[i] if i in s.tof_at else float("inf") for i in idx)
        return ranges, ages, frames

    async def explore(self, keys: list[str], config: ExploreConfig | None = None):
        """Resolve each robot's default layout; explicit config is a common override."""
        if not keys or len(keys) != len(set(keys)):
            raise ValueError("select unique robots")
        captured = []
        for key in keys:
            s = self.sessions[key]
            self._check_localization(s)
            self._can_move(s)
            if not s.capabilities & wire.TOF_SENSOR:
                raise ValueError(f"{s.key}: exploration needs the ToF sensors")
            if not s.control.speed_mode:
                raise ValueError(f"{s.key}: exploration needs the firmware wheel-speed loop (profile speed_control)")
            captured.append((s, s.control.localization_token, config if config is not None else config_for(s.profile)))
        for s, _, _ in captured:
            s.control.motion_preflight = True
        try:
            for s, token, cfg in captured:
                self._check_localization(s, token)
                await self.set_sensors(s, True)
                self._check_localization(s, token)
            deadline = time.monotonic() + 4.0
            while True:
                for s, token, _ in captured:
                    self._check_localization(s, token)
                now = time.monotonic()
                stale = [s.key for s, _, cfg in captured if any(age > cfg.stale_s for age in self._explore_inputs(s,cfg,now)[1])]
                if not stale:
                    break
                if now > deadline:
                    for s, token, _ in captured:
                        self._check_localization(s, token)
                        await self.set_sensors(s, False)
                    raise ValueError(f"{stale[0]}: no fresh frame from every sensor the explorer uses")
                await asyncio.sleep(.1)
            now = time.monotonic()
            for s, token, _ in captured:
                self._check_localization(s, token)
            for s, _, cfg in captured:
                s.control.goal = None
                s.control.explorer = Explorer(cfg, s.profile.track_width_m, now)
                s.control.last_change = [now] * 2
                s.control.status = "exploring"
                self.event(s, "exploring: random forward / back-up / gentle turn on the front ToF sensors")
                s.record("explore", session_id=s.session_id, config=asdict(cfg))
        finally:
            for s, _, _ in captured:
                s.control.motion_preflight = False

    async def waypoint(self, key: str, x_m: float, y_m: float):
        s = self.sessions[key]
        self._check_localization(s)
        self._can_move(s)
        token = s.control.localization_token
        pose = s.pose
        if not all(math.isfinite(v) for v in (x_m, y_m)) or not .03 <= math.hypot(x_m - pose.x_m, y_m - pose.y_m) <= 2:
            raise ValueError("waypoint must be finite and 0.03–2 m from the current local pose")
        s.control.motion_preflight = True
        try:
            await self.set_sensors(s, True)
            self._check_localization(s, token)
            s.control.goal = Waypoint(x_m, y_m, time.monotonic())
            s.control.goal.initial_distance_m = s.control.goal.error(pose)
            s.control.last_change = [time.monotonic()] * 2
            s.control.status = "moving"
            self.event(s, f"waypoint accepted: ({x_m:.3f}, {y_m:.3f}) m in this robot's local frame")
            s.record("waypoint", session_id=s.session_id, target=asdict(s.control.goal))
        finally:
            s.control.motion_preflight = False

    async def forward(self, keys: list[str], distance: float = .5):
        # Preflight all selected robots before starting any of them.
        if not keys or len(keys) != len(set(keys)) or not .03 <= distance <= 2:
            raise ValueError("select unique robots and a distance of 0.03–2 m")
        captured = []
        for key in keys:
            s = self.sessions[key]
            self._check_localization(s)
            self._can_move(s)
            captured.append((s, s.control.localization_token))
        for s, token in captured:
            self._check_localization(s, token)
            pose = s.pose
            await self.waypoint(s.key, pose.x_m + distance * math.cos(pose.heading_rad),
                                pose.y_m + distance * math.sin(pose.heading_rad))

    async def set_demand(self, key, consumer_id, kind, ttl_ms, min_rate_hz=0):
        s = self.sessions.get(key)
        if s is None or not s.connected:
            return Error(Code.STALE)
        return await self.demands.set(s,consumer_id,kind,ttl_ms,min_rate_hz)

    async def release_demand(self, key, consumer_id):
        s = self.sessions.get(key)
        if s is None or not s.connected:
            return Error(Code.STALE)
        return await self.demands.release(s,consumer_id)

    async def set_sensors(self, s: ControlHandle, on: bool):
        """Ask the robot to run (True) or idle (False) its ToF sensors and full-rate IMU."""
        if await self.demands.mission(s, on):
            return
        s.control.acquisition_mission = on
        if not s.connected or not s.ready or s.control.sensors_on == on or not s.control.sensors_control:
            return
        s.control.sensors_on = on
        await self._send(s, wire.SENSORS, 1 if on else 0, purpose="sensors on" if on else "sensors off")

    async def sensors(self, keys: list[str] | None, on: bool):
        for s in [s for k, s in self.sessions.items() if s.connected and (keys is None or k in keys)]:
            await self.set_sensors(s, on)

    async def reset_maps(self):
        """Fleet-wide restart of the mapping: every connected robot gets a new map and origin."""
        for key, s in list(self.sessions.items()):
            if s.connected:
                await self.reset_map(key)

    async def reset_map(self, key: str):
        """Start mapping from zero: new map, odometry origin at the robot's current position and heading."""
        s = self.sessions[key]
        pending_motion = any(value[0] not in (wire.WELCOME, wire.SENSORS) for value in s.pending.values())
        if (not s.connected or s.control.motion_preflight or s.control.explorer or pending_motion
                or s.control.goal and s.control.goal.status in ('moving','stopping')):
            raise ValueError('reset requires an idle control state')
        s.reset()
        if type(s.protocol_identity) is Identity:
            self.configurations.invalidate(s.protocol_identity)
        self.event(s, "map and odometry origin reset")
        s.record("reset", session_id=s.session_id)

    async def halt(self, s: ControlHandle, reason="operator stop", status="stopped"):
        live=self.sessions.get(s.key)
        if live is None or live.control is not s.control:return Error(Code.STALE)
        s.control.localization_token = object()  # retire pending motion admissions
        if type(s.protocol_identity) is Identity:self.authority.invalidate(s.protocol_identity)
        if status != "fault":
            s.control.explore_faulted = None
        if s.control.goal:
            s.control.goal.status, s.control.goal.reason = status, reason
        if s.control.explorer:
            ex = s.control.explorer
            s.control.explorer = None
            s.control.explore_faulted = ex.cfg if status == "fault" else None
            reason = f"{reason} (explored {time.monotonic() - ex.started:.0f} s: {ex.turns} turns, {ex.backups} back-ups, {ex.cliffs} cliffs)"
            s.record("explore_end", session_id=s.session_id, reason=reason, turns=ex.turns, backups=ex.backups)
        s.control.status = status
        self.event(s, reason)
        if s.connected:
            if type(s.protocol_identity) is Identity:
                bound=self._authority_binding(s.key,stop_only=True,expected=s)
                if isinstance(bound,Error):return bound
                result=await self.authority.stop(s.protocol_identity)
                if isinstance(result,Error) and result.code==Code.TIMEOUT:
                    s.control.status='fault'
                    if s.control.goal:s.control.goal.status,s.control.goal.reason='fault','STOP acknowledgment timeout'
                    return result  # local operation deadline is not transport failure
                if isinstance(result,Error):raise ValueError('typed STOP failed')
            else:
                await self._send(s, wire.STOP, purpose=status)
                await self.set_sensors(s, False)

    async def stop(self, keys: list[str] | None = None):
        selected = [s for k, s in self.sessions.items() if s.connected and (keys is None or k in keys)]
        results = await asyncio.gather(*(self.halt(s) for s in selected), return_exceptions=True)
        for s, result in zip(selected, results):
            if isinstance(result, BaseException):
                s.close()  # Firmware lease also expires if STOP cannot be delivered.

    async def _controller(self, s: ControlHandle):
        try:
            while s.connected and not self.closing:
                await asyncio.sleep(.05)
                current = self.sessions.get(s.key)
                if current is None or current.control is not s.control:
                    return
                unknown = s.legacy_motion_unknown
                if unknown:
                    await self._localization_hold(s)
                now = time.monotonic()
                # Motion freshness and peer liveness are independent. Latch
                # this captured control generation once; transport owns death.
                if any(now - sent > 1.5 for _, sent, _ in s.pending.values()):
                    s.control.acknowledgment_fault = True
                    s.control.resume_explore = None
                    s.control.resume_sensors = False
                    try:
                        if not unknown:
                            await self.halt(s, "command acknowledgment timeout", "fault")
                    except (OSError, ValueError, asyncio.TimeoutError):
                        pass  # bounded best effort; transport retains its own failure policy
                    s.control.explore_faulted = None
                    return
                if unknown:
                    continue
                if s.control.explorer:
                    await self._explore_step(s, now)
                    continue
                goal = s.control.goal
                if not goal or goal.status not in ("moving", "stopping"):
                    continue
                if now - s.last_state_at > .35:
                    await self.halt(s, "telemetry timeout", "fault")
                elif now - goal.started_at > s.profile.waypoint_timeout_s:
                    await self.halt(s, "waypoint timeout; check wheel calibration", "fault")
                elif goal.error(s.pose) > goal.initial_distance_m + .15:
                    await self.halt(s, "moving away from waypoint; check motor/encoder signs", "fault")
                elif goal.status == "moving":
                    if s.control.speed_mode:
                        rate = s.yaw_rate if (s.imu_yaw is not None and now - s.last_imu_at < .25) else 0.0
                        left, right = counts_per_second(s.profile, *wheel_speeds(s.profile, s.pose, goal, rate))
                    else:
                        left, right = guide(s.profile, s.pose, goal)
                    if not left and not right:
                        goal.status = s.control.status = "stopping"
                        await self._send(s, wire.STOP, purpose="reached")
                    elif any(abs(s.state.get(name, 0)) >= max(1, s.profile.min_pwm) and
                             now - s.control.last_change[i] > s.profile.stall_timeout_s
                             for i, name in enumerate(("pwm_left", "pwm_right"))):
                        await self.halt(s, "wheel stalled or encoder not reporting", "fault")
                    elif now - s.control.last_drive_at >= .1 and not s.pending:
                        await self._send(s, wire.DRIVE_SPEED if s.control.speed_mode else wire.DRIVE, left, right)
                        s.control.last_drive_at = now
        except (OSError, ValueError, asyncio.TimeoutError) as exc:
            self.event(s, f"controller stopped: {str(exc) or type(exc).__name__}")
            s.close()

    async def _resume_captured(self, s, cfg, token):
        # Capture before scheduling without changing the injectable two-argument
        # resume adapter. A job that has not started also retains its old fence.
        try:
            self._check_localization(s, token)
        except ValueError:
            return
        await self._resume_explore(s, cfg)

    async def _resume_explore(self, s: ControlHandle, cfg: ExploreConfig):
        try:
            token = s.control.localization_token
            for _ in range(30):                       # fresh state first (the explorer's preflight needs it)
                self._check_localization(s, token)
                if s.state and time.monotonic() - s.last_state_at < .35:
                    break
                await asyncio.sleep(.1)
            self._check_localization(s, token)
            await self.explore([s.key], cfg)
            self.event(s, "exploration resumed after the reconnect")
        except (ValueError, OSError, asyncio.TimeoutError) as exc:
            self.event(s, f"exploration not resumed: {exc}")

    async def _explore_step(self, s: ControlHandle, now: float):
        current = self.sessions.get(s.key)
        if current is None or current.control is not s.control:
            return
        if s.legacy_motion_unknown:
            await self._localization_hold(s)
            return
        ex = s.control.explorer
        if now - s.last_state_at > .35:
            await self.halt(s, "telemetry timeout", "fault")
        elif any(abs(s.state.get(name, 0)) >= max(1, s.profile.min_pwm) and
                 now - s.control.last_change[i] > s.profile.stall_timeout_s
                 for i, name in enumerate(("pwm_left", "pwm_right"))):
            await self.halt(s, "wheel stalled or encoder not reporting", "fault")
        elif now - s.control.last_drive_at >= .1 and not s.pending:
            ranges, ages, frames = self._explore_inputs(s, ex.cfg, now)
            pose = s.pose
            v, w = ex.step(ranges, ages, pose.heading_rad, (pose.x_m, pose.y_m), now, frames)
            if ex.cliff:
                while ex.cliff.log:
                    self.event(s, ex.cliff.log.pop(0))
            if ex.state == "stopped":
                await self.halt(s, f"exploration stopped: {ex.reason}", "fault")
                return
            half = s.profile.track_width_m / 2
            left, right = counts_per_second(s.profile, v - w * half, v + w * half)
            await self._send(s, wire.DRIVE_SPEED, left, right, purpose=ex.state)
            s.control.last_drive_at = now

    async def acknowledged(self, s, command_seq, result, op, purpose):
        current = self.sessions.get(s.key)
        if (current is None or current.control is not s.control or not s.connected
                or s.control.acknowledgment_fault):
            return  # runtime retires that exact pending sequence; no late effects
        if s.legacy_motion_unknown:
            await self._localization_hold(s)
            current = self.sessions.get(s.key)
            if current is None or current.control is not s.control or not s.connected:
                return
        s.control.last_command = f"{OP_NAMES[op]} #{command_seq} — {'ACK' if result == 0 else 'ERROR ' + str(result)}"
        if result:
            if op == wire.SENSORS:
                s.control.sensors_control = False
                self.event(s, f"firmware without sensor control (code {result}); its sensors run while connected")
            elif op == wire.CONFIG:
                if s.config_snapshot is not None:
                    await self.halt(s,"configured profile rejected; motion inhibited","fault")
                    return
                s.control.speed_mode = False
                self.event(s, f"firmware rejected the speed profile (code {result}); guiding with raw PWM")
            elif op in (wire.DRIVE, wire.DRIVE_SPEED):
                await self.halt(s, f"drive rejected by firmware (code {result})", "fault")
            else:
                raise wire.WireError(f"command {command_seq} rejected: {result}")
        elif op == wire.WELCOME:
            s.mark_ready()
            s.control.status = 'fault' if s.legacy_motion_unknown else ("idle" if s.profile.calibrated else "needs calibration")
            if s.control.resume_sensors:
                s.control.resume_sensors = False
                await self.set_sensors(s, True)
            if s.profile.calibrated and s.profile.speed_control and \
                    s.capabilities & (wire.MOTORS | wire.ENCODERS) == (wire.MOTORS | wire.ENCODERS):
                await self._send(s, wire.CONFIG, purpose="profile")
        elif op == wire.CONFIG:
            s.control.speed_mode = True
            self.event(s, "wheel-speed control configured from the profile")
            if s.control.resume_explore is not None:
                cfg, s.control.resume_explore = s.control.resume_explore, None
                asyncio.create_task(self._resume_captured(s, cfg, s.control.localization_token))

    def observe_encoders(self, s, data, now):
        for i, name in enumerate(("encoder_left", "encoder_right")):
            if s.state.get(name) != data[name]:
                s.control.last_change[i] = now

    async def state_received(self, s, data):
        current = self.sessions.get(s.key)
        if current is None or current.control is not s.control:
            return
        if s.legacy_motion_unknown:
            await self._localization_hold(s)
            return
        s.control.localization_fault = False
        if s.control.goal and s.control.goal.status == "stopping" and not any(data[k] for k in ("pwm_left", "pwm_right")):
            if not any(op == wire.STOP for op, _, _ in s.pending.values()):
                s.control.goal.status = "reached" if s.control.goal.error(s.pose) <= s.profile.waypoint_tolerance_m else "fault"
                s.control.goal.reason = "" if s.control.goal.status == "reached" else "coasted outside waypoint tolerance"
                s.control.status = s.control.goal.status
                self.event(s, f"waypoint {s.control.goal.status}; error {s.control.goal.error(s.pose):.3f} m")
                await self.set_sensors(s, False)
