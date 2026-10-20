"""Retained delivery and conflict aggregates for one capture source."""
from rrv2.mapping.values import Delivery, ObservationId
from .codec import decode, encode


def validate(value):
    source, key, digest = value["source"], value["key"], value["digest"]
    count, conflicts = value["count"], value["conflicts"]
    first, last, conflict_digest = value["first"], value["last"], value["conflict_digest"]
    if (type(source) is not str or len(source) != 32
            or type(key) is not bytes or len(key) > 1024
            or type(digest) is not bytes or len(digest) != 32
            or any(type(n) is not int or not 0 <= n < 2**63 for n in (count, conflicts))
            or not count and not conflicts):
        raise ValueError("invalid source evidence")
    ObservationId(**decode(key))
    if count:
        Delivery(**first)
        Delivery(**last)
        if count == 1 and first != last:
            raise ValueError("invalid single delivery evidence")
    elif first is not None or last is not None:
        raise ValueError("invalid absent delivery evidence")
    if ((conflicts == 0 and conflict_digest is not None)
            or conflicts and (type(conflict_digest) is not bytes or len(conflict_digest) != 32)):
        raise ValueError("invalid conflict evidence")
    return source, key, digest, count, encode(first), encode(last), conflicts, conflict_digest
