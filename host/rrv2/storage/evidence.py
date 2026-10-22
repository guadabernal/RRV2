"""Projection authority at the persisted raw evidence boundary."""
from dataclasses import replace

from rrv2.mapping.projection import HISTORICAL, name, validate_definition
from rrv2.mapping.submaps import geometry_read
from rrv2.mapping.values import Delivery, Observation, ObservationId, merge_projections, projection_evidence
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


def raw_evidence(value):
    original = Observation.read(value["observation"])
    validate_definition(original, value.get("projection_definition"))
    definitions = dict(value.get("projection_definitions", ()))
    if len(definitions) > 16:
        raise ValueError("projection definition inventory")
    definition = value.get("projection_definition")
    if definition is not None:
        previous = definitions.setdefault(name(definition), definition)
        if previous != definition:
            raise ValueError("conflicting projection definition")
    for expected, item in definitions.items():
        if name(item) != expected:
            raise ValueError("projection definition identity")
    projections = value.get("projections", (projection_evidence(original, value["geometry"]),))
    if type(projections) is not tuple or len(projections) > 16:
        raise ValueError("projection evidence inventory")
    retained = ()
    chosen = None
    for item in projections:
        if type(item) is not tuple or len(item) != 5:
            raise ValueError("projection evidence shape")
        candidate = replace(original, projection=item[0], pose=item[1], frame=item[2], gap=item[3])
        definition = definitions.get(candidate.projection)
        validate_definition(candidate, definition)
        geometry_read(item[4])
        if definition is not None and definition["algorithm"] == HISTORICAL:
            continue
        retained, _ = merge_projections(retained, item)
        if item == projection_evidence(original, value["geometry"]):
            chosen = (candidate, item[4], definition)
        elif chosen is None and candidate.pose is not None:
            chosen = (candidate, item[4], definition)
    definition = value.get("projection_definition")
    historical = definition is not None and definition["algorithm"] == HISTORICAL
    if not historical:
        chosen = (original, value["geometry"], definition)
    elif chosen is None:
        chosen = (replace(original, pose=None, frame=None, projection=None, gap=False), value["geometry"], None)
    observation, geometry, definition = chosen
    if not retained:
        retained = (projection_evidence(observation, geometry),)
    return dict(value, observation=observation.value(), geometry=geometry,
                projection_definition=definition, projections=retained,
                projection_definitions=tuple((key, item) for key, item in sorted(definitions.items())
                    if item["algorithm"] != HISTORICAL))
