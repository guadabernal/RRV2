"""Bounded local submaps and complete algorithm checkpoints."""
from collections import deque, OrderedDict
from dataclasses import asdict
import hashlib
import math

import numpy as np
import fleet_protocol as wire
from rrv2.storage.codec import encode, decode
from .geometry import Geometry, SensorGeometry, Ray
from .live_map import LiveMap, MapConfig
from .values import Submap, Checkpoint, STATE_BYTES

ALGORITHM = "rrv2-submaps-3"
SCALARS = ("projection_rejected", "n", "origin", "touched", "corr", "pose",
           "last_match_ms", "last_accept_ms", "ref_ms", "last_key", "frames", "rays",
           "matches", "rejected", "skipped", "last_gain")


class BoundedMap(LiveMap):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.observed = np.zeros_like(self.grid, dtype="u1")

    def _integrate(self, sx, sy, hx, hy, weights):
        if not all(self._cells(x, y)[2].all() for x, y in ((sx, sy), (hx, hy))):
            raise ValueError("ray outside submap")
        for x0, y0, x1, y1 in zip(sx, sy, hx, hy):
            steps = max(1, int(math.ceil(math.hypot(x1 - x0, y1 - y0) / self.cfg.cell_m)))
            fraction = np.arange(steps + 1) / steps
            ix, iy, valid = self._cells(x0 + (x1 - x0) * fraction, y0 + (y1 - y0) * fraction)
            self.observed[iy[valid], ix[valid]] = 1
        super()._integrate(sx, sy, hx, hy, weights)


def geometry_value(geometry):
    return () if geometry is None else tuple(asdict(sensor) for sensor in geometry.sensors)


def geometry_read(value):
    return Geometry(None, tuple(SensorGeometry(**sensor) for sensor in value)) if value else None


def map_state(live):
    def plain(value):
        if isinstance(value, np.generic):
            return value.item()
        if type(value) in (list, tuple):
            return tuple(plain(item) for item in value)
        return value
    pending = []
    for sensor, (pose, points) in live.pending.items():
        rays = tuple(asdict(ray) for ray in points) if live.geometry else tuple(a.tolist() for a in points)
        pending.append((sensor, pose, rays))
    return dict(config=asdict(live.cfg), geometry=geometry_value(live.geometry),
                scalars={key: plain(getattr(live, key)) for key in SCALARS},
                grid=live.grid.astype("<f4").tobytes(),
                observed=live.observed.tobytes(),
                ref=None if live.ref is None else live.ref.astype("<f4").tobytes(),
                poses=plain(tuple(live.poses)), path=plain(tuple(live.path)), pending=tuple(pending),
                keyframes=tuple(sorted(live.keyframes.items())))


