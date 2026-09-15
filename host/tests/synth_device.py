"""Synthetic VL53L5CX rig — an executable spec of the firmware.

Implements the same transport interface the real serial port presents to
link.Link (read/write/reset_input_buffer/close), the full PROTOCOL.md command
set with the same ACK/ERR strings and semantics as src/main.cpp (ported from
marker_study.ino), and a
scene model that generates plausible ranging frames: a background plane,
retroreflective-tape zones (huge signal + valid distance), and an IR-LED
marker (ambient bump + SPAD blinding) coupled to the device's own LED state.

Scenes can be switched by TAG: `scene_by_tag` maps regex patterns to scene
overrides, applied when the current tag matches — so a trial YAML's phase
tags drive the simulated scene the same way a human placing markers would.

Parity with the firmware is by construction and covered by
test_commands_offline.py; anything only the real silicon can prove is listed
in docs/marker_study_reference.md §10, "verified on hardware only".
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np

import protocol


def silicon_sharpener(pct: int) -> int:
    """Model the VL53L5CX ULD's sharpener round trip. The driver stores
    ``pct*255//100`` in an 8-bit register and reads back ``reg*100//255``, so
    the value the firmware ACKs / puts in the banner is the QUANTIZED one:
    5 -> 4, 10 -> 9, 20 -> 20, 50 -> 49. Real hardware banners show
    sharpener_pct=4 after the firmware's default SHARP 5, and the quick trial
    plans expect 4 — the synthetic device must agree."""
    return (int(pct) * 255 // 100) * 100 // 255


CMD_LINE_MAX = 96
TAG_MAX = 32

DEFAULT_SCENE = {
    "background_mm": 1200,     # flat wall/floor plane
    "noise_mm": 6,             # per-frame distance noise (1 sigma)
    "ambient_kcps": 4,         # room ambient floor
    "ambient_noise": 2,
    "signal_kcps": 900,        # background return strength
    "spads": 12000,
    "tape_zones": {},          # zone -> peak signal kcps (valid range at tape_mm)
    "tape_mm": 800,
    "ambient_leak_kcps": 0,    # ambient bump in tape zones (simulates active->ambient leak)
    "led_zones": {},           # zone -> ambient bump kcps while the device LED is driven
}

# Demo scene used by `runner.py --synth` rehearsals and the end-to-end test:
# tags containing "s3" reveal the tape marker; the LED zones react to the
# device's own LED state. tape_mm matches the pilots' 1.0 m ground truth so
# the distance-error metric comes out near zero.
DEMO_SCENE_BY_TAG = {
    r"s3": {"tape_zones": {27: 240000, 28: 180000}, "tape_mm": 1000,
            "led_zones": {35: 120, 36: 90}},
}

# Short-test scenes.  These make the quick YAMLs exercise distinct left,
# centre, right, near, and far conditions during CI/synthetic rehearsals.
QUICK_SCENE_BY_TAG = {
    r"s3-tn": {"tape_zones": {27: 300000, 28: 220000}, "tape_mm": 500},
    r"s3-tl": {"tape_zones": {25: 230000, 26: 170000}, "tape_mm": 1000},
    r"s3-tc": {"tape_zones": {27: 220000, 28: 165000}, "tape_mm": 1000},
    r"s3-tr": {"tape_zones": {29: 225000, 30: 165000}, "tape_mm": 1000},
    r"s3-tf": {"tape_zones": {27: 70000, 28: 48000}, "tape_mm": 2000},
    r"s[23]-ln": {"led_zones": {27: 180, 28: 130}},
    r"s[23]-ll": {"led_zones": {25: 135, 26: 95}},
    r"s[23]-lc": {"led_zones": {27: 130, 28: 90}},
    r"s[23]-lr": {"led_zones": {29: 135, 30: 95}},
    r"s[23]-lf": {"led_zones": {27: 45, 28: 30}},
}


class SynthDevice:
    port = "synth://vl53l5cx"

    def __init__(self, scene=None, scene_by_tag=None, chunk: int = 509, targets_per_zone: int = 2):
        self.base_scene = dict(DEFAULT_SCENE, **(scene or {}))
        self.scene_by_tag = list((scene_by_tag or {}).items())
        self.chunk = chunk
        if targets_per_zone not in (1, 2):
            raise ValueError("targets_per_zone must be 1 or 2")
        self.targets_per_zone = targets_per_zone

        # config state — mirrors the firmware defaults exactly
        self.resolution = 64
        self.freq_hz = 10
        self.sharpener = silicon_sharpener(5)   # 4: silicon read-back of the default 5%
        self.target_order = 1     # 0=closest 1=strongest
        self.ranging_mode = 0     # 0=cont 1=auto
        self.integration_ms = 5
        self.tag = ""
        self.streaming = True
        self.led_on = False       # commanded steady state
        self.led_duty_cmd = 255   # remembered duty; LED OFF does not clobber
        self.led_blink = False
        self.sensor_online = True

        self.seq = 0
        self.cmd_seq = 0
        self.esp_ms = 2000
        self.short_writes = 0

        self._led_drive_on = False
        self._led_applied_duty = 0
        self._transition_pending = False

        self._pending = bytearray()
        self._line = ""
        self._overflow = False

        self._emit_banner()  # as if the board reset when the port opened

    # -- transport interface -------------------------------------------------
    def read(self, n):
        if not self._pending and self.streaming and self.sensor_online:
            self._pending.extend(self._make_frame())
        out = bytes(self._pending[:min(n, self.chunk)])
        del self._pending[:len(out)]
        return out

    def write(self, b):
        for ch in b.decode("ascii", errors="replace"):
            if ch in "\r\n":
                if self._overflow:
                    self._overflow = False
                    self._line = ""
                elif self._line:
                    self._handle(self._line)
                    self._line = ""
            elif self._overflow:
                pass  # discard until newline — one ERR per overlong line
            elif len(self._line) < CMD_LINE_MAX:
                self._line += ch
            else:
                self._overflow = True
                self._line = ""
                self._ack("ERR command line too long")

    def reset_input_buffer(self):
        self._pending.clear()

    def close(self):
        pass

    # -- output helpers ------------------------------------------------------
    def _send(self, payload: bytes):
        self._pending.extend(protocol.cobs_encode(payload) + b"\x00")

    def _log(self, text: str):
        self._send(bytes([protocol.FRAME_LOG]) + text.encode())

    def _ack(self, text: str):
        self._send(bytes([protocol.FRAME_ACK]) + text.encode())

    def _ack_ok(self, text: str):
        self.cmd_seq += 1
        self._ack(text)

    def _emit_banner(self):
        self._log("MARKER_STUDY_BANNER")
        for kv in [
            "protocol_version=1",
            "fw_build=synth",
            f"nb_target_per_zone={self.targets_per_zone}",
            "motion_indicator=disabled",
            f"resolution={self.resolution}",
            f"ranging_freq_hz={self.freq_hz}",
            f"ranging_mode={'autonomous' if self.ranging_mode else 'continuous'}",
            f"sharpener_pct={self.sharpener}",
            f"target_order={'strongest' if self.target_order else 'closest'}",
            f"integration_ms={self.integration_ms}",
            "led_gpio=13",
            "led_pwm_ok=1",
            f"led_state={1 if self._led_drive_on else 0}",
            f"led_duty={self.led_duty_cmd}",
            f"led_blink={1 if self.led_blink else 0}",
            "i2c_sda=8", "i2c_scl=9", "i2c_hz=400000",
            "wire_max_packet=128",
            f"serial_short_writes={self.short_writes}",
            "silicon_temp=unavailable_sentinel_-128",
            f"cmd_seq={self.cmd_seq}",
            f"sensor_online={1 if self.sensor_online else 0}",
            f"streaming={1 if self.streaming else 0}",
        ]:
            self._log(kv)
        self._log("READY")

    # -- LED drive (mirrors firmware setLedDrive) ----------------------------
    def _set_led_drive(self, on: bool):
        duty = self.led_duty_cmd if on else 0
        if duty != self._led_applied_duty:
            self._led_applied_duty = duty
            self._transition_pending = True
        self._led_drive_on = on

    # -- command handling (ACK/ERR strings mirror the firmware) --------------
    def _handle(self, line: str):
        line = line.rstrip(" ")
        if not line:
            return
        verb, _, args = line.partition(" ")
        verb = verb.upper()
        args = args.lstrip(" ")

        if verb == "PING":
            self._ack_ok("ACK PONG")
        elif verb == "BANNER":
            self._emit_banner()
            self._ack_ok("ACK BANNER")
        elif verb == "CFG":
            self._ack_ok(
                f"ACK CFG res={self.resolution} freq={self.freq_hz} "
                f"mode={'auto' if self.ranging_mode else 'cont'} "
                f"sharp={self.sharpener} "
                f"order={'strongest' if self.target_order else 'closest'} "
                f"integ={self.integration_ms} tag={self.tag or '(none)'} "
                f"led={'on' if self._led_drive_on else 'off'} "
                f"duty={self.led_duty_cmd} blink={1 if self.led_blink else 0} "
                f"stream={1 if self.streaming else 0} nbtgt={self.targets_per_zone} i2c_hz=400000 "
                f"cmd_seq={self.cmd_seq + 1}")
        elif verb == "TAG":
            if not args:
                self.tag = ""
                self._ack_ok("ACK TAG (cleared)")
            elif len(args.encode()) > TAG_MAX:
                self._ack(f"ERR TAG max {TAG_MAX} bytes, got {len(args.encode())}")
            else:
                self.tag = args  # case preserved
                self._ack_ok(f"ACK TAG {self.tag}")
        elif verb == "LED":
            self._cmd_led(args)
        elif verb == "SHARP":
            v = self._parse(args, 0, 99)
            if v is None:
                self._ack("ERR SHARP takes 0-99")
            else:
                self.sharpener = silicon_sharpener(v)   # ACK echoes read-back, like the firmware
                self._ack_ok(f"ACK SHARP {self.sharpener}")
        elif verb == "ORDER":
            a = args.upper()
            if a == "CLOSEST":
                self.target_order = 0
                self._ack_ok("ACK ORDER CLOSEST")
            elif a == "STRONGEST":
                self.target_order = 1
                self._ack_ok("ACK ORDER STRONGEST")
            else:
                self._ack("ERR ORDER takes CLOSEST|STRONGEST")
        elif verb == "MODE":
            a = args.upper()
            if a == "CONT":
                self.ranging_mode = 0
                self._ack_ok("ACK MODE CONT")
            elif a == "AUTO":
                self.ranging_mode = 1
                ic = self._reclamp_integration(self.resolution, self.freq_hz, True)
                if ic is not None:
                    self._ack_ok(f"ACK MODE AUTO integ={self.integration_ms} (clamped)")
                else:
                    self._ack_ok("ACK MODE AUTO")
            else:
                self._ack("ERR MODE takes CONT|AUTO")
        elif verb == "INTEG":
            self._cmd_integ(args)
        elif verb == "FREQ":
            fceil = 15 if self.resolution == 64 else 60
            v = self._parse(args, 1, fceil)
            if v is None:
                self._ack(f"ERR FREQ takes 1-{fceil} Hz at res {self.resolution}")
            else:
                self.freq_hz = v
                ic = self._reclamp_integration(self.resolution, v, self.ranging_mode == 1)
                if ic is not None:
                    self._ack_ok(f"ACK FREQ {self.freq_hz} integ={self.integration_ms} (clamped)")
                else:
                    self._ack_ok(f"ACK FREQ {self.freq_hz}")
        elif verb == "RES":
            self._cmd_res(args)
        elif verb == "START":
            self.streaming = True
            self._ack_ok("ACK START")
        elif verb == "STOP":
            self.streaming = False
            self._ack_ok("ACK STOP")
        else:
            self._ack(f"ERR unknown command: {verb}")

    def _cmd_led(self, args: str):
        sub, _, val = args.partition(" ")
        sub = sub.upper()
        val = val.strip()
        if sub == "ON":
            self.led_on = True
            if not self.led_blink:
                self._set_led_drive(True)
            self._ack_ok("ACK LED ON")
        elif sub == "OFF":
            self.led_on = False
            if not self.led_blink:
                self._set_led_drive(False)
            self._ack_ok("ACK LED OFF")
        elif sub == "DUTY":
            v = self._parse(val, 0, 255)
            if v is None:
                self._ack("ERR LED DUTY takes 0-255")
                return
            self.led_duty_cmd = v
            if self._led_drive_on:
                self._set_led_drive(True)
            self._ack_ok(f"ACK LED DUTY {self.led_duty_cmd}")
        elif sub == "BLINK":
            v = self._parse(val, 0, 1)
            if v is None:
                self._ack("ERR LED BLINK takes 0|1")
                return
            self.led_blink = (v == 1)
            if not self.led_blink:
                self._set_led_drive(self.led_on)
            self._ack_ok(f"ACK LED BLINK {v}")
        else:
            self._ack("ERR LED takes ON|OFF|DUTY <0-255>|BLINK <0|1>")

    def _integ_ceiling(self, res=None, freq=None) -> int:
        res = self.resolution if res is None else res
        freq = max(1, self.freq_hz if freq is None else freq)
        periods = 4 if res == 64 else 1
        return max(2, min(255, (1000 // freq - 1) // periods))

    def _reclamp_integration(self, res, freq, auto_mode):
        """PROTOCOL.md §4.3 across FREQ/RES/MODE — mirrors the firmware's
        reclampIntegration(). Returns the clamped value or None."""
        if not auto_mode:
            return None
        ceil_ms = self._integ_ceiling(res, freq)
        if self.integration_ms <= ceil_ms:
            return None
        self.integration_ms = ceil_ms
        return ceil_ms

    def _cmd_integ(self, args: str):
        if self.ranging_mode == 0:
            self._ack("ERR INTEG requires MODE AUTO (continuous mode ignores integration time)")
            return
        ceil_ms = self._integ_ceiling()
        periods = 4 if self.resolution == 64 else 1
        v = self._parse(args, 2, ceil_ms)
        if v is None:
            self._ack(f"ERR INTEG takes 2-{ceil_ms} ms at {self.freq_hz} Hz / "
                      f"res {self.resolution} ({periods} period{'' if periods == 1 else 's'} "
                      f"+ 1 ms must fit the frame period)")
            return
        self.integration_ms = v
        self._ack_ok(f"ACK INTEG {self.integration_ms}")

    def _cmd_res(self, args: str):
        v = self._parse(args, 16, 64)
        if v not in (16, 64):
            self._ack("ERR RES takes 16|64")
            return
        fceil = 15 if v == 64 else 60
        old_freq = self.freq_hz
        clamped = self.freq_hz > fceil
        self.resolution = v
        if clamped:
            self.freq_hz = fceil
        ic = self._reclamp_integration(v, self.freq_hz, self.ranging_mode == 1)
        extra = f" integ={self.integration_ms} (clamped)" if ic is not None else ""
        if clamped:
            self._ack_ok(f"ACK RES {self.resolution} freq={self.freq_hz} (clamped from {old_freq}){extra}")
        else:
            self._ack_ok(f"ACK RES {self.resolution} freq={self.freq_hz}{extra}")

    @staticmethod
    def _parse(s: str, lo: int, hi: int):
        # strict, firmware-parity parse: parseLong() requires strtol to consume
        # the whole token, so "1_2" (a valid Python int literal!) must be
        # rejected here too — only an optional sign followed by ASCII digits
        if not s or not re.fullmatch(r"[+-]?[0-9]+", s.strip()):
            return None
        v = int(s.strip())
        return v if lo <= v <= hi else None

    # -- scene + frame generation -------------------------------------------
    def _scene(self) -> dict:
        scene = dict(self.base_scene)
        for pattern, overrides in self.scene_by_tag:
            if re.search(pattern, self.tag):
                scene.update(overrides)
        return scene

    def _make_frame(self) -> bytes:
        # mirror the firmware's ordering: capture state + transition flag,
        # clear the flag, toggle if blinking (marks the NEXT frame), emit
        led_state = 1 if self._led_drive_on else 0
        transition = 1 if self._transition_pending else 0
        self._transition_pending = False
        if self.led_blink:
            self._set_led_drive(not self._led_drive_on)

        scene = self._scene()
        z, t = self.resolution, self.targets_per_zone
        rng = np.random.default_rng(10_000 + self.seq)

        dist = rng.normal(scene["background_mm"], scene["noise_mm"], z)
        sig = rng.normal(scene["signal_kcps"], scene["signal_kcps"] * 0.05, z).clip(1)
        amb = rng.normal(scene["ambient_kcps"], scene["ambient_noise"], z).clip(0)
        spads = np.full(z, scene["spads"], dtype=float)
        status = np.full(z, 5, dtype=np.uint8)
        sigma = rng.normal(6, 1, z).clip(1)
        refl = np.full(z, 12, dtype=np.uint8)

        for zone, peak in scene["tape_zones"].items():
            if zone < z:
                sig[zone] = peak
                dist[zone] = scene["tape_mm"] + rng.normal(0, 2)
                refl[zone] = 255
                sigma[zone] = 2
                amb[zone] += scene["ambient_leak_kcps"]

        if led_state:
            duty_scale = self._led_applied_duty / 255.0
            for zone, bump in scene["led_zones"].items():
                if zone < z:
                    amb[zone] += bump * duty_scale
                    # A simple synthetic proxy for local active-channel degradation.
                    spads[zone] *= max(0.3, 1.0 - 0.7 * duty_scale)
                    if duty_scale >= 0.5:
                        status[zone] = 3
                    sig[zone] *= max(0.5, 1.0 - 0.5 * duty_scale)

        frame = protocol.RangingFrame(
            protocol_version=1, seq=self.seq, esp_millis=self.esp_ms,
            silicon_temp=-128, resolution=z, targets_per_zone=t,
            led_state=led_state, led_duty=self.led_duty_cmd,
            led_transition=transition, sharpener=self.sharpener,
            target_order=self.target_order, ranging_mode=self.ranging_mode,
            integration_ms=self.integration_ms, ranging_freq=self.freq_hz,
            tag=self.tag,
            amb=amb.astype(np.uint32),
            spads=spads.astype(np.uint32),
            ntgt=np.ones(z, dtype=np.uint8),
            sig=(sig[:, None] if t == 1 else np.stack([sig, np.zeros(z)], axis=1)).astype(np.uint32),
            sigma=(sigma[:, None] if t == 1 else np.stack([sigma, np.zeros(z)], axis=1)).astype(np.uint16),
            dist=(dist[:, None] if t == 1 else np.stack([dist, np.zeros(z)], axis=1)).astype(np.int16),
            status=(status[:, None] if t == 1 else np.stack([status, np.zeros(z, dtype=np.uint8)], axis=1)).astype(np.uint8),
            refl=(refl[:, None] if t == 1 else np.stack([refl, np.zeros(z, dtype=np.uint8)], axis=1)).astype(np.uint8),
        )
        self.seq += 1
        self.esp_ms += 1000 // self.freq_hz
        return protocol.cobs_encode(protocol.pack_ranging(frame)) + b"\x00"
