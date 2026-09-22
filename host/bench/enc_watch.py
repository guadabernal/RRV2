#!/usr/bin/env python3
"""Welcome one robot and log its encoder counts every 0.5 s without sending any
motion command, for hand-turn tests (counts per wheel revolution, encoder signs).

    RRV2_FLEET_TOKEN=... python host/bench/enc_watch.py --robot ccac39d9b4dc --seconds 60
"""
import argparse, asyncio, os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import fleet_protocol as w

ap = argparse.ArgumentParser()
ap.add_argument("--robot", required=True)
ap.add_argument("--bind", default="192.168.8.2")
ap.add_argument("--port", type=int, default=7447)
ap.add_argument("--seconds", type=float, default=60)
ap.add_argument("--every", type=float, default=0.5)
a = ap.parse_args()
TOKEN = os.environ["RRV2_FLEET_TOKEN"].encode()
TARGET = int(a.robot, 16)


async def main():
    done = asyncio.get_event_loop().create_future()

    async def handle(reader, writer):
        nonlocal_rid = [None]
        try:
            hello = await w.read_packet(reader, 10)
            rid, sid = hello.robot_id, hello.session_id
            nonlocal_rid[0] = rid
            if rid != TARGET:
                writer.close(); return   # keep waiting for the target robot
            writer.write(w.Packet(w.COMMAND, rid, sid, 1, hello.uptime_ms, w.COMMAND_DATA.pack(w.WELCOME, 0, 0, 0, TOKEN)).encode())
            await writer.drain()
            t0 = time.time(); last = 0; first = None
            while time.time() - t0 < a.seconds:
                pkt = await w.read_packet(reader, 3)
                if pkt.kind != w.STATE: continue
                d = w.unpack_state(pkt.payload)
                if first is None: first = (d["encoder_left"], d["encoder_right"])
                if time.time() - last >= a.every:
                    last = time.time()
                    print("%6.1f s  L=%d R=%d  dL=%+d dR=%+d" % (last - t0, d["encoder_left"], d["encoder_right"],
                                                              d["encoder_left"] - first[0], d["encoder_right"] - first[1]), flush=True)
            writer.write(w.Packet(w.COMMAND, rid, sid, 2, 0, w.COMMAND_DATA.pack(w.STOP, 0, 0, 0, TOKEN)).encode())
            await writer.drain()
        except Exception as e:
            print("error:", repr(e))
        finally:
            writer.close()
        if nonlocal_rid[0] == TARGET and not done.done(): done.set_result(True)

    srv = await asyncio.start_server(handle, a.bind, a.port)
    print("listening; turn the wheels once the counts start printing")
    try:
        await asyncio.wait_for(done, a.seconds + 45)
    except asyncio.TimeoutError:
        print("no robot connected")
    srv.close()


asyncio.run(main())
