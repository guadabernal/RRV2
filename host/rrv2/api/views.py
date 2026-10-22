from collections.abc import Mapping

from rrv2.protocol.types import Code, Error, Ok, freeze_json, uint
from .framing import encode, value

VIEW_BYTES = 128 * 1024
SCOPE_FIELDS = frozenset(('host_scope', 'generation', 'identity', 'revision', 'origin'))


def scope_read(scope):
    if not isinstance(scope, Mapping) or set(scope) != SCOPE_FIELDS:
        raise ValueError('invalid source scope')
    host = scope['host_scope']
    if type(host) is not str or len(host) != 32 or any(c not in '0123456789abcdef' for c in host):
        raise ValueError('invalid host scope')
    if scope['generation'] is not None:
        uint(scope['generation'], 64)
    identity = scope['identity']
    if identity is not None:
        if not isinstance(identity, Mapping) or set(identity) not in (
                {'robot_id', 'session_id'}, {'robot_id', 'session_id', 'boot_id'}):
            raise ValueError('invalid scope identity')
        for name, number in identity.items():
            uint(number, 32 if name == 'session_id' else 64)
    revision = scope['revision']
    if revision is not None:
        if not isinstance(revision, Mapping) or set(revision) != {
                'config_epoch', 'calibration_revision', 'active_hash'}:
            raise ValueError('invalid scope revision')
        uint(revision['config_epoch'], 32)
        uint(revision['calibration_revision'], 32)
        digest = revision['active_hash']
        if type(digest) is not str or len(digest) != 64 or bytes.fromhex(digest).hex() != digest:
            raise ValueError('invalid scope hash')
    origin = scope['origin']
    if origin is not None:
        if not isinstance(origin, Mapping) or set(origin) != {'native_epoch', 'host_odom_epoch'}:
            raise ValueError('invalid scope origin')
        for number in origin.values():
            uint(number, 64)
            if not number:
                raise ValueError('invalid scope epoch')
    return freeze_json(scope, max_bytes=2048)


def detached(result, limit=VIEW_BYTES):
    if type(result) is Error:
        return result
    try:
        public = value(result.value)
        encode(public, limit)
        encode(dict(id=2**64-1, ok=True, value=public, code=None))
        return Ok(freeze_json(public, max_bytes=limit))
    except (ValueError, TypeError, OverflowError):
        return Error(Code.FULL)


def robot_batch(result):
    if type(result) is Error:
        return result
    if type(result.value) not in (tuple, list) or len(result.value) > 16:
        return Error(Code.FULL)
    return detached(result)


def configuration_projection(snapshot, scope):
    calibration = snapshot.resolved['calibration']
    sensors = tuple({name: sensor[name] for name in ('id', 'kind', 'revision', 'base_from_sensor', 'tof')
                     if name in sensor} for sensor in calibration['sensors']
                    if sensor['kind'] in ('imu', 'tof'))
    motion = snapshot.resolved['policy']['motion']
    return freeze_json(dict(scope=scope, revision=value(snapshot.revision),
        canonical_hash=snapshot.revision.active_hash.hex(),
        drive=calibration['drive'], sensor_roles=calibration['sensor_roles'],
        sensors=sensors, motion={name: motion[name] for name in (
            'remote_lease_ms', 'renewal_ms', 'state_freshness_ms', 'obstacle_freshness_ms',
            'local_watchdog_ms', 'max_speed_mps', 'max_yaw_rate_radps',
            'max_acceleration_mps2', 'stop_margin_m', 'min_pwm', 'max_pwm',
            'disconnected_policy')}), max_bytes=16384)
