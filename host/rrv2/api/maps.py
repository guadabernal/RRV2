"""Lossless map-only API values and bounded complete response envelopes."""
from dataclasses import asdict

from rrv2.protocol.map_query import Cost, CostQuery, Occupancy, Query, Readiness, Tile, TileRequest, robot_key
from rrv2.protocol.types import Code, Error, Ok, uint
from .framing import encode


def decimal(value):
    if type(value) is not str or not value.isascii() or not value.isdecimal() or len(value) > 20:
        raise ValueError("invalid decimal identity")
    number = int(value)
    uint(number, 64)
    if str(number) != value:
        raise ValueError("noncanonical decimal identity")
    return number


def query_value(query):
    value = asdict(query)
    if type(query) is CostQuery:
        value["query"]["revision"] = str(query.query.revision)
    else:
        value["revision"] = str(query.revision)
    return value


def request_read(kind, value):
    if type(value) is not dict:
        raise ValueError("invalid map request")
    value = dict(value)
    if kind == "cost":
        value["query"] = request_read("occupancy", value["query"])
        return CostQuery(**value)
    value["revision"] = decimal(value["revision"])
    return (TileRequest if kind == "tile" else Query)(**value)


def result_value(value):
    result = asdict(value)
    if type(value) is Readiness:
        result["revision"] = str(value.revision)
    elif type(value) is Occupancy:
        result["query"] = query_value(value.query)
        result["transform_revision"] = str(value.transform_revision)
    elif type(value) is Cost:
        result["request"] = query_value(value.request)
        result["transform_revision"] = str(value.transform_revision)
    elif type(value) is Tile:
        result["request"] = query_value(value.request)
    else:
        raise ValueError("invalid map result")
    encode(dict(id=2**64 - 1, ok=True, value=result, code=None))
    return result


def dispatch(port, operation, args):
    if port is None:
        return Error(Code.UNSUPPORTED)
    kind = "readiness" if operation == "map_readiness" else operation
    expected = {"robot"} if kind == "readiness" else {"robot", "request"}
    if set(args) != expected:
        return Error(Code.INVALID)
    robot_key(args["robot"])
    result = (port.readiness(args["robot"]) if kind == "readiness" else
              getattr(port, kind)(args["robot"], request_read(kind, args["request"])))
    if type(result) is Error:
        return result
    try:
        result.value.__post_init__()
        return Ok(result_value(result.value))
    except ValueError:
        return Error(Code.FULL)


def response_read(kind, value):
    value = dict(value)
    if kind == "map_readiness":
        value["revision"] = decimal(value["revision"])
        if value["reason"] is not None:
            value["reason"] = Code(value["reason"])
        return Readiness(**value)
    if kind == "tile":
        value["request"] = request_read(kind, value["request"])
        value["bytes"] = bytes.fromhex(value["bytes"])
        return Tile(**value)
    value["transform_revision"] = decimal(value["transform_revision"])
    value["cells"] = bytes.fromhex(value["cells"])
    field = "query" if kind == "occupancy" else "request"
    value[field] = request_read(kind, value[field])
    return (Occupancy if kind == "occupancy" else Cost)(**value)
