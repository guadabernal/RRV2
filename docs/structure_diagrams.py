"""Draws the diagrams in docs/structure.html.

    python docs/structure_diagrams.py

Each diagram is laid out by hand on a grid here, written as SVG, and put into
docs/structure.html between <!-- diagram:name --> and <!-- /diagram:name -->. Edit the
coordinates and labels below, run the script, reload the page. Standard library only.
"""
from __future__ import annotations

from pathlib import Path
import re

INK, MUTED, LINE = "#1d232b", "#5d6874", "#6b7682"
FILL = dict(robot=("#e8f1fb", "#9cbfe3"), pc=("#eef7ee", "#9fcca3"), hw=("#fbf3e4", "#e0c48a"),
            file=("#f3eefb", "#b9a3dc"), plain=("#fff", "#9aa4ae"), queue=("#fff", "#6b7682"),
            bad=("#fbe9e7", "#e3a69b"), ok=("#eef7ee", "#9fcca3"), note=("#fbf3e4", "#e0c48a"))
FONT = 'system-ui, -apple-system, "Segoe UI", sans-serif'


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def width_of(text: str, size: float) -> float:
    return len(text) * size * 0.53 + 2


class Diagram:
    def __init__(self, name: str, width: int, height: int, label: str):
        self.name, self.w, self.h, self.title = name, width, height, label
        self.nodes: dict[str, tuple[float, float, float, float]] = {}
        self.back: list[str] = []      # lanes, drawn first
        self.body: list[str] = []

    # ---- shapes ----
    def lane(self, x, y, w, h, title="", title_at="left"):
        fill, stroke = "#f6f7f9", "#d6dbe1"
        self.back.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{fill}" stroke="{stroke}"/>')
        if title:
            tx, anchor = (x + 12, "start") if title_at == "left" else (x + w - 12, "end")
            self.back.append(f'<text x="{tx}" y="{y + 18}" font-size="13" font-weight="600" fill="{MUTED}" text-anchor="{anchor}">{esc(title)}</text>')

    def box(self, id, x, y, w, h, title, *sub, kind="plain", dashed=False, rx=6, shape="rect"):
        self.nodes[id] = (x, y, w, h)
        fill, stroke = FILL[kind]
        dash = ' stroke-dasharray="5 3"' if dashed else ""
        if shape == "cyl":
            ry = 7
            self.body.append(
                f'<path d="M{x},{y + ry} a{w / 2},{ry} 0 0 1 {w},0 v{h - 2 * ry} a{w / 2},{ry} 0 0 1 -{w},0 z" fill="{fill}" stroke="{stroke}"/>'
                f'<path d="M{x},{y + ry} a{w / 2},{ry} 0 0 0 {w},0" fill="none" stroke="{stroke}"/>')
        elif shape == "round":
            self.body.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{h / 2}" fill="{fill}" stroke="{stroke}"{dash}/>')
        else:
            self.body.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}"{dash}/>')
        lines = [(title, 13, 600, INK)] + [(s, 12, 400, MUTED) for s in sub]
        lh = [16 if size == 13 else 15 for _, size, _, _ in lines]
        total = sum(lh)
        cy = y + h / 2 - total / 2
        for (text, size, weight, color), step in zip(lines, lh):
            cy += step
            self.body.append(f'<text x="{x + w / 2}" y="{cy - 4}" font-size="{size}" font-weight="{weight}" fill="{color}" text-anchor="middle">{esc(text)}</text>')

    def text(self, x, y, s, size=12, color=MUTED, anchor="start", weight=400):
        self.body.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{color}" text-anchor="{anchor}">{esc(s)}</text>')

    def dot(self, x, y, end=False):
        if end:
            self.body.append(f'<circle cx="{x}" cy="{y}" r="7" fill="#fff" stroke="{INK}"/><circle cx="{x}" cy="{y}" r="4" fill="{INK}"/>')
        else:
            self.body.append(f'<circle cx="{x}" cy="{y}" r="6" fill="{INK}"/>')

    # ---- edges ----
    def port(self, ref: str):
        """'id', 'id.r', 'id.r@0.3' -> (x, y, side)."""
        m = re.fullmatch(r"(\w+)(?:\.([lrtb]))?(?:@([\d.]+))?", ref)
        id, side, frac = m.group(1), m.group(2), float(m.group(3) or 0.5)
        x, y, w, h = self.nodes[id]
        if side is None:
            return x + w / 2, y + h / 2, None
        if side == "l":
            return x, y + h * frac, side
        if side == "r":
            return x + w, y + h * frac, side
        if side == "t":
            return x + w * frac, y, side
        return x + w * frac, y + h, side

    def route(self, a: str, b: str):
        ax, ay, sa = self.port(a)
        bx, by, sb = self.port(b)
        if sa is None or sb is None:       # pick sides from the relative position
            xa, ya, wa, ha = self.nodes[re.match(r"\w+", a).group(0)]
            xb, yb, wb, hb = self.nodes[re.match(r"\w+", b).group(0)]
            if xb >= xa + wa:
                sa, sb = sa or "r", sb or "l"
            elif xb + wb <= xa:
                sa, sb = sa or "l", sb or "r"
            elif yb >= ya + ha:
                sa, sb = sa or "b", sb or "t"
            else:
                sa, sb = sa or "t", sb or "b"
            ax, ay, _ = self.port(f"{re.match(r'\w+', a).group(0)}.{sa}" + (a[a.index('@'):] if '@' in a else ''))
            bx, by, _ = self.port(f"{re.match(r'\w+', b).group(0)}.{sb}" + (b[b.index('@'):] if '@' in b else ''))
        horizontal = {"l", "r"}
        if sa in horizontal and sb in horizontal:
            if abs(ay - by) < 1:
                return [(ax, ay), (bx, by)]
            mx = (ax + bx) / 2
            return [(ax, ay), (mx, ay), (mx, by), (bx, by)]
        if sa not in horizontal and sb not in horizontal:
            if abs(ax - bx) < 1:
                return [(ax, ay), (bx, by)]
            my = (ay + by) / 2
            return [(ax, ay), (ax, my), (bx, my), (bx, by)]
        if sa in horizontal:
            return [(ax, ay), (bx, ay), (bx, by)]
        return [(ax, ay), (ax, by), (bx, by)]

    def edge(self, a, b, label=None, *, dotted=False, pts=None, lpos=None, loff=(0, 0), anchor="middle",
             arrow=True, bg=True, start_arrow=False):
        pts = pts or self.route(a, b)
        d = "M" + " L".join(f"{x},{y}" for x, y in pts)
        dash = ' stroke-dasharray="4 3"' if dotted else ""
        end = f' marker-end="url(#ar-{self.name})"' if arrow else ""
        start = f' marker-start="url(#ar-{self.name})"' if start_arrow else ""
        self.body.append(f'<path d="{d}" fill="none" stroke="{LINE}" stroke-width="1.4"{dash}{end}{start}/>')
        if label:
            if lpos is None:
                seg = max(zip(pts, pts[1:]), key=lambda s: abs(s[1][0] - s[0][0]) + abs(s[1][1] - s[0][1]))
                lx, ly = (seg[0][0] + seg[1][0]) / 2, (seg[0][1] + seg[1][1]) / 2
                lpos = (lx, ly + 4)
            self.label(lpos[0] + loff[0], lpos[1] + loff[1], label, anchor=anchor, bg=bg)

    def label(self, x, y, text, anchor="middle", bg=True, size=12, color=MUTED):
        lines = text.split("\n")
        if bg:
            w = max(width_of(s, size) for s in lines) + 6
            h = 14 * len(lines) + 2
            bx = x - w / 2 if anchor == "middle" else x - 3 if anchor == "start" else x - w + 3
            self.body.append(f'<rect x="{bx}" y="{y - 11}" width="{w}" height="{h}" fill="#fff" fill-opacity="0.92"/>')
        for i, s in enumerate(lines):
            self.body.append(f'<text x="{x}" y="{y + 14 * i}" font-size="{size}" fill="{color}" text-anchor="{anchor}">{esc(s)}</text>')

    def svg(self) -> str:
        parts = [f'<svg viewBox="0 0 {self.w} {self.h}" role="img" aria-label="{esc(self.title)}" font-family=\'{FONT}\'>',
                 f'<defs><marker id="ar-{self.name}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                 f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{LINE}"/></marker></defs>']
        return "\n".join(parts + self.back + self.body + ["</svg>"])


