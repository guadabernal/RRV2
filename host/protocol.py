"""Wire-format pack/unpack for the RRV2 firmware (marker_study wire protocol v1).

Mirrors PROTOCOL.md exactly — that file is authoritative. Any layout change
updates PROTOCOL.md, the firmware, and this module in the same commit.

Run ``python protocol.py`` to execute the self-test (COBS vectors + a full
pack -> encode -> decode -> unpack round trip).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

import numpy as np

PROTOCOL_VERSION = 1

FRAME_RANGING = 0x01
FRAME_LOG = 0x02
FRAME_ACK = 0x03

TAG_MAX = 32

# ---------------------------------------------------------------------------
# Ranging frame layout (PROTOCOL.md §3) — little-endian, no padding
# ---------------------------------------------------------------------------

# §3.1 header: frame_type, protocol_version, seq, esp_millis, silicon_temp,
# resolution, targets_per_zone, led_state, led_duty, led_transition,
# sharpener_pct, target_order, ranging_mode, integration_ms, ranging_freq_hz,
# tag_len  -> 22 bytes, then tag_len bytes of UTF-8 tag.
HEADER_STRUCT = struct.Struct("<BBIIbBBBBBBBBBBB")
assert HEADER_STRUCT.size == 22

# §3.2 zone record: ambient_per_spad u32, nb_spads_enabled u32, nb_target_detected u8
ZONE_DTYPE = np.dtype([("amb", "<u4"), ("spads", "<u4"), ("ntgt", "u1")])
assert ZONE_DTYPE.itemsize == 9

# §3.3 zone-target record (zone-major, target-minor: index = zone*T + target):
# signal_per_spad u32, range_sigma_mm u16, distance_mm i16, target_status u8, reflectance u8
TARGET_DTYPE = np.dtype(
    [("sig", "<u4"), ("sigma", "<u2"), ("dist", "<i2"), ("status", "u1"), ("refl", "u1")]
)
assert TARGET_DTYPE.itemsize == 10

# Sentinel: SparkFun wrapper does not expose silicon temperature (PROTOCOL.md §5)
SILICON_TEMP_UNAVAILABLE = -128

# target_status semantics (ST UM2884): 5 = valid, 9 = valid at 50% confidence.
# The experiment's plotting rule masks everything except 5.
STATUS_VALID = 5


class ProtocolError(Exception):
    """Raised when a payload does not match PROTOCOL.md."""


@dataclass
class RangingFrame:
    protocol_version: int
    seq: int
    esp_millis: int
    silicon_temp: int
    resolution: int          # 16 or 64 == zone count Z
    targets_per_zone: int    # T
    led_state: int
    led_duty: int
    led_transition: int
    sharpener: int
    target_order: int        # 0=closest 1=strongest
    ranging_mode: int        # 0=continuous 1=autonomous
    integration_ms: int
    ranging_freq: int
    tag: str
    # zone arrays, shape (Z,) — raw native zone order, no orientation applied
    amb: np.ndarray = field(repr=False)
    spads: np.ndarray = field(repr=False)
    ntgt: np.ndarray = field(repr=False)
    # zone-target arrays, shape (Z, T)
    sig: np.ndarray = field(repr=False)
    sigma: np.ndarray = field(repr=False)
    dist: np.ndarray = field(repr=False)
    status: np.ndarray = field(repr=False)
    refl: np.ndarray = field(repr=False)
    host_ts: float | None = field(default=None, repr=False)

    @property
    def grid_side(self) -> int:
        return 8 if self.resolution == 64 else 4


def unpack_ranging(payload: bytes) -> RangingFrame:
    """Decode a type-0x01 payload (COBS already removed, type byte included)."""
    if len(payload) < HEADER_STRUCT.size:
        raise ProtocolError(f"payload too short for header: {len(payload)} bytes")

    (frame_type, version, seq, esp_millis, silicon_temp, resolution,
     targets_per_zone, led_state, led_duty, led_transition, sharpener,
     target_order, ranging_mode, integration_ms, ranging_freq,
     tag_len) = HEADER_STRUCT.unpack_from(payload, 0)

    if frame_type != FRAME_RANGING:
        raise ProtocolError(f"not a ranging frame: type=0x{frame_type:02x}")
    if version != PROTOCOL_VERSION:
        raise ProtocolError(f"protocol version mismatch: got {version}, expected {PROTOCOL_VERSION}")
    if resolution not in (16, 64):
        raise ProtocolError(f"bad resolution {resolution}")
    if not 1 <= targets_per_zone <= 4:
        raise ProtocolError(f"bad targets_per_zone {targets_per_zone}")
    if tag_len > TAG_MAX:
        raise ProtocolError(f"bad tag_len {tag_len}")

    z, t = resolution, targets_per_zone
    off = HEADER_STRUCT.size
    expected = off + tag_len + z * ZONE_DTYPE.itemsize + z * t * TARGET_DTYPE.itemsize
    if len(payload) != expected:
        raise ProtocolError(f"payload length {len(payload)} != expected {expected} "
                            f"(Z={z} T={t} tag_len={tag_len})")

    tag = payload[off:off + tag_len].decode("utf-8", errors="replace")
    off += tag_len

    zones = np.frombuffer(payload, dtype=ZONE_DTYPE, count=z, offset=off)
    off += z * ZONE_DTYPE.itemsize
    targets = np.frombuffer(payload, dtype=TARGET_DTYPE, count=z * t, offset=off)

    return RangingFrame(
        protocol_version=version, seq=seq, esp_millis=esp_millis,
        silicon_temp=silicon_temp, resolution=resolution,
        targets_per_zone=targets_per_zone, led_state=led_state,
        led_duty=led_duty, led_transition=led_transition, sharpener=sharpener,
        target_order=target_order, ranging_mode=ranging_mode,
        integration_ms=integration_ms, ranging_freq=ranging_freq, tag=tag,
        amb=zones["amb"].copy(),
        spads=zones["spads"].copy(),
        ntgt=zones["ntgt"].copy(),
        sig=targets["sig"].reshape(z, t).copy(),
        sigma=targets["sigma"].reshape(z, t).copy(),
        dist=targets["dist"].reshape(z, t).copy(),
        status=targets["status"].reshape(z, t).copy(),
        refl=targets["refl"].reshape(z, t).copy(),
    )


def pack_ranging(f: RangingFrame) -> bytes:
    """Inverse of unpack_ranging — used by the self-test to prove the layout."""
    tag_bytes = f.tag.encode("utf-8")
    if len(tag_bytes) > TAG_MAX:
        raise ProtocolError(f"tag too long: {len(tag_bytes)} bytes")

    header = HEADER_STRUCT.pack(
        FRAME_RANGING, f.protocol_version, f.seq, f.esp_millis, f.silicon_temp,
        f.resolution, f.targets_per_zone, f.led_state, f.led_duty,
        f.led_transition, f.sharpener, f.target_order, f.ranging_mode,
        f.integration_ms, f.ranging_freq, len(tag_bytes))

    z, t = f.resolution, f.targets_per_zone
    zones = np.empty(z, dtype=ZONE_DTYPE)
    zones["amb"], zones["spads"], zones["ntgt"] = f.amb, f.spads, f.ntgt

    targets = np.empty(z * t, dtype=TARGET_DTYPE)
    targets["sig"] = f.sig.reshape(-1)
    targets["sigma"] = f.sigma.reshape(-1)
    targets["dist"] = f.dist.reshape(-1)
    targets["status"] = f.status.reshape(-1)
    targets["refl"] = f.refl.reshape(-1)

    return header + tag_bytes + zones.tobytes() + targets.tobytes()


def to_grid(arr, resolution: int = 64) -> np.ndarray:
    """Raw zone vector -> 2-D grid with row = zone // side (PROTOCOL.md §3.4).

    This is the RAW display convention, not scene orientation — the dihedral
    transform from configs/orientation.json is applied on top of this by the
    plotting/analysis tools.
    """
    side = 8 if resolution == 64 else 4
    a = np.asarray(arr)
    if a.ndim == 1:
        if a.size != resolution:
            raise ValueError(f"expected {resolution} zones, got {a.size}")
        return a.reshape(side, side)
    if a.shape[-1] == resolution:
        return a.reshape(a.shape[:-1] + (side, side))
    if a.shape[0] == resolution:
        # ST arrays are often zone-major, e.g. (zones, targets). Move zones
        # last so the result is (targets, side, side).
        moved = np.moveaxis(a, 0, -1)
        return moved.reshape(moved.shape[:-1] + (side, side))
    raise ValueError(f"no axis has the expected {resolution} zones: shape={a.shape}")


# ---------------------------------------------------------------------------
# COBS (PROTOCOL.md §1.1)
# ---------------------------------------------------------------------------

class CobsError(Exception):
    pass


def cobs_decode(block: bytes) -> bytes:
    """Decode one COBS block (delimiter already stripped, must contain no 0x00)."""
    out = bytearray()
    i = 0
    n = len(block)
    if n == 0:
        raise CobsError("empty block")
    while i < n:
        code = block[i]
        if code == 0:
            raise CobsError("zero byte inside block")
        seg_end = i + code
        if seg_end > n:
            raise CobsError("truncated block")
        out += block[i + 1:seg_end]
        i = seg_end
        if code != 0xFF and i < n:
            out.append(0)
    return bytes(out)


def cobs_encode(data: bytes) -> bytes:
    """Encode; output contains no 0x00 (delimiter is appended by the caller).

    Direct port of the Wikipedia COBS reference encoder — byte-identical to
    the firmware's cobsEncode(), including the short form (no redundant empty
    group) when the input ends exactly on a full 254-byte block.
    """
    n = len(data)
    out = bytearray(n + n // 254 + 2)  # +1 overhead bound, +1 scratch slack
    code_idx = 0
    write = 1
    code = 1
    for i, byte in enumerate(data):
        if byte:
            out[write] = byte
            write += 1
            code += 1
        if byte == 0 or code == 0xFF:
            out[code_idx] = code
            code = 1
            code_idx = write
            if byte == 0 or i + 1 < n:
                write += 1
    out[code_idx] = code  # may land at index `write` (excluded) after a final full block
    return bytes(out[:write])


# ---------------------------------------------------------------------------
# self-test
# ---------------------------------------------------------------------------

def _selftest() -> None:
    # Canonical COBS vectors (Wikipedia examples).
    vectors = [
        (b"", b"\x01"),
        (b"\x00", b"\x01\x01"),
        (b"\x00\x00", b"\x01\x01\x01"),
        (b"\x11\x22\x00\x33", b"\x03\x11\x22\x02\x33"),
        (b"\x11\x22\x33\x44", b"\x05\x11\x22\x33\x44"),
        (b"\x11\x00\x00\x00", b"\x02\x11\x01\x01\x01"),
        (bytes(range(1, 255)), b"\xff" + bytes(range(1, 255))),
        (bytes(range(0, 255)), b"\x01\xff" + bytes(range(1, 255))),
    ]
    for raw, enc in vectors:
        got_enc = cobs_encode(raw)
        assert got_enc == enc, f"encode({raw!r}) = {got_enc!r}, want {enc!r}"
        assert cobs_decode(enc) == raw, f"decode({enc!r}) != {raw!r}"

    # Round-trip on structured pseudo-random payloads (fixed seed).
    rng = np.random.default_rng(1234)
    for _ in range(50):
        raw = rng.integers(0, 256, size=int(rng.integers(1, 2000)), dtype=np.uint8).tobytes()
        assert cobs_decode(cobs_encode(raw)) == raw
        assert b"\x00" not in cobs_encode(raw)

    # Full ranging-frame round trip, both resolutions.
    for res in (64, 16):
        z, t = res, 2
        f = RangingFrame(
            protocol_version=PROTOCOL_VERSION, seq=123456, esp_millis=987654,
            silicon_temp=SILICON_TEMP_UNAVAILABLE, resolution=res,
            targets_per_zone=t, led_state=1, led_duty=200, led_transition=0,
            sharpener=5, target_order=1, ranging_mode=0, integration_ms=5,
            ranging_freq=15, tag="tape_S3",
            amb=rng.integers(0, 2**20, z).astype(np.uint32),
            spads=rng.integers(0, 16384, z).astype(np.uint32),
            ntgt=rng.integers(0, t + 1, z).astype(np.uint8),
            sig=rng.integers(0, 2**24, (z, t)).astype(np.uint32),  # tape can exceed uint16 — layout must carry it
            sigma=rng.integers(0, 500, (z, t)).astype(np.uint16),
            dist=rng.integers(-100, 4000, (z, t)).astype(np.int16),
            status=rng.integers(0, 14, (z, t)).astype(np.uint8),
            refl=rng.integers(0, 256, (z, t)).astype(np.uint8),
        )
        payload = pack_ranging(f)
        expected_len = 22 + len(f.tag) + z * 9 + z * t * 10
        assert len(payload) == expected_len, (len(payload), expected_len)

        wire = cobs_encode(payload) + b"\x00"
        assert wire[-1] == 0 and b"\x00" not in wire[:-1]
        g = unpack_ranging(cobs_decode(wire[:-1]))

        for name in ("protocol_version seq esp_millis silicon_temp resolution "
                     "targets_per_zone led_state led_duty led_transition sharpener "
                     "target_order ranging_mode integration_ms ranging_freq tag").split():
            assert getattr(f, name) == getattr(g, name), name
        for name in "amb spads ntgt sig sigma dist status refl".split():
            assert np.array_equal(getattr(f, name), getattr(g, name)), name

    # Size math from PROTOCOL.md §3.5.
    assert 22 + 0 + 64 * 9 + 64 * 2 * 10 == 1878
    print("protocol.py self-test: OK "
          "(COBS vectors, 50 fuzz round-trips, 8x8+4x4 frame round-trips)")


if __name__ == "__main__":
    _selftest()
