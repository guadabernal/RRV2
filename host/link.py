"""Serial link to the RRV2 firmware (marker_study wire protocol v1, PROTOCOL.md).

Handles: port discovery (macOS /dev/cu.usbmodem*, NEVER /dev/tty.*), COBS
decode with resync, frame dispatch, boot-banner wait, and command/ACK.

Design notes
------------
- Opening the port asserts DTR/RTS, which resets the ESP32 on most boards:
  expect ~2 s of boot before the banner. wait_banner() pumps for it instead of
  sleeping; if the board did NOT reset (no spontaneous banner), it sends
  ``BANNER`` to request a re-print.
- Single-threaded: every blocking call pumps the serial stream, so type-0x02
  firmware log lines are printed the moment they arrive, whatever you were
  waiting for.
- The dependency is **pyserial** (imported as ``serial``). The unrelated PyPI
  package named ``serial`` breaks this import — see pyproject.toml.
"""

from __future__ import annotations

import os
import sys
import time
from collections import deque

try:
    import serial
    import serial.tools.list_ports
except ImportError:
    # Tolerated at import time so the failure surfaces as a clear LinkError
    # in find_port() rather than a bare ImportError at startup.
    serial = None

import protocol


class LinkError(Exception):
    pass


def find_port(explicit: str | None = None) -> str:
    """Locate the ESP32's serial port.

    macOS: only /dev/cu.usbmodem* is acceptable — /dev/tty.usbmodem* blocks on
    carrier detect. Elsewhere (bench-testing on Linux/Windows): match the
    Espressif native-USB VID 0x303A.
    """
    if serial is None:
        raise LinkError(
            "pyserial is not installed (or the bogus PyPI 'serial' package "
            "shadows it) — restore the pyserial project dependency."
        )
    if explicit:
        if sys.platform == "darwin" and explicit.startswith("/dev/tty."):
            raise LinkError(
                f"refusing {explicit}: /dev/tty.* blocks on carrier detect on macOS — "
                f"use the matching /dev/cu.* device"
            )
        return explicit

    ports = list(serial.tools.list_ports.comports())
    if sys.platform == "darwin":
        cands = [p for p in ports if p.device.startswith("/dev/cu.usbmodem")]
    else:
        cands = [p for p in ports if p.vid == 0x303A]
        if not cands:
            cands = [p for p in ports if "usbmodem" in p.device.lower()]

    if not cands:
        raise LinkError(
            "no ESP32 serial port found. Is the board plugged in? "
            "(macOS: expect /dev/cu.usbmodem*; check `ls /dev/cu.*`)"
        )
    if len(cands) > 1:
        listing = "\n  ".join(f"{p.device}  ({p.description})" for p in cands)
        raise LinkError(f"multiple candidate ports — pick one with --port:\n  {listing}")
    return cands[0].device


