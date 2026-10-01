"""Owner-local inert lifecycle; future implementation stays in this domain."""
from rrv2.api.client import RuntimePorts


class RuntimeService:
    def __init__(self, ports: RuntimePorts):
        self.ports = ports

    async def receive_feature(self, event):
        from rrv2.protocol.types import Code, Error
        return Error(Code.UNSUPPORTED)

    async def dispatch_feature(self, request):
        from rrv2.protocol.types import Code, Error
        return Error(Code.UNSUPPORTED)

    async def start(self):
        pass

    async def close(self):
        pass


def create_runtime_service(ports: RuntimePorts) -> RuntimeService:
    return RuntimeService(ports)
