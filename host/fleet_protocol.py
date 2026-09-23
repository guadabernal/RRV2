"""Bounded, ID-addressed Wi-Fi packets. Independent of the legacy USB framing."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import struct

VERSION = 1
HEADER = struct.Struct("<2sBBHQIII")
HELLO_DATA = struct.Struct("<I32s48s")
STATE_DATA = struct.Struct("<iibbbBII")
ACK_DATA = struct.Struct("<IB")
COMMAND_DATA = struct.Struct("<BbbH32s")
HELLO, STATE, TOF, ACK, COMMAND, LOG, IMU = range(1, 8)
IMU_DATA = struct.Struct("<I10fB")
WELCOME, DRIVE, STOP, DRIVE_SPEED, CONFIG, SENSORS = range(6)   # SENSORS: COMMAND_DATA layout, left = 1 run / 0 idle
SPEED_DATA = struct.Struct("<BhhH32s")           # opcode, left/right counts per second, lease ms, token
CONFIG_DATA = struct.Struct("<B32sbbbbfffB")      # opcode, token, motor signs L/R, encoder signs L/R, kff, kp, ki, min pwm
MAX_CPS = 20000
MOTORS, ENCODERS, TOF_SENSOR, IMU_SENSOR = 1, 2, 4, 8
MAX_PAYLOAD = 4096


class WireError(ValueError):
    pass


def pack_speed(left_cps: int, right_cps: int, lease_ms: int, token: bytes) -> bytes:
    left_cps = max(-MAX_CPS, min(MAX_CPS, int(round(left_cps))))
    right_cps = max(-MAX_CPS, min(MAX_CPS, int(round(right_cps))))
    return SPEED_DATA.pack(DRIVE_SPEED, left_cps, right_cps, lease_ms, token)


def pack_config(token: bytes, motor_sign_left: int, motor_sign_right: int, encoder_sign_left: int,
                encoder_sign_right: int, kff: float = 0.02, kp: float = 0.01, ki: float = 0.05, min_pwm: int = 0) -> bytes:
    return CONFIG_DATA.pack(CONFIG, token, motor_sign_left, motor_sign_right, encoder_sign_left, encoder_sign_right,
                            kff, kp, ki, min_pwm)


def robot_key(robot_id: int) -> str:
    return f"{robot_id:012x}"


def newer(seq: int, previous: int) -> bool:
    return 0 < ((seq - previous) & 0xFFFFFFFF) < 0x80000000


@dataclass
class Packet:
    kind: int
    robot_id: int
    session_id: int
    seq: int
    uptime_ms: int
    payload: bytes = b""

    def encode(self) -> bytes:
        if not 0 < self.robot_id <= 0xFFFFFFFFFFFFFFFF or not self.session_id:
            raise WireError("robot ID and session ID must be nonzero")
        if len(self.payload) > MAX_PAYLOAD or self.kind not in range(1, 8):
            raise WireError("invalid packet type or length")
        return HEADER.pack(b"RR", VERSION, self.kind, len(self.payload),
                           self.robot_id, self.session_id, self.seq, self.uptime_ms) + self.payload


async def read_packet(reader: asyncio.StreamReader, timeout: float = 2.0) -> Packet:
    async def read():
        raw = await reader.readexactly(HEADER.size)
        magic, version, kind, size, robot_id, session, seq, uptime = HEADER.unpack(raw)
        if magic != b"RR" or version != VERSION or kind not in range(1, 8):
            raise WireError("invalid fleet header")
        if size > MAX_PAYLOAD or not robot_id or not session:
            raise WireError("invalid fleet length or identity")
        payload = await reader.readexactly(size)
        return Packet(kind, robot_id, session, seq, uptime, payload)
    return await asyncio.wait_for(read(), timeout)


def unpack_state(payload: bytes) -> dict:
    if len(payload) != STATE_DATA.size:
        raise WireError("invalid state size")
    left, right, pwm_l, pwm_r, rssi, flags, heap, tof_seq = STATE_DATA.unpack(payload)
    if abs(pwm_l) > 100 or abs(pwm_r) > 100:
        raise WireError("invalid motor PWM")
    return dict(encoder_left=left, encoder_right=right, pwm_left=pwm_l, pwm_right=pwm_r,
                rssi_dbm=rssi, sensor_online=bool(flags & 1), streaming=bool(flags & 2),
                free_heap_bytes=heap, tof_seq=tof_seq)


MAX_SENSORS = 3


def unpack_imu(payload: bytes) -> dict:
    if len(payload) != IMU_DATA.size:
        raise WireError("invalid IMU size")
    seq, qi, qj, qk, qr, gx, gy, gz, ax, ay, az, acc = IMU_DATA.unpack(payload)
    if acc > 3:
        raise WireError("invalid IMU accuracy")
    return dict(seq=seq, quat=[qi, qj, qk, qr], gyro_rads=[gx, gy, gz], accel_ms2=[ax, ay, az], accuracy=acc)


def unpack_tof(payload: bytes) -> dict:
    # Payload = [sensor index][legacy v1 ranging payload]. Retain every sensor
    # value, including all targets, status, signal and ambient.
    import dataclasses
    import protocol
    if not payload or payload[0] >= MAX_SENSORS:
        raise WireError("invalid ToF sensor index")
    try:
        frame = protocol.unpack_ranging(payload[1:])
    except protocol.ProtocolError as exc:
        raise WireError(str(exc)) from exc
    result = {"sensor": payload[0]}
    for field in dataclasses.fields(frame):
        value = getattr(frame, field.name)
        result[field.name] = value.tolist() if hasattr(value, "tolist") else value
    return result