# ---------------------------------------------------------------------------
def system() -> Diagram:
    d = Diagram("system", 1000, 400, "Robots, router and PC")
    d.lane(20, 20, 260, 360, "Robot: XIAO ESP32-S3, firmware/")
    d.box("sens", 40, 60, 220, 60, "Sensors", "3 × ToF at 10 Hz, IMU at 100 Hz", "sensors.cpp, imu_wt901.cpp", kind="robot")
    d.box("link", 40, 160, 220, 60, "Link", "packets out, commands in", "main.cpp loop, net.cpp", kind="robot")
    d.box("mot", 40, 260, 220, 60, "Motors", "lease, speed loop, encoders", "motors.cpp", kind="robot")
    d.edge("sens.b", "link.t", "frames", loff=(28, 0))
    d.edge("link.b", "mot.t", "drive", loff=(26, 0))
    d.edge("mot.r@0.5", "link.r@0.5", "counts", dotted=True, pts=[(260, 290), (272, 290), (272, 190), (260, 190)], lpos=(278, 268), anchor="start", bg=False)

    d.box("router", 460, 160, 140, 60, "Router", "192.168.8.1", "2.4 GHz Wi-Fi, DHCP", kind="hw")
    d.edge("link.r@0.2", "router.l@0.2", "STATE, TOF, IMU, LOG, ACK", lpos=(360, 164))
    d.edge("router.l@0.8", "link.r@0.8", "COMMAND, 300 ms leases", lpos=(360, 228))

    d.lane(640, 20, 340, 360, "PC: 192.168.8.2")
    d.box("fleet", 660, 60, 300, 60, "Robot link", "rrv2/link/fleet.py: TCP server on 7447", "keeps each robot's latest STATE, TOF, IMU", kind="pc")
    d.box("tool", 660, 150, 300, 60, "web/server.py", "one server, port 8000", "Test tab and Explore tab", kind="pc")
    d.box("page", 660, 240, 140, 50, "Browser page", "polls JSON and PNGs", kind="pc")
    d.box("ex", 820, 240, 140, 50, "rrv2/explore/", "mission, a runner each", kind="pc")
    d.box("cap", 660, 320, 140, 44, "Runs", "<project>/data/runs/", kind="file", shape="cyl")
    d.box("replay", 820, 320, 140, 44, "dust/, shape/", "analysis, figures", kind="pc")
    d.edge("router.r", "fleet.l", "cable", pts=[(600, 190), (640, 190)], lpos=(620, 180), bg=False)
    d.edge("fleet.b@0.5", "tool.t@0.5")
    d.edge("tool.b@0.23", "page.t")
    d.edge("tool.b@0.77", "ex.t")
    d.edge("fleet.l@0.5", "cap.l", "--record", dotted=True, pts=[(660, 90), (648, 90), (648, 342), (660, 342)], lpos=(648, 232), anchor="middle")
    d.edge("cap.r", "replay.l")
    return d


