"""Owner-local factory seam; numeric query/cache behavior belongs to T15c."""
from dataclasses import dataclass
from typing import Callable

from rrv2.protocol.map_query import MapQueryPort
from rrv2.protocol.types import Code, Error, LegacyIdentity, Result
from .state import MappingState


@dataclass(frozen=True, slots=True)
class MapInput:
    """Mapping-only borrowed state plus immutable connection/reset fence.

    No Session, socket or foreign domain state. A generation is an opaque local
    object, never a wire/reset epoch or evidence of configuration readiness.
    """
    identity: LegacyIdentity
    generation: object
    connected: bool
    state: MappingState


def create_query_service(lookup: Callable[[str], MapInput | None],
                         inventory: Callable[[], Result[tuple[str, ...]]]) -> MapQueryPort:
    # Bind once per FleetServer. Future owners use lookup at each operation, not
    # a retained old map; gate defaults do not even read the mapping input.
    def unsupported(*args):
        return Error(Code.UNSUPPORTED)
    return MapQueryPort(unsupported, unsupported, unsupported)
