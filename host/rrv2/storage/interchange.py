"""Versioned offline capture interchange and bounded legacy JSONL import."""
from .ownership import writing
import hashlib
import json
from pathlib import Path
import sqlite3
import uuid

from rrv2.mapping.values import Delivery, Observation, ObservationId, STATE_BYTES
from .codec import encode, decode

FORMAT = "rrv2-capture-2"
LEGACY_FORMAT = "rrv2-capture-1"
ROW_BYTES = 2 * STATE_BYTES + 1024


class ImportFailure(ValueError):
    def __init__(self, source, line, committed, inserted, status):
        self.source, self.line = source, line
        self.committed, self.inserted, self.status = committed, inserted, status
        super().__init__(f"import {source} failed at line {line}: {status}; "
                         f"{committed} rows committed, {inserted} inserted")


def export_jsonl(history, destination, *, source=None):
    if history.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='historical_bundles'").fetchone():
        if history.db.execute("SELECT 1 FROM historical_bundles LIMIT 1").fetchone():
            from .portable import export_jsonl as export_portable
            return export_portable(history, destination, source)
    if source is not None:
        raise ValueError("source selection requires portable historical bundles")
    def line(value):
        return (json.dumps(value, allow_nan=False, separators=(",", ":")) + "\n").encode()
    digest = hashlib.sha256()
    with Path(destination).open("xb") as output:
        source = history.db.execute("SELECT source FROM capture_identity").fetchone()[0]
        header = line(dict(format=FORMAT, source=source,
                           watermark=str(history.watermark)))
        output.write(header)
        digest.update(header)
        count = 0
        for ordinal, value in history.events():
            raw = encode(value, STATE_BYTES, 32768)
            row = line(dict(ordinal=str(ordinal), value_hex=raw.hex()))
            output.write(row)
            digest.update(row)
            count += 1
            if value["kind"] == "observation":
                observation = Observation.read(value["observation"])
                evidence = history.db.execute(
                    "SELECT source,count,first,last,conflicts,conflict_digest "
                    "FROM source_evidence WHERE key=? ORDER BY source", (observation.id.key,))
                for origin, deliveries, first, last, conflicts, conflict_digest in evidence:
                    raw = encode(dict(source=origin, key=observation.id.key, digest=observation.content_hash,
                                      count=deliveries, first=decode(first), last=decode(last),
                                      conflicts=conflicts, conflict_digest=conflict_digest))
                    row = line(dict(evidence_hex=raw.hex()))
                    output.write(row)
                    digest.update(row)
                    count += 1
        output.write(line(dict(end=FORMAT, count=count, sha256=digest.hexdigest(),
                               completeness=history.completeness,
                               loss_count=history.loss_count, losses=history.losses)))


def _legacy(value, source, ordinal):
    robot = value.get("robot_id", 0)
    robot = int(robot, 16) if type(robot) is str else robot
    kind = {2: "state", 3: "tof", 7: "imu"}.get(value.get("kind"))
    if value.get("event") == "rx" and kind is not None:
        if type(value.get("data")) is not dict:
            raise ValueError("invalid legacy observation payload")
        sensor = value["data"].get("sensor", 0)
        stream_name = f"tof:{sensor}" if kind == "tof" else kind
        pose = value.get("pose")
        pose = None if pose is None else (pose["x_m"], pose["y_m"], pose["heading_rad"])
        observation = Observation(ObservationId(robot, None, stream_name, ordinal, source),
            None, None, f"legacy-import/{source}", None, value.get("uptime_ms", 0),
            None, pose, encode(value["data"]), kind)
        return dict(kind="observation", observation=observation.value(),
                    delivery=dict(session=value.get("session_id", 0), generation=0,
                                  arrival_ns=0, historical=True), geometry=())
    return dict(kind="event", record=value, import_key=encode((source, ordinal)))


def _status(value):
    if (type(value) is not dict or value.get("state") not in ("open", "complete", "incomplete")
            or any(type(value.get(key)) is not int or not 0 <= value[key] < 2**63
                   for key in ("admission_loss", "writer_loss"))):
        raise ValueError("invalid capture status")
    return value


