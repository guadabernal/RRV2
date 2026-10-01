"""Narrow control inputs and effects; no transport/session/map object crosses here.

Inputs are read at each property access: scalars/copies, or a read-only live
PoseReader preserving the captured pose identity across awaits. Mutable nested frame
lists are detached copies (retaining the decoder's list shape for exploration).
The only shared mutable handle is this domain's own ControlState.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from rrv2.config import Profile
from .state import ControlState


@dataclass(frozen=True)
class ControlInputs:
    key: str
    session_id: int
    profile: Profile
    connected: bool
    ready: bool
    capabilities: int
    pending: object
    last_state_at: float
    state: object
    pose: object
    imu_yaw: float | None
    yaw_rate: float
    last_imu_at: float
    tofs: object
    tof_at: object
    config_snapshot: object
    protocol_identity: object = None


@dataclass(frozen=True)
class ControlHandle:
    control: ControlState
    read: Callable[[str], object]
    send: Callable
    event: Callable
    record: Callable
    reset: Callable
    close: Callable
    mark_ready: Callable
    mark_disconnected: Callable
    activate_config: Callable | None = None


# Deliberately enumerated, read-only inputs; never forward arbitrary attributes.
for _name in ControlInputs.__dataclass_fields__:
    setattr(ControlHandle, _name, property(lambda self, name=_name: self.read(name)))


def _protocol_identity(handle):
    # Pre-negotiation and older injected composition readers remain optional.
    try:
        return handle.read('protocol_identity')
    except KeyError:
        return None


ControlHandle.protocol_identity = property(_protocol_identity)


def _legacy_motion_unknown(handle):
    try:
        value = handle.read('legacy_motion_unknown')
    except KeyError:
        return False  # explicit older injected reader adapter
    if type(value) is not bool:
        raise ValueError('invalid legacy localization quality')
    return value


ControlHandle.legacy_motion_unknown = property(_legacy_motion_unknown)
