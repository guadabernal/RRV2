"""Offline reconstruction. No live control or estimation owner is reachable."""
from rrv2.mapping.submaps import Submaps
from rrv2.mapping.values import Observation
from .interchange import import_jsonl, ImportFailure
from .store import HistoryReader


def replay(directory, robot, *, canonical=False, use_checkpoint=True):
    with HistoryReader(directory) as history:
        watermark, state = history.checkpoint(robot) if use_checkpoint and not canonical else (0, None)
        maps = Submaps.restore(state) if state is not None else Submaps()
        for ordinal, value in history.events(after=watermark, canonical=canonical, robot=robot):
            if value["kind"] == "observation":
                maps.apply(Observation.read(value["observation"]), value["geometry"], ordinal)
        maps.losses.extend(history.losses)
        maps.loss_count = min(2**64 - 1, maps.loss_count + history.loss_count)
        if history.completeness["state"] != "complete":
            maps.note_loss("capture_incomplete", history.completeness["state"])
        return maps
