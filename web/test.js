// The Test tab: the connected robots, what each sensor reads, a point cloud view, the camera when a robot
// has one, ToF recording and driving by hand. It polls the server only while the tab is shown.
(() => {
'use strict';
const $ = id => document.getElementById(id);
const FAR_MM = 2000;            // ToF distances at or beyond this are black
const VALID = new Set([5, 9]);  // VL53L5CX status codes that mean a good range
let robotId = null, sensorKey = null, driving = null, shown = false, timer = null;

function post(direction) {
  if (!robotId) return;
  fetch('/api/drive', {method: 'POST', headers: {'Content-Type': 'application/json'},
                       body: JSON.stringify({robot: robotId, direction})}).catch(() => {});
}

// While a key or button is held the command repeats; the server stops the robot if the repeats end.
function drive(direction) {
  if (driving === direction) return;
  driving = direction;
  document.querySelectorAll('#pad button').forEach(b => b.classList.toggle('on', b.dataset.d === direction));
  post(direction || 'stop');
}
setInterval(() => { if (driving) post(driving); }, 100);

const KEYS = {ArrowUp: 'forward', ArrowDown: 'back', ArrowLeft: 'left', ArrowRight: 'right'};
addEventListener('keydown', e => { if (shown && KEYS[e.key]) { e.preventDefault(); drive(KEYS[e.key]); } });
addEventListener('keyup', e => { if (KEYS[e.key] === driving) drive(null); });
addEventListener('blur', () => drive(null));
document.addEventListener('visibilitychange', () => { if (document.hidden) drive(null); });
document.querySelectorAll('#pad button').forEach(b => {
  b.addEventListener('pointerdown', e => { e.preventDefault(); b.setPointerCapture(e.pointerId); drive(b.dataset.d); });
  ['pointerup', 'pointercancel', 'lostpointercapture'].forEach(n => b.addEventListener(n, () => drive(null)));
});

function showRobots(robots) {
  $('empty').hidden = robots.length > 0;
  if (!robots.some(r => r.id === robotId)) {
    drive(null);
    robotId = robots.length ? robots[0].id : null;
    sensorKey = null;
  }
  const box = $('robots'), list = robots.map(r => r.id + r.name + r.address).join();
  if (box.dataset.shown !== list) {
    box.dataset.shown = list;
    box.replaceChildren(...robots.map(r => {
      const b = document.createElement('button');
      b.innerHTML = '<span></span><small></small>';
      b.children[0].textContent = r.name;
      b.children[1].textContent = r.address;
      b.onclick = () => { drive(null); robotId = r.id; sensorKey = null; refresh(); };
      return b;
    }));
  }
  robots.forEach((r, i) => box.children[i].classList.toggle('on', r.id === robotId));
}

// Buttons stay in place between polls: a click is lost if its button is replaced while pressed.
// The point cloud and the camera are views of their own, after the sensors.
function views(summary) {
  const items = [...summary.sensors], tof = items.filter(s => s.key.startsWith('tof'));
  if (tof.length) items.push({key: 'cloud', label: 'Point cloud', active: tof.some(s => s.active)});
  if (summary.camera) items.push({key: 'camera', label: 'Camera', active: true});
  return items;
}

function showSensors(summary) {
  const items = views(summary), box = $('sensors'), list = items.map(s => s.key).join();
  if (box.dataset.shown !== list) {
    box.dataset.shown = list;
    box.replaceChildren(...items.map(s => {
      const b = document.createElement('button');
      b.innerHTML = '<i></i><span></span>';
      b.children[1].textContent = s.label;
      b.onclick = () => {
        if (s.key === 'camera') reading = null;     // clicking Camera again reconnects to the stream
        sensorKey = s.key;
        showDetail(detail);
      };
      return b;
    }));
  }
  items.forEach((s, i) => {
    box.children[i].className = (s.active ? '' : 'dead') + (s.key === sensorKey ? ' on' : '');
  });
}

// Each view builds its elements once, then only redraws, so the page does not flicker.
let reading = null, detail = null;
function view(key, build) {
  if (reading !== key) {
    reading = key;
    stopCamera();
    $('reading').innerHTML = build;
  }
}

function showTof(data, label) {
  view(sensorKey, `<div class="row"><canvas id="grid" width="320" height="320"></canvas><div>
      <b>${label}</b>
      <div class="note">near</div><div id="scale"></div><div class="note">${FAR_MM} mm and beyond</div>
      <p class="note">Red cross: no valid range in that zone.<br>Left and up are as the sensor looks out from the robot;<br>the bottom rows see the floor.</p>
      <div id="seq" class="note"></div></div></div>`);
  if (!data) return;
  const n = Math.round(Math.sqrt(data.dist.length)), size = 320 / n, c = $('grid').getContext('2d');
  c.textAlign = 'center'; c.textBaseline = 'middle'; c.font = '11px system-ui';
  for (let i = 0; i < n; ++i) for (let j = 0; j < n; ++j) {
    const zone = (n - 1 - i) * n + j;    // zone rows run horizontally, high index on the robot's left
    const x = i * size, y = j * size, mm = data.dist[zone], ok = VALID.has(data.status[zone]);
    const v = ok ? Math.round(255 * (1 - Math.min(mm, FAR_MM) / FAR_MM)) : 255;
    c.fillStyle = `rgb(${v},${v},${v})`;
    c.fillRect(x, y, size, size);
    if (ok) { c.fillStyle = v > 110 ? '#000' : '#fff'; c.fillText(mm, x + size / 2, y + size / 2); }
    else { c.strokeStyle = '#c33'; c.beginPath(); c.moveTo(x + 8, y + 8); c.lineTo(x + size - 8, y + size - 8);
           c.moveTo(x + size - 8, y + 8); c.lineTo(x + 8, y + size - 8); c.stroke(); }
  }
  $('seq').textContent = 'frame ' + data.seq;
}

function rotate([x, y, z, w], v) {   // quaternion (i j k real) applied to a vector
  const t = [2 * (y * v[2] - z * v[1]), 2 * (z * v[0] - x * v[2]), 2 * (x * v[1] - y * v[0])];
  return [v[0] + w * t[0] + y * t[2] - z * t[1], v[1] + w * t[1] + z * t[0] - x * t[2], v[2] + w * t[2] + x * t[1] - y * t[0]];
}

function arrow(c, x0, y0, x1, y1, color, text) {
  const a = Math.atan2(y1 - y0, x1 - x0);
  c.strokeStyle = c.fillStyle = color; c.lineWidth = 3;
  c.beginPath(); c.moveTo(x0, y0); c.lineTo(x1, y1); c.stroke();
  c.beginPath(); c.moveTo(x1, y1);
  c.lineTo(x1 - 11 * Math.cos(a - .4), y1 - 11 * Math.sin(a - .4));
  c.lineTo(x1 - 11 * Math.cos(a + .4), y1 - 11 * Math.sin(a + .4)); c.fill();
  if (text) { c.font = '13px system-ui'; c.fillText(text, x1 + 6, y1 - 4); }
}

function showImu(data) {
  view('imu', `<div class="row">
      <div><canvas id="axes" width="240" height="240"></canvas><div class="note">Robot axes: X forward, Y left, Z up</div></div>
      <div><canvas id="dial" width="240" height="240"></canvas><div class="note">Heading seen from above; yaw starts at power-up</div></div>
      <table id="imuTable"></table></div>`);
  if (!data) return;
  const [i, j, k, w] = data.quat, deg = 180 / Math.PI;
  const roll = Math.atan2(2 * (w * i + j * k), 1 - 2 * (i * i + j * j));
  const pitch = Math.asin(Math.max(-1, Math.min(1, 2 * (w * j - k * i))));
  const yaw = Math.atan2(2 * (w * k + i * j), 1 - 2 * (j * j + k * k));

  let c = $('axes').getContext('2d');
  c.clearRect(0, 0, 240, 240);
  const project = ([x, y, z]) => [120 + 85 * (-y * .87 + x * .35), 135 + 85 * (x * .35 + y * .2 - z * .87)];
  [[[1, 0, 0], '#c33', 'X'], [[0, 1, 0], '#2a2', 'Y'], [[0, 0, 1], '#36c', 'Z']].forEach(([v, color, name]) => {
    arrow(c, 120, 135, ...project(rotate(data.quat, v)), color, name);
  });

  c = $('dial').getContext('2d');
  c.clearRect(0, 0, 240, 240);
  c.strokeStyle = '#ccc'; c.lineWidth = 1;
  c.beginPath(); c.arc(120, 120, 95, 0, 7); c.stroke();
  arrow(c, 120, 120, 120 - 85 * Math.sin(yaw), 120 - 85 * Math.cos(yaw), '#264f78');

  const f = v => v.toFixed(2), g = v => (v * deg).toFixed(1);
  $('imuTable').innerHTML = `<tr><th></th><th>x</th><th>y</th><th>z</th></tr>
    <tr><td>accel m/s&sup2;</td>${data.accel_ms2.map(v => `<td>${f(v)}</td>`).join('')}</tr>
    <tr><td>gyro &deg;/s</td>${data.gyro_rads.map(v => `<td>${g(v)}</td>`).join('')}</tr>
    <tr><td>roll / pitch / yaw &deg;</td><td>${g(roll)}</td><td>${g(pitch)}</td><td>${g(yaw)}</td></tr>`;
}

function showEncoders(state) {
  view('encoders', `<table class="big" id="enc"></table>`);
  if (!state) return;
  $('enc').innerHTML = `<tr><th></th><th>left</th><th>right</th></tr>
    <tr><td>encoder counts</td><td>${state.encoder_left}</td><td>${state.encoder_right}</td></tr>
    <tr><td>motor PWM %</td><td>${state.pwm_left}</td><td>${state.pwm_right}</td></tr>`;
}

// ---- Camera: the robot's own MJPEG stream. Only one stream is open, and only while the view is shown ----
function showCamera(url) {
  view('camera', `<img id="camImg" alt="Camera">
    <p id="camMsg" class="note" hidden>No picture from <a id="camLink" target="_blank" rel="noopener"></a>. Click Camera to try again.</p>`);
  const img = $('camImg');
  if (img.dataset.src === url) return;
  img.dataset.src = url;
  img.hidden = false;
  $('camMsg').hidden = true;
  img.onerror = () => {
    if (!img.getAttribute('src')) return;
    img.hidden = true;
    $('camLink').href = $('camLink').textContent = url;
    $('camMsg').hidden = false;
  };
  img.src = url;
}

function stopCamera() {
  const img = $('camImg');
  if (img) { img.removeAttribute('src'); img.dataset.src = ''; }
}

// ---- Point cloud: the latest frame of every ToF sensor in the robot's frame, mm ----
const SENSOR_COLORS = ['#2a78d6', '#eb6834', '#1baf7a'];   // A, B, C
const CAMERAS = {'3D': [210, 30], Top: [180, 90], Side: [270, 0]};   // azimuth and elevation of the eye, degrees
const LOOK_AT = [400, 0, 0], W = 560, H = 420;
let cloud = null, cam = {az: 210, el: 30, zoom: 360}, colorBy = 'height', marks = [];

function heightColor(z) {   // diverging about the floor: blue below it, grey on it, red above
  const mix = (a, b, t) => a.map((v, i) => Math.round(v + (b[i] - v) * t));
  const grey = [138, 137, 132];
  return `rgb(${z < 0 ? mix(grey, [42, 120, 214], Math.min(1, -z / 50)) : mix(grey, [227, 73, 72], Math.min(1, z / 100))})`;
}

function projector() {   // orthographic: point in mm -> [screen x, screen y, depth toward the eye]
  const a = cam.az * Math.PI / 180, e = cam.el * Math.PI / 180, k = cam.zoom / 1000;
  const right = [-Math.sin(a), Math.cos(a), 0], up = [-Math.sin(e) * Math.cos(a), -Math.sin(e) * Math.sin(a), Math.cos(e)];
  const eye = [Math.cos(e) * Math.cos(a), Math.cos(e) * Math.sin(a), Math.sin(e)];
  const dot = (u, v) => u[0] * v[0] + u[1] * v[1] + u[2] * v[2];
  return p => { const d = [p[0] - LOOK_AT[0], p[1] - LOOK_AT[1], p[2] - LOOK_AT[2]];
                return [W / 2 + k * dot(d, right), H / 2 - k * dot(d, up), dot(d, eye)]; };
}

function showCloud() {
  view('cloud', `<div class="row"><div style="position:relative"><canvas id="cloud"></canvas><div id="tip" hidden></div></div>
    <div><div class="seg" id="cams"></div><p class="seg" id="colors"><b>Colour by</b><br></p>
      <div id="legend"></div><table id="cloudTable" style="margin-top:10px"></table>
      <p class="note">Robot frame: x forward, y left, z up; z = 0 is the floor.<br>Drag to turn, scroll to zoom, hover a point for its values.<br>
      Faint lines: zones that saw nothing in range.<br>A level floor shows grey at z = 0. Floor on one side of a<br>sensor means its roll in the robot's profile is wrong.</p></div></div>`);
  const canvas = $('cloud');
  if (canvas.dataset.ready) return;
  canvas.dataset.ready = 1;
  canvas.style.width = W + 'px'; canvas.style.height = H + 'px';
  const buttons = (box, names, pick) => names.forEach(name => {
    const b = document.createElement('button');
    b.textContent = name; b.dataset.name = name;
    b.onclick = () => { pick(name); drawCloud(); };
    box.append(b);
  });
  buttons($('cams'), Object.keys(CAMERAS), name => { [cam.az, cam.el] = CAMERAS[name]; });
  buttons($('colors'), ['height', 'sensor'], name => { colorBy = name; });
  let drag = null;
  canvas.addEventListener('pointerdown', e => { drag = [e.clientX, e.clientY]; canvas.setPointerCapture(e.pointerId); });
  canvas.addEventListener('pointerup', () => { drag = null; });
  canvas.addEventListener('pointermove', e => {
    if (drag) {
      cam.az -= (e.clientX - drag[0]) * 0.4;
      cam.el = Math.max(-10, Math.min(90, cam.el + (e.clientY - drag[1]) * 0.4));
      drag = [e.clientX, e.clientY];
      $('tip').hidden = true;
      drawCloud();
      return;
    }
    const r = canvas.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
    const near = marks.reduce((best, m) => { const d = Math.hypot(m.x - x, m.y - y); return d < 8 && (!best || d < best.d) ? {...m, d} : best; }, null);
    $('tip').hidden = !near;
    if (near) { $('tip').textContent = near.text; $('tip').style.left = (x + 12) + 'px'; $('tip').style.top = (y + 12) + 'px'; }
  });
  canvas.addEventListener('pointerleave', () => { $('tip').hidden = true; });
  canvas.addEventListener('wheel', e => {
    e.preventDefault();
    cam.zoom = Math.max(80, Math.min(3000, cam.zoom * Math.exp(-e.deltaY * 0.001)));
    drawCloud();
  }, {passive: false});
  drawCloud();
}

function drawCloud() {
  const canvas = $('cloud');
  if (!canvas || !canvas.dataset.ready || !cloud || cloud.robot !== robotId) return;
  const c = canvas.getContext('2d'), P = projector(), dpr = devicePixelRatio || 1;
  if (canvas.width !== Math.round(W * dpr)) { canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr); }   // sharp at any zoom or screen
  c.setTransform(dpr, 0, 0, dpr, 0, 0);
  c.clearRect(0, 0, W, H);
  const line = (a, b, color, width = 1, dash = []) => {
    const [x0, y0] = P(a), [x1, y1] = P(b);
    c.strokeStyle = color; c.lineWidth = width; c.setLineDash(dash);
    c.beginPath(); c.moveTo(x0, y0); c.lineTo(x1, y1); c.stroke(); c.setLineDash([]);
  };
  const text = (p, s, color = '#52514e') => { const [x, y] = P(p); c.fillStyle = color; c.font = '12px system-ui'; c.fillText(s, x + 4, y - 4); };
  for (let v = -1000; v <= 1500; v += 100) {     // the floor, 10 cm squares
    if (v >= -200) line([v, -1000, 0], [v, 1000, 0], v % 500 ? '#eeeeec' : '#d3d2ce');
    if (v <= 1000) line([-200, v, 0], [1500, v, 0], v % 500 ? '#eeeeec' : '#d3d2ce');
  }
  [500, 1000, 1500].forEach(x => text([x, -1000, 0], x / 1000 + ' m', '#8a8984'));
  const ring = (radius, z, color, dash) => {
    for (let i = 0; i < 48; ++i) {
      const a = i * Math.PI / 24, b = (i + 1) * Math.PI / 24;
      line([radius * Math.cos(a), radius * Math.sin(a), z], [radius * Math.cos(b), radius * Math.sin(b), z], color, 1.5, dash);
    }
  };
  ring(cloud.radius_mm, 0, '#52514e', []);
  ring(cloud.radius_mm, cloud.height_mm, '#8a8984', [4, 3]);
  line([0, 0, 0], [120, 0, 0], '#0b0b0b', 2); text([120, 0, 0], 'x');
  line([0, 0, 0], [0, 120, 0], '#0b0b0b', 2); text([0, 120, 0], 'y');
  const dots = [];
  for (const s of cloud.sensors) {
    const color = SENSOR_COLORS[s.sensor] || '#52514e';
    if (!s.origin) continue;
    for (const d of s.open) line(s.origin, s.origin.map((v, i) => v + 400 * d[i]), color + '40', 1);
    const tip = s.origin.map((v, i) => v + 80 * s.axis[i]);
    line(s.origin, tip, color, 2);
    text(tip, s.label, '#0b0b0b');
    s.points.forEach((p, i) => dots.push({p, w: s.weights[i], s, color: colorBy === 'sensor' ? color : heightColor(p[2])}));
  }
  marks = [];
  dots.map(d => ({...d, q: P(d.p)})).sort((a, b) => a.q[2] - b.q[2]).forEach(d => {
    c.fillStyle = d.color;
    c.beginPath(); c.arc(d.q[0], d.q[1], d.w >= 1 ? 3 : 2, 0, 7); c.fill();
    marks.push({x: d.q[0], y: d.q[1], text: `ToF ${d.s.label}: x ${d.p[0]}, y ${d.p[1]}, z ${d.p[2]} mm` +
                                          (d.w < 1 ? ' (weak return)' : '')});
  });
  document.querySelectorAll('#cams button').forEach(b => b.classList.toggle('on', String(CAMERAS[b.dataset.name]) === String([cam.az, cam.el])));
  document.querySelectorAll('#colors button').forEach(b => b.classList.toggle('on', b.dataset.name === colorBy));
  const swatch = s => `<span class="swatch" style="background:${SENSOR_COLORS[s.sensor] || '#52514e'}"></span>`;
  $('legend').innerHTML = colorBy === 'height'
    ? '<div id="heightScale"></div><div class="note" style="display:flex;justify-content:space-between;width:200px"><span>-5 cm</span><span>floor</span><span>+10 cm</span></div>'
    : cloud.sensors.map(s => `${swatch(s)}ToF ${s.label} &nbsp;`).join('');
  $('cloudTable').innerHTML = '<tr><th>ToF</th><th>points</th><th>open</th><th>age s</th></tr>' + cloud.sensors.map(s =>
    `<tr><td>${swatch(s)}${s.label}</td><td>${s.points.length}</td><td>${s.open.length}</td><td>${s.age_s.toFixed(1)}</td></tr>`).join('');
}

function showDetail(d) {
  const s = d.summary;
  $('page').hidden = false;
  $('name').textContent = s.name;
  $('info').textContent = `${s.id} at ${s.address}, ${s.build}` + (s.rssi_dbm == null ? '' : `, Wi-Fi ${s.rssi_dbm} dBm`);
  if (!views(s).some(x => x.key === sensorKey)) { sensorKey = s.sensors[0].key; }
  showSensors(s);
  const sensor = s.sensors.find(x => x.key === sensorKey);
  if (sensorKey === 'imu') showImu(d.imu);
  else if (sensorKey === 'encoders') showEncoders(d.state);
  else if (sensorKey === 'cloud') showCloud();
  else if (sensorKey === 'camera') showCamera(s.camera);
  else showTof(d[sensorKey], sensor.label);
  $('log').textContent = d.logs.slice(-5).join('\n');
}

// ToF recording: every frame of this robot's ToF sensors, with ambient and SPADs, to a CSV.
// A poll sent before the last click may answer after it: recClicks drops those stale answers.
let recording = false, recClicks = 0;
function showRec(r) {
  recording = r.recording;
  $('recBtn').textContent = recording ? 'Stop ToF recording' : 'Start ToF recording';
  $('recBtn').classList.toggle('on', recording);
  $('recNote').textContent = r.path ? `${recording ? 'recording to' : 'saved'} ${r.path}, ${r.frames} frames` : '';
}
async function pollRec() {
  const clicks = recClicks, r = await (await fetch('/api/tof_record?robot=' + robotId)).json();
  if (clicks === recClicks && !$('recBtn').disabled) showRec(r);
}
$('recBtn').onclick = async () => {
  if (!robotId) return;
  recClicks++;
  $('recBtn').disabled = true;
  try {
    const r = await fetch('/api/tof_record', {method: 'POST', headers: {'Content-Type': 'application/json'},
                                               body: JSON.stringify({robot: robotId, on: !recording})});
    showRec(await r.json());
  } catch (e) {
    /* the next poll shows the state */
  } finally {
    $('recBtn').disabled = false;
  }
};

let busy = false;
async function refresh() {
  if (busy) return;
  busy = true;
  try {
    const url = '/api/state' + (robotId ? '?robot=' + robotId : '');
    const state = await (await fetch(url)).json();
    showRobots(state.robots);
    if (state.detail && state.detail.summary.id === robotId) {
      // the camera's address is in the robot list's summary only
      state.detail.summary.camera = (state.robots.find(r => r.id === robotId) || {}).camera || null;
      showDetail(detail = state.detail);
      await pollRec();
    }
    else if (!robotId) { $('page').hidden = true; stopCamera(); reading = null; }
    if (sensorKey === 'cloud' && robotId) {
      cloud = await (await fetch('/api/cloud?robot=' + robotId)).json();
      drawCloud();
    }
  } catch (e) {
    showRobots([]);
    $('page').hidden = true;
    stopCamera();
    reading = null;
  }
  busy = false;
}

// Poll only while the tab is shown; leaving it lets go of the robot and closes the camera stream.
addEventListener('rrv2:tab', e => {
  shown = e.detail === 'test';
  if (shown && !timer) {
    timer = setInterval(refresh, 150);
    refresh();
  } else if (!shown) {
    drive(null);
    clearInterval(timer);
    timer = null;
    stopCamera();
  }
});
addEventListener('rrv2:stopall', () => drive(null));
})();
