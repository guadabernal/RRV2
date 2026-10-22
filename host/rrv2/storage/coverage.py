"""Writer-certified source cuts and their current parent owner."""
from dataclasses import asdict, dataclass

from rrv2.mapping.values import CloseResult

MAX_COUNTER = 2**63 - 1
SOURCE_KINDS = ("observation", "retention_gap", "coverage_loss")
HISTORY_REQUESTS = ("history_origin", "history_certify", "history_begin", "history_page", "history_checkpoint", "history_verify",
                    "history_install", "history_pin", "history_release", "history_cancel", "history_collect")

SHARED_REQUESTS = ("shared_revision", "shared_membership", "shared_budget", "shared_prepare",
                   "shared_pin", "shared_abandon", "shared_reconcile", "shared_barrier")
MARKER_EXCLUDED_REQUESTS = SHARED_REQUESTS + ("history_cancel", "history_release", "history_collect")


def counter(value):
    if type(value) is not int or not 0 <= value <= MAX_COUNTER:
        raise ValueError("invalid coverage counter")
    return value


def identity(value):
    if (type(value) is not str or len(value) != 32
            or any(char not in "0123456789abcdef" for char in value)):
        raise ValueError("invalid capture identity")
    return value


@dataclass(frozen=True, slots=True)
class Prefix:
    source: str
    storage: tuple[int, int]
    epoch: str
    through: int
    mutation: int
    cut: int
    revision: int

    def __post_init__(self):
        identity(self.source)
        identity(self.epoch)
        if (type(self.storage) is not tuple or len(self.storage) != 2
                or any(type(value) is not int or value < 0 for value in self.storage)):
            raise ValueError("invalid capture storage identity")
        for value in (self.through, self.mutation, self.cut, self.revision):
            counter(value)

    def value(self):
        return asdict(self)

    @classmethod
    def read(cls, value):
        if type(value) is not dict or set(value) != set(cls.__dataclass_fields__):
            raise ValueError("invalid source prefix")
        return cls(**value)


@dataclass(slots=True)
class Pending:
    callback: object
    source: bool
    kind: str
    effect: bytes = b""
    charge: int = 0


@dataclass(frozen=True, slots=True)
class CaptureClose(CloseResult):
    complete: bool = False


class Coverage:
    def __init__(self, changed):
        self.state = "cold"
        self.revision = 0
        self.head = None
        self.pending = {}
        self.marker = None
        self.changed = changed

    def quarantine(self, reason):
        if self.state in ("quarantined", "retired"):
            return
        self.state = "quarantined"
        if self.revision < MAX_COUNTER:
            self.revision += 1
        if self.head is not None:
            self.marker = dict(epoch=self.head.epoch, serial=self.revision, reason=reason)
        self.changed()

    def opened(self, value):
        prefix = Prefix.read(value["prefix"])
        if self.head is not None:
            raise ValueError("capture owner already opened")
        self.head = prefix
        if self.state == "cold" and value["healthy"] is True:
            self.state = "healthy"
        else:
            self.state = "cold"
            self.quarantine("unclean_open")

    def received(self, value):
        prefix = Prefix.read(value["prefix"])
        if self.head is None or (prefix.source, prefix.storage, prefix.epoch) != (
                self.head.source, self.head.storage, self.head.epoch):
            raise ValueError("wrong capture writer")
        if prefix.mutation < self.head.mutation or prefix.through < self.head.through:
            raise ValueError("regressing capture prefix")
        changed = prefix.mutation != self.head.mutation
        self.head = prefix
        if value["healthy"] is not True:
            self.quarantine("writer_uncertainty")
        elif changed:
            if self.revision == MAX_COUNTER:
                self.quarantine("counter_exhausted")
            else:
                self.revision += 1
                self.changed()

    def matches(self, prefix):
        return (type(prefix) is Prefix and self.state in ("healthy", "sealed")
                and self.head is not None and prefix.revision == self.revision
                and (prefix.source, prefix.storage, prefix.epoch, prefix.mutation) ==
                    (self.head.source, self.head.storage, self.head.epoch, self.head.mutation)
                and prefix.through <= self.head.through)

    def accepts(self, prefix):
        return self.matches(prefix) and not any(item.source for item in self.pending.values())