def firmware() -> Diagram:
    d = Diagram("firmware", 1000, 410, "Firmware tasks, queues and timer")
    d.box("tof", 20, 60, 120, 52, "3 × VL53L5CX", "8×8 zones, 10 Hz", kind="hw")
    d.box("imu", 20, 150, 120, 52, "WT901 IMU", "100 Hz", kind="hw")
    d.box("st", 180, 60, 170, 52, "task sensors", "sensors.cpp, core 1", kind="robot")
    d.box("it", 180, 150, 170, 52, "task imu", "plus boards only", kind="robot")
    d.box("tq", 390, 66, 120, 40, "tofQueue · 6", kind="queue", dashed=True)
    d.box("lq", 390, 121, 120, 40, "logQueue · 16", kind="queue", dashed=True)
    d.box("iq", 390, 176, 120, 40, "imuQueue · 8", kind="queue", dashed=True)
    d.box("loop", 550, 60, 120, 156, "loop()", "main.cpp", "≤ 3 TOF, ≤ 4 IMU,", "1 LOG per pass", kind="robot")
    d.box("net", 710, 60, 120, 156, "net.cpp", "Wi-Fi, TCP, OTA", "STATE every 50 ms", "8 KB tx buffer", kind="robot")
    d.box("pc", 890, 60, 90, 156, "PC", "fleet.py", "192.168.8.2", "port 7447", kind="hw")
    d.box("enc", 20, 310, 120, 52, "2 encoders", "interrupt per edge", kind="hw")
    d.box("mo", 180, 300, 230, 72, "motors.cpp", "10 ms timer: lease, speed loop", "fault after 300 ms opposed", kind="robot")
    d.box("drv", 450, 310, 120, 52, "DRV8410", "20 kHz PWM", kind="hw")

    d.edge("tof.r", "st.l", "I2C 1", loff=(0, -6), bg=False)
    d.edge("imu.r", "it.l", "I2C 2", loff=(0, -6), bg=False)
    d.edge("st.r", "tq.l")
    d.edge("st.b@0.5", "lq.l", "log lines", pts=[(265, 112), (265, 141), (390, 141)], lpos=(330, 135), bg=False)
    d.edge("it.r", "iq.l")
    d.edge("tq.r", "loop.l@0.166")
    d.edge("lq.r", "loop.l@0.52")
    d.edge("iq.r", "loop.l@0.87")
    d.edge("loop.r", "net.l", "send", loff=(0, -6), bg=False)
    d.edge("net.r@0.3", "pc.l@0.3", "packets", loff=(0, -6), bg=False)
    d.edge("pc.l@0.7", "net.r@0.7", "COMMAND", loff=(-6, 14), bg=False)
    d.edge("net.t", "st.t", "sensors on / off", dotted=True, pts=[(770, 60), (770, 36), (265, 36), (265, 60)], lpos=(518, 30))
    d.edge("net.b@0.5", "mo.t@0.5", "drive, stop, config", pts=[(770, 216), (770, 252), (295, 252), (295, 300)], lpos=(532, 246))
    d.edge("mo.t@0.8", "net.b@0.3", "counts, pwm", dotted=True, pts=[(364, 300), (364, 274), (746, 274), (746, 216)], lpos=(555, 282))
    d.edge("enc.r", "mo.l", "counts", loff=(0, -6), bg=False)
    d.edge("mo.r", "drv.l")
    return d


