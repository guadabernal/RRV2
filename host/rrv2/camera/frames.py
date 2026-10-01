"""Immutable bounded JPEG values; no sockets, clocks, or device-state inference."""
from dataclasses import dataclass

from rrv2.protocol.types import Identity, LegacyIdentity, uint

MAX_JPEG_BYTES = 262144
MAX_WIDTH, MAX_HEIGHT = 640, 480
U64_MAX = (1 << 64) - 1


def dimensions(content: bytes) -> tuple[int, int]:
    """Check complete baseline JPEG framing, not entropy decoding/image quality."""
    if type(content) is not bytes or not 4 <= len(content) <= MAX_JPEG_BYTES or content[:2] != b'\xff\xd8':
        raise ValueError('invalid JPEG framing')
    pos, size, shape, scanned = 2, len(content), None, False
    while pos < size:
        if content[pos] != 255:
            raise ValueError('invalid JPEG marker')
        while pos < size and content[pos] == 255:
            pos += 1
        if pos == size:
            break
        marker, pos = content[pos], pos + 1
        if marker == 0xD9:
            if shape is not None and scanned and pos == size:
                return shape
            break
        if marker not in (0xC0, 0xC4, 0xDB, 0xDD, 0xDA, 0xFE, *range(0xE0, 0xF0)) or pos + 2 > size:
            break
        length = int.from_bytes(content[pos:pos + 2], 'big')
        end = pos + length
        if length < 2 or end > size:
            break
        if marker == 0xC0:
            if shape is not None or length < 11:
                break
            height = int.from_bytes(content[pos + 3:pos + 5], 'big')
            width = int.from_bytes(content[pos + 5:pos + 7], 'big')
            components = content[pos + 7]
            if (content[pos + 2] != 8 or not 1 <= components <= 4 or length != 8 + 3 * components
                    or not 1 <= width <= MAX_WIDTH or not 1 <= height <= MAX_HEIGHT):
                break
            shape = (width, height)
        if marker == 0xDA:
            if shape is None or scanned or length < 8 or length != 6 + 2 * content[pos + 2]:
                break
            scanned, pos = True, end
            start = pos
            # Bounded byte scan: stuffed FF00 and restart markers belong to entropy.
            while pos < size:
                if content[pos] != 255:
                    pos += 1
                    continue
                next_pos = pos + 1
                while next_pos < size and content[next_pos] == 255:
                    next_pos += 1
                if next_pos < size and (content[next_pos] == 0 or 0xD0 <= content[next_pos] <= 0xD7):
                    pos = next_pos + 1
                    continue
                break
            if pos == start:
                break
            continue
        pos = end
    raise ValueError('incomplete or unsupported JPEG')


@dataclass(frozen=True, slots=True)
class Jpeg:
    identity: Identity | LegacyIdentity
    frame_id: int
    received_ns: int
    width: int
    height: int
    content: bytes

    def __post_init__(self):
        if type(self.identity) not in (Identity, LegacyIdentity):
            raise ValueError('invalid camera identity')
        for value in (self.frame_id, self.received_ns):
            uint(value, 64)
        if not self.frame_id or type(self.width) is not int or type(self.height) is not int:
            raise ValueError('invalid frame metadata')
        if dimensions(self.content) != (self.width, self.height):
            raise ValueError('JPEG dimensions disagree')
