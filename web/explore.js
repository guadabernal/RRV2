// The Explore tab: Start, Reset maps, a card per robot, the shared map and one map per robot, and click
// to go. It polls the server only while the tab is shown.
(() => {
'use strict';
const $ = id => document.getElementById(id);
const RUNNING = new Set(['spin', 'explore', 'home']);
const CASING = 'rgba(0, 0, 0, .45)';     // under robot overlays, so every robot colour reads on white and grey
let M = null, layout = null, pick = null, timers = [], polling = false, loading = false, noteTimer = 0;
const bitmaps = {};          // map name -> {img, extent}

async function post(path, body = {}) {
  let text;
  try {
    const r = await fetch('/api/' + path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
    text = (await r.json()).error || 'ok';
  } catch (e) {
    text = 'no answer from the server';
  }
  $('ex-note').textContent = text;
  $('ex-note').className = text === 'ok' ? 'ok' : 'bad';
  clearTimeout(noteTimer);
  noteTimer = setTimeout(() => { $('ex-note').textContent = ''; }, 5000);
}

$('ex-start').onclick = () => {
  const robots = [], start_poses = {};
  for (const r of M ? M.robots : []) {
    const card = $('ex-card-' + r.id);
    if (!r.connected || !card.querySelector('.use').checked) continue;
    const [x, y, deg] = [...card.querySelectorAll('input.pose')].map(i => parseFloat(i.value) || 0);
    robots.push(r.id);
    start_poses[r.id] = [x, y, deg * Math.PI / 180];
  }
  post('start', {robots, start_poses, dry_run: $('ex-dry').checked, algorithm: +$('ex-alg').value});
};
$('ex-reset').onclick = () => post('reset');

// Cards and per-robot maps are rebuilt only when the set of robots changes, so inputs keep their values.
function build() {
  const key = M.robots.map(r => r.id).join();
  if (key === layout) return;
  layout = key;
  $('ex-cards').replaceChildren(...M.robots.map(r => {
    const card = document.createElement('div');
    card.className = 'card';
    card.id = 'ex-card-' + r.id;
    card.style.borderLeftColor = r.color;
    const deg = Math.round(r.start_pose[2] * 180 / Math.PI);
    card.innerHTML = `<label><input type="checkbox" class="use" checked> <b></b></label> <small class="state"></small>
      <small>start x <input class="pose" value="${r.start_pose[0]}"> y <input class="pose" value="${r.start_pose[1]}">
      heading <input class="pose" value="${deg}">&deg;</small><small class="target"></small><small class="log"></small>`;
    card.querySelector('b').textContent = r.name;
    const stop = document.createElement('button');
    stop.textContent = 'Stop';
    stop.className = 'danger';
    stop.onclick = () => post('stop/' + r.id);
    const go = document.createElement('button');
    go.textContent = 'Click to go';
    go.className = 'go';
    go.onclick = () => { pick = pick === r.id ? null : r.id; cards(); };
    card.append(stop, go);
    return card;
  }));
  if (!M.robots.length) $('ex-cards').innerHTML = '<div class="empty">Waiting for robots...</div>';
  $('ex-mine').replaceChildren(...M.robots.map(r => {
    const panel = document.createElement('div');
    panel.className = 'panel';
    panel.innerHTML = `<h3><span class="swatch"></span><span></span></h3><canvas class="map" id="ex-map-${r.id}"></canvas>`;
    panel.querySelector('.swatch').style.background = r.color;
    panel.querySelector('h3 span:last-child').textContent = r.name;
    panel.querySelector('canvas').onclick = clicked;
    return panel;
  }));
}

function cards() {
  const running = RUNNING.has(M.phase);
  for (const r of M.robots) {
    const card = $('ex-card-' + r.id);
    card.querySelector('.state').textContent = (r.connected ? r.state : 'disconnected') + (r.reason ? ': ' + r.reason : '') +
      (r.driven_m ? `, ${r.driven_m} m driven` : '') + (r.calibrated ? '' : ', not calibrated (dry run only)');
    const t = r.target;
    card.querySelector('.target').textContent = !t ? '' : t.look_at ?
      `looking closer at something doubtful near (${t.look_at[0].toFixed(2)}, ${t.look_at[1].toFixed(2)})` :
      `target (${t.xy[0].toFixed(2)}, ${t.xy[1].toFixed(2)})` +
      (t.utility === null ? ' sent by hand' : `, utility ${t.utility}, cost ${t.cost}`);
    card.querySelector('.log').textContent = r.log;
    card.querySelectorAll('input').forEach(i => { i.disabled = running; });
    card.querySelector('.go').classList.toggle('on', pick === r.id);
  }
  $('ex-status').textContent = `${M.phase}${M.reason ? ': ' + M.reason : ''} | ${M.elapsed_s} s | ${M.known_m2} m² known | ` +
    `${M.frontiers.reduce((n, f) => n + f.length, 0)} frontier cells (yellow), ` +
    `${(M.blocked || []).reduce((n, f) => n + f.length, 0)} behind something doubtful (red) | plan ${M.plan.version} (${M.plan.reason || '-'})`;
  const name = pick && (M.robots.find(r => r.id === pick) || {}).name;
  $('ex-sharedinfo').textContent = name ? `- click a map to send ${name} there` : M.extent ? '' : '- none yet';
  document.querySelectorAll('canvas.map').forEach(c => c.classList.toggle('picking', !!pick));
}

function view(canvas) {
  const [x0, x1, y0, y1] = M.extent, s = canvas.clientWidth / (x1 - x0);
  canvas.width = canvas.clientWidth;
  canvas.height = Math.max(1, Math.round((y1 - y0) * s));
  return {s, x0, y1, X: x => (x - x0) * s, Y: y => (y1 - y) * s};
}

// A polyline in metres, over a darker casing when asked.
function line(g, v, points, color, width, casing) {
  if (points.length < 2) return;
  const trace = () => {
    g.beginPath();
    points.forEach(([x, y], i) => i ? g.lineTo(v.X(x), v.Y(y)) : g.moveTo(v.X(x), v.Y(y)));
    g.stroke();
  };
  if (casing) { g.strokeStyle = CASING; g.lineWidth = width + 2; trace(); }
  g.strokeStyle = color; g.lineWidth = width; trace();
}

// Frontier cells as small squares with a dark rim of their own hue: readable on free white and unknown grey.
function cells(g, v, groups, color, rim) {
  g.fillStyle = rim;
  for (const f of groups) for (const [x, y] of f) g.fillRect(v.X(x) - 2.5, v.Y(y) - 2.5, 5, 5);
  g.fillStyle = color;
  for (const f of groups) for (const [x, y] of f) g.fillRect(v.X(x) - 1.5, v.Y(y) - 1.5, 3, 3);
}

function draw(canvas, name, only) {
  if (!canvas) return;
  if (!M.extent) {             // no maps (idle or reset): blank the canvas and forget the old picture
    canvas.getContext('2d').clearRect(0, 0, canvas.width, canvas.height);
    delete bitmaps[name];
    return;
  }
  const v = view(canvas), g = canvas.getContext('2d');
  canvas.view = v;
  const b = bitmaps[name];
  if (b) {
    g.imageSmoothingEnabled = false;
    const [x0, x1, y0, y1] = b.extent;
    g.drawImage(b.img, v.X(x0), v.Y(y1), (x1 - x0) * v.s, (y1 - y0) * v.s);
  }
  cells(g, v, M.frontiers, '#ffd400', '#7a6400');
  cells(g, v, M.blocked || [], '#e03030', '#6e1010');
  for (const r of M.robots) {
    if ((only && r.id !== only) || !r.pose) continue;
    line(g, v, r.trail, r.color + 'aa', 1.5);
    line(g, v, r.path, r.color, 3, true);
    const aim = r.target && (r.target.look_at || r.target.face);
    if (aim) {                                   // dotted line from the target to what the robot will face there
      g.setLineDash([2, 4]);
      line(g, v, [r.target.xy, aim], r.color, 2, true);
      g.setLineDash([]);
    }
    if (r.target) {
      const [x, y] = r.target.xy, k = 7;
      const cross = () => {
        g.beginPath(); g.moveTo(v.X(x) - k, v.Y(y) - k); g.lineTo(v.X(x) + k, v.Y(y) + k);
        g.moveTo(v.X(x) + k, v.Y(y) - k); g.lineTo(v.X(x) - k, v.Y(y) + k); g.stroke();
      };
      g.strokeStyle = CASING; g.lineWidth = 5; cross();
      g.strokeStyle = r.color; g.lineWidth = 3; cross();
      g.setLineDash([4, 4]); g.lineWidth = 1.5;   // the area Burgard's utility discounts around a target
      g.beginPath(); g.arc(v.X(x), v.Y(y), M.max_range_m * v.s, 0, 2 * Math.PI); g.stroke(); g.setLineDash([]);
    }
    const [x, y, h] = r.pose;
    const body = () => { g.beginPath(); g.arc(v.X(x), v.Y(y), r.radius * v.s, 0, 2 * Math.PI); };
    const heading = () => {
      g.beginPath(); g.moveTo(v.X(x), v.Y(y));
      g.lineTo(v.X(x + 1.6 * r.radius * Math.cos(h)), v.Y(y + 1.6 * r.radius * Math.sin(h))); g.stroke();
    };
    body(); g.fillStyle = r.color + '66'; g.fill();
    g.strokeStyle = CASING; g.lineWidth = 4; g.stroke(); heading();
    g.strokeStyle = r.color; g.lineWidth = 2; body(); g.stroke(); heading();
  }
}

function clicked(e) {
  const v = e.target.view;
  if (!pick || !v) return;
  post('goto/' + pick, {x: v.x0 + e.offsetX / v.s, y: v.y1 - e.offsetY / v.s});
  pick = null;
  if (M) cards();
}
$('ex-shared').onclick = clicked;

async function poll() {
  if (polling) return;
  polling = true;
  try {
    try {
      M = await (await fetch('/api/mission')).json();
    } catch (e) {
      $('ex-status').textContent = 'no answer from the server';
      return;
    }
    build();
    cards();
    draw($('ex-shared'), 'shared', null);
    M.robots.forEach(r => draw($('ex-map-' + r.id), r.id, r.id));
  } finally {
    polling = false;
  }
}

async function maps() {
  if (loading || !M || !M.extent) return;
  loading = true;
  const extent = M.extent.slice();
  const names = ['shared', ...M.robots.filter(r => r.pose).map(r => r.id)];
  await Promise.all(names.map(async name => {
    try {
      const r = await fetch(`/api/map/${name}.png?extent=${extent.join(',')}`);
      if (r.ok) bitmaps[name] = {img: await createImageBitmap(await r.blob()), extent};
    } catch (e) { /* next round */ }
  }));
  loading = false;
}

addEventListener('rrv2:tab', e => {
  timers.forEach(clearInterval);
  timers = [];
  if (e.detail !== 'explore') return;
  timers = [setInterval(poll, 200), setInterval(maps, 1000)];
  poll().then(maps);
});
})();