class Link:
    """One serial connection. Use as a context manager or call close()."""

    def __init__(self, port: str | None = None, baud: int = 921600,
                 print_logs: bool = True, transport=None):
        self.print_logs = print_logs
        self.banner: dict[str, str] | None = None
        self._buf = bytearray()
        self._frames: deque[protocol.RangingFrame] = deque(maxlen=512)
        self._acks: deque[str] = deque()
        self._frame_queue_drops = 0
        self._frames_discarded_during_drain = 0
        self._banner_lines: list[str] | None = None  # non-None while collecting
        self._decode_errors = 0
        self._banner_nudged = False
        self._banner_ack_pending = False  # a nudge's ACK BANNER is still in flight

        if transport is not None:  # injected fake port — offline tests only
            self.port = getattr(transport, "port", "mock")
            self.ser = transport
            return

        self.port = find_port(port)
        kwargs = dict(baudrate=baud, timeout=0.05)
        if os.name == "posix":
            kwargs["exclusive"] = True  # fail fast instead of silently sharing
        try:
            self.ser = serial.Serial(self.port, **kwargs)
        except (serial.SerialException, OSError) as e:
            msg = str(e)
            if any(s in msg for s in ("Resource busy", "Errno 16", "Access is denied",
                                      "PermissionError", "Device or resource busy")):
                raise LinkError(
                    f"{self.port} is busy — close the Arduino IDE Serial Monitor "
                    f"(or any other program holding the port) and retry."
                ) from e
            raise LinkError(f"could not open {self.port}: {msg}") from e

    # -- context manager -----------------------------------------------------
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        try:
            self.ser.close()
        except Exception:
            pass

    # -- stream pump ---------------------------------------------------------
    def _pump(self):
        """Read whatever is available and dispatch complete COBS blocks."""
        chunk = self.ser.read(4096)
        if chunk:
            self._buf.extend(chunk)
        if len(self._buf) > 1_000_000:
            # A missing delimiter or wrong firmware must not grow memory forever.
            self._decode_errors += 1
            self._buf.clear()
            print("[link] input buffer exceeded 1 MB without a usable delimiter; cleared",
                  file=sys.stderr)
        while True:
            idx = self._buf.find(b"\x00")
            if idx < 0:
                return
            block = bytes(self._buf[:idx])
            del self._buf[:idx + 1]
            if not block:
                continue  # back-to-back delimiters / leading garbage
            try:
                payload = protocol.cobs_decode(block)
            except protocol.CobsError:
                # resync is automatic: we already advanced to the next delimiter
                self._decode_errors += 1
                if self._decode_errors in (1, 10, 100):
                    print(f"[link] dropped {self._decode_errors} undecodable block(s) "
                          f"(normal right after connect)", file=sys.stderr)
                continue
            self._dispatch(payload)

    def _dispatch(self, payload: bytes):
        if not payload:
            return
        ftype = payload[0]
        if ftype == protocol.FRAME_RANGING:
            try:
                frame = protocol.unpack_ranging(payload)
                frame.host_ts = time.time()  # host receive time, consumed by runner.py's CSV
                if len(self._frames) == self._frames.maxlen:
                    self._frame_queue_drops += 1
                self._frames.append(frame)
            except protocol.ProtocolError as e:
                self._decode_errors += 1
                print(f"[link] bad ranging frame: {e}", file=sys.stderr)
        elif ftype == protocol.FRAME_LOG:
            text = payload[1:].decode("utf-8", errors="replace")
            if self.print_logs:
                print(f"[fw] {text}")
            self._feed_banner(text)
        elif ftype == protocol.FRAME_ACK:
            text = payload[1:].decode("utf-8", errors="replace")
            if self._banner_ack_pending and text == "ACK BANNER":
                # Reply to wait_banner()'s nudge, which returns on READY without
                # waiting for this ACK. Absorbing it here keeps command()'s
                # request/reply pairing aligned: otherwise the first real
                # command adopts it as its own reply and every later reply is
                # the previous command's ACK (masking any genuine ERR).
                self._banner_ack_pending = False
            else:
                self._acks.append(text)
        else:
            self._decode_errors += 1
            print(f"[link] unknown frame type 0x{ftype:02x} ({len(payload)} B)",
                  file=sys.stderr)

    def _feed_banner(self, line: str):
        if line == "MARKER_STUDY_BANNER":
            self._banner_lines = []
        elif self._banner_lines is not None:
            if line == "READY":
                banner = {}
                for kv in self._banner_lines:
                    if "=" in kv:
                        k, _, v = kv.partition("=")
                        banner[k.strip()] = v.strip()
                self.banner = banner
                self._banner_lines = None
            else:
                self._banner_lines.append(line)

    # -- public API ----------------------------------------------------------
    def wait_banner(self, timeout: float = 15.0) -> dict[str, str]:
        """Pump until the boot banner is complete; nudge with BANNER if quiet.

        Also performs the mandatory NB_TARGET_PER_ZONE check (PROTOCOL.md §2).
        """
        t0 = time.monotonic()
        while self.banner is None:
            self._pump()
            elapsed = time.monotonic() - t0
            # No reset happened (board was already running)? Ask for a replay.
            if elapsed > 3.5 and not self._banner_nudged:
                self._banner_nudged = True
                self._banner_ack_pending = True
                self.ser.write(b"BANNER\n")
            if elapsed > timeout:
                raise LinkError(
                    f"no boot banner within {timeout:.0f}s. Is the right firmware "
                    f"flashed? Is something else reading {self.port}?"
                )

        tpz = self.banner.get("nb_target_per_zone")
        if tpz == "1":
            print("[link] one target per zone (stock SparkFun build): sufficient for "
                  "the quick feasibility test; target-1 CSV fields will be blank.",
                  file=sys.stderr)
        elif tpz != "2":
            print(f"[link] WARNING: unsupported nb_target_per_zone={tpz!r}; expected 1 or 2.",
                  file=sys.stderr)
        if self.banner.get("motion_indicator") != "disabled":
            print("[link] WARNING: motion indicator compiled IN — uncomment "
                  "VL53L5CX_DISABLE_MOTION_INDICATOR in the library's platform.h.",
                  file=sys.stderr)
        if self.banner.get("sensor_online") == "0":
            print("[link] WARNING: firmware reports the VL53L5CX is OFFLINE — "
                  "no ranging frames will arrive. Check wiring.", file=sys.stderr)
        if self.banner.get("led_pwm_ok") == "0":
            print("[link] WARNING: LEDC PWM initialization failed; LED marker phases will fail.",
                  file=sys.stderr)
        return self.banner

    def command(self, line: str, timeout: float = 3.0) -> str:
        """Send one ASCII command, return its ACK text. Raises on ERR/timeout."""
        self._acks.clear()
        self.ser.write(line.strip().encode("ascii") + b"\n")
        t0 = time.monotonic()
        while not self._acks:
            self._pump()
            if time.monotonic() - t0 > timeout:
                raise LinkError(f"no ACK for {line!r} within {timeout:.1f}s")
        reply = self._acks.popleft()
        if reply.startswith("ERR"):
            raise LinkError(f"{line!r} -> {reply}")
        return reply

    def read_frames(self, n: int, timeout: float = 30.0,
                    fresh: bool = True) -> list[protocol.RangingFrame]:
        """Collect n ranging frames.

        fresh=True discards the OS input backlog and everything already queued,
        so the capture starts strictly after this call — essential when a human
        just moved something in the scene. The frame torn at the cut point is
        dropped by COBS resync.
        """
        if fresh:
            try:
                self.ser.reset_input_buffer()
            except Exception:
                pass
            self._buf.clear()
            self._frames.clear()
        out: list[protocol.RangingFrame] = []
        t0 = time.monotonic()
        while len(out) < n:
            self._pump()
            while self._frames and len(out) < n:
                out.append(self._frames.popleft())
            if time.monotonic() - t0 > timeout:
                raise LinkError(
                    f"got {len(out)}/{n} frames in {timeout:.0f}s — is the sensor "
                    f"online and streaming? (check the banner / firmware logs above)"
                )
        return out

    def drain(self, seconds: float = 0.2):
        """Pump and intentionally discard frames during a settling interval.

        Settling frames are not capture data.  Clearing them as they arrive
        prevents an intentional drain from overflowing the bounded capture
        queue and being misreported as transport loss.  A separate counter is
        retained in metadata for transparency.
        """
        t0 = time.monotonic()
        while time.monotonic() - t0 < seconds:
            self._pump()
            self._frames_discarded_during_drain += len(self._frames)
            self._frames.clear()
            # Avoid a busy-spin while keeping settling intervals accurate to
            # far better than one sensor period.
            time.sleep(0.001)

    def stats(self) -> dict[str, int]:
        return {
            "decode_errors": int(self._decode_errors),
            "frame_queue_drops": int(self._frame_queue_drops),
            "frames_discarded_during_drain": int(self._frames_discarded_during_drain),
            "queued_frames_at_close": int(len(self._frames)),
        }


def print_banner(banner: dict[str, str]):
    width = max((len(k) for k in banner), default=0)
    print("-- boot banner " + "-" * 40)
    for k, v in banner.items():
        print(f"  {k:<{width}}  {v}")
    print("-" * 55)