def link() -> Diagram:
    d = Diagram("link", 1000, 640, "One session on the link")
    R, F, A = 190, 560, 880
    for x, name, sub in ((R, "Robot", "net.cpp"), (F, "PC", "fleet.py"), (A, "Website", "Test or Explore tab")):
        d.box(name, x - 75, 20, 150, 40, name, sub, kind="robot" if x == R else "pc")
        d.body.append(f'<line x1="{x}" y1="60" x2="{x}" y2="{d.h - 10}" stroke="{LINE}" stroke-dasharray="3 3"/>')

    def msg(y, a, b, text, dashed=False):
        dash = ' stroke-dasharray="4 3"' if dashed else ""
        d.body.append(f'<path d="M{a},{y} L{b},{y}" fill="none" stroke="{LINE}" stroke-width="1.4"{dash} marker-end="url(#ar-link)"/>')
        d.label((a + b) / 2, y - 6, text, bg=False, color=INK)

    def note(y, x, text, w=None, anchor="middle"):
        w = w or width_of(text, 12) + 16
        bx = x - w / 2 if anchor == "middle" else x
        d.body.append(f'<rect x="{bx}" y="{y - 11}" width="{w}" height="22" rx="4" fill="{FILL["note"][0]}" stroke="{FILL["note"][1]}"/>')
        d.body.append(f'<text x="{bx + w / 2}" y="{y + 4}" font-size="12" fill="{INK}" text-anchor="middle">{esc(text)}</text>')

    def frame(y0, y1, x0, x1, title):
        d.back.append(f'<rect x="{x0}" y="{y0}" width="{x1 - x0}" height="{y1 - y0}" fill="#f6f7f9" stroke="#d6dbe1" stroke-dasharray="4 3"/>')
        d.back.append(f'<text x="{x0 + 8}" y="{y0 + 15}" font-size="12" font-weight="600" fill="{MUTED}">{esc(title)}</text>')

    msg(95, R, F, "TCP connect, retried every 1 s")
    msg(125, R, F, "HELLO: capabilities, token, build stamp")
    note(150, F, "new Robot; a rebooted robot replaces its old socket")
    msg(185, F, R, "WELCOME, echoing the HELLO uptime")
    msg(215, F, R, "CONFIG: wheel and encoder signs, gains, minimum pwm")
    msg(245, R, F, "ACK after every command: sequence, result", dashed=True)
    note(270, R, "no WELCOME within 5 s: drop and redial")
    frame(290, 400, 100, 650, "while connected")
    msg(325, R, F, "STATE every 50 ms: encoders, pwm, RSSI, flags, heap")
    msg(355, R, F, "TOF at 10 Hz per sensor, IMU at about 50 Hz, LOG lines")
    msg(385, F, R, "SENSORS = 1 every 1 s: keepalive, keeps ranging")
    note(425, R, "5 s without a PC packet, or a send stalled 1.5 s: drop and redial")
    note(425, F + 60, "3 s without a packet: robot dropped")
    msg(465, A, F, "drive_speed(left, right): a held key or a runner step")
    msg(495, F, R, "DRIVE_SPEED, lease 300 ms, uptime = the last STATE's")
    frame(508, 592, 100, 650, "every 100 ms, while drive_speed is repeated within 0.3 s")
    msg(552, F, R, "DRIVE_SPEED again, lease 300 ms")
    msg(580, R, F, "ACK", dashed=True)
    msg(614, F, R, "STOP: not repeated within 0.3 s, or stop pressed")
    note(632, R + 100, "a lease that ends with no new command: the motor timer coasts the wheels")
    return d


