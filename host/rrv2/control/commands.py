"""Unchanged legacy command payload generation (300 ms lease)."""
from __future__ import annotations

import fleet_protocol as wire
from .channels import to_channels

OP_NAMES = ("WELCOME", "DRIVE", "STOP", "DRIVE_SPEED", "CONFIG", "SENSORS")


def command_payload(p, op, left, right, token):
    # Chassis sides -> driver channels, for the drive commands only (SENSORS carries a flag in byte 1).
    ch_left, ch_right = to_channels(p, left, right) if op in (wire.DRIVE, wire.DRIVE_SPEED) else (left, right)
    if op == wire.DRIVE_SPEED:
        payload = wire.pack_speed(ch_left, ch_right, 300, token)
    elif op == wire.CONFIG:
        motor = to_channels(p, p.motor_sign_left, p.motor_sign_right)
        enc = to_channels(p, p.encoder_sign_left, p.encoder_sign_right)
        payload = wire.pack_config(token, *motor, *enc, p.kff, p.kp, p.ki, p.min_pwm)
    else:
        payload = wire.COMMAND_DATA.pack(op, ch_left, ch_right, 300, token)
    return payload
