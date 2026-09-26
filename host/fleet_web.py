"""Small HTTP server for the fleet: a live map page next to the camera stream.

GET  /                  the page: robot cards (Start / Stop), STOP ALL and RESET MAP, live maps of robots 1-3
GET  /robots            JSON list of robots
GET  /status/<id>       JSON status of one robot (pose, explorer state, ranges, map stats)
GET  /map/<id>.png      the robot's live occupancy map with its corrected path
POST /explore/<id>      start exploration          POST /stop/<id>   stop one robot
POST /reset/<id>        new map, odometry origin at the robot's current pose
POST /manual/<id>?f=&t= manual (WASD) drive keep-alive: forward m/s and turn rad/s for 0.4 s; 0,0 stops
POST /reset             the same for every connected robot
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
 header button{font-size:15px;padding:6px 14px;border:0;border-radius:6px;color:#fff;cursor:pointer}
 #stopall{background:#b22} #resetall{background:#357}
 #note{color:#8c8}
 #robots{display:flex;flex-wrap:wrap;gap:10px;padding:12px 16px 0 16px}
 .robot{background:#243040;border-radius:8px;padding:8px 12px;min-width:220px;border:2px solid transparent}
 .robot.sel{border-color:#5a8ad8}
 .robot .name{font-weight:600;cursor:pointer} .robot .id{font-size:12px;color:#aab;margin-left:6px}
 .robot .link{margin-left:10px;font-size:13px} .on{color:#5c5} .off{color:#e55}
 .robot .row{margin-top:6px;display:flex;gap:6px;align-items:center}
 .robot .row button{font-size:13px;padding:4px 10px} .robot .ex{font-size:12px;color:#aab;margin-left:auto}
 .robot .row button.on{background:#2a6;color:#fff;border:0;border-radius:4px}
 #manualbar{padding:6px 16px;background:#173;color:#dfd;font-size:14px} #manualbar[hidden]{display:none}
 main{padding:12px 16px}
 .grid{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin-bottom:12px}
 .panel{background:#1b1b1b;padding:8px;border-radius:8px;min-height:120px}
 .panel h2{margin:0 0 6px 0;font-size:14px;font-weight:600;color:#aaa;display:flex;justify-content:space-between}
 .panel h2 span{font-weight:400;font-size:12px;color:#8a8}
 .panel img{width:100%;image-rendering:pixelated;background:#333;display:block}
 .panel .empty{color:#666;font-size:13px;padding:30px 0;text-align:center}
 #status{font:12px/1.5 ui-monospace,monospace;white-space:pre-wrap;padding:6px 16px 12px 16px;color:#999}
</style></head><body>
<header><b>RRV2 fleet</b> <button id="stopall">STOP ALL</button> <button id="resetall">RESET MAP</button> <span id="note"></span></header>
<div id="manualbar" hidden>Manual control: <b id="manualname"></b> — hold <b>W</b> forward, <b>S</b> back, <b>A</b> left, <b>D</b> right; release to stop; <b>Esc</b> or the button ends it</div>
<div id="robots"></div>
<main>
 <div class="grid" id="maps"></div>
</main>
<div id="status"></div>
<script>
const SLOTS = [["1", "Robot 1"], ["2", "Robot 2"], ["3", "Robot 3"]];   // top row: maps of robots 1-3 by profile name
const $ = id => document.getElementById(id);
let list = [], selected = null, manual = null;
const keys = {};                                      // WASD keys currently held
const MANUAL_F = 0.10, MANUAL_T = 1.0;                // m/s and rad/s
function manualSpeeds(){
  const f = (keys.w ? MANUAL_F : 0) + (keys.s ? -MANUAL_F : 0);
  const t = (keys.a ? MANUAL_T : 0) + (keys.d ? -MANUAL_T : 0);
  return [f, t];
}
async function manualSend(force){
  if (!manual) return;
  const [f, t] = manualSpeeds();
  if (f === 0 && t === 0 && !force) return;
  try { const r = await fetch(`/manual/${manual}?f=${f}&t=${t}`, {method: 'POST'}); if (!r.ok) $('note').textContent = await r.text(); } catch (e) {}
}
function manualStart(id){
  manual = id; $('manualbar').hidden = false; $('manualname').textContent = (list.find(r => r.robot_id === id) || {name: id}).name;
  fetch('/stop/' + id, {method: 'POST'});             // ends any exploration or waypoint first
  robots();
}
function manualEnd(){
  if (!manual) return;
  for (const k in keys) keys[k] = false;
  const id = manual; manual = null; $('manualbar').hidden = true;
  fetch(`/manual/${id}?f=0&t=0`, {method: 'POST'});
  robots();
}
document.addEventListener('keydown', e => {
  if (!manual || e.repeat) return;
  const k = e.key.toLowerCase();
  if (k === 'escape') { manualEnd(); return; }
  if ('wasd'.includes(k)) { keys[k] = true; e.preventDefault(); manualSend(true); }
});
document.addEventListener('keyup', e => {
  if (!manual) return;
  const k = e.key.toLowerCase();
  if ('wasd'.includes(k)) { keys[k] = false; e.preventDefault(); const [f, t] = manualSpeeds(); if (f === 0 && t === 0) fetch(`/manual/${manual}?f=0&t=0`, {method: 'POST'}); else manualSend(true); }
});
window.addEventListener('blur', () => { for (const k in keys) keys[k] = false; if (manual) fetch(`/manual/${manual}?f=0&t=0`, {method: 'POST'}); });
setInterval(() => manualSend(false), 100);           // keep-alive while a key is held; the server stops 0.4 s after the last one
function num(r){ const m = /\\d+/.exec(r.name); return m ? m[0] : null; }
async function post(path){ const r = await fetch(path, {method:'POST'}); $('note').textContent = await r.text(); setTimeout(() => $('note').textContent = '', 4000); }
$('stopall').onclick = () => { manualEnd(); post('/stop'); };
$('resetall').onclick = () => post('/reset');
$('maps').innerHTML = SLOTS.map(([n, name]) => `<div class="panel"><h2>${name} <span id="mapinfo${n}"></span></h2><img id="map${n}" alt="map" hidden><div class="empty" id="mapempty${n}">not connected</div></div>`).join('');
async function robots(){
  list = await (await fetch('/robots')).json();
  list.sort((a, b) => (num(a) || 99) - (num(b) || 99));
  if (!selected && list.length) selected = list[0].robot_id;
  $('robots').innerHTML = list.map(r => `<div class="robot ${r.robot_id === selected ? 'sel' : ''}" data-id="${r.robot_id}">
     <span class="name">${r.name}</span><span class="id">${r.robot_id}</span>
     <span class="link ${r.connected ? 'on' : 'off'}">${r.connected ? 'connected' : 'not connected'}</span>
     <div class="row"><button data-act="explore" ${r.connected && r.calibrated ? '' : 'disabled'}>Start</button>
       <button data-act="stop" ${r.connected ? '' : 'disabled'}>Stop</button>
       <button data-act="manual" class="${manual === r.robot_id ? 'on' : ''}" ${r.connected ? '' : 'disabled'}>${manual === r.robot_id ? 'Manual: WASD live' : 'Manual'}</button>
       <span class="ex">${r.explore ? r.explore.state + ' · ' + r.explore.turns + ' turns' : (r.connected ? r.status : '')}</span></div></div>`).join('');
  for (const [n] of SLOTS) {
    const r = list.find(x => num(x) === n);
    const img = $('map' + n), empty = $('mapempty' + n);
    if (r && r.connected && r.calibrated) { img.hidden = false; empty.hidden = true; }
    else { img.hidden = true; empty.hidden = false; empty.textContent = !r || !r.connected ? 'not connected' : 'no calibrated profile'; }
  }
}
$('robots').onclick = e => {
  const card = e.target.closest('.robot'); if (!card) return;
  if (e.target.dataset.act === 'manual') { if (manual === card.dataset.id) manualEnd(); else { manualEnd(); manualStart(card.dataset.id); } return; }
  if (e.target.dataset.act === 'stop' && manual === card.dataset.id) manualEnd();
  if (e.target.dataset.act) post('/' + e.target.dataset.act + '/' + card.dataset.id);
  selected = card.dataset.id; robots();
};
setInterval(() => {
  const t = Date.now();
  for (const [n] of SLOTS) { const r = list.find(x => num(x) === n); if (r && r.connected && r.calibrated) $('map' + n).src = '/map/' + r.robot_id + '.png?t=' + t; }
}, 500);
setInterval(async () => {
  const lines = [];
  for (const r of list) {
    if (!r.connected) continue;
    const s = await (await fetch('/status/' + r.robot_id)).json();
    const p = s.map && s.map.pose ? s.map.pose : (s.pose || {x_m:0,y_m:0,heading_rad:0});
    const m = s.map ? `map ${s.map.frames} frames, ${s.map.rays} rays, ${s.map.matches} matches` : 'no map';
    lines.push(`${s.name}: ${s.status}, sensors ${s.sensors_on ? 'running' : 'idle'}, pose ${p.x_m.toFixed(2)} ${p.y_m.toFixed(2)} m ${(p.heading_rad*180/Math.PI).toFixed(0)}°, ${m}` +
      (s.explore ? `, explore ${s.explore.state} (${s.explore.turns} turns, ${s.explore.backups} back-ups)` : ''));
    const n = num(r); if (n && s.map) $('mapinfo' + n).textContent = `${s.map.rays} rays · ${s.map.matches} matches`;
  }
  $('status').textContent = lines.join('\\n');
}, 1000);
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
            query = dict(part.split("=", 1) for part in target.split("?", 1)[1].split("&") if "=" in part) if "?" in target else {}
            self._query = query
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
        query = getattr(self, "_query", {})
        if method == "GET" and path == "/":
            return 200, "text/html; charset=utf-8", PAGE.encode()
        if method == "GET" and path == "/robots":
            robots = [dict(robot_id=r["robot_id"], name=r["name"], connected=r["connected"], status=r["status"],
                           calibrated=r["calibrated"], explore=r["explore"],
                           camera_url=self.fleet.sessions[r["robot_id"]].profile.camera_url)
                      for r in self.fleet.snapshot()["robots"]]
            # Robots with a profile that have never connected are listed too, so every card is there from the start.
            known = {r["robot_id"] for r in robots}
            for key, profile in self.fleet.profiles.items():
                if key not in known:
                    robots.append(dict(robot_id=key, name=profile.name, connected=False, status="offline",
                                       calibrated=profile.calibrated, explore=None, camera_url=profile.camera_url))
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
        if method == "POST" and path.startswith("/manual/"):
            # /manual/<id>?f=<m/s>&t=<rad/s>, sent every 100 ms while a key is down; f=0&t=0 stops.
            s = self._robot(path[len("/manual/"):])
            try:
                await self.fleet.manual(s.key, float(query.get("f", "0")), float(query.get("t", "0")))
                return 200, "text/plain", b"ok"
            except ValueError as exc:
                return 409, "text/plain", str(exc).encode()
        if method == "POST" and path == "/reset":
            await self.fleet.reset_maps()
            return 200, "text/plain", b"maps reset"
        if method == "POST" and path == "/stop":
            await self.fleet.stop()
            return 200, "text/plain", b"stopped all"
        if method != "GET" and method != "POST":
            return 405, "text/plain", b"method not allowed"
        return 404, "text/plain", b"not found"