def guard() -> Diagram:
    d = Diagram("guard", 1000, 560, "How a command is judged")
    X, W = 60, 300
    d.box("c", 110, 20, 200, 40, "COMMAND arrives")
    d.box("q1", X, 90, W, 46, "robot id, session, token and size match?")
    d.box("q2", X, 160, W, 46, "sequence newer than the last one?")
    d.box("op", X, 230, W, 46, "which op?")
    d.box("q3", X, 320, W, 46, "wheels in range, lease 50 to 350 ms?")
    d.box("q4", X, 390, W, 46, "motors fitted and no OTA running?")
    d.box("q5", X, 460, W, 46, "uptime stamp within 500 ms of now?")
    d.box("okd", X, 520, W, 36, "OK: drive, the lease starts", kind="ok")
    d.box("u1", 400, 90, 130, 46, "UNAUTHORIZED", kind="bad")
    d.box("e1", 400, 160, 130, 46, "EXPIRED", kind="bad")
    d.box("i3", 400, 320, 130, 46, "INVALID", kind="bad")
    d.box("n4", 400, 390, 130, 46, "NO_MOTORS", kind="bad")
    d.box("e5", 400, 460, 130, 46, "EXPIRED", kind="bad")
    d.box("oks", 700, 230, 150, 40, "OK: stop", kind="ok")
    d.box("okw", 700, 290, 150, 40, "OK: session welcomed", kind="ok")
    d.box("u2", 700, 350, 150, 40, "UNAUTHORIZED", kind="bad")
    d.box("qv", 700, 410, 150, 46, "values valid?")
    d.box("oka", 700, 480, 150, 40, "OK: applied", kind="ok")
    d.box("iv", 880, 410, 100, 46, "INVALID", kind="bad")

    d.edge("c.b", "q1.t")
    for q, nxt, out in (("q1", "q2", "u1"), ("q2", "op", "e1")):
        d.edge(f"{q}.r", f"{out}.l", "no", loff=(0, -6), bg=False)
        d.edge(f"{q}.b", f"{nxt}.t", "yes", lpos=(X + W / 2 + 8, 153 + (0 if q == "q1" else 70)), anchor="start", bg=False)
    d.edge("op.b", "q3.t", "DRIVE, DRIVE_SPEED", lpos=(X + W / 2 + 8, 295), anchor="start", bg=False)
    for q, nxt, out in (("q3", "q4", "i3"), ("q4", "q5", "n4"), ("q5", "okd", "e5")):
        d.edge(f"{q}.r", f"{out}.l", "no", loff=(0, -6), bg=False)
        y = d.nodes[q][1] + 46
        d.edge(f"{q}.b", f"{nxt}.t", "yes", lpos=(X + W / 2 + 8, y + 17), anchor="start", bg=False)
    trunk = 560
    for i, (target, text) in enumerate((("oks", "STOP, at any time"), ("okw", "WELCOME"), ("u2", "others before WELCOME"), ("qv", "SENSORS, CONFIG"))):
        y = 250 + 60 * i + (3 if target == "qv" else 0)
        pts = [(X + W, 253), (trunk, 253)] if i == 0 else [(trunk, 253), (trunk, y)]
        pts = pts + [(trunk, y), (700, y)] if i == 0 else pts + [(700, y)]
        d.edge("op.r", f"{target}.l", text, pts=pts, lpos=(630, y - 8), bg=False)
    d.edge("qv.r", "iv.l", "no", loff=(0, -6), bg=False)
    d.edge("qv.b", "oka.t", "yes", lpos=(783, 473), anchor="start", bg=False)
    d.text(400, 540, "Anything but OK stops the motors. The ACK carries the result; the PC logs it as \"command N refused\".", color=MUTED)
    return d


