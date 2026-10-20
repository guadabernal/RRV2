"""Bounded local value encoding. This is not a robot wire protocol."""
import math
import struct


def encode(value, limit=65536, nodes=4096):
    out = bytearray()
    remaining = nodes

    def put(raw):
        if len(raw) > limit - len(out):
            raise ValueError("value exceeds byte limit")
        out.extend(raw)

    def visit(item, depth):
        nonlocal remaining
        remaining -= 1
        if remaining < 0 or depth > 16:
            raise ValueError("value exceeds shape limit")
        kind = type(item)
        if item is None:
            put(b"n")
        elif kind is bool:
            put(b"t" if item else b"f")
        elif kind is int:
            if not -(2**63) <= item < 2**64:
                raise ValueError("integer outside 64 bits")
            put(b"i" + struct.pack(">q", item) if item < 0 else b"u" + struct.pack(">Q", item))
        elif kind is float:
            if not math.isfinite(item):
                raise ValueError("nonfinite number")
            put(b"d" + struct.pack(">d", item))
        elif kind in (bytes, str):
            if len(item) > limit - len(out):
                raise ValueError("value exceeds byte limit")
            raw = item.encode("utf8") if kind is str else item
            put((b"s" if kind is str else b"b") + struct.pack(">I", len(raw)))
            put(raw)
        elif kind in (list, tuple, dict):
            if len(item) > remaining:
                raise ValueError("value exceeds node limit")
            put((b"m" if kind is dict else b"a") + struct.pack(">I", len(item)))
            if kind is dict:
                if any(type(k) is not str for k in item):
                    raise ValueError("nonstring key")
                for key in sorted(item):
                    visit(key, depth + 1)
                    visit(item[key], depth + 1)
            else:
                for child in item:
                    visit(child, depth + 1)
        else:
            raise ValueError("unsupported local value")
    visit(value, 0)
    return bytes(out)


def decode(raw, limit=65536, nodes=4096):
    if type(raw) is not bytes or len(raw) > limit:
        raise ValueError("invalid encoded value")
    offset, remaining = 0, nodes

    def take(size):
        nonlocal offset
        if size > len(raw) - offset:
            raise ValueError("truncated value")
        value = raw[offset:offset + size]
        offset += size
        return value

    def visit(depth):
        nonlocal remaining
        remaining -= 1
        if remaining < 0 or depth > 16:
            raise ValueError("value exceeds shape limit")
        tag = take(1)
        if tag in (b"n", b"t", b"f"):
            return {b"n": None, b"t": True, b"f": False}[tag]
        if tag in (b"i", b"u", b"d"):
            value = struct.unpack({b"i": ">q", b"u": ">Q", b"d": ">d"}[tag], take(8))[0]
            if tag == b"d" and not math.isfinite(value):
                raise ValueError("nonfinite number")
            return value
        size = struct.unpack(">I", take(4))[0]
        if tag in (b"b", b"s"):
            value = take(size)
            return value.decode("utf8") if tag == b"s" else value
        if tag not in (b"a", b"m") or size > remaining:
            raise ValueError("invalid collection")
        if tag == b"a":
            return tuple(visit(depth + 1) for _ in range(size))
        result = {}
        for _ in range(size):
            key = visit(depth + 1)
            if type(key) is not str or key in result:
                raise ValueError("invalid key")
            result[key] = visit(depth + 1)
        return result
    value = visit(0)
    if offset != len(raw):
        raise ValueError("trailing bytes")
    return value
