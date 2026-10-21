import hashlib
import math
import json

from rrv2.storage.codec import encode

LIVE = 'rrv2-live-origin-1'
HISTORICAL = 'rrv2-historical-1'


def name(definition):
    return hashlib.sha256(encode(definition)).digest()


def validate_definition(observation, definition):
    if definition is None:
        if observation.projection is not None:
            raise ValueError('missing projection definition')
        return
    if (type(definition) is not dict or set(definition) != {'algorithm', 'origin', 'calibration', 'frame', 'parameters'}
            or definition['algorithm'] not in (LIVE, HISTORICAL)
            or type(definition['parameters']) is not tuple or len(definition['parameters']) > 8
            or type(definition['frame']) is not str or not 0 < len(definition['frame']) <= 160
            or type(definition['origin']) is not bytes or len(definition['origin']) > 1024
            or definition['frame'] != observation.frame or observation.projection != name(definition)):
        raise ValueError('invalid projection definition')
    calibration(definition['calibration'], observation.revision)


def calibration(value, revision):
    if type(value) is not dict or set(value) != {'revision', 'drive', 'canonical'} or value['revision'] != revision:
        raise ValueError('calibration identity')
    canonical = value['canonical']
    if (type(canonical) is not bytes or len(canonical) > 4608 or revision is None
            or revision[0] <= 0 or revision[1] <= 0 or hashlib.sha256(canonical).digest() != revision[2]):
        raise ValueError('canonical calibration digest')
    document = json.loads(canonical)
    if (document['calibration']['drive'] != value['drive']
            or document['calibration']['revision'] != revision[1]):
        raise ValueError('canonical drive mismatch')
    drive = value['drive']
    if set(drive) != {'left', 'right', 'swap_sides', 'track_width_m', 'wheel_speed_at_full_pwm_mps', 'imu_yaw_sign'}:
        raise ValueError('drive fields')
    if type(drive['swap_sides']) is not bool or drive['imu_yaw_sign'] not in (-1, 1):
        raise ValueError('drive signs')
    for field in ('track_width_m', 'wheel_speed_at_full_pwm_mps'):
        v = drive[field]
        if type(v) not in (int, float) or not math.isfinite(v) or v <= 0:
            raise ValueError('drive bounds')
    for side in ('left', 'right'):
        wheel = drive[side]
        if wheel['encoder_sign'] not in (-1, 1):
            raise ValueError('encoder sign')
        for field in ('diameter_m', 'counts_per_rev'):
            v = wheel[field]
            if type(v) not in (int, float) or not math.isfinite(v) or v <= 0:
                raise ValueError('wheel bounds')
    return drive
