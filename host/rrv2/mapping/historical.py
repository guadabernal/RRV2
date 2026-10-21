"""Bounded reconstruction from native measurements and an explicit saved origin."""
from dataclasses import replace
import math

import fleet_protocol as wire
from rrv2.estimation.odometry import count_delta, wrap, yaw_from_quat
from rrv2.storage.codec import encode, decode
from .projection import LIVE, HISTORICAL, calibration, name, validate_definition
from .values import Observation, STATE_BYTES, projection_evidence
from .submaps import Submaps, geometry_read


class Historical:
    def __init__(self, maps=None):
        self.maps = maps or Submaps()
        self.segment = None
        self.anchor = self.imu = self.pose = self.definition = self.calibration = None
        self.floors = {}
        self.pending = []
        self.pending_bytes = 0
        self.gaps = []
        self.coverage_unknown = False
        self._geometry_revision, self._geometry = None, ()
        self.variance = 0.
        self.unknown = True
        if self.maps.historical is not None:
            self.restore(self.maps.historical)

    def state(self):
        return dict(algorithm=HISTORICAL, segment=self.segment, anchor=self.anchor, imu=self.imu,
                    pose=self.pose, definition=self.definition, calibration=self.calibration,
                    floors=tuple(self.floors.items()), pending=tuple(self.pending),
                    variance=self.variance, unknown=self.unknown, gaps=tuple(self.gaps),
                    coverage_unknown=self.coverage_unknown)

    def restore(self, value):
        def uint(v):
            return type(v) is int and 0 <= v < 2**64
        def pose(v):
            return type(v) is tuple and len(v) == 3 and all(type(n) in (int, float) and math.isfinite(n) for n in v)
        def imu(v):
            return v is None or (type(v) is tuple and len(v) == 2 and uint(v[0])
                and type(v[1]) in (int, float) and math.isfinite(v[1]))
        if (type(value) is not dict or value.get('algorithm') != HISTORICAL
                or set(value) != set(self.state()) or type(value['pending']) is not tuple
                or len(value['pending']) > 128 or type(value['floors']) is not tuple or len(value['floors']) > 5
                or type(value['unknown']) is not bool or type(value['coverage_unknown']) is not bool
                or type(value['gaps']) is not tuple or len(value['gaps']) > 128
                or type(value['variance']) not in (int, float)
                or not math.isfinite(value['variance']) or not 0 <= value['variance'] <= 1e6
                or not imu(value['imu']) or value['pose'] is not None and not pose(value['pose'])):
            raise ValueError('invalid historical checkpoint')
        segment, anchor = value['segment'], value['anchor']
        if segment is not None:
            if (type(segment) is not tuple or len(segment) != 4 or not uint(segment[0]) or not segment[0]
                    or not uint(segment[1]) or not segment[1] or not uint(segment[3])):
                raise ValueError('historical source segment')
            from rrv2.protocol.replay import Source
            from rrv2.protocol.types import Revision
            Source(segment[0], segment[1], 2, revision=None if segment[2] is None else Revision(*segment[2]), native_epoch=segment[3])
        elif any(value[k] is not None for k in ('anchor', 'imu', 'pose', 'definition', 'calibration')) or value['pending'] or value['floors']:
            raise ValueError('historical checkpoint has no source')
        if anchor is not None and (type(anchor) is not tuple or len(anchor) != 4 or not uint(anchor[0])
                or any(type(n) is not int or not -2**31 <= n < 2**31 for n in anchor[1:3]) or not imu(anchor[3])):
            raise ValueError('historical encoder anchor')
        floors = {}
        for item in value['floors']:
            if type(item) is not tuple or len(item) != 2:
                raise ValueError('historical source floor')
            stream, floor = item
            if (stream not in ('state', 'imu', 'tof:0', 'tof:1', 'tof:2') or stream in floors
                    or type(floor) is not tuple or len(floor) != 2 or not all(uint(n) for n in floor)):
                raise ValueError('historical source floor')
            floors[stream] = floor
        if anchor is not None and ('state' not in floors or floors['state'][1] != anchor[0]):
            raise ValueError('historical anchor floor')
        if value['calibration'] is not None:
            calibration(value['calibration'], segment[2])
        definition = value['definition']
        if definition is not None:
            from .values import ObservationId
            if definition['algorithm'] != HISTORICAL or definition['calibration'] != value['calibration']:
                raise ValueError('historical calibration changed')
            origin = decode(definition['origin'])
            if type(origin) is not tuple or len(origin) != 3 or not uint(origin[1]) or not pose(origin[2]):
                raise ValueError('historical origin')
            identity = ObservationId(**decode(origin[0]))
            if (identity.robot, identity.boot, identity.stream) != (*segment[:2], 'state'):
                raise ValueError('historical origin identity')
            observation = Observation(identity, segment[2], None, definition['frame'], origin[1], None,
                None, origin[2], b'', 'state', projection=name(definition), native_epoch=segment[3])
            validate_definition(observation, definition)
            if anchor is not None and origin[1] > anchor[0]:
                raise ValueError('historical origin order')
        elif value['pose'] is not None or not value['unknown']:
            raise ValueError('historical pose lacks origin')
        from rrv2.protocol.feature_wire import validate_measurement
        pending_bytes = 0
        for item in value['pending']:
            if type(item) is not tuple or len(item) != 2 or not uint(item[0]):
                raise ValueError('historical pending record')
            observation = Observation.read(item[1]['observation'])
            if (observation.kind != 'tof' or observation.acquired_us is None
                    or (observation.id.robot, observation.id.boot, observation.revision, observation.native_epoch) != segment):
                raise ValueError('historical pending source')
            validate_measurement(3, observation.payload)
            from .values import Delivery
            Delivery(**item[1]['delivery'])
            if type(item[1]['geometry']) is not tuple or len(item[1]['geometry']) > 3:
                raise ValueError('historical pending geometry')
            geometry_read(item[1]['geometry'])
            if item[1].get('calibration') is not None:
                calibration(item[1]['calibration'], observation.revision)
            validate_definition(observation, item[1].get('projection_definition'))
            self._projections(observation, item[1])
            pending_bytes += len(encode(item, 65536, 4096))
        if pending_bytes > 262144:
            raise ValueError('historical pending bytes')
        from rrv2.protocol.replay import ReplayGap, decode as replay_decode
        from rrv2.protocol.types import Identity
        for raw, identity in value['gaps']:
            if type(replay_decode(raw, Identity(**identity))) is not ReplayGap:
                raise ValueError('historical retained gap')
        encode(value, STATE_BYTES, 32768)
        for field in value:
            if field not in ('algorithm', 'floors', 'pending', 'gaps'):
                setattr(self, field, value[field])
        self.floors, self.pending, self.gaps = floors, list(value['pending']), list(value['gaps'])
        self.pending_bytes = pending_bytes

    def add_gap(self, value, robot):
        from rrv2.protocol.replay import ReplayGap, decode as replay_decode
        from rrv2.protocol.types import Identity
        gap = replay_decode(value['payload'], Identity(**value['identity']))
        if type(gap) is not ReplayGap:
            raise ValueError('invalid gap evidence')
        if gap.source.robot != robot:
            return
        saved = (value['payload'], value['identity'])
        if saved in self.gaps:
            return
        self.maps.note_loss('native_retention', (gap.serial, gap.reason, gap.count, gap.conservative))
        if gap.conservative:
            retained = []
            for raw, identity in self.gaps:
                old = replay_decode(raw, Identity(**identity))
                if old.conservative and self._contains(old, gap):
                    return
                if not old.conservative or not self._contains(gap, old):
                    retained.append((raw, identity))
            self.gaps = retained
        if len(self.gaps) == 128:
            self.coverage_unknown = True
        else:
            self.gaps.append(saved)

    @staticmethod
    def _contains(outer, inner):
        a, b = outer.source, inner.source
        return ((a.robot, a.boot, a.kind, a.sensor) == (b.robot, b.boot, b.kind, b.sensor)
            and all(getattr(a, field) is None or getattr(a, field) == getattr(b, field)
                    for field in ('revision', 'generation', 'native_epoch'))
            and outer.count >= inner.count
            and all(low is None or other_low is not None and low <= other_low <= other_high <= high
                    for low, high, other_low, other_high in
                    ((outer.first, outer.last, inner.first, inner.last),
                     (outer.first_us, outer.last_us, inner.first_us, inner.last_us))))

    def _unsupported(self, observation, first, last, kind=2):
        from rrv2.protocol.replay import decode as replay_decode
        from rrv2.protocol.types import Identity
        unsupported = self.coverage_unknown
        retained = []
        for raw, identity in self.gaps:
            gap = replay_decode(raw, Identity(**identity))
            source = gap.source
            same_boot = (source.robot, source.boot) == (observation.id.robot, observation.id.boot)
            same_context = (source.native_epoch is None or source.native_epoch == observation.native_epoch) and (source.generation is None or source.generation == observation.sensor_generation)
            revision = None if source.revision is None else (source.revision.config_epoch, source.revision.calibration_revision, source.revision.active_hash)
            same_context = same_context and (revision is None or revision == observation.revision)
            same_kind = source.kind == {'state': 2, 'imu': 7, 'tof': 3}[observation.kind]
            stream_sensor = int(observation.id.stream[-1]) if observation.kind == 'tof' else 0
            if (same_boot and same_kind and same_context and source.sensor == stream_sensor and not gap.conservative
                    and gap.count == 1 and gap.first == observation.id.sequence
                    and (gap.first_us is None or gap.first_us == observation.acquired_us)):
                continue
            retained.append((raw, identity))
            if not same_boot or source.kind != kind:
                continue
            if source.native_epoch is not None and source.native_epoch != observation.native_epoch:
                continue
            revision = None if source.revision is None else (source.revision.config_epoch,
                source.revision.calibration_revision, source.revision.active_hash)
            if revision is not None and revision != observation.revision:
                continue
            if gap.first_us is None or gap.last_us >= first and gap.first_us <= last:
                unsupported = True
        self.gaps = retained
        return unsupported

    def checkpoint(self):
        self.maps.historical = self.state()
        return self.maps.checkpoint()

    @staticmethod
    def _projections(observation, value):
        retained = value.get('projections', (projection_evidence(observation, value['geometry']),))
        if type(retained) is not tuple or not 1 <= len(retained) <= 16:
            raise ValueError('historical projection inventory')
        for item in retained:
            if type(item) is not tuple or len(item) != 5:
                raise ValueError('historical projection evidence')
            if type(item[4]) is not tuple or len(item[4]) > 3:
                raise ValueError('historical projection geometry')
            replace(observation, projection=item[0], pose=item[1], frame=item[2], gap=item[3])
            geometry_read(item[4])
        return retained

    def _project(self, ordinal, value, pose):
        observation = Observation.read(value['observation'])
        self._projections(observation, value)
        physical = value.get('physical', observation.content_hash)
        if pose is not None and self.definition is not None:
            if not value['geometry'] and self.calibration is not None:
                if self._geometry_revision != observation.revision:
                    import json
                    from rrv2.config.snapshot import ConfigSnapshot
                    from rrv2.protocol.types import Revision
                    from .geometry import geometry_from_snapshot
                    from .submaps import geometry_value
                    document = json.loads(self.calibration['canonical'])
                    self._geometry = ()
                    if 'identity' in document:
                        snapshot = ConfigSnapshot(observation.id.robot, Revision(*observation.revision),
                            self.calibration['canonical'], document, 'active')
                        self._geometry = geometry_value(geometry_from_snapshot(snapshot))
                    self._geometry_revision = observation.revision
                value = dict(value, geometry=self._geometry)
            observation = replace(observation, pose=pose, frame=self.definition['frame'],
                projection=name(self.definition), gap=False, format_version=2)
            value = dict(value, observation=observation.value(), projection_definition=self.definition,
                         calibration=self.calibration, source_ordinal=ordinal, physical=physical)
        unsupported = (pose is None and self.unknown and self.definition is not None
                       and observation.pose is not None and observation.projection is not None)
        if unsupported or (pose is None and value.get('projection_definition') is not None
                           and value['projection_definition']['algorithm'] == HISTORICAL):
            observation = replace(observation, pose=None, gap=True)
            value = dict(value, observation=observation.value(), projection_only=True)
        self.maps.apply(observation, value['geometry'], ordinal)
        return value if pose is not None and self.definition is not None else None

    def consume(self, ordinal, value):
        return tuple(item for item in self.consume_steps(ordinal, value) if item is not None)

    def consume_steps(self, ordinal, value):
        value = {key: value[key] for key in ('kind', 'observation', 'geometry', 'delivery',
            'calibration', 'projection_definition', 'projections', 'physical') if key in value}
        observation = Observation.read(value['observation'])
        if observation.id.boot is None or observation.native_epoch is None:
            self.maps.apply(observation, value['geometry'], ordinal)
            return
        segment = (observation.id.robot, observation.id.boot, observation.revision, observation.native_epoch)
        if segment != self.segment:
            yield from self.finish_steps()
            self.segment = segment
            self.anchor = self.imu = self.pose = self.definition = self.calibration = None
            self.floors.clear()
            self.variance = 0.
            self.unknown = True
        tick = observation.acquired_us
        if tick is None or observation.native_epoch == 0:
            self.maps.apply(observation, value['geometry'], ordinal)
            return
        self._unsupported(observation, tick, tick)
        previous = self.floors.get(observation.id.stream)
        if previous is not None and (observation.id.sequence <= previous[0] or tick <= previous[1]):
            self.maps.note_loss('historical_order', observation.id.key)
            return
        self.floors[observation.id.stream] = (observation.id.sequence, tick)
        candidate = value.get('calibration')
        if candidate is not None:
            calibration(candidate, observation.revision)
            if self.calibration is not None and self.calibration != candidate:
                self.unknown = True
                self.maps.note_loss('historical_calibration_conflict', observation.id.key)
            else:
                self.calibration = candidate
        if observation.kind == 'imu':
            data = wire.unpack_imu(observation.payload)
            q = data['quat']
            if .9 < sum(v*v for v in q) < 1.1:
                self.imu = (tick, yaw_from_quat(*q))
            else:
                self.imu = None
            return
        if observation.kind == 'tof':
            size = len(encode((ordinal, value), 65536, 4096))
            while len(self.pending) == 128 or self.pending_bytes + size > 262144:
                old_ordinal, old = self.pending.pop(0)
                self.pending_bytes -= len(encode((old_ordinal, old), 65536, 4096))
                self._project(old_ordinal, old, None)
                self.maps.note_loss('historical_pending_full', observation.id.key)
                yield None
            self.pending.append((ordinal, value))
            self.pending_bytes += size
            return
        data = wire.unpack_state(observation.payload)
        definition = value.get('projection_definition')
        anchored_now = False
        was_unknown = self.unknown
        if (self.definition is None or self.unknown) and observation.pose is not None and not observation.gap and self.calibration is not None:
            validate_definition(observation, definition)
            if definition is None or definition['algorithm'] == LIVE:
                self.pose = observation.pose
                self.definition = dict(algorithm=HISTORICAL,
                    origin=encode((observation.id.key, tick, observation.pose)), calibration=self.calibration,
                    frame=observation.frame, parameters=(500000, 250000, 120000, 128, 262144))
                self.unknown = False
                anchored_now = True
        if self.calibration is None:
            self.maps.apply(observation, value['geometry'], ordinal)
            return
        drive = calibration(self.calibration, observation.revision)
        left, right = data['encoder_left'], data['encoder_right']
        if drive['swap_sides']:
            left, right = right, left
        imu = self.imu if self.imu and 0 <= tick - self.imu[0] <= 120000 else None
        old_pose = self.pose
        old = self.anchor
        if old is not None and not anchored_now:
            old_tick, old_left, old_right, old_imu = old
            dt = (tick - old_tick) / 1e6
            dl = count_delta(left, old_left)*drive['left']['encoder_sign']*math.pi*drive['left']['diameter_m']/drive['left']['counts_per_rev']
            dr = count_delta(right, old_right)*drive['right']['encoder_sign']*math.pi*drive['right']['diameter_m']/drive['right']['counts_per_rev']
            if (self._unsupported(observation, old_tick, tick) or not 0 < dt <= .5
                    or max(abs(dl), abs(dr)) > drive['wheel_speed_at_full_pwm_mps']*dt*2+.005):
                self.unknown = True
                self.variance = min(1e6, self.variance + max(1., dt))
            elif not self.unknown and self.pose is not None:
                distance, turn = (dl+dr)/2, (dr-dl)/drive['track_width_m']
                if (imu and old_imu and 0 < imu[0]-old_imu[0] <= 120000
                        and not self._unsupported(observation, old_imu[0], imu[0], 7)):
                    turn = drive['imu_yaw_sign']*wrap(imu[1]-old_imu[1])
                else:
                    self.variance = min(1e6, self.variance + .001)
                scale = math.sin(turn/2)/(turn/2) if abs(turn) > 1e-8 else 1.
                x, y, heading = self.pose
                self.pose = (x+distance*scale*math.cos(heading+turn/2),
                             y+distance*scale*math.sin(heading+turn/2), wrap(heading+turn))
                self.variance = min(1e6, self.variance + abs(distance)*.01 + abs(turn)*.01)
        self.anchor = (tick, left, right, imu)
        pending = []
        for pending_ordinal, item in self.pending:
            captured = Observation.read(item['observation'])
            at = captured.acquired_us
            if at > tick:
                pending.append((pending_ordinal, item))
                yield None
                continue
            pose = None
            if not was_unknown and not self.unknown and old is not None and old_pose is not None and old[0] <= at <= tick and tick-old[0] <= 250000:
                fraction = (at-old[0])/(tick-old[0])
                pose = (old_pose[0]+fraction*(self.pose[0]-old_pose[0]),
                        old_pose[1]+fraction*(self.pose[1]-old_pose[1]),
                        wrap(old_pose[2]+fraction*wrap(self.pose[2]-old_pose[2])))
            yield self._project(pending_ordinal, item, pose)
        self.pending = pending
        self.pending_bytes = sum(len(encode(item, 65536, 4096)) for item in pending)
        yield self._project(ordinal, value, self.pose if not self.unknown else None)

    def finish(self):
        for _ in self.finish_steps():
            pass

    def finish_steps(self):
        for ordinal, value in self.pending:
            self._project(ordinal, value, None)
            yield None
        self.pending.clear()
        self.pending_bytes = 0
