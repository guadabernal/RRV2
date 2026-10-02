"""One client, one ordinary operation, latest input only; no robot connection.

UI liveness is independent of the API library heartbeat. Native sensing/motor
leases remain authoritative; these polling periods are not real-time promises.
"""
import asyncio
from dataclasses import dataclass
import time

from rrv2.api.grants import ClientGrant
from rrv2.protocol.types import Code, Error, Ok
from .input import Intent, Robot

TICK = .01
DRIVE_PERIOD = .02
RENEW_PERIOD = .10
UI_TIMEOUT = .08
OP_TIMEOUT = .08
DISCOVERY_PERIOD = .5


@dataclass(frozen=True, slots=True)
class View:
    robots: tuple = ()
    status: str = 'Connecting'
    busy: bool = True
    rejected_serial: int = -1
    closed: bool = False


class Controller:
    def __init__(self, client, read, publish, *, now=time.monotonic):
        self.client, self.read, self.publish, self.now = client, read, publish, now
        self.robots = ()
        self.status = 'Select a configured robot, then Arm'
        self.rejected = -1
        self.grant = self.bound = None
        self.serial = -1
        self.op = None
        self.kind = ''
        self.cleanup = False
        self.closing = False
        self.last_drive = self.last_renew = self.last_discovery = float('-inf')
        self.started = 0.
        self.confirmed = False

    def start(self, kind, coroutine, intent, now):
        assert self.op is None
        self.kind, self.started = kind, now
        self.operation_intent = intent
        async def execute():
            latest = self.read()
            if kind in ('acquire', 'drive', 'renew') and (
                    not self.fresh(latest, self.now()) or latest.serial != intent.serial
                    or latest.robot != intent.robot or latest.velocity != intent.velocity):
                coroutine.close()
                return Error(Code.STALE)
            return await coroutine
        self.op = asyncio.create_task(execute())

    def veto(self, intent, message):
        self.rejected = max(self.rejected, intent.serial, self.serial)
        self.cleanup = True
        self.status = message

    def fresh(self, intent, now):
        return (0 <= now-intent.at <= UI_TIMEOUT and intent.focused
                and intent.armed and not intent.closing)

    async def tick(self):
        intent, now = self.read(), self.now()
        self.closing |= intent.closing or self.client.closed
        active = self.grant is not None or self.kind == 'acquire'
        if active and (not self.fresh(intent, now) or intent.serial != self.serial
                       or intent.robot != self.bound
                       or intent.velocity.v_mps == intent.velocity.w_radps == 0):
            self.veto(intent, 'Stopped — input ended or UI pulse expired')
        if self.op is not None and active and now-self.started > OP_TIMEOUT and self.kind != 'release':
            self.veto(intent, 'Stopped — command response too slow')
        if self.cleanup:
            # Arm clicks during old cleanup cannot schedule successor motion.
            self.rejected = max(self.rejected, intent.serial)
        if self.op is not None and self.op.done():
            task, kind = self.op, self.kind
            self.op, self.kind = None, ''
            try:
                result = task.result()
            except Exception:
                result = Error(Code.FAILED)
            if kind == 'inventory':
                if isinstance(result, Ok):
                    self.robots = tuple(Robot.read(v) for v in result.value[:16])
                    if self.grant:
                        self.confirmed = self.bound in self.robots
                        if not self.confirmed:
                            self.veto(intent, 'Stopped — robot identity/configuration changed')
                else:
                    self.veto(intent, 'Discovery unavailable')
            elif kind == 'release':
                self.grant = self.bound = None
                self.cleanup = False
                if not isinstance(result, Ok):
                    self.status = 'Cleanup unconfirmed — reconnect explicitly'
                    self.closing = True
                else:
                    self.status = 'Stopped — Arm required'
            elif kind in ('acquire', 'renew'):
                if isinstance(result, Ok) and type(result.value) is ClientGrant:
                    # Even a late renewal replaces evidence needed for release.
                    self.grant = result.value
                    if kind == 'acquire':
                        self.confirmed = False
                    self.last_renew = self.started
                    if not self.cleanup:
                        self.status = 'Manual ownership — input held'
                else:
                    self.veto(intent, f'Stopped — {result.code if isinstance(result, Error) else "invalid grant"}')
            elif kind == 'drive' and not isinstance(result, Ok):
                self.veto(intent, f'Stopped — {result.code if isinstance(result, Error) else "drive rejected"}')
        if self.closing:
            self.veto(intent, self.status if self.client.closed else 'Closing — releasing captured owner')
        if self.op is None:
            if self.cleanup:
                if self.grant is not None:
                    self.start('release', self.client.release(self.bound.robot_id, self.grant), intent, now)
                else:
                    self.bound = None
                    self.cleanup = False
            elif self.grant is not None:
                if not self.confirmed:
                    self.last_discovery = now
                    self.start('inventory', self.client.list_robots(), intent, now)
                elif now-self.last_renew >= RENEW_PERIOD:
                    self.start('renew', self.client.renew(self.bound.robot_id, self.grant), intent, now)
                elif now-self.last_discovery >= DISCOVERY_PERIOD:
                    self.last_discovery = now
                    self.start('inventory', self.client.list_robots(), intent, now)
                elif now-self.last_drive >= DRIVE_PERIOD:
                    self.last_drive = now
                    self.start('drive', self.client.drive(self.bound.robot_id, self.grant, intent.velocity), intent, now)
            elif (not self.closing and self.fresh(intent, now) and intent.serial > self.rejected
                  and intent.robot is not None and intent.robot.available
                  and intent.robot in self.robots
                  and (intent.velocity.v_mps or intent.velocity.w_radps)):
                self.serial, self.bound = intent.serial, intent.robot
                self.status = 'Acquiring manual ownership'
                self.start('acquire', self.client.acquire(intent.robot.robot_id), intent, now)
            elif not self.closing and now-self.last_discovery >= DISCOVERY_PERIOD:
                self.last_discovery = now
                self.start('inventory', self.client.list_robots(), intent, now)
        done = self.closing and self.op is None and self.grant is None
        self.publish(View(self.robots, self.status, self.cleanup or self.op is not None and self.kind in ('release', 'acquire'), self.rejected, done))
        return done

    async def run(self):
        try:
            while not await self.tick():
                await asyncio.sleep(TICK)
        finally:
            # Public requests have bounded completion. Do not cancel an assigned
            # robot write just because the GUI has disappeared.
            if self.op is not None:
                await asyncio.gather(self.op, return_exceptions=True)
            await self.client.close()
