"""One serial capture loop per robot; all methods run on its owning event loop."""
import asyncio
from dataclasses import dataclass, field
import time

from rrv2.protocol.types import Code, Error, Identity, LegacyIdentity, Ok, uint
from .capture import CaptureClient, capture_address
from .fanout import LatestFrames, Subscription
from .frames import Jpeg, MAX_JPEG_BYTES, U64_MAX


@dataclass(frozen=True, slots=True)
class CameraConfig:
    max_robots: int = 16
    max_clients: int = 8
    max_bytes: int = MAX_JPEG_BYTES
    interval_ms: int = 1000
    timeout_ms: int = 2000

    def __post_init__(self):
        for value, low, high in ((self.max_robots, 1, 16), (self.max_clients, 1, 16),
                                 (self.max_bytes, 4, MAX_JPEG_BYTES), (self.interval_ms, 500, 1000),
                                 (self.timeout_ms, 500, 5000)):
            if type(value) is not int or not low <= value <= high:
                raise ValueError('invalid host camera budget')


@dataclass(frozen=True, slots=True)
class HostCameraHealth:
    identity: Identity | LegacyIdentity | None
    generation: int
    state: str
    inflight: bool
    subscribers: int
    frames: int
    failures: int
    dropped: int
    last_frame_ns: int | None
    next_retry_ns: int | None
    last_reason: Code | None

    def __post_init__(self):
        if self.identity is not None and type(self.identity) not in (Identity, LegacyIdentity):
            raise ValueError('invalid camera association')
        for value in (self.generation, self.frames, self.failures, self.dropped):
            uint(value, 64)
        uint(self.subscribers, 16)
        if (self.subscribers > 16 or type(self.inflight) is not bool
                or self.state not in ('idle', 'capturing', 'backoff', 'offline', 'closed')
                or self.last_reason is not None and type(self.last_reason) is not Code):
            raise ValueError('invalid host health')
        for value in (self.last_frame_ns, self.next_retry_ns):
            if value is not None:
                uint(value, 64)


@dataclass(frozen=True, slots=True)
class _Binding:
    identity: Identity | LegacyIdentity
    url: str
    generation: int


@dataclass
class _Robot:
    store: LatestFrames
    binding: _Binding | None = None
    identity: Identity | LegacyIdentity | None = None
    generation: int = 0
    task: asyncio.Task | None = None
    wake: asyncio.Event = field(default_factory=asyncio.Event)
    state: str = 'offline'
    inflight: bool = False
    frames: int = 0
    failures: int = 0
    last_frame_ns: int | None = None
    next_retry_ns: int | None = None
    last_reason: Code | None = None
    last_id: int = 0
    streak: int = 0
    rebind_cancel: bool = False
    started: bool = False


