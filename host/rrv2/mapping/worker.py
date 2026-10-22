"""Mapper process entry and immutable publication."""
from dataclasses import asdict
import zlib

from rrv2.storage.codec import encode, decode
from .values import Observation, STATE_BYTES
from .submaps import Submaps


class MapperWorker:
    def __init__(self, options):
        self.maps = Submaps()
        self.maps.ordinal = options.get("ordinal", 0)
        self.maps.number = options.get("number", 0)
        self.fault = options.get("fault")
        self.history = None
        self.history_fence = None

    def __call__(self, raw):
        value = decode(raw)
        if self.fault == "cpu":
            while True:
                pass
        if value["kind"] == "history_cancel":
            if self.history_fence == (value["fence"], value["history_job"]):
                self.history.close()
                self.history = None
                self.history_fence = None
            return encode(dict(fence=value["fence"], status="cancelled", historical=True,
                               history_job=value["history_job"]))
        if value["kind"] == "ack":
            while self.maps.sealed and self.maps.sealed[0].ordinal <= value["ordinal"]:
                self.maps.sealed.popleft()
            return encode(dict(fence=value["fence"], status="ack"))
        projections = ()
        historical = value["kind"] in ("history", "history_next")
        if historical:
            from rrv2.storage.replay import ReplayJob
            if value["kind"] == "history":
                if self.history is not None:
                    self.history.close()
                if value.get("authority") is not None:
                    from rrv2.storage.domains import DomainReplay
                    self.history = DomainReplay(value["path"], value["robot"], value["authority"], value["prefix"])
                else:
                    self.history = ReplayJob(value["path"], value["robot"], canonical=True, prefix=value["prefix"])
                self.history_fence = (value["fence"], value["history_job"])
            if self.history is None or self.history_fence != (value["fence"], value["history_job"]):
                return encode(dict(fence=value["fence"], status="stale", historical=True,
                                   history_job=value["history_job"]))
            projections = self.history.advance()
            maps = self.history.reconstruction.maps
            status = "replayed" if self.history.done else "history_pending"
            publish = self.history.done
        else:
            maps = self.maps
            observation = Observation.read(value["observation"])
            status = maps.apply(observation, value["geometry"], value.get("watermark", 0))
            publish = observation.kind == "tof" or observation.gap
        result = dict(fence=value["fence"], status=status, number=maps.number,
                      ordinal=maps.ordinal,
                      sealed_count=maps.ordinal - int(maps.live is not None),
                      lost_sealed=maps.lost_sealed, watermark=maps.watermark,
                      historical=historical, projections=projections, losses=tuple(maps.losses),
                      history_job=value.get("history_job"),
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
        raw = encode(result, STATE_BYTES, 32768)
        return encode(dict(historical_result=zlib.compress(raw)), STATE_BYTES, 32768) if historical else raw


def decode_result(raw):
    value = decode(raw, STATE_BYTES, 32768)
    if set(value) == {'historical_result'}:
        inflater = zlib.decompressobj()
        expanded = inflater.decompress(value['historical_result'], STATE_BYTES + 1)
        if len(expanded) > STATE_BYTES or not inflater.eof or inflater.unused_data:
            raise ValueError('invalid historical result')
        value = decode(expanded, STATE_BYTES, 32768)
        if value.get('historical') is not True:
            raise ValueError('invalid historical result type')
    return value
