"""Narrow in-process client reads and commands, wired only by runtime.

This is the legacy embedded-client adapter, not the future persistent client
service. Snapshot shapes and synchronous map reads retain their legacy format.
"""
from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class MapReader:
    snapshot: Callable
    render_png: Callable


@dataclass(frozen=True)
class ClientProfile:
    name: str
    calibrated: bool
    camera_url: str


@dataclass(frozen=True)
class ClientRobot:
    key: str
    camera_url: str
    map: MapReader | None


@dataclass(frozen=True)
class ClientAPI:
    snapshot: Callable
    robot: Callable
    read_profiles: Callable
    explore: Callable
    stop: Callable
    reset_map: Callable
    reset_maps: Callable
    forward: Callable
    waypoint: Callable
    sensors: Callable

    @property
    def profiles(self):
        return self.read_profiles()