def restore_map(value):
    config = MapConfig(**value["config"])
    cells = round(config.size_m / config.cell_m)
    if (not .01 <= config.cell_m <= 1 or not 1 <= cells <= 380 or config.keep_hits
            or len(value["grid"]) != cells**2 * 4 or len(value["observed"]) != cells**2
            or value["ref"] is not None and len(value["ref"]) != cells**2 * 4
            or len(value["poses"]) > 128 or len(value["path"]) > 300
            or len(value["pending"]) > 3 or len(value["geometry"]) > 3
            or set(value["scalars"]) != set(SCALARS) or value["scalars"]["n"] != cells):
        raise ValueError("unbounded map state")
    live = BoundedMap(config, geometry=geometry_read(value["geometry"]))
    for key, item in value["scalars"].items():
        if key not in SCALARS:
            raise ValueError("unknown map state")
        setattr(live, key, list(item) if key == "touched" else item)
    live.grid = np.frombuffer(value["grid"], dtype="<f4").reshape(live.n, live.n).copy()
    live.observed = np.frombuffer(value["observed"], dtype="u1").reshape(live.n, live.n).copy()
    live.ref = (None if value["ref"] is None else
                np.frombuffer(value["ref"], dtype="<f4").reshape(live.n, live.n).copy())
    live.poses = deque(value["poses"], maxlen=128)
    live.path = deque(value["path"], maxlen=300)
    live.pending = {}
    for sensor, pose, points in value["pending"]:
        live.pending[sensor] = (pose, tuple(Ray(**ray) for ray in points) if live.geometry
                               else tuple(np.asarray(array) for array in points))
    if "keyframes" in value:
        keys = value["keyframes"]
        if (type(keys) is not tuple or len(keys) > 3
                or any(type(row) is not tuple or len(row) != 2 for row in keys)):
            raise ValueError("invalid sensor keyframes")
        previous = -1
        for sensor, pose in keys:
            if (type(sensor) is not int or not previous < sensor < 3
                    or type(pose) is not tuple or len(pose) != 3
                    or any(type(v) not in (int, float) or not math.isfinite(v) for v in pose)):
                raise ValueError("invalid sensor keyframes")
            live.keyframes[sensor] = pose
            previous = sensor
    elif live.last_key is not None:
        # Older checkpoints used one shared keyframe; preserve their suppression.
        live.keyframes = {slot: tuple(live.last_key) for slot in range(3)}
    return live