def tools() -> Diagram:
    d = Diagram("tools", 1000, 450, "The website, the runs it records, and the analysis")
    d.lane(20, 20, 960, 96, "rrv2/link, robots, sensing: shared by everything")
    d.box("fleet", 40, 48, 290, 52, "fleet.py Fleet", "accept, a reader per robot, control thread", kind="plain")
    d.box("map", 350, 48, 290, 52, "pointcloud, cloud, mapping, mapper, team", "packets to points to the evidence map", kind="plain")
    d.box("prof", 660, 48, 300, 52, "profiles.py", "signs, outline, ToF mounts, calibrated", kind="plain")
    d.lane(20, 136, 960, 120, "web/server.py :8000, one link for every tab", title_at="right")
    d.box("t1", 40, 176, 440, 56, "Test tab: test.js", "/api/state, /api/cloud, /api/drive, /api/tof_record", kind="pc")
    d.box("t2", 520, 176, 440, 56, "Explore tab: explore.js", "/api/mission, /api/map, /api/start, /api/stop; rrv2/explore/", kind="pc")
    d.edge("fleet.b", "t1.t", pts=[(185, 100), (185, 176)])
    d.edge("map.b@0.9", "t2.t@0.2", pts=[(611, 100), (611, 176)])
    d.box("tof", 40, 290, 210, 52, "ToF recordings", "shape/data/tof/<run>.csv", kind="file", shape="cyl")
    d.box("cap", 400, 290, 210, 52, "Runs", "<project>/data/runs/, --record", kind="file", shape="cyl")
    d.box("git", 760, 290, 210, 52, "Kept runs", "<run>.jsonl.gz, committed", kind="file", shape="cyl")
    d.edge("t1.b@0.2", "tof.t", "Start ToF recording", lpos=(155, 268), anchor="start", bg=False)
    d.edge("t1.b@0.8", "cap.t@0.35", pts=[(392, 232), (392, 262), (473.5, 262), (473.5, 290)])
    d.edge("t2.b@0.2", "cap.t@0.65", pts=[(608, 232), (608, 262), (536.5, 262), (536.5, 290)])
    d.label(505, 256, "--record", bg=True)
    d.edge("cap.r", "git.l", "gzip", dotted=True, loff=(0, -6), bg=False)
    d.box("tofpy", 40, 380, 210, 48, "shape/analysis/tof.py", "zone grids", kind="pc")
    d.box("cal", 280, 380, 210, 48, "rrv2/robots/calibrate.py", "checks ToF mounts and odometry", kind="pc")
    d.box("replay", 520, 380, 210, 48, "dust/analysis/replay.py", "the same Mapper, plus a report", kind="pc")
    d.box("out", 760, 380, 210, 48, "<project>/figures/", "maps; raw_runs/", kind="file", shape="cyl")
    d.edge("tof.b", "tofpy.t")
    d.edge("cap.b@0.25", "cal.t", pts=[(452.5, 342), (452.5, 380)])
    d.edge("cap.b@0.75", "replay.t", pts=[(557.5, 342), (557.5, 380)])
    d.edge("replay.r", "out.l")
    d.edge("tofpy.b", "out.b", pts=[(145, 428), (145, 440), (865, 440), (865, 428)])
    return d


