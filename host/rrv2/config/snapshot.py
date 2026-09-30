"""Immutable validated input values; resolution/activation belongs to later cards."""
from dataclasses import dataclass
import hashlib

from rrv2.protocol.types import ReadOnlyJSON, Revision, freeze_json, thaw_json, uint


@dataclass(frozen=True)
class ConfigSnapshot:
    robot_id: int
    revision: Revision
    canonical: bytes
    resolved: ReadOnlyJSON
    readiness: str

    def __post_init__(self):
        from .schema import canonical_bytes, validate_document
        uint(self.robot_id, 64)
        if not self.robot_id or type(self.revision) is not Revision:
            raise ValueError("invalid snapshot identity/revision")
        if self.readiness not in ('unconfigured', 'validated', 'staged', 'active', 'mismatch', 'failed'):
            raise ValueError("invalid configuration readiness")
        frozen = freeze_json(self.resolved)
        document = thaw_json(frozen)
        validate_document(document, 'resolved')
        if (type(self.canonical) is not bytes or self.canonical != canonical_bytes(document)
                or self.revision.active_hash != hashlib.sha256(self.canonical).digest()
                or self.robot_id != int(document['identity']['robot_key'], 16)
                or self.revision.calibration_revision != document['calibration']['revision']):
            raise ValueError("snapshot document/revision mismatch")
        if self.readiness == 'active' and not self.revision.config_epoch:
            raise ValueError("active snapshot requires activation epoch")
        object.__setattr__(self, 'resolved', frozen)


def check_snapshot(snapshot, robot_id=None):
    if snapshot is not None and (type(snapshot) is not ConfigSnapshot
                                or robot_id is not None and snapshot.robot_id != robot_id):
        raise ValueError("invalid configuration snapshot")
