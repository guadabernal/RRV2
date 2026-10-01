"""Explicit legacy migration drafts; no mounting or physical evidence is invented."""
from dataclasses import asdict, dataclass
from copy import deepcopy
import re

from rrv2.protocol.types import freeze_json
from .profiles import Profile
from .loader import TOF_SLOTS
from .schema import ConfigValidationError, validate_document


@dataclass(frozen=True)
class Migration:
    robot_draft: object
    diagnostics: tuple[str, ...]
    camera_url: str

    def __post_init__(self):
        object.__setattr__(self, 'robot_draft', freeze_json(self.robot_draft))

    def telemetry_profile(self):
        """Preserve existing camera discovery routing, disarmed and unresolved."""
        identity = self.robot_draft['identity']
        return Profile(name=identity['name'], calibrated=False, camera_url=self.camera_url)


def migrate_profile(key: str, profile: Profile, hardware, *, document_id: str, revision: int) -> Migration:
    """Map every flat Profile field into a deliberately incomplete robot draft.

    The caller must supply a named reviewed hardware document and robot document
    identity/revision. No calibration revision, footprint, sensor transforms,
    ToF models or evidence is inferred from legacy ``calibrated``. A human must
    complete these fields before the draft can pass the frozen robot schema.
    """
    validate_document(hardware, 'hardware')
    if (type(key) is not str or not re.fullmatch(r'[0-9a-fA-F]{12,16}', key)
            or not int(key, 16)):
        raise ConfigValidationError('$.identity.robot_key: invalid legacy identity')
    if (type(document_id) is not str or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}', document_id)
            or type(revision) is not int or not 1 <= revision <= 2147483647):
        raise ConfigValidationError('$.sources: explicit valid robot ID/revision required')
    # Revalidate a detached legacy profile in case it was mutated after creation.
    values = asdict(profile)
    Profile(**values)
    drive = {}
    for side in ('left', 'right'):
        drive[side] = {'diameter_m': values.pop(f'wheel_diameter_{side}_m')}
        for field in ('counts_per_rev', 'encoder_sign', 'motor_sign'):
            drive[side][field] = values.pop(f'{field}_{side}')
    for field in ('track_width_m', 'swap_sides', 'wheel_speed_at_full_pwm_mps', 'imu_yaw_sign'):
        drive[field] = values.pop(field)
    slots = {'A', 'B'} if hardware['compiled']['variant'].startswith('rrv2_cam') else set(TOF_SLOTS)
    tofs = {TOF_SLOTS[sensor['id']]: sensor['id'] for sensor in hardware['compiled']['sensors']
            if sensor['kind'] == 'tof' and sensor['id'] in slots}
    roles, diagnostics = {}, []
    for role in ('left', 'center', 'right'):
        index = values.pop(f'tof_{role}')
        if index >= 0 and index not in tofs:
            diagnostics.append(f'calibration.sensor_roles.{role}: manifest sensor index unavailable')
        elif index >= 0:
            roles[role] = tofs[index]
    if len(roles.values()) != len(set(roles.values())):
        diagnostics.append('calibration.sensor_roles: duplicate legacy sensor roles require review')
    identity = {'robot_key': f'{int(key, 16):012x}', 'name': values.pop('name')}
    camera_url = values.pop('camera_url')  # Supported by the existing Profile client adapter.
    values.pop('calibrated')
    motion = {k: values.pop(k) for k in ('min_pwm', 'max_pwm')}
    # Every remaining accepted Profile field is explicitly controller policy.
    controller_fields = ('speed_control', 'kff', 'kp', 'ki', 'min_speed_mps', 'imu_heading',
                         'heading_gain', 'heading_damping_s', 'cruise_speed_mps',
                         'waypoint_tolerance_m', 'waypoint_timeout_s', 'stall_timeout_s')
    controller = {key: values.pop(key) for key in controller_fields}
    if values:
        raise ConfigValidationError('$: unmapped legacy profile fields')
    draft = dict(schema_version=1, kind='robot', id=document_id, revision=revision,
                 hardware={'id': hardware['id'], 'revision': hardware['revision']}, identity=identity,
                 calibration={'drive': drive, 'sensor_roles': roles},
                 overrides={'motion': motion, 'controller': controller})
    diagnostics.extend(f'calibration.{field}: missing; manual physical calibration required'
                       for field in ('revision', 'evidence', 'footprint', 'sensors'))
    diagnostics.append('calibrated: legacy flag cannot establish validated evidence or activation')
    return Migration(deepcopy(draft), tuple(diagnostics), camera_url)