@writing
def import_jsonl(store, path, *, source=None):
    try:
        with Path(path).open("rb") as stream:
            first = stream.readline(65537)
    except OSError:
        first = b""
    if len(first) <= 65536:
        try:
            candidate = json.loads(first)
        except (ValueError, RecursionError):
            candidate = None
        if type(candidate) is dict and candidate.get("format") == "rrv2-capture-3":
            from .portable import import_jsonl as import_portable
            return import_portable(store, path, source=source)
    chosen = source
    source = source or uuid.uuid4().hex
    if type(source) is not str or len(source) != 32:
        raise ValueError("invalid import source")
    line_number = committed = inserted = count = previous = 0
    header = footer = pending_key = None
    delivery_seen = False
    previous_origin = ""
    digest = hashlib.sha256()
    prior = store.db.execute(
        "SELECT state,admission_loss,writer_loss FROM capture_status WHERE id=1").fetchone()
    occupied = bool(store.db.execute("SELECT 1 FROM events LIMIT 1").fetchone())

    def commit(value, **kwargs):
        nonlocal committed, inserted
        result = store.commit(value, **kwargs)
        if result["status"] != "ok":
            raise ImportFailure(source, line_number, committed, inserted, result["status"])
        if value["kind"] != "status":
            committed += 1
            inserted += int(result["inserted"])
        return result

    try:
        store.db.execute("UPDATE capture_status SET state='open' WHERE id=1")
        store.db.commit()
        with Path(path).open("rb") as stream:
            while True:
                raw = stream.readline((ROW_BYTES if header else 65536) + 1)
                if not raw:
                    break
                line_number += 1
                if len(raw) > (ROW_BYTES if header else 65536):
                    raise ValueError("oversize JSONL row")
                row = json.loads(raw)
                if type(row) is not dict:
                    raise ValueError("invalid JSONL row")
                if line_number == 1 and "format" in row and "event" not in row:
                    if (row["format"] not in (FORMAT, LEGACY_FORMAT)
                            or type(row.get("source")) is not str or len(row["source"]) != 32):
                        raise ValueError("invalid interchange header")
                    header = row
                    if chosen is not None and row["format"] == FORMAT and chosen != row["source"]:
                        raise ValueError("capture source cannot be reassigned")
                    source = chosen or row["source"]
                    watermark = int(row["watermark"])
                    if not 0 <= watermark < 2**63:
                        raise ValueError("invalid source watermark")
                    digest.update(raw)
                    continue
                if header is None:
                    if ("value_hex" in row or "evidence_hex" in row or "end" in row
                            or "watermark" in row and "source" in row):
                        raise ValueError("missing interchange header")
                    commit(_legacy(row, source, line_number),
                           receipt=(source, encode(("event", line_number)), hashlib.sha256(raw).digest()),
                           delivery_source=source)
                    continue
                if footer is not None:
                    raise ValueError("data after interchange footer")
                if "end" in row:
                    if pending_key is not None and not delivery_seen:
                        raise ValueError("missing delivery evidence")
                    if (row["end"] != header["format"] or row.get("count") != count
                            or row.get("sha256") != digest.hexdigest()):
                        raise ValueError("invalid interchange footer")
                    _status(row.get("completeness"))
                    if (type(row.get("loss_count")) is not int or not 0 <= row["loss_count"] < 2**63
                            or type(row.get("losses")) is not list or len(row["losses"]) > 128):
                        raise ValueError("invalid interchange loss")
                    footer = row
                    continue
                if "evidence_hex" in row:
                    if header["format"] != FORMAT:
                        raise ValueError("unsupported source evidence")
                    from .evidence import validate
                    evidence = decode(bytes.fromhex(row["evidence_hex"]))
                    origin, key, _, deliveries, *_ = validate(evidence)
                    if key != pending_key or origin <= previous_origin:
                        raise ValueError("invalid evidence order")
                    store.import_evidence(evidence)
                    delivery_seen |= deliveries > 0
                    previous_origin = origin
                    committed += 1
                    count += 1
                    digest.update(raw)
                    continue
                if pending_key is not None and not delivery_seen:
                    raise ValueError("missing delivery evidence")
                pending_key = None
                delivery_seen = False
                previous_origin = ""
                ordinal = int(row["ordinal"])
                if not previous < ordinal <= watermark:
                    raise ValueError("invalid source ordinal")
                encoded = bytes.fromhex(row["value_hex"])
                value = decode(encoded, STATE_BYTES, 32768)
                kind = value["kind"]
                if kind == "observation":
                    observation = Observation.read(value["observation"])
                    Delivery(**value["delivery"])
                    if header["format"] == FORMAT:
                        pending_key = observation.id.key
                elif kind == "checkpoint":
                    if hashlib.sha256(value["state"]).digest() != value["checksum"]:
                        raise ValueError("checkpoint checksum")
                    value = dict(value, kind="source_checkpoint", source=source, source_ordinal=ordinal)
                elif kind not in ("event", "source_checkpoint", "source_status", "retention_gap"):
                    raise ValueError("unsupported interchange record")
                if kind != "observation":
                    value["import_key"] = encode((source, ordinal))
                commit(value, receipt=(source, encode(("event", ordinal)), hashlib.sha256(encoded).digest()),
                       delivery_source=source if header["format"] == LEGACY_FORMAT else None)
                count += 1
                previous = ordinal
                digest.update(raw)
        if header is not None and footer is None:
            raise ValueError("missing interchange footer")
        status = dict(state="complete", admission_loss=0, writer_loss=0) if footer is None else footer["completeness"]
        lost = max(prior[1], status["admission_loss"])
        failed = max(prior[2], status["writer_loss"], int(status["state"] != "complete"),
                     int(occupied and prior[0] != "complete"), 0 if footer is None else footer["loss_count"])
        if footer is not None:
            commit(dict(kind="source_status", source=source, watermark=watermark,
                        completeness=status, loss_count=footer["loss_count"], losses=footer["losses"],
                        import_key=encode((source, "status", hashlib.sha256(encode(footer)).digest()))))
        commit(dict(kind="status", admission_loss=lost, writer_loss=failed))
        return source
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError,
            OSError, sqlite3.Error, RecursionError) as exc:
        failure = exc if isinstance(exc, ImportFailure) else ImportFailure(
            source, line_number, committed, inserted, str(exc))
        try:
            result = store.commit(dict(kind="status", admission_loss=prior[1],
                                       writer_loss=max(1, prior[2])))
            if result["status"] != "ok":
                failure.add_note(f"incomplete status rejected: {result['status']}")
        except (OSError, sqlite3.Error, ValueError, OverflowError) as status_error:
            failure.add_note(f"incomplete status unavailable: {status_error}")
        if failure is exc:
            raise
        raise failure from exc