def explore() -> Diagram:
    d = Diagram("explore", 1000, 580, "Mapping, planning and driving in rrv2/explore/")
    d.lane(20, 20, 920, 130, "Mapping: in each robot's link thread, as packets arrive · rrv2/explore/world.py, rrv2/sensing/cloud.py, mapping.py, mapper.py, team.py")
    d.box("pk", 40, 70, 120, 52, "packets", "fleet.py on_packet", kind="plain")
    d.box("cl", 190, 46, 210, 44, "rrv2/sensing/cloud.py", "TOF → hit, floor, drop; doubt", kind="pc")
    d.box("od", 190, 100, 210, 44, "odometry", "STATE, IMU → pose; tilt, slip", kind="pc")
    d.box("cm", 420, 70, 220, 52, "Mapper per robot", "evidence per 2 cm cell and height", kind="pc")
    d.box("snap", 660, 70, 260, 52, "World", "maps summed and judged as one; poses", kind="plain")
    d.edge("pk.r@0.3", "cl.l", pts=[(160, 86), (175, 86), (175, 68), (190, 68)])
    d.edge("pk.r@0.7", "od.l", pts=[(160, 106), (175, 106), (175, 122), (190, 122)])
    d.edge("cl.r", "cm.l@0.3", pts=[(400, 68), (410, 68), (410, 86), (420, 86)])
    d.edge("od.r", "cm.l@0.7", pts=[(400, 122), (410, 122), (410, 106), (420, 106)])
    d.edge("cm.r", "snap.l")

    d.lane(20, 170, 920, 180, "Planning: twice a second, or sooner on an event · mission.py, grid.py, allocate.py, inspections.py")
    d.box("grid", 760, 212, 160, 52, "plan grid", "room to things, 2 cm", kind="pc")
    d.box("pass", 580, 212, 160, 52, "where it may be", "clear, doubtful, blocked", kind="pc")
    d.box("cost", 400, 212, 160, 52, "travel costs", "tight places cost ×3", kind="pc")
    d.box("fr", 220, 212, 160, 52, "frontiers", "edge of the unknown", kind="pc")
    d.box("gates", 40, 212, 160, 52, "doubts", "gates of hidden groups", kind="pc")
    d.box("when", 400, 290, 160, 44, "reassign on", "event, 3 s, 0.3 m driven", kind="plain", dashed=True)
    d.box("al", 220, 290, 160, 44, "allocate", "Burgard 1 or 2; looks", kind="pc")
    d.box("path", 40, 290, 160, 44, "paths, the Plan", "descend, shortcut, tight", kind="pc")
    d.box("pg", 760, 290, 160, 44, "pose graph", "every 3 s · slam.py", kind="pc")
    for a, b in (("grid", "pass"), ("pass", "cost"), ("cost", "fr"), ("fr", "gates")):
        d.edge(f"{a}.l", f"{b}.r")
    d.edge("fr.b", "al.t")
    d.edge("gates.b@0.7", "al.t@0.25", pts=[(152, 264), (152, 277), (260, 277), (260, 290)])
    d.edge("when.l", "al.r", dotted=True)
    d.edge("al.l", "path.r")
    d.edge("snap.b", "grid.t", "snapshot", pts=[(790, 122), (790, 212)], lpos=(800, 172), anchor="start", bg=False)
    d.edge("pg.r", "snap.r@0.75", "lays the maps", pts=[(920, 312), (930, 312), (930, 109), (920, 109)],
           lpos=(924, 280), anchor="end", bg=False)

    d.lane(20, 370, 920, 190, "Driving: a Runner per robot, 20 steps a second · runner.py, safety.py, follow.py", title_at="right")
    d.box("sm", 40, 420, 270, 52, "state machine", "learn, spin, wait, follow, look, hold, recover", kind="pc")
    d.box("pp", 330, 420, 180, 52, "pure pursuit", "60 mm/s, 45 in tight places", "turn in place when 45° off", kind="pc")
    d.box("gd", 530, 420, 190, 52, "guard", "room to move? tilt, edge, stale", kind="pc")
    d.box("drv", 330, 500, 180, 44, "drive()", "wheel speeds eased, ≤ 0.10 m/s²", kind="pc")
    d.box("fl", 530, 500, 190, 44, "fleet.drive_speed", "a 300 ms lease every 50 ms", kind="plain")
    d.edge("sm.r", "pp.l")
    d.edge("pp.r", "gd.l")
    d.edge("gd.b", "drv.t", pts=[(625, 472), (625, 486), (420, 486), (420, 500)])
    d.edge("drv.r", "fl.l")
    d.edge("path.b", "sm.t", "targets and paths", pts=[(120, 334), (120, 358), (175, 358), (175, 420)], lpos=(183, 392), anchor="start", bg=False)
    d.edge("sm.t@0.8", "when.b", "notify: spun, arrived, looked, failed, blocked, stopped", dotted=True,
           pts=[(256, 420), (256, 342), (480, 342), (480, 334)], lpos=(420, 362))
    d.edge("snap.r", "gd.r", "hazards: what it saw in the last 30 s", dotted=True,
           pts=[(920, 96), (960, 96), (960, 446), (720, 446)], lpos=(830, 440), bg=False)
    return d


def phases() -> Diagram:
    d = Diagram("phases", 1000, 170, "Mission phases")
    for id, x, y, text in (("idle", 40, 60, "idle"), ("spin", 200, 60, "spin"), ("explore", 400, 60, "explore"),
                           ("home", 600, 60, "home"), ("done", 790, 60, "done"), ("stopped", 790, 122, "stopped")):
        d.box(id, x, y, 110, 36, text, shape="round")
    d.dot(26, 78)
    d.edge("idle.l", "idle.l", pts=[(32, 78), (40, 78)])
    d.edge("idle.r", "spin.l", "Start", loff=(0, -6), bg=False)
    d.edge("spin.r", "explore.l", "every robot spun,\nor 70 s", loff=(0, -20), bg=False)
    d.edge("explore.r", "home.l", "nothing left to try\nfor 2 s", loff=(0, -20), bg=False)
    d.edge("home.r", "done.l", "all home,\nor 120 s", loff=(0, -20), bg=False)
    d.edge("home.b", "stopped.l", "STOP ALL, or every runner stopped", pts=[(655, 96), (655, 140), (790, 140)], lpos=(560, 134))
    d.edge("explore.b", "stopped.l", pts=[(455, 96), (455, 140), (655, 140)], arrow=False)
    d.edge("spin.b", "stopped.l", pts=[(255, 96), (255, 140), (455, 140)], arrow=False)
    d.edge("done.r", "idle.t", "Reset", pts=[(900, 78), (930, 78), (930, 24), (95, 24), (95, 60)], lpos=(460, 18), bg=False)
    d.edge("stopped.r", "done.r", pts=[(900, 140), (930, 140), (930, 78)], arrow=False)
    return d


