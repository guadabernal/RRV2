import asyncio
from collections import deque
import hashlib
import json
import math

import fleet_protocol as wire
from rrv2.config.schema import canonical_bytes
from rrv2.protocol.contracts import Frame, Offer, decode_offer, LIFECYCLE_FEATURE
from rrv2.protocol.config_transaction import encode_request as encode_config
from rrv2.protocol.features import ConfigRequest, RequestMeta
from rrv2.protocol.lifecycle import LifecycleRequest, RequestId
from rrv2.protocol.lifecycle_wire import encode_request, decode_event
from rrv2.protocol.types import Identity
from rrv2.simulation.proxy import read_frame

TOKEN = b'0' * 32


def floor_ranges():
    values = []
    for zone in range(64):
        elevation = (zone % 8 - 3.5) * math.pi / 4 / 8
        distance = .045 / -math.sin(elevation) if elevation < 0 else 1.
        values.append(round(1000 * (distance if distance <= 1.2 else 1.)))
    return tuple(values)


class NativeDriver:
    def __init__(self):
        self.frames = deque(maxlen=256)
        self.writer = self.listener = None
        self.identity = None
        self.seq = 0
        self.task = None
        self._ready = asyncio.Event()

    async def start(self):
        self.listener = await asyncio.start_server(self._accept, '127.0.0.1', 0, limit=8192)
        return self.listener.sockets[0].getsockname()[1]

    async def _accept(self, reader, writer):
        if self.writer is not None:
            writer.close()
            return
        self.writer = writer
        self.task = asyncio.current_task()
        self._ready.set()
        try:
            while True:
                self.frames.append(await read_frame(reader))
        except (OSError, asyncio.IncompleteReadError):
            pass

    async def until(self, predicate, timeout=3):
        async with asyncio.timeout(timeout):
            while not predicate():
                await asyncio.sleep(.002)
        return predicate()

    async def frame(self, kind, payload, version=2):
        await self._ready.wait()
        self.seq += 1
        identity = self.identity
        frame = Frame(kind, identity.robot_id, identity.session_id, self.seq, 0, payload,
                      version, identity.boot_id if version == 2 else 0)
        self.writer.write(frame.encode())
        await self.writer.drain()
        return self.seq

    async def negotiate(self):
        await self.until(lambda: any(f.kind == wire.HELLO for f in self.frames))
        hello = next(f for f in self.frames if f.kind == wire.HELLO)
        self.identity = Identity(hello.robot_id, 1, hello.session_id)
        for op in (wire.WELCOME, wire.STOP):
            await self.frame(wire.COMMAND, wire.COMMAND_DATA.pack(op, 0, 0, 0, TOKEN), 1)
        await self.frame(wire.COMMAND, b'\x06' + TOKEN + Offer(2, 2, 15 | LIFECYCLE_FEATURE).encode(), 1)
        await self.until(lambda: any(f.kind == 8 for f in self.frames))
        offer = next(f for f in self.frames if f.kind == 8)
        self.identity = Identity(offer.robot_id, offer.boot_id, offer.session_id)
        assert decode_offer(offer.payload).supported == 15 | LIFECYCLE_FEATURE
        seq = await self.frame(8, offer.payload)
        await self.ack(seq)

    async def ack(self, seq):
        return await self.until(lambda: next((f for f in self.frames if f.kind == 4
            and int.from_bytes(f.payload[:4], 'little') == seq), None))

    async def lifecycle(self, action, number, **kwargs):
        request = LifecycleRequest(self.identity, action, RequestId(number.to_bytes(16, 'little')), **kwargs)
        raw = bytearray(encode_request(request)); raw[1:33] = TOKEN
        await self.frame(14, bytes(raw))
        return await self.until(lambda: next((decode_event(f.payload, self.identity) for f in self.frames
            if f.kind == 14 and decode_event(f.payload, self.identity).id == request.id), None))

    async def configure(self, path):
        document = json.loads(path.read_bytes())
        document['identity']['robot_key'] = f'{self.identity.robot_id:012x}'
        canonical = canonical_bytes(document)
        digest = hashlib.sha256(canonical).digest()
        meta = RequestMeta(self.identity, 0)
        requests = [ConfigRequest(meta, 'begin', 1, len(canonical), 1, digest)]
        requests += [ConfigRequest(meta, 'chunk', 1, offset=offset, data=canonical[offset:offset + 4051])
                     for offset in range(0, len(canonical), 4051)]
        requests += [ConfigRequest(meta, 'commit', 1, hash=digest)]
        for request in requests:
            payload = bytearray(encode_config(request)); payload[9:41] = TOKEN
            seq = await self.frame(9, bytes(payload))
        await self.until(lambda: any(f.kind == 9 for f in self.frames))
        return document

    async def close(self):
        if self.writer:
            self.writer.close()
            await self.writer.wait_closed()
        if self.task:
            await self.task
        if self.listener:
            self.listener.close()
            await self.listener.wait_closed()
