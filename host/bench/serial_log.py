#!/usr/bin/env python3
"""Read a robot's USB port for a while, optionally sending one command first.

Works with the bench sketches (plain text at 115200) and with the robot
firmware (COBS-framed binary at 921600): binary frames are reduced to their
printable runs so log lines and ACKs stay readable.

    python host/bench/serial_log.py /dev/cu.usbmodem101 --baud 921600 --seconds 20 --send BANNER
"""
import argparse, re, sys, time
import serial

ap = argparse.ArgumentParser()
ap.add_argument("port")
ap.add_argument("--baud", type=int, default=115200)
ap.add_argument("--seconds", type=float, default=10)
ap.add_argument("--send", help="line to send 2 s after opening (the open resets the ESP32)")
ap.add_argument("--after", type=float, default=2.0, help="seconds to wait before sending")
ap.add_argument("--grep", help="only print lines matching this regex")
ap.add_argument("--raw", action="store_true", help="print bytes as text without frame filtering")
a = ap.parse_args()

s = serial.Serial()
s.port, s.baudrate, s.timeout = a.port, a.baud, 0.2
s.dtr = s.rts = False
s.open()
t0 = time.time(); sent = False; buf = b""; seen = set()
while time.time() - t0 < a.seconds:
    if a.send and not sent and time.time() - t0 >= a.after:
        s.write((a.send + "\n").encode()); s.flush(); sent = True
    buf += s.read(65536)
    if a.raw:
        sys.stdout.write(buf.decode(errors="replace")); sys.stdout.flush(); buf = b""
        continue
    lines = re.findall(rb"[\x20-\x7e]{4,}", buf)
    buf = buf[-64:]
    for m in lines:
        line = m.decode(errors="replace")
        if line in seen: continue
        seen.add(line)
        if a.grep and not re.search(a.grep, line): continue
        print(line); sys.stdout.flush()
s.close()
