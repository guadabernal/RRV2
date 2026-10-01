"""Explicit, default-inert runtime activation through existing immutable ports."""
from dataclasses import dataclass
import ipaddress
import os

from rrv2.api.client import RuntimePorts
from rrv2.protocol.contracts import CAMERA_CAPABILITY
from rrv2.protocol.types import LegacyIdentity, Ok
from .capture import HttpCaptureClient
from .worker import CameraConfig, create_camera_worker
from .http_service import Viewer


@dataclass(frozen=True, slots=True)
class RuntimeOptions:
    enabled: bool = False
    viewer_port: int = 8081
    capture_port: int = 80
    limits: CameraConfig = CameraConfig()

    def __post_init__(self):
        if (type(self.enabled) is not bool or type(self.viewer_port) is not int or not 0 <= self.viewer_port <= 65535
                or type(self.capture_port) is not int or not 1 <= self.capture_port <= 65535
                or type(self.limits) is not CameraConfig):
            raise ValueError('invalid camera runtime options')

    @classmethod
    def environment(cls):
        enabled = os.environ.get('RRV2_CAMERA_FANOUT', '0')
        if enabled not in ('0', '1'):
            raise ValueError('RRV2_CAMERA_FANOUT must be 0 or 1')
        if enabled == '0':
            return cls()  # no parsing/network/subscriptions when disabled
        try:
            return cls(True, int(os.environ.get('RRV2_CAMERA_VIEWER_PORT', '8081')),
                       int(os.environ.get('RRV2_CAMERA_CAPTURE_PORT', '80')))
        except ValueError:
            raise ValueError('invalid camera port option') from None


class RuntimeService:
    def __init__(self, ports: RuntimePorts, options=None, request=None):
        self.ports = ports
        self.options = options if options is not None else RuntimeOptions.environment()
        if type(self.options) is not RuntimeOptions:
            raise ValueError('invalid camera options')
        self.worker = self.viewer = None
        self._request = request
        self._cancel = None
        self._started = self._closed = False
        self._known = {}  # at most the configured worker's bounded robot inventory

    async def start(self):
        if self._closed:
            raise RuntimeError('camera service closed')
        if self._started or not self.options.enabled:
            return
        self._started = True
        self.worker = create_camera_worker(self.options.limits, self._request or HttpCaptureClient())
        self.viewer = Viewer(self.worker, self.options.viewer_port)
        try:
            await self.viewer.start()
            self._cancel = self.ports.subscribe(('registry', 'config'), self._event)
            self._refresh()
        except BaseException:
            await self.close()
            raise

    def _event(self, event):
        if not self._closed:
            try:
                self._refresh(event)
            except Exception:
                self._invalidate()

    def _invalidate(self):
        for key, previous in self._known.items():
            self.worker.disconnect(previous[0].robot_id)
            self._known[key] = (previous[0], None)

    def _refresh(self, event=None):
        # The public snapshot is current registry evidence. Event session equality
        # alone cannot distinguish a delayed disconnect after repeated wire IDs.
        snapshot = self.ports.client.snapshot()
        rows = snapshot.get('robots', ())
        if len(rows) > 16:
            self._invalidate()
            return
        inventory = {row['robot_id']: row for row in rows}
        keys = (event.robot_key,) if event is not None else tuple(inventory)
        for key in keys:
            if key is None:
                continue
            previous = self._known.get(key)
            row = inventory.get(key)
            if row is None or not row.get('connected'):
                if previous:
                    self.worker.disconnect(previous[0].robot_id)
                    self._known[key] = (previous[0], None)
                continue
            # Old cleanup reports disconnected while the replacement is connected.
            if event is not None and event.topic == 'registry' and event.data.get('connected') is False:
                continue
            if event is not None and event.topic == 'registry' and event.data.get('session_id') != row['session_id']:
                continue
            try:
                identity = LegacyIdentity(int(key, 16), row['session_id'])
                peer = str(ipaddress.ip_address(row['peer']))
                profile = self.ports.client.profiles.get(key)
                capable = bool(row['capabilities'] & CAMERA_CAPABILITY) or bool(profile and profile.camera_url)
                config = self.ports.config(key)
                if config is not None and config.readiness == 'active' and not config.resolved['policy']['camera']['enabled']:
                    capable = False
                if not capable:
                    if previous:
                        self.worker.disconnect(identity.robot_id)
                        self._known[key] = (identity, None)
                    continue
                authority = f'[{peer}]' if ':' in peer else peer
                url = f'http://{authority}:{self.options.capture_port}/capture'
                # Every admitted registry registration is a replacement, even for
                # identical wire IDs/URL. Config refresh with equal association is not.
                replacement = event is not None and event.topic == 'registry'
                if replacement or previous is None or previous[:2] != (identity, url):
                    result = self.worker.update_address(identity, url)
                    if not isinstance(result, Ok):
                        continue
                self._known[key] = (identity, url)
            except (ValueError, TypeError, KeyError):
                if previous:
                    self.worker.disconnect(previous[0].robot_id)
                    self._known[key] = (previous[0], None)

    async def close(self):
        self._closed = True
        if self._cancel is not None:
            self._cancel()
            self._cancel = None
        if self.viewer is not None:
            await self.viewer.close()
        if self.worker is not None:
            await self.worker.close()
        self._known.clear()


def create_runtime_service(ports: RuntimePorts) -> RuntimeService:
    return RuntimeService(ports)
