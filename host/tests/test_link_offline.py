#!/usr/bin/env python3
"""Offline exercise of link.py: COBS stream resync, dispatch, banner, ACK, frames.

A mock transport replaces the serial port (via Link(transport=...)); everything
else is the real code path. Runnable standalone or under pytest. No hardware.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))       # serial_stub
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # link/protocol

import numpy as np

from serial_stub import ensure_serial
ensure_serial()

import link as linkmod
import protocol

BANNER_LINES = [
    "protocol_version=1", "fw_build=test", "nb_target_per_zone=2",
    "motion_indicator=disabled", "resolution=64", "ranging_freq_hz=15",
    "ranging_mode=continuous", "sharpener_pct=5", "target_order=strongest",
    "integration_ms=5", "led_gpio=13", "led_state=0", "led_duty=255",
    "led_blink=0",
    "i2c_sda=8", "i2c_scl=9", "i2c_hz=1000000", "wire_max_packet=128",
    "serial_short_writes=0", "silicon_temp=unavailable_sentinel_-128",
    "cmd_seq=0", "sensor_online=1", "streaming=1",
]


def frame_bytes(payload: bytes) -> bytes:
    return protocol.cobs_encode(payload) + b"\x00"


def log_frame(text: str) -> bytes:
    return frame_bytes(bytes([protocol.FRAME_LOG]) + text.encode())


def ack_frame(text: str) -> bytes:
    return frame_bytes(bytes([protocol.FRAME_ACK]) + text.encode())


def ranging_frame(seq: int) -> bytes:
    rng = np.random.default_rng(seq)
    z, t = 64, 2
    f = protocol.RangingFrame(
        protocol_version=1, seq=seq, esp_millis=1000 + seq, silicon_temp=-128,
        resolution=z, targets_per_zone=t, led_state=0, led_duty=0,
        led_transition=0, sharpener=5, target_order=1, ranging_mode=0,
        integration_ms=5, ranging_freq=15, tag="",
        amb=rng.integers(0, 999, z).astype(np.uint32),
        spads=rng.integers(0, 16384, z).astype(np.uint32),
        ntgt=rng.integers(0, 3, z).astype(np.uint8),
        sig=rng.integers(0, 2**20, (z, t)).astype(np.uint32),
        sigma=rng.integers(0, 500, (z, t)).astype(np.uint16),
        dist=rng.integers(0, 4000, (z, t)).astype(np.int16),
        status=rng.integers(0, 14, (z, t)).astype(np.uint8),
        refl=rng.integers(0, 256, (z, t)).astype(np.uint8),
    )
    return frame_bytes(protocol.pack_ranging(f))


class MockSerial:
    port = "mock://vl53l5cx"

    def __init__(self, stream: bytes, chunk: int = 173):
        # odd chunk size on purpose: frames arrive split at awkward boundaries
        self.stream = stream
        self.pos = 0
        self.chunk = chunk
        self.written = b""

    def read(self, n):
        c = self.stream[self.pos:self.pos + min(n, self.chunk)]
        self.pos += len(c)
        return c

    def write(self, b):
        self.written += b

    def reset_input_buffer(self):
        pass  # the fresh-capture flush is a no-op against a canned stream

    def close(self):
        pass


def _build_stream() -> bytes:
    banner = [log_frame("MARKER_STUDY_BANNER")] \
        + [log_frame(kv) for kv in BANNER_LINES] + [log_frame("READY")]
    return (
        b"\x13\x37GARBAGE-NO-DELIM-YET"    # junk before the first delimiter
        + b"\x00"                          # -> undecodable block, dropped
        + b"\x00\x00"                      # empty blocks, skipped
        + ranging_frame(7)[100:]           # TAIL of a frame: connected mid-stream
        + b"".join(banner)
        + ranging_frame(1)
        + ack_frame("ACK PONG")
        + ranging_frame(2)
        + ranging_frame(3)
    )


def test_link_pipeline():
    lk = linkmod.Link(transport=MockSerial(_build_stream()), print_logs=False)

    banner = lk.wait_banner(timeout=5)
    assert banner["nb_target_per_zone"] == "2"
    assert banner["led_gpio"] == "13"
    assert banner["serial_short_writes"] == "0"
    assert len(banner) == len(BANNER_LINES), sorted(banner)

    reply = lk.command("PING", timeout=5)
    assert reply == "ACK PONG", reply
    assert lk.ser.written.endswith(b"PING\n")

    frames = lk.read_frames(3, timeout=5, fresh=False)
    assert [f.seq for f in frames] == [1, 2, 3], [f.seq for f in frames]
    assert frames[0].silicon_temp == -128
    assert frames[0].sig.shape == (64, 2)

    # the junk block and the torn mid-stream frame were both dropped, not fatal
    assert lk._decode_errors >= 2, lk._decode_errors


_NO_PYSERIAL_SCRIPT = """
import sys
sys.path.insert(0, {host!r})
sys.modules['serial'] = None  # forces ImportError on `import serial`
import link
assert link.serial is None
try:
    link.find_port()
    raise AssertionError('find_port should have raised')
except link.LinkError as e:
    assert 'pyserial' in str(e), str(e)
print('OK')
"""


def test_link_imports_without_pyserial():
    """link.py must import fine with pyserial absent (the injected-transport
    path needs no port); only real-port use raises a clear LinkError."""
    import subprocess
    host = str(Path(__file__).resolve().parents[1])
    out = subprocess.run(
        [sys.executable, "-c", _NO_PYSERIAL_SCRIPT.format(host=host)],
        capture_output=True, text=True, timeout=60)
    assert out.returncode == 0 and "OK" in out.stdout, out.stderr


if __name__ == "__main__":
    test_link_pipeline()
    test_link_imports_without_pyserial()
    print("test_link_offline: OK (resync past garbage + torn frame, "
          f"banner with {len(BANNER_LINES)} keys, ACK routing, "
          "3 ranging frames in order)")
