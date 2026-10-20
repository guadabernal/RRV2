"""Offline reconstruction. No live control or estimation owner is reachable."""
import json
import uuid

from rrv2.mapping.submaps import Submaps
from rrv2.mapping.values import Observation, ObservationId
from .codec import encode
from .store import HistoryReader


def replay(directory, robot, *, canonical=False, use_checkpoint=True):
    with HistoryReader(directory) as history:
        watermark, state = history.checkpoint(robot) if use_checkpoint and not canonical else (0, None)
        maps = Submaps.restore(state) if state is not None else Submaps()
        for ordinal, value in history.events(after=watermark, canonical=canonical, robot=robot):
            if value["kind"] == "observation":
                maps.apply(Observation.read(value["observation"]), value["geometry"], ordinal)
        maps.losses.extend(history.losses)
        maps.loss_count += history.loss_count
        if history.completeness["state"] != "complete":
            maps.note_loss("capture_incomplete", history.completeness["state"])
        return maps


def import_jsonl(store, path, *, source=None):
    source = source or uuid.uuid4().hex
    with open(path, encoding="utf8") as stream:
        for ordinal, line in enumerate(stream, 1):
            if len(line) > 65536:
                raise ValueError("oversize JSONL row")
            value = json.loads(line)
            robot = value.get("robot_id", 0)
            robot = int(robot, 16) if type(robot) is str else robot
            kind = {2: "state", 3: "tof", 7: "imu"}.get(value.get("kind"))
            if value.get("event") == "rx" and kind is not None:
                sensor = value.get("data", {}).get("sensor", 0)
                stream_name = f"tof:{sensor}" if kind == "tof" else kind
                pose = value.get("pose")
                pose = None if pose is None else (pose["x_m"], pose["y_m"], pose["heading_rad"])
                observation = Observation(ObservationId(robot, None, stream_name, ordinal, source),
                    None, None, f"legacy-import/{source}", None, value.get("uptime_ms", 0),
                    None, pose, encode(value["data"]), kind)
                store.commit(dict(kind="observation", observation=observation.value(),
                                  delivery=dict(session=value.get("session_id", 0), generation=0,
                                                arrival_ns=0, historical=True), geometry=()))
            else:
                store.commit(dict(kind="event", record=value, import_key=encode((source, ordinal))))
    return source
