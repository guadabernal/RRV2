"""Mapper process entry and immutable publication."""
from dataclasses import asdict

from rrv2.storage.codec import encode, decode
from .values import Observation, STATE_BYTES
from .submaps import Submaps


class MapperWorker:
    def __init__(self, options):
        self.maps = Submaps()
        self.maps.ordinal = options.get("ordinal", 0)
        self.maps.number = options.get("number", 0)
        self.fault = options.get("fault")

    def __call__(self, raw):
        value = decode(raw)
        if self.fault == "cpu":
            while True:
                pass
        if value["kind"] == "ack":
            while self.maps.sealed and self.maps.sealed[0].ordinal <= value["ordinal"]:
                self.maps.sealed.popleft()
            return encode(dict(fence=value["fence"], status="ack"))
        if value["kind"] == "history":
            from rrv2.storage.replay import replay
            maps = replay(value["path"], value["robot"], canonical=True)
            status = "replayed"
            publish = True
        else:
            maps = self.maps
            observation = Observation.read(value["observation"])
            status = maps.apply(observation, value["geometry"], value.get("watermark", 0))
            publish = observation.kind == "tof" or observation.gap
        result = dict(fence=value["fence"], status=status, number=maps.number,
                      ordinal=maps.ordinal,
                      sealed_count=maps.ordinal - int(maps.live is not None),
                      lost_sealed=maps.lost_sealed, watermark=maps.watermark,
                      historical=value["kind"] == "history", losses=tuple(maps.losses),
                      source_ticket=value.get("source_ticket"))
        if publish:
            snapshot = maps.snapshot()
            result["submap"] = None if snapshot is None else asdict(snapshot)
            result["root"] = b"" if snapshot is None else snapshot.digest
            checkpoint = maps.checkpoint()
            result["checkpoint"] = checkpoint.state
            result["checksum"] = checkpoint.checksum
            result["sealed_ordinal"] = maps.sealed[-1].ordinal if maps.sealed else 0
            live = maps.live
            result["summary"] = encode(dict(frames=live.frames if live else 0,
                rays=live.rays if live else 0, submaps=maps.ordinal, lost_sealed=maps.lost_sealed,
                matches=live.matches if live else 0, rejected=live.rejected if live else 0,
                origin=maps.origin, world_from_map=None))
            result["png"] = live.render_png(scale=1) if live is not None else b""
        return encode(result, STATE_BYTES, 32768)
