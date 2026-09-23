"""Small HTTP server for the fleet: a live map page next to the camera stream.

GET  /                  the page: one row per robot (Start / Stop / Reset map), STOP ALL, live map, camera, status
GET  /robots            JSON list of robots
GET  /status/<id>       JSON status of one robot (pose, explorer state, ranges, map stats)
GET  /map/<id>.png      the robot's live occupancy map with its corrected path
POST /explore/<id>      start exploration          POST /stop/<id>   stop one robot
POST /reset/<id>        new map, odometry origin at the robot's current pose
POST /stop              stop every robot

The camera image comes straight from the robot's own HTTP server (profile
field camera_url, e.g. http://192.168.8.201:81/stream); this server never
proxies video. Plain HTTP on the bench LAN, no authentication: the fleet token
protects the robots, not this page.
"""
from __future__ import annotations

import asyncio
import json
import time
from urllib.parse import unquote

PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>RRV2 fleet</title>
<style>
 body{font-family:system-ui,sans-serif;margin:0;background:#111;color:#ddd}
 header{display:flex;gap:12px;align-items:center;padding:10px 16px;background:#222}
 header button{font-size:15px;padding:6px 14px}
 #stopall{background:#b22;color:#fff;border:0;border-radius:6px}
 table{border-collapse:collapse;margin:12px 16px 0 16px}
 td,th{padding:6px 10px;text-align:left;border-bottom:1px solid #333;font-size:14px}
 tr.sel td{background:#243040}
 tr td:first-child{cursor:pointer}
 td button{font-size:13px;padding:4px 10px;margin-right:6px}
 main{display:flex;flex-wrap:wrap;gap:16px;padding:16px}
 .panel{background:#1b1b1b;padding:10px;border-radius:8px}
 .panel h2{margin:0 0 8px 0;font-size:15px;font-weight:600;color:#aaa}
 img{max-width:100%;image-rendering:pixelated;background:#333}
 #status{font:13px/1.5 ui-monospace,monospace;white-space:pre;padding:8px 16px;color:#bbb}
 #note{color:#8c8}
</style></head><body>
<header><b>RRV2 fleet</b> <button id="stopall">STOP ALL</button> <span id="note"></span></header>
<table><thead><tr><th>robot</th><th>status</th><th>exploring</th><th></th></tr></thead><tbody id="rows"></tbody></table>
<main>
 <div class="panel"><h2 id="maptitle">Live map</h2><img id="map" alt="map"></div>
 <div class="panel" id="campanel" hidden><h2>Camera</h2><img id="cam" alt="camera"></div>
</main>
<div id="status">waiting for robots…</div>
<script>
let robot = null, camUrl = "";
const $ = id => document.getElementById(id);
async function post(path){ const r = await fetch(path, {method:'POST'}); $('note').textContent = await r.text(); setTimeout(() => $('note').textContent = '', 4000); }
async function robots(){
  const list = await (await fetch('/robots')).json();
  if (!robot && list.length) robot = list[0].robot_id;
  $('rows').innerHTML = list.map(r => `<tr class="${r.robot_id === robot ? 'sel' : ''}" data-id="${r.robot_id}">
     <td>${r.name}<br><small>${r.robot_id}</small></td>
     <td>${r.connected ? r.status : 'offline'}${r.calibrated ? '' : ' · no profile'}</td>
     <td>${r.explore ? r.explore.state + ' · ' + r.explore.turns + ' turns' : '–'}</td>
     <td><button data-act="explore" ${r.connected && r.calibrated ? '' : 'disabled'}>Start</button>
         <button data-act="stop" ${r.connected ? '' : 'disabled'}>Stop</button>
         <button data-act="reset" ${r.connected && r.calibrated ? '' : 'disabled'}>Reset map</button></td></tr>`).join('');
}
$('rows').onclick = e => {
  const row = e.target.closest('tr'); if (!row) return;
  const id = row.dataset.id;
  if (e.target.dataset.act) { post('/' + e.target.dataset.act + '/' + id); }
  robot = id; robots();
};
$('stopall').onclick = () => post('/stop');
setInterval(() => { if (robot) $('map').src = '/map/' + robot + '.png?t=' + Date.now(); }, 400);
setInterval(async () => {
  if (!robot) return;
  const s = await (await fetch('/status/' + robot)).json();
  const p = s.map && s.map.pose ? s.map.pose : (s.pose || {x_m:0,y_m:0,heading_rad:0});
  const ex = s.explore ? `${s.explore.state}  turns ${s.explore.turns}  back-ups ${s.explore.backups}  ranges mm ${JSON.stringify(s.explore.ranges_mm)}` : 'not exploring';
  const m = s.map ? `frames ${s.map.frames}  rays ${s.map.rays}  matches ${s.map.matches}  correction ${s.map.correction.x_m.toFixed(3)}, ${s.map.correction.y_m.toFixed(3)} m, ${s.map.correction.heading_deg.toFixed(1)}°` : 'no map (profile not calibrated)';
  $('maptitle').textContent = 'Live map · ' + s.name;
  $('status').textContent = `${s.name}  ${s.status}  ${s.connected ? 'connected' : 'offline'}  sensors ${s.sensors_on ? 'RUNNING' : 'idle'}  telemetry age ${s.age_s == null ? '-' : s.age_s.toFixed(2)} s\\n` +
    `pose x ${p.x_m.toFixed(3)} y ${p.y_m.toFixed(3)} heading ${(p.heading_rad*180/Math.PI).toFixed(1)}°   encoders ${s.state.encoder_left ?? '-'} / ${s.state.encoder_right ?? '-'}   pwm ${s.state.pwm_left ?? '-'} / ${s.state.pwm_right ?? '-'}\\n` +
    `explore: ${ex}\\nmap: ${m}\\nlast command: ${s.last_command}`;
  if (s.camera_url !== camUrl) { camUrl = s.camera_url; $('campanel').hidden = !camUrl; $('cam').src = camUrl || ''; }
}, 500);
robots(); setInterval(robots, 2000);
</script></body></html>
"""


class WebServer:
    def __init__(self, fleet, host: str = "0.0.0.0", port: int = 8080):
        self.fleet = fleet
        self.host, self.port = host, port
        self.server = None
        self.address = ""

    async def start(self):
        self.server = await asyncio.start_server(self._handle, self.host, self.port, limit=16384)
        self.port = self.server.sockets[0].getsockname()[1]
        self.address = f"http://{self.host}:{self.port}/"

    async def close(self):
        if self.server:
            self.server.close()
            await self.server.wait_closed()

    def _robot(self, key: str):
        s = self.fleet.sessions.get(key.lower())
        if s is None:
            raise KeyError(key)
        return s

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)
            line = head.split(b"\r\n", 1)[0].decode("latin-1")
            method, target, _ = line.split(" ", 2)
            path = unquote(target.split("?", 1)[0])
            status, ctype, body = await self._route(method, path)
        except (asyncio.TimeoutError, asyncio.IncompleteReadError, ValueError):
            status, ctype, body = 400, "text/plain", b"bad request"
        except KeyError:
            status, ctype, body = 404, "text/plain", b"unknown robot"
        reason = {200: "OK", 400: "Bad Request", 404: "Not Found", 405: "Method Not Allowed", 409: "Conflict"}.get(status, "OK")
        writer.write(f"HTTP/1.1 {status} {reason}\r\nContent-Type: {ctype}\r\nContent-Length: {len(body)}\r\n"
                     f"Cache-Control: no-store\r\nConnection: close\r\n\r\n".encode() + body)
        try:
            await writer.drain()
        except (ConnectionError, OSError):
            pass
        writer.close()

    async def _route(self, method: str, path: str):
        if method == "GET" and path == "/":
            return 200, "text/html; charset=utf-8", PAGE.encode()
        if method == "GET" and path == "/robots":
            robots = [dict(robot_id=r["robot_id"], name=r["name"], connected=r["connected"], status=r["status"],
                           calibrated=r["calibrated"], explore=r["explore"])
                      for r in self.fleet.snapshot()["robots"]]
            return 200, "application/json", json.dumps(robots).encode()
        if method == "GET" and path.startswith("/status/"):
            s = self._robot(path[len("/status/"):])
            r = next(x for x in self.fleet.snapshot()["robots"] if x["robot_id"] == s.key)
            body = {k: r[k] for k in ("robot_id", "name", "status", "connected", "age_s", "pose", "state", "explore",
                                      "last_command", "capabilities", "imu_age_s", "calibrated", "sensors_on")}
            body["map"] = s.map.snapshot() if getattr(s, "map", None) else None
            body["camera_url"] = s.profile.camera_url
            body["time"] = time.time()
            return 200, "application/json", json.dumps(body).encode()
        if method == "GET" and path.startswith("/map/") and path.endswith(".png"):
            s = self._robot(path[len("/map/"):-4])
            if not getattr(s, "map", None):
                return 404, "text/plain", b"no map: the profile is not calibrated"
            return 200, "image/png", s.map.render_png()
        if method == "POST" and path.startswith("/explore/"):
            s = self._robot(path[len("/explore/"):])
            try:
                await self.fleet.explore([s.key])
                return 200, "text/plain", f"exploring: {s.key}".encode()
            except ValueError as exc:
                return 409, "text/plain", str(exc).encode()
        if method == "POST" and path.startswith("/stop/"):
            s = self._robot(path[len("/stop/"):])
            await self.fleet.stop([s.key])
            return 200, "text/plain", f"stopped: {s.key}".encode()
        if method == "POST" and path.startswith("/reset/"):
            s = self._robot(path[len("/reset/"):])
            await self.fleet.reset_map(s.key)
            return 200, "text/plain", f"map reset: {s.key}".encode()
        if method == "POST" and path == "/stop":
            await self.fleet.stop()
            return 200, "text/plain", b"stopped all"
        if method != "GET" and method != "POST":
            return 405, "text/plain", b"method not allowed"
        return 404, "text/plain", b"not found"
