"""Owner-local inert lifecycle; future implementation stays in this domain."""
from rrv2.api.client import RuntimePorts


class RuntimeService:
    def __init__(self, ports: RuntimePorts):
        self.ports = ports

    async def start(self):
        pass

    async def close(self):
        pass


def create_runtime_service(ports: RuntimePorts) -> RuntimeService:
    return RuntimeService(ports)
