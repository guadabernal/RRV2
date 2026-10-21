"""Projection authority at the persisted raw evidence boundary."""
from dataclasses import replace

from rrv2.mapping.projection import HISTORICAL, name, validate_definition
from rrv2.mapping.submaps import geometry_read
from rrv2.mapping.values import Observation, merge_projections, projection_evidence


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