class CameraWorker:
    def __init__(self, config: CameraConfig, request: CaptureClient, *, clock=time.monotonic_ns, sleep=asyncio.sleep):
        if type(config) is not CameraConfig or not callable(getattr(request, 'capture', None)):
            raise ValueError('invalid camera worker inputs')
        self.config, self.request = config, request
        self._clock, self._sleep = clock, sleep
        self._robots = {}
        self._generation = 0
        self._closed = False

    def update_address(self, identity, url):
        if self._closed:
            return Error(Code.CLOSED)
        try:
            if type(identity) not in (Identity, LegacyIdentity):
                return Error(Code.INVALID)
            capture_address(url)
        except (ValueError, TypeError):
            return Error(Code.INVALID)
        robot = self._robots.get(identity.robot_id)
        if self._generation == U64_MAX:
            if robot is not None:
                self.disconnect(identity.robot_id, Code.FULL)
            return Error(Code.FULL)
        if robot is None:
            if len(self._robots) == self.config.max_robots:
                return Error(Code.FULL)
            robot = _Robot(LatestFrames(self.config.max_clients, self.config.max_bytes))
            self._robots[identity.robot_id] = robot
        self._generation += 1
        robot.identity, robot.generation = identity, self._generation
        robot.binding = _Binding(identity, url, robot.generation)
        robot.store.clear()
        robot.last_frame_ns = robot.next_retry_ns = robot.last_reason = None
        robot.last_id = robot.streak = 0
        robot.state = 'idle'
        # Retire the awaited old request in the same loop; never spawn a replacement
        # capture alongside a cancelling one (including repeated identical bindings).
        if robot.task is None:
            self._launch(robot)
        else:
            robot.rebind_cancel = True
            robot.task.cancel()
        robot.wake.set()
        return Ok(None)

    def _launch(self, robot):
        robot.rebind_cancel = False
        robot.started = False
        task = robot.task = asyncio.create_task(self._run(robot), name='camera-capture')
        def finished(done):
            if robot.task is not done:
                return
            robot.task = None
            if done.cancelled():
                if not self._closed and robot.rebind_cancel and not robot.started and robot.binding is not None:
                    self._launch(robot)  # our cancellation before the coroutine first ran
                elif not self._closed and not robot.rebind_cancel:
                    self.disconnect(robot.identity.robot_id, Code.FAILED)
            elif done.exception() is not None and not self._closed:
                self.disconnect(robot.identity.robot_id, Code.FAILED)
        task.add_done_callback(finished)

    def disconnect(self, robot_id, reason=Code.NOT_READY):
        robot = self._robots.get(robot_id)
        if robot is not None:
            robot.binding = None
            robot.store.clear()
            robot.last_frame_ns = robot.next_retry_ns = None
            robot.last_reason, robot.state = reason, 'offline'
            if robot.task is not None:
                robot.rebind_cancel = True
                robot.task.cancel()

    def subscribe(self, robot_id):
        if self._closed:
            return Subscription(reason=Code.CLOSED)
        robot = self._robots.get(robot_id)
        if robot is None:
            return Subscription(reason=Code.NOT_READY)
        sub = robot.store.subscribe()
        robot.wake.set()
        return sub

    def health(self, robot_id):
        robot = self._robots.get(robot_id)
        if robot is None:
            return HostCameraHealth(None, 0, 'offline', False, 0, 0, 0, 0, None, None, Code.NOT_READY)
        return HostCameraHealth(robot.identity, robot.generation, robot.state, robot.inflight,
                                robot.store.subscribers, robot.frames, robot.failures, robot.store.dropped,
                                robot.last_frame_ns, robot.next_retry_ns, robot.last_reason)

    def robot_ids(self):
        return tuple(sorted(self._robots))

    async def _run(self, robot):
        robot.started = True
        while not self._closed:
            try:
                robot.rebind_cancel = False
                binding = robot.binding
                if binding is None or not robot.store.subscribers:
                    robot.state = 'offline' if binding is None else 'idle'
                    robot.next_retry_ns = None
                    robot.wake.clear()
                    await robot.wake.wait()
                    continue
                started = self._clock()
                deadline = started + self.config.timeout_ms * 1_000_000
                robot.inflight, robot.state = True, 'capturing'
                robot.next_retry_ns = None
                try:
                    async with asyncio.timeout(self.config.timeout_ms / 1000):
                        result = await self.request.capture(binding.identity, binding.url, deadline, self.config.max_bytes)
                except TimeoutError:
                    result = Error(Code.TIMEOUT)
                except Exception:
                    result = Error(Code.FAILED)
                finally:
                    robot.inflight = False
                if self._closed or robot.binding is not binding:
                    continue  # old callback cannot change current health or subscribers
                now = self._clock()
                if type(result) is Ok:
                    f = result.value
                    if (type(f) is not Jpeg or f.identity != binding.identity or len(f.content) > self.config.max_bytes
                            or not started <= f.received_ns <= min(now, deadline)):
                        result = Error(Code.INVALID)
                    elif now > deadline:
                        result = Error(Code.TIMEOUT)
                    elif f.frame_id <= robot.last_id:
                        result = Error(Code.STALE)
                elif type(result) is not Error:
                    result = Error(Code.FAILED)
                if isinstance(result, Ok):
                    robot.store.publish(result.value)
                    robot.last_id, robot.last_frame_ns = result.value.frame_id, result.value.received_ns
                    robot.frames = min(U64_MAX, robot.frames + 1)
                    robot.streak, robot.last_reason, robot.state = 0, None, 'idle'
                    delay = self.config.interval_ms / 1000
                else:
                    robot.failures = min(U64_MAX, robot.failures + 1)
                    robot.streak = min(5, robot.streak + 1)
                    robot.last_reason, robot.state = result.code, 'backoff'
                    delay = (1, 2, 4, 8, 30)[robot.streak - 1]
                robot.next_retry_ns = now + int(delay * 1e9)
                await self._sleep(delay)  # completion-based spacing: no catch-up bursts
            except asyncio.CancelledError:
                if self._closed or not robot.rebind_cancel:
                    raise
                asyncio.current_task().uncancel()
                # Replacement/disconnect cancel the same loop, then it rechecks demand.
                continue
        robot.inflight = False

    async def close(self):
        self._closed = True
        tasks = []
        for robot in self._robots.values():
            robot.binding = None
            robot.store.close()
            robot.state, robot.next_retry_ns = 'closed', None
            if robot.task is not None:
                robot.task.cancel()
                tasks.append(robot.task)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        for robot in self._robots.values():
            robot.task = None
            robot.inflight = False


def create_camera_worker(config, request):
    return CameraWorker(config, request)