class Submaps:
    def __init__(self, integration=None):
        self.integration = integration
        self.live = None
        self.segment = None
        self.origin = (0., 0.)
        self.ordinal = self.number = self.watermark = self.lost_sealed = 0
        self.sealed = deque(maxlen=2)
        self.recent = OrderedDict()
        self.cursors = {}
        self.first = self.last = b""
        self.observations = 0
        self.losses = deque(maxlen=128)
        self.loss_count = 0
        self.geometry = ()
        self.historical = None

    def note_loss(self, reason, detail):
        self.loss_count = min(2**64 - 1, self.loss_count + 1)
        self.losses.append((reason, detail))

    def snapshot(self):
        if self.live is None:
            return None
        grid = self.live.grid.astype("<f4").tobytes()
        return Submap(self.segment, self.ordinal, self.origin, self.live.cfg.cell_m,
                      self.live.n, grid, self.live.observed.tobytes(),
                      self.first, self.last, self.observations)

    def seal(self):
        if self.live is not None:
            self.live._integrate_pending()
            if len(self.sealed) == self.sealed.maxlen:
                self.lost_sealed += 1
                self.note_loss("sealed_history_unavailable", self.sealed[0].ordinal)
            self.sealed.append(self.snapshot())
        self.live = None

    def apply(self, observation, geometry=(), watermark=0):
        key, digest = observation.id.key, observation.content_hash
        if key in self.recent:
            return "duplicate" if self.recent[key] == digest else "conflict"
        source = encode((observation.id.robot, observation.id.boot,
                         observation.id.legacy_source, observation.id.stream))
        if observation.id.sequence <= self.cursors.get(source, -1):
            return "late"
        if len(self.cursors) >= 16 and source not in self.cursors:
            self.note_loss("source_cursor_limit", self.number)
            return "source_limit"
        previous = self.cursors.get(source)
        if observation.kind != "state" and observation.id.boot is not None and previous is not None and observation.id.sequence > previous + 1:
            first, last = previous + 1, observation.id.sequence - 1
            self.losses.append(("source_gap", (source, first, last)))
            self.loss_count = min(2**64 - 1, self.loss_count + last - first + 1)
        self.cursors[source] = observation.id.sequence
        self.recent[key] = digest
        while len(self.recent) > 128:
            self.recent.popitem(last=False)
        self.watermark = max(self.watermark, watermark)
        segment = observation.segment
        if (segment != self.segment or geometry != self.geometry or observation.gap
                or observation.frame is None):
            self.seal()
            self.segment, self.geometry = segment, geometry
        self.number += 1
        if observation.pose is None or observation.gap or observation.frame is None:
            self.note_loss("unprojected", key)
            return "unprojected"
        x, y, heading = observation.pose
        reach = max((sensor["max_range_m"] + math.hypot(*sensor["origin"][:2])
                     for sensor in geometry), default=1.25)
        if reach > 3.5:
            self.note_loss("sensor_reach_exceeds_grid_bound", key)
            return "unprojected"
        size = max(6., 2 * (reach + .3))
        margin = reach + .1
        if self.live is not None:
            px, py, _ = self.live.corrected(x - self.origin[0], y - self.origin[1], heading)
            if max(abs(px), abs(py)) >= size / 2 - margin or self.observations >= 2048:
                self.seal()
        if self.live is None:
            self.ordinal += 1
            self.origin = (x, y)
            self.live = BoundedMap(MapConfig(size_m=size), geometry=geometry_read(geometry))
            if self.integration is not None:
                ordinal, origin, segment = self.ordinal, self.origin, self.segment
                self.live.integration = lambda key, outcome, pose, rays: self.integration(
                    key, outcome, segment, ordinal, origin, pose, rays)
            self.live.poses = deque(maxlen=128)
            self.live.path = deque(maxlen=300)
            self.first, self.observations = key, 0
        local_pose = (x - self.origin[0], y - self.origin[1], heading)
        ms = observation.acquired_us / 1000 if observation.acquired_us is not None else observation.serialized_ms
        if observation.kind == "state":
            self.live.add_pose(ms, *local_pose)
        elif observation.kind == "tof":
            frame = wire.unpack_tof(observation.payload) if observation.id.boot is not None else decode(observation.payload)
            try:
                self.live.add_captured_frame(frame, local_pose, ms, True,
                                             key if self.integration is not None else None)
            except ValueError:
                self.note_loss("projection_rejected", key)
                return "unprojected"
        self.last = key
        self.observations += 1
        return "applied"

    def checkpoint(self):
        value = dict(algorithm=ALGORITHM, numpy=np.__version__, live=None if self.live is None else map_state(self.live),
                     segment=self.segment, origin=self.origin, ordinal=self.ordinal,
                     number=self.number, watermark=self.watermark, lost_sealed=self.lost_sealed,
                     sealed=tuple(asdict(item) for item in self.sealed),
                     recent=tuple(self.recent.items()), cursors=tuple(self.cursors.items()),
                     first=self.first, last=self.last, observations=self.observations,
                     losses=tuple(self.losses), loss_count=self.loss_count, geometry=self.geometry, historical=self.historical)
        raw = encode(value, STATE_BYTES, 32768)
        return Checkpoint(self.watermark, raw, hashlib.sha256(raw).digest())

    @classmethod
    def restore(cls, raw):
        value = decode(raw, STATE_BYTES, 32768)
        if value.pop("algorithm") != ALGORITHM or value.pop("numpy") != np.__version__:
            raise ValueError("incompatible checkpoint")
        value.setdefault("historical", None)
        result = cls()
        if (set(value) != set(result.__dict__) - {"integration"} or len(value["sealed"]) > 2
                or len(value["recent"]) > 128 or len(value["cursors"]) > 16
                or len(value["losses"]) > 128 or len(value["geometry"]) > 3):
            raise ValueError("unbounded checkpoint")
        for key, item in value.items():
            if key == "live":
                if item is not None and "keyframes" not in item:
                    raise ValueError("missing sensor keyframes")
                result.live = None if item is None else restore_map(item)
            elif key == "sealed":
                result.sealed = deque((Submap(**submap) for submap in item), maxlen=2)
            elif key == "recent":
                result.recent = OrderedDict(item)
            elif key == "cursors":
                result.cursors = dict(item)
            elif key == "losses":
                result.losses = deque(item, maxlen=128)
            else:
                setattr(result, key, item)
        if result.historical is not None:
            from .historical import Historical
            Historical().restore(result.historical)
        return result