def runner() -> Diagram:
    d = Diagram("runner", 1000, 300, "One robot's runner")
    for id, x, y in (("learn", 30, 40), ("spin", 200, 40), ("wait", 410, 40), ("follow", 580, 40),
                     ("look", 410, 170), ("hold", 580, 170), ("recover", 740, 170), ("stopped", 870, 170)):
        d.box(id, x, y, 90, 36, id, shape="round")
    d.dot(12, 58)
    d.edge("learn.l", "learn.l", pts=[(18, 58), (30, 58)])
    d.edge("learn.r", "spin.l", "floor learned,\nor 3 s", loff=(0, -20), bg=False)
    d.edge("learn.t", "wait.t", "dry run", pts=[(75, 40), (75, 18), (455, 18), (455, 40)], lpos=(255, 12), bg=False)
    d.edge("spin.r", "wait.l", "380° in 60° steps,\nor no room to turn", loff=(0, -20), bg=False)
    d.edge("wait.r@0.3", "follow.l@0.3", "a new Plan\nwith a path", loff=(0, -22), bg=False)
    d.edge("follow.l@0.7", "wait.r@0.7", "target dropped", loff=(0, 14), bg=False)
    d.edge("follow.b@0.35", "hold.t@0.35", "another robot\nin the way", lpos=(647, 108), anchor="start", bg=False)
    d.edge("hold.t@0.65", "follow.b@0.65", "it is out of the way", lpos=(647, 148), anchor="start", bg=False)
    d.edge("follow.r", "recover.t", "no room to move,\nan edge, or tilted", pts=[(670, 58), (785, 58), (785, 170)], lpos=(792, 108), anchor="start", bg=False)
    d.edge("follow.b@0.08", "look.t@0.7", "at the target's spot", pts=[(587, 76), (587, 118), (473, 118), (473, 170)], lpos=(530, 110))
    d.edge("look.t@0.3", "wait.b@0.3", "faced it, 3 fresh frames\nper sensor; or failed", lpos=(430, 122), anchor="end", bg=False)
    d.edge("hold.b", "wait.b@0.1", "5 s (15 s for the lower chip ID): ask for a plan around it", pts=[(625, 206), (625, 222), (300, 222), (300, 100), (419, 100), (419, 76)], lpos=(430, 226))
    d.edge("recover.b", "hold.b", "backed out 15 cm at most: new plan; twice on one target: it failed", pts=[(785, 206), (785, 240), (300, 240), (300, 222)], lpos=(560, 244), arrow=False)
    d.edge("recover.r", "stopped.l", "3 failures\nin a row", loff=(0, -34), bg=False)
    d.edge("spin.b", "stopped.b", "no full turn after 60 s", pts=[(245, 76), (245, 258), (915, 258), (915, 206)], lpos=(520, 262))
    d.dot(975, 188, end=True)
    d.edge("stopped.r", "stopped.r", pts=[(960, 188), (966, 188)])
    d.text(30, 290, "stopped is also reached from any state: a guard stop (stale data, stalled wheels), the link lost, or STOP ALL; done when the mission ends.")
    return d


DIAGRAMS = [system, firmware, link, guard, tools, explore, phases, runner]


def main():
    path = Path(__file__).with_name("structure.html")
    html = path.read_text(encoding="utf-8")
    for make in DIAGRAMS:
        d = make()
        pattern = re.compile(rf"(<!-- diagram:{d.name} -->).*?(<!-- /diagram:{d.name} -->)", re.S)
        if not pattern.search(html):
            raise SystemExit(f"structure.html has no <!-- diagram:{d.name} --> marker")
        html = pattern.sub(lambda m: m.group(1) + "\n" + d.svg() + "\n" + m.group(2), html, count=1)
    path.write_text(html, encoding="utf-8")
    print(f"wrote {len(DIAGRAMS)} diagrams into {path.name}")


if __name__ == "__main__":
    main()
