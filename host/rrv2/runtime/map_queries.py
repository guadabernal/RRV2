"""Instance-bound, synchronous query admission and generation fences."""
import inspect

from rrv2.mapping import query as owner
from rrv2.protocol.map_query import MapQueryPort, Readiness, Query, Occupancy, TileRequest, Tile, robot_key
from rrv2.protocol.types import Code, Error, Ok, require


def bind_queries(lookup, inventory, closed):
    """Construct the owner factory once; keep all mutable inputs inside mapping."""
    service = owner.create_query_service(lookup, inventory)
    require(type(service) is MapQueryPort)
    service.__post_init__()
    active = False

    def call(method, key, request=None):
        nonlocal active
        request_type, response_type = {'readiness': (type(None), Readiness),
            'occupancy': (Query, Occupancy), 'tile': (TileRequest, Tile)}[method]
        try:
            robot_key(key)
            require(type(request) is request_type)
            if request is not None:
                request.__post_init__()
        except (ValueError, TypeError, AttributeError):
            return Error(Code.INVALID)
        if closed():
            return Error(Code.CLOSED)
        if active:
            return Error(Code.BUSY)
        before = lookup(key)
        if before is None:
            return Error(Code.NOT_READY)
        previous_map = before.state.map
        previous_config = before.state.config_snapshot
        active = True
        try:
            fn = getattr(service, method)
            result = fn(key) if request is None else fn(key, request)
            if inspect.isawaitable(result):
                if inspect.iscoroutine(result):
                    result.close()
                return Error(Code.FAILED)
            if closed():
                return Error(Code.CLOSED)
            after = lookup(key)
            if (after is None or before.identity != after.identity or before.connected != after.connected or
                    before.generation is not after.generation or before.state is not after.state or
                    previous_map is not after.state.map or previous_config is not after.state.config_snapshot):
                return Error(Code.STALE)
            if type(result) is Error:
                result.__post_init__()
                return Error(result.code)  # never publish owner exception/detail text
            require(type(result) is Ok and type(result.value) is response_type)
            result.value.__post_init__()  # recheck malicious/malformed frozen-value bypasses
            if method == 'occupancy':
                require(result.value.query == request)
            elif method == 'tile':
                require(result.value.request == request)
            if previous_map is None and (method != 'readiness' or result.value.ready):
                return Error(Code.NOT_READY)
            return result
        except Exception:
            return Error(Code.FAILED)
        finally:
            active = False

    return MapQueryPort(lambda key: call('readiness', key),
                        lambda key, request: call('occupancy', key, request),
                        lambda key, request: call('tile', key, request))
