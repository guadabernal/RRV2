"""Public reset outcomes retain the exact native operation identity."""
from dataclasses import dataclass
from typing import Callable

from rrv2.protocol.types import Code, Revision, require, uint
from rrv2.runtime.timing import Source


@dataclass(frozen=True, slots=True)
class ResetResult:
    status: str
    operation_id: str
    source: Source
    revision: Revision
    reason: Code | None = None
    native_epoch: int | None = None
    host_odom_epoch: int | None = None

    def __post_init__(self):
        require(self.status in ('pending', 'complete', 'failed', 'ambiguous'))
        require(type(self.operation_id) is str and len(self.operation_id) == 32)
        require(len(bytes.fromhex(self.operation_id)) == 16)
        require(type(self.source) is Source and type(self.revision) is Revision)
        require(self.reason is None or type(self.reason) is Code)
        if self.status == 'complete':
            require(self.reason is None)
            uint(self.native_epoch, 64); uint(self.host_odom_epoch, 64)
            require(self.native_epoch > 0 and self.host_odom_epoch > 0)
        else:
            require(self.native_epoch is None and self.host_odom_epoch is None)


@dataclass(frozen=True, slots=True)
class ResetPorts:
    begin: Callable
    status: Callable
