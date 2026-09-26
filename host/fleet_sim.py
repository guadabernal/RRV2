"""Differential-drive robot simulator using the exact ESP32 TCP packet layout."""
from __future__ import annotations

import asyncio
import hmac
import math
import time
import uuid

import fleet_protocol as wire
from fleet_navigation import Profile


def demo_profiles(count=2):
    return {wire.robot_key(i + 1): Profile(
        name=f"Sim robot {i + 1}", calibrated=True,
        wheel_diameter_left_m=.065 + i * .01,
        wheel_diameter_right_m=.065 + i * .01,
        track_width_m=.14 + i * .03,
        counts_per_rev_left=1440 + i * 240,
        counts_per_rev_right=1440 + i * 240,
        motor_sign_right=-1 if i % 2 else 1,
        encoder_sign_left=-1 if i % 2 else 1,
        min_pwm=12,
    ) for i in range(count)}


class SimRobot:
    SENSOR_BEARINGS = {0: math.radians(-25), 1: 0.0, 2: math.radians(25)}   # A left, B straight, C right (as on robot 1)

    FLOOR_M = (0.27, 0.18, 0.12)      # the bottom three positions of each grid see the floor this far ahead (robot 1 mounting)

    def __init__(self, robot_id: int, profile: Profile, token: str, tof=True,
                 wheel_gain=(1.0, 1.0), arena=None, radius=0.05, cliff_x=None):
        # arena = (width, height) in metres: a box centred on the start pose; the
        # ToF sensors then range the walls and `bumped` records a wall contact.
        # cliff_x: with an arena, the floor ends at this x (an edge); floor zones
        # looking beyond it report no target, and `fell` records a wheel past it.
        self.arena = arena
        self.radius = radius
        self.cliff_x = cliff_x
        self.fell = False
        self.pose = [0.0, 0.0, 0.0]
        self.bumped = False
        self.min_wall_m = float("inf")
        self.robot_id = robot_id
        self.profile = profile
        self.token = token.encode("ascii")
        self.has_tof = tof
        self.capabilities = wire.MOTORS | wire.ENCODERS | (wire.TOF_SENSOR if tof else 0)
        self.wheel_gain = wheel_gain
        self.counts = [0.0, 0.0]
        self.pwm = [0, 0]
        self.deadline = 0.0
        self.started = time.monotonic()
        self.seq = self.command_seq = self.tof_seq = 0
        self.session_id = 1
        self.welcomed = False
        self.send_state = True
        self.ack_commands = True
        self.stalled = [False, False]
        self.commands = []
        self.config = None          # last accepted CONFIG (signs, gains) or None
        self.sensors_on = False     # SENSORS command state; ToF frames only when on
        self.reject_config = False  # pretend to be firmware without the speed loop
        self.writer = None

    def uptime(self):
        return int((time.monotonic() - self.started) * 1000) & 0xFFFFFFFF

    async def send(self, kind, payload):
        self.seq = (self.seq + 1) & 0xFFFFFFFF
        self.writer.write(wire.Packet(kind, self.robot_id, self.session_id,
                                      self.seq, self.uptime(), payload).encode())
        await self.writer.drain()

    async def run(self, host, port, reconnect=True):
        while True:
            stream = None
            try:
                reader, self.writer = await asyncio.open_connection(host, port)
                self.session_id = uuid.uuid4().int & 0xFFFFFFFF or 1
                self.seq = self.command_seq = 0
                self.welcomed = False
                await self.send(wire.HELLO, wire.HELLO_DATA.pack(self.capabilities, self.token, b"RRV2 SIMULATOR"))
                stream = asyncio.create_task(self._stream())
                while True:
                    packet = await wire.read_packet(reader, 60)
                    await self._command(packet)
            except (OSError, ValueError, asyncio.IncompleteReadError, asyncio.TimeoutError):
                if not reconnect:
                    return
            finally:
                self.pwm[:] = [0, 0]
                if stream:
                    stream.cancel()
                    await asyncio.gather(stream, return_exceptions=True)
                if self.writer:
                    self.writer.close()
                    try:
                        await self.writer.wait_closed()
                    except OSError:
                        pass
            await asyncio.sleep(.25)

    def _speed_to_pwm(self, cps, diameter, cpr, motor_sign):
        """Ideal speed loop: the PWM this simulated wheel needs for the requested counts/s."""
        mps = cps * math.pi * diameter / cpr
        return motor_sign * max(-100, min(100, round(mps / self.profile.wheel_speed_at_full_pwm_mps * 100)))

    async def _command(self, packet):
        if packet.kind != wire.COMMAND or not packet.payload:
            raise wire.WireError("invalid command")
        op = packet.payload[0]
        size = {wire.DRIVE_SPEED: wire.SPEED_DATA.size, wire.CONFIG: wire.CONFIG_DATA.size}.get(op, wire.COMMAND_DATA.size)
        if len(packet.payload) != size:
            raise wire.WireError("invalid command")
        config = None
        if op == wire.DRIVE_SPEED:
            _, left, right, lease, token = wire.SPEED_DATA.unpack(packet.payload)
        elif op == wire.CONFIG:
            _, token, *config = wire.CONFIG_DATA.unpack(packet.payload)
            left = right = lease = 0
        else:
            op, left, right, lease, token = wire.COMMAND_DATA.unpack(packet.payload)
        code = 0
        if packet.robot_id != self.robot_id or packet.session_id != self.session_id or not hmac.compare_digest(token, self.token):
            code = 3
        elif not wire.newer(packet.seq, self.command_seq):
            code = 2
        else:
            self.command_seq = packet.seq
            if op == wire.WELCOME:
                self.welcomed = True
            elif op in (wire.DRIVE, wire.DRIVE_SPEED):
                limit = wire.MAX_CPS if op == wire.DRIVE_SPEED else 100
                if abs(left) > limit or abs(right) > limit or not 50 <= lease <= 350:
                    code = 1
                elif not self.welcomed:
                    code = 3
                elif not self.capabilities & wire.MOTORS:
                    code = 4
                elif (self.uptime() - packet.uptime_ms) & 0xFFFFFFFF > 500:
                    code = 2
                elif op == wire.DRIVE_SPEED and self.config is None:
                    code = 4
            elif op == wire.CONFIG:
                if any(sign not in (-1, 1) for sign in config[:4]) or not (0 <= config[4] < 1 and 0 <= config[5] < 1
                                                                          and 0 <= config[6] < 10 and config[7] <= 100):
                    code = 1
                elif not self.welcomed or self.reject_config:
                    code = 3
                else:
                    self.config = tuple(config)
            elif op == wire.SENSORS:
                if left > 1:
                    code = 1
                elif not self.welcomed:
                    code = 3
                else:
                    self.sensors_on = bool(left)
            elif op != wire.STOP:
                code = 1
        p = self.profile
        if code == 0 and op == wire.DRIVE:
            self.pwm[:] = [left, right]
            self.deadline = time.monotonic() + lease / 1000
        elif code == 0 and op == wire.DRIVE_SPEED:
            self.pwm[:] = [self._speed_to_pwm(left, p.wheel_diameter_left_m, p.counts_per_rev_left, p.motor_sign_left),
                           self._speed_to_pwm(right, p.wheel_diameter_right_m, p.counts_per_rev_right, p.motor_sign_right)]
            self.deadline = time.monotonic() + lease / 1000
        elif op not in (wire.CONFIG, wire.SENSORS) or code:
            self.pwm[:] = [0, 0]
        self.commands.append((packet.robot_id, packet.session_id, op, left, right, code))
        self.commands[:] = self.commands[-500:]
        if self.ack_commands:
            await self.send(wire.ACK, wire.ACK_DATA.pack(packet.seq, code))

    async def _stream(self):
        last = time.monotonic()
        last_tof = last
        while True:
            await asyncio.sleep(.05)
            now = time.monotonic()
            # Integrate only the part of the interval covered by the motor lease.
            dt = max(0, min(now, self.deadline) - last)
            p = self.profile
            travel = [0.0, 0.0]
            for i, diameter, cpr, motor_sign, encoder_sign in (
                (0, p.wheel_diameter_left_m, p.counts_per_rev_left, p.motor_sign_left, p.encoder_sign_left),
                (1, p.wheel_diameter_right_m, p.counts_per_rev_right, p.motor_sign_right, p.encoder_sign_right),
            ):
                speed = self.pwm[i] * motor_sign / 100 * p.wheel_speed_at_full_pwm_mps * self.wheel_gain[i]
                if not self.stalled[i]:
                    self.counts[i] += speed * dt / (math.pi * diameter) * cpr * encoder_sign
                    travel[i] = speed * dt
            self._move(*travel)
            if now >= self.deadline:
                self.pwm[:] = [0, 0]
            last = now
            if self.welcomed and self.send_state:
                counts = [(round(value) + 2**31) % 2**32 - 2**31 for value in self.counts]
                await self.send(wire.STATE, wire.STATE_DATA.pack(*counts, *self.pwm, -42,
                                                                 3 if self.has_tof else 0, 180000, self.tof_seq))
            if self.welcomed and self.has_tof and self.sensors_on and now - last_tof >= .1:
                last_tof = now
                self.tof_seq += 1
                for sensor in range(wire.MAX_SENSORS):
                    await self.send(wire.TOF, bytes([sensor]) + self._tof(sensor))

    def _move(self, dl: float, dr: float):
        """Integrate the chassis pose from per-wheel travel (used only with an arena)."""
        if self.arena is None:
            return
        p = self.profile
        distance, turn = (dl + dr) / 2, (dr - dl) / p.track_width_m
        self.pose[0] += distance * math.cos(self.pose[2] + turn / 2)
        self.pose[1] += distance * math.sin(self.pose[2] + turn / 2)
        self.pose[2] = math.atan2(math.sin(self.pose[2] + turn), math.cos(self.pose[2] + turn))
        gap = min(self.arena[0] / 2 - abs(self.pose[0]), self.arena[1] / 2 - abs(self.pose[1])) - self.radius
        self.min_wall_m = min(self.min_wall_m, gap)
        if gap <= 0:
            self.bumped = True
        if self.cliff_x is not None and self.pose[0] + self.radius * 0.6 > self.cliff_x:
            self.fell = True

    def wall_range_mm(self, sensor: int) -> int | None:
        """Range from the sphere's surface to the arena wall along a sensor's bearing."""
        if self.arena is None:
            return None
        angle = self.pose[2] + self.SENSOR_BEARINGS[sensor]
        c, s = math.cos(angle), math.sin(angle)
        t = float("inf")
        if abs(c) > 1e-9:
            t = min(t, ((self.arena[0] / 2 if c > 0 else -self.arena[0] / 2) - self.pose[0]) / c)
        if abs(s) > 1e-9:
            t = min(t, ((self.arena[1] / 2 if s > 0 else -self.arena[1] / 2) - self.pose[1]) / s)
        mm = (t - self.radius) * 1000
        return int(max(0, mm)) if mm < 4000 else None

    def _tof(self, sensor=0):
        import numpy as np
        import protocol
        z, t = 64, 1
        distance = np.array([900 + 300 * sensor + int(120 * math.sin(i / 7 + self.tof_seq / 30 + sensor)) for i in range(z)],
                            dtype=np.int16).reshape(z, t)
        status_value = 5
        status = np.full((z, t), 5, dtype=np.uint8)
        if self.arena is not None:
            wall = self.wall_range_mm(sensor)
            distance = np.full((z, t), wall if wall is not None else 0, dtype=np.int16)
            status_value = 5 if wall is not None else 255
            status[:] = status_value
            # Floor rows: zone row*8+col with col 5..7 looking at the floor (robot 1 mounting).
            angle = self.pose[2] + self.SENSOR_BEARINGS[sensor]
            for zi in range(z):
                col = zi % 8
                if col >= 5:
                    ahead = self.FLOOR_M[col - 5]
                    gx = self.pose[0] + (self.radius + ahead) * math.cos(angle)
                    if self.cliff_x is not None and gx > self.cliff_x:
                        distance[zi] = 0; status[zi] = 255            # nothing under that zone: the floor has ended
                    else:
                        distance[zi] = int(ahead * 1000); status[zi] = 5
        frame = protocol.RangingFrame(
            protocol_version=1, seq=self.tof_seq, esp_millis=self.uptime(), silicon_temp=-128,
            resolution=z, targets_per_zone=t, led_state=0, led_duty=0, led_transition=0,
            sharpener=4, target_order=1, ranging_mode=0, integration_ms=10, ranging_freq=10, tag="sim",
            amb=np.full(z, 25, dtype=np.uint32), spads=np.full(z, 8000, dtype=np.uint32),
            ntgt=np.ones(z, dtype=np.uint8), sig=np.full((z, t), 2500, dtype=np.uint32),
            sigma=np.full((z, t), 5, dtype=np.uint16), dist=distance,
            status=status if self.arena is not None else np.full((z, t), status_value, dtype=np.uint8), refl=np.full((z, t), 30, dtype=np.uint8))
        return protocol.pack_ranging(frame)
