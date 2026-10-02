"""Pure dead-man input state. Selection and focus never grant authority."""
from dataclasses import dataclass
import math
from rrv2.protocol.types import Velocity

KEYS = frozenset(('Up', 'Down', 'Left', 'Right'))


@dataclass(frozen=True, slots=True)
class Robot:
    robot_id: int
    name: str
    generation: int | None
    identity: tuple
    revision: tuple
    available: bool

    @classmethod
    def read(cls, value):
        identity, revision = value.get('identity') or {}, value.get('revision') or {}
        return cls(value['robot_id'], value['name'], value['generation'],
                   tuple(sorted(identity.items())), tuple(sorted(revision.items())),
                   value['connected'] is True and value['configuration'] == 'active'
                   and bool(revision) and 'boot_id' in identity)


@dataclass(frozen=True, slots=True)
class Intent:
    serial: int = 0
    robot: Robot | None = None
    armed: bool = False
    focused: bool = False
    keys: frozenset = frozenset()
    speed: float = .03
    turn: float = .3
    at: float = 0.
    closing: bool = False

    @property
    def velocity(self):
        if not self.armed or not self.focused or self.closing:
            return Velocity(0., 0.)
        return Velocity(self.speed * (('Up' in self.keys) - ('Down' in self.keys)),
                        self.turn * (('Left' in self.keys) - ('Right' in self.keys)))


class Inputs:
    def __init__(self):
        self.serial = 0
        self.robot = None
        self.armed = self.focused = self.closing = False
        self.keys = set()
        self.speed, self.turn = .03, .3

    def stop(self):
        self.serial += 1
        self.armed = False
        self.keys.clear()

    def select(self, robot):
        if robot != self.robot:
            self.stop()
            self.robot = robot

    def focus(self, focused):
        if not focused:
            self.stop()
        self.focused = bool(focused)

    def arm(self):
        if self.focused and self.robot is not None and self.robot.available and not self.closing:
            self.stop()
            self.armed = True

    def press(self, key):
        if key in KEYS and self.armed and self.focused:
            self.keys.add(key)

    def release(self, key):
        if key in self.keys:
            self.stop()  # every genuine key-up ends this deliberate motion interval

    def limits(self, speed, turn):
        if (type(speed) not in (int, float) or type(turn) not in (int, float)
                or not math.isfinite(speed) or not math.isfinite(turn)
                or not 0 <= speed <= .15 or not 0 <= turn <= 1.):
            raise ValueError('teleop speed outside UI bounds')
        self.stop()
        self.speed, self.turn = float(speed), float(turn)

    def close(self):
        self.stop()
        self.closing = True

    def snapshot(self, now):
        return Intent(self.serial, self.robot, self.armed, self.focused,
                      frozenset(self.keys), self.speed, self.turn, now, self.closing)


class Keys:
    """Tk's synthetic release/press pair shares a timestamp on X11.

    Defer a release for at most one scheduled millisecond. Only the matching
    timestamp cancels it; a real release is never kept alive by another key.
    """
    def __init__(self, inputs, schedule, cancel, changed):
        self.inputs, self.schedule, self.cancel, self.changed = inputs, schedule, cancel, changed
        self.pending = {}

    def press(self, key, stamp):
        previous = self.pending.pop(key, None)
        if previous:
            self.cancel(previous[1])
            if previous[0] != stamp:
                self.inputs.release(key)
        self.inputs.press(key)
        self.changed()

    def release(self, key, stamp):
        if key not in KEYS or key in self.pending:
            return
        def apply():
            self.pending.pop(key, None)
            self.inputs.release(key)
            self.changed()
        self.pending[key] = (stamp, self.schedule(1, apply))

    def clear(self):
        for _, token in self.pending.values():
            self.cancel(token)
        self.pending.clear()
        self.inputs.stop()
        self.changed()
