"""Detached endpoint grant provenance; never a fleet wire record."""
from dataclasses import dataclass

from rrv2.protocol.types import Grant, Identity, Revision, uint


@dataclass(frozen=True, slots=True)
class ClientGrant:
    handle: int
    grant: Grant

    def __post_init__(self):
        uint(self.handle, 64)
        if not self.handle or type(self.grant) is not Grant:
            raise ValueError('invalid client grant')

    @property
    def identity(self):return self.grant.identity
    @property
    def epoch(self):return self.grant.epoch
    @property
    def owner_id(self):return self.grant.owner_id
    @property
    def expires_us(self):return self.grant.expires_us
    @property
    def revision(self):return self.grant.revision


def decode(value):
    if type(value) is not dict or set(value) != {'handle', 'grant'}:
        raise ValueError('invalid client grant')
    g = value['grant']
    if type(g) is not dict or set(g) != {'identity', 'owner_id', 'epoch', 'expires_us', 'revision'}:
        raise ValueError('invalid grant evidence')
    r = g['revision']
    if type(r) is not dict or set(r) != {'config_epoch', 'calibration_revision', 'active_hash'}:
        raise ValueError('invalid revision')
    return ClientGrant(value['handle'], Grant(Identity(**g['identity']), g['owner_id'],
                       g['epoch'], g['expires_us'], Revision(r['config_epoch'],
                       r['calibration_revision'], bytes.fromhex(r['active_hash']))))
