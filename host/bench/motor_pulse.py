#!/usr/bin/env python3
"""Welcome one robot over the fleet link and pulse its wheels, reporting the
firmware's applied PWM and the encoder deltas. Robots are refreshed with short
leases exactly as the fleet server would; a STOP follows every pulse.

    RRV2_FLEET_TOKEN=... python host/bench/motor_pulse.py --robot ccac39d9b4dc
    python host/bench/motor_pulse.py --robot ccac39d9b4dc --pwm 60 --pulses L:1,0 R:0,1 B:1,-1

Pulses are NAME:leftsign,rightsign multiplied by --pwm. The robot must be
calibrated only for the fleet server's waypoints; this script drives raw PWM,
so keep the wheels free or the robot supervised.
"""
import argparse, asyncio, os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import fleet_protocol as w

ap = argparse.ArgumentParser()
ap.add_argument("--robot", required=True, help="chip id (hex) to drive; other robots are ignored")
ap.add_argument("--bind", default="192.168.8.2")
ap.add_argument("--port", type=int, default=7447)
ap.add_argument("--pwm", type=int, default=80)
ap.add_argument("--seconds", type=float, default=0.5, help="length of each pulse")
ap.add_argument("--lease", type=int, default=300)
ap.add_argument("--pulses", nargs="+", default=["L:1,0", "R:0,1", "B:1,-1"])
ap.add_argument("--wait", type=float, default=40, help="seconds to wait for the robot")
a = ap.parse_args()
TOKEN = os.environ["RRV2_FLEET_TOKEN"].encode()
TARGET = int(a.robot, 16)


class SkipRobot(Exception):
    pass


async def session(reader, writer):
    hello = await w.read_packet(reader, 10)
    assert hello.kind == w.HELLO
    caps, tok, fw = w.HELLO_DATA.unpack(hello.payload)
    if tok.rstrip(b"\0") != TOKEN:
        raise SkipRobot("token mismatch")
    rid, sid = hello.robot_id, hello.session_id
    if rid != TARGET:
        raise SkipRobot(f"{rid:012x}")
    print(f"robot {rid:012x} fw={fw.rstrip(b'\\0').decode()} motors={bool(caps & 1)} encoders={bool(caps & 2)}")
    seq = 0
    last = {"uptime": hello.uptime_ms, "data": None}
    acks = {}

    def send(op, l=0, r=0, lease=0):
        nonlocal seq
        seq += 1
        writer.write(w.Packet(w.COMMAND, rid, sid, seq, last["uptime"], w.COMMAND_DATA.pack(op, l, r, lease, TOKEN)).encode())
        return seq

    async def pump(until):
        while time.time() < until:
            pkt = await w.read_packet(reader, 2)
            if pkt.kind == w.STATE:
                last["uptime"] = pkt.uptime_ms; last["data"] = w.unpack_state(pkt.payload)
            elif pkt.kind == w.ACK:
                s_, res = w.ACK_DATA.unpack(pkt.payload); acks[s_] = res

    ws = send(w.WELCOME); await writer.drain()
    await pump(time.time() + 0.6)
    d = last["data"]
    print("welcome ack", acks.get(ws), "| encoders", d["encoder_left"], d["encoder_right"])
    for spec in a.pulses:
        name, signs = spec.split(":")
        ls, rs = (int(x) for x in signs.split(","))
        l, r = ls * a.pwm, rs * a.pwm
        e0 = (last["data"]["encoder_left"], last["data"]["encoder_right"])
        t_end = time.time() + a.seconds; applied = set(); drive = []
        while time.time() < t_end:
            drive.append(send(w.DRIVE, l, r, a.lease)); await writer.drain()
            await pump(time.time() + 0.1)
            applied.add((last["data"]["pwm_left"], last["data"]["pwm_right"]))
        st = send(w.STOP); await writer.drain()
        await pump(time.time() + 0.7)
        e1 = (last["data"]["encoder_left"], last["data"]["encoder_right"])
        ok = sum(1 for s_ in drive if acks.get(s_) == 0)
        print(f"{name:4s} L={l:+d} R={r:+d} {a.seconds}s: dL={e1[0]-e0[0]:+d} dR={e1[1]-e0[1]:+d} | applied {sorted(applied)} | acks {ok}/{len(drive)} | stop {acks.get(st)}")
        await asyncio.sleep(0.5)
    send(w.STOP); await writer.drain(); await pump(time.time() + 0.3)


async def main():
    done = asyncio.get_event_loop().create_future()

    async def handle(reader, writer):
        try:
            await session(reader, writer)
        except SkipRobot as e:
            print("ignoring", e); writer.close(); return   # keep waiting for the target robot
        except Exception as e:
            print("session error:", repr(e))
        finally:
            writer.close()
        if not done.done(): done.set_result(True)

    srv = await asyncio.start_server(handle, a.bind, a.port)
    print("listening; waiting for the robot (it retries every 2 s)...")
    try:
        await asyncio.wait_for(done, a.wait)
    except asyncio.TimeoutError:
        print(f"no robot {a.robot} connected in {a.wait:.0f} s")
    srv.close()


asyncio.run(main())
