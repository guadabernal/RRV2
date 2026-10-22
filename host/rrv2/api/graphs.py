from collections.abc import Mapping

from rrv2.protocol.types import Code, Error, uint
from .framing import MAX_REQUEST


def selection_read(expected):
    if not isinstance(expected, Mapping) or set(expected) != {
            'workspace', 'selection', 'published_revision', 'source', 'generation'}:
        raise ValueError('invalid graph selection')
    from rrv2.protocol.types import identifier
    identifier(expected['workspace'])
    for name in ('published_revision', 'generation'):
        uint(expected[name], 64)
    for name in ('selection', 'source'):
        digest = expected[name]
        if type(digest) is not str or len(digest) != 64 or bytes.fromhex(digest).hex() != digest:
            raise ValueError('invalid graph digest')
    return dict(expected)


def dispatch(provider, args):
    if provider is None:
        return Error(Code.UNSUPPORTED)
    if set(args) != {'expected', 'plan'}:
        return Error(Code.INVALID)
    expected = selection_read(args['expected'])
    raw = args['plan']
    if type(raw) is not str or not 0 < len(raw) <= MAX_REQUEST:
        return Error(Code.INVALID)
    from rrv2.mapping.shared_values import read_plan
    snapshot, pairs, prefix = read_plan(bytes.fromhex(raw))
    if prefix:
        return Error(Code.INVALID)
    return provider(expected, snapshot, pairs)
