"""Detached public sensor observations with explicit acquisition provenance."""
from dataclasses import dataclass

import fleet_protocol as wire
from rrv2.protocol.features import Sample
from rrv2.protocol.types import Identity, LegacyIdentity, freeze_json, uint


SCHEMA = 'rrv2.observation.v1'


def decimal(value):
    if value is None:
        return None
    uint(value, 64)
    return str(value)


@dataclass(frozen=True, slots=True)
class Observation:
    topic: str
    stream: str
    robot_key: str
    host_scope: str
    generation: int
    ordinal: int
    sensor_id: int | None
    provenance: object
    measurement: object

    def __post_init__(self):
        if self.topic not in ('state', 'imu', 'tof') or self.stream != (
                f'tof:{self.sensor_id}' if self.topic == 'tof' else self.topic):
            raise ValueError('invalid observation stream')
        if type(self.host_scope) is not str or len(self.host_scope) != 32 or any(
                char not in '0123456789abcdef' for char in self.host_scope):
            raise ValueError('invalid host scope')
        uint(self.generation, 64); uint(self.ordinal, 64)
        if self.topic == 'tof' and (type(self.sensor_id) is not int or self.sensor_id not in range(3)):
            raise ValueError('invalid ToF sensor')
        if self.topic != 'tof' and self.sensor_id is not None:
            raise ValueError('unexpected sensor ID')
        object.__setattr__(self, 'provenance', freeze_json(self.provenance))
        object.__setattr__(self, 'measurement', freeze_json(self.measurement))

    def public(self):
        return dict(schema=SCHEMA, topic=self.topic, stream=self.stream,
                    robot_key=self.robot_key, host_scope=self.host_scope,
                    generation=decimal(self.generation),
                    ordinal=decimal(self.ordinal), sensor_id=self.sensor_id,
                    provenance=self.provenance, measurement=self.measurement)


def _measurement(kind, payload):
    return (wire.unpack_state(payload) if kind == 'state' else
            wire.unpack_imu(payload) if kind == 'imu' else wire.unpack_tof(payload))


def from_sample(sample: Sample, host_scope: str, generation: int, ordinal: int) -> Observation:
    if type(sample) is not Sample or type(sample.stamp.identity) is not Identity:
        raise ValueError('invalid v2 sample')
    stamp = sample.stamp
    identity = stamp.identity
    revision = stamp.revision
    provenance = dict(source='v2', robot_id=decimal(identity.robot_id),
                      boot_id=decimal(identity.boot_id), session_id=decimal(identity.session_id),
                      acquisition_id=decimal(stamp.acquisition_id), acquired_us=decimal(stamp.acquired_us),
                      serialized_ms=stamp.serialized_ms, received_ns=decimal(stamp.received_ns),
                      utc_ns=decimal(stamp.utc_ns), reset_epoch=decimal(stamp.native_epoch),
                      uncertainty_us=stamp.uncertainty_us, authority_epoch=None,
                      config_epoch=revision.config_epoch,
                      calibration_revision=revision.calibration_revision,
                      active_hash=revision.active_hash.hex())
    return Observation(sample.kind, stamp.stream, wire.robot_key(identity.robot_id), host_scope, generation,
                       ordinal, sample.sensor_id if sample.kind == 'tof' else None,
                       provenance, _measurement(sample.kind, sample.payload))


def from_legacy(identity: LegacyIdentity, packet, received_ns: int | None,
                host_scope: str, generation: int, ordinal: int) -> Observation:
    if type(identity) is not LegacyIdentity:
        raise ValueError('invalid legacy identity')
    topic = {wire.STATE: 'state', wire.IMU: 'imu', wire.TOF: 'tof'}[packet.kind]
    measurement = _measurement(topic, packet.payload)
    sensor_id = measurement['sensor'] if topic == 'tof' else None
    provenance = dict(source='legacy', robot_id=decimal(identity.robot_id), boot_id=None,
                      session_id=decimal(identity.session_id), legacy_wire_seq=packet.seq,
                      acquisition_id=None, acquired_us=None, serialized_ms=packet.uptime_ms,
                      received_ns=decimal(received_ns), utc_ns=None, reset_epoch=None, uncertainty_us=None,
                      authority_epoch=None, config_epoch=None, calibration_revision=None,
                      active_hash=None)
    return Observation(topic, f'tof:{sensor_id}' if topic == 'tof' else topic,
                       wire.robot_key(identity.robot_id), host_scope, generation, ordinal, sensor_id,
                       provenance, measurement)
