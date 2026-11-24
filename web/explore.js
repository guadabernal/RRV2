// The Explore tab: Start (the ticked robots explore on their own, from wherever they were put down), a card per
// robot, the shared map and one map per robot (all in view at once), and click to go. STOP ALL, in the top bar,
// stops the robots and clears the maps. It polls the server only while the tab is shown.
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
  const robots = (M ? M.robots : []).filter(r => r.connected && $('ex-card-' + r.id).querySelector('.use').checked).map(r => r.id);
  post('start', {robots, placement: 'unknown', on_marks: $('ex-marks').checked,
    project: $('ex-record').value, ir_hold: $('ex-ir').checked, ir_min_rise: +$('ex-ir-rise').value || 1000});
};

$('ex-record').onchange = () => { $('ex-ir').checked = $('ex-record').value === 'shape'; remember(); };   // shape runs freeze for IR unless unticked
$('ex-ir').onchange = $('ex-ir-rise').onchange = () => remember();

// record to, freeze for IR and its rise outlast a reload, in this browser only
const KEPT = 'rrv2.explore.recording';
function remember() {
  try {
    localStorage.setItem(KEPT, JSON.stringify({project: $('ex-record').value, ir: $('ex-ir').checked, rise: $('ex-ir-rise').value}));
  } catch (e) { /* storage blocked: the defaults stand */ }
}
try {
  const kept = JSON.parse(localStorage.getItem(KEPT) || 'null');
  if (kept) {
    if ([...$('ex-record').options].some(o => o.value === kept.project)) $('ex-record').value = kept.project;
    $('ex-ir').checked = !!kept.ir;
    if (+kept.rise > 0) $('ex-ir-rise').value = kept.rise;
  }
} catch (e) { /* nothing kept, or storage blocked */ }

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
    card.innerHTML = `<label><input type="checkbox" class="use" checked> <b></b></label><span class="mode"></span> <small class="state"></small>
      <small class="target"></small><small class="log"></small>`;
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
    panel.innerHTML = `<h3><span class="swatch"></span><span></span></h3><div class="fit"><canvas class="map" id="ex-map-${r.id}"></canvas></div>`;
    panel.querySelector('.swatch').style.background = r.color;
    panel.querySelector('h3 span:last-child').textContent = r.name;
    panel.querySelector('canvas').onclick = clicked;
    return panel;
  }));
}

// What a robot is doing now, in a word, and its kind: go, wait, rx (reading an IR emitter) or off.
function mode(r) {
  if (!r.connected) return ['disconnected', 'off'];
  if (!r.running) return [r.state === 'done' ? 'done' : r.state === 'idle' ? 'idle' : 'stopped', 'off'];
  if (r.receiving ?? /^frozen for IR/.test(r.reason)) return ['receiving IR', 'rx'];
  if (r.state === 'learn' || r.state === 'spin') return ['looking around', 'go'];
  if (r.state === 'hold' || /^waiting/.test(r.reason)) return ['waiting', 'wait'];
  return [M.phase === 'home' ? 'going home' : 'exploring', 'go'];
}

// The mission in a line: what it is doing, in a word, then the numbers, each named.
const PHASES = {idle: ['idle', 'off'], spin: ['looking around', 'go'], explore: ['exploring', 'go'], home: ['going home', 'go'],
                done: ['done', 'off'], stopped: ['stopped', 'off']};
function status(running) {
  const el = (tag, text, cls) => { const e = document.createElement(tag); e.textContent = text; if (cls) e.className = cls; return e; };
  const fact = (name, value) => { const s = el('span', name + ' '); s.append(el('b', value)); return s; };
  const count = groups => (groups || []).reduce((n, f) => n + f.length, 0);
  const receiving = M.robots.filter(r => mode(r)[1] === 'rx').map(r => r.name);
  const [doing, kind] = PHASES[M.phase] || [M.phase, 'off'];
  const parts = [el('span', doing, 'mode ' + kind)];
  if (receiving.length) parts.push(el('span', 'receiving IR: ' + receiving.join(', '), 'mode rx'));
  if (M.reason) parts.push(el('span', M.reason));
  if (running) {
    parts.push(fact('time', `${Math.round(M.elapsed_s)} s`), fact('mapped', `${M.known_m2} m²`), fact('frontier', `${M.frontier_cells ?? count(M.frontiers)} cells`),
                    fact('behind doubt', `${M.blocked_cells ?? count(M.blocked)} cells`),
                    fact('plan', `${M.plan.version} (${M.plan.reason || '-'})`));
    if (M.ir_hold) parts.push(fact('freeze for IR', 'on'));
  }
  if (M.recording) parts.push(fact(running ? 'recording to' : 'last run recorded to', M.recording));
  $('ex-status').replaceChildren(...parts);
}

// The legend beside the shared map, as the figures draw theirs (dust/analysis/replay.py): the map's states as
// patches, each robot's path in its colour, the start; then what only the live map shows.
function legend() {
  const key = M.robots.filter(r => r.pose).map(r => r.id + r.color).join();
  if ($('ex-legend').dataset.key === key) return;
  $('ex-legend').dataset.key = key;
  const INK = '#52514e';
  const svg = inner => `<svg width="30" height="14" viewBox="0 0 30 14">${inner}</svg>`;
  const patch = fill => svg(`<rect x="3" y="2" width="24" height="10" fill="${fill}" stroke="#9a9a9a"/>`);
  const stroke = (color, width, dash = '') => svg(`<line x1="1" y1="7" x2="29" y2="7" stroke="${color}" stroke-width="${width}" stroke-dasharray="${dash}"/>`);
  const cell = (fill, rim) => svg(`<rect x="12" y="4" width="6" height="6" fill="${fill}" stroke="${rim}" stroke-width="1.5"/>`);
  const rows = [[patch('#000000'), 'occupied'], [patch('#f0961e'), 'suspect'], [patch('#ebebeb'), 'free'], [patch('#808080'), 'unknown'],
    ...M.robots.filter(r => r.pose).map(r => [stroke(r.color, 1.5), `${r.name} path`]),
    [svg(`<circle cx="15" cy="7" r="4.5" fill="${INK}" stroke="#fff"/>`), 'start'],
    null,
    [svg(`<circle cx="13" cy="7" r="5" fill="${INK}55" stroke="${INK}" stroke-width="1.5"/><line x1="13" y1="7" x2="24" y2="7" stroke="${INK}" stroke-width="1.5"/>`), 'robot, now'],
    [svg(`<ellipse cx="15" cy="7" rx="12" ry="5" fill="none" stroke="${INK}" stroke-dasharray="3 3"/>`), 'where it may be (95%)'],
    [stroke(INK, 3), 'planned path'],
    [svg(`<path d="M10 2 L20 12 M20 2 L10 12" stroke="${INK}" stroke-width="2.5"/>`), 'target'],
    [stroke(INK, 2, '2 4'), 'what it will face there'],
    [cell('#ffd400', '#7a6400'), 'frontier'], [cell('#e03030', '#6e1010'), 'frontier behind doubt']];
  $('ex-legend').innerHTML = rows.map(r => r ? `<div>${r[0]}<span></span></div>` : '<div class="gap"></div>').join('');
  $('ex-legend').querySelectorAll('span').forEach((s, i) => { s.textContent = rows.filter(Boolean)[i][1]; });
}

function cards() {
  const running = RUNNING.has(M.phase);
  for (const r of M.robots) {
    const card = $('ex-card-' + r.id);
    const [doing, kind] = mode(r);
    card.querySelector('.mode').textContent = doing;
    card.querySelector('.mode').className = 'mode ' + kind;
    card.querySelector('.state').textContent = (r.connected ? r.state : 'disconnected') + (r.reason ? ': ' + r.reason : '') +
      (r.driven_m ? `, ${r.driven_m} m driven` : '') + (r.calibrated ? '' : ', not calibrated: it may not drive');
    const loc = M.localization?.robots?.[r.id];
    if (loc) card.querySelector('.state').textContent += M.localization.ready ?
      `, position uncertainty ≈${Math.round(1000 * loc.position_sigma_m)} mm (1σ)` : ', map not yet registered';
    const t = r.target;
    card.querySelector('.target').textContent = !t ? '' : t.look_at ?
      `looking closer at something doubtful near (${t.look_at[0].toFixed(2)}, ${t.look_at[1].toFixed(2)})` :
      `target (${t.xy[0].toFixed(2)}, ${t.xy[1].toFixed(2)})` +
      (t.aside ? ', out of another robot\'s way' : t.home ? ', home' :
       t.utility === null ? ' sent by hand' : `, utility ${t.utility}, cost ${t.cost}`);
    card.querySelector('.log').textContent = r.log;
    card.querySelector('.use').disabled = running;
    card.querySelector('.go').classList.toggle('on', pick === r.id);
  }
  status(running);
  legend();
  if (M.session_project) $('ex-record').value = M.session_project;     // --record: the server's capture takes every start
  $('ex-record').disabled = running || !!M.session_project;
  const dust = $('ex-record').value !== 'shape';       // dust runs have no IR emitters: freezing for IR is the shape project's
  if (dust) $('ex-ir').checked = false;
  $('ex-ir').disabled = running || dust;
  $('ex-ir-rise').disabled = running || !$('ex-ir').checked;
  const name = pick && (M.robots.find(r => r.id === pick) || {}).name;
  $('ex-marks').disabled = running;
  const ticked = M.robots.filter(r => r.connected && $('ex-card-' + r.id).querySelector('.use').checked);
  const marks = !running && $('ex-marks').checked && ticked.length > 1 &&
    `- before Start, put them in a row facing the same way: ${ticked.map((r, k) => k ? `${r.name} 30 cm to the right of ${ticked[k - 1].name}` : r.name).join(', ')}`;
  $('ex-sharedinfo').textContent = name ? `- click a map to send ${name} there` : marks ? marks :
    M.extent && M.localization && !M.localization.ready ? '- separate maps: each robot explores its own until they overlap' :
    M.extent ? '' : '- none yet';
  document.querySelectorAll('canvas.map').forEach(c => c.classList.toggle('picking', !!pick));
}

// The canvas as large as its box (.fit) lets the whole extent be: the maps fit the window, with no scrolling.
// The maps get the height the window has left under the controls and the cards, so nothing needs scrolling to.
function fitMaps() {
  const tab = $('tab-explore'), maps = tab.querySelector('.maps');
  const left = tab.getBoundingClientRect().bottom - (maps.getBoundingClientRect().top + tab.scrollTop) - 12;
  maps.style.height = Math.max(320, Math.floor(left)) + 'px';
}
addEventListener('resize', () => { if (M && !$('tab-explore').hidden) { fitMaps(); poll(); } });

function view(canvas, extent) {
  const [x0, x1, y0, y1] = extent, box = canvas.parentElement;
  const s = Math.max(1e-6, Math.min(box.clientWidth / (x1 - x0), box.clientHeight / (y1 - y0)));
  canvas.width = Math.max(1, Math.round((x1 - x0) * s));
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
  const extent = M.extent;
  if (!extent) {               // no maps (idle, or stopped and cleared): blank the canvas and forget the old picture
    canvas.getContext('2d').clearRect(0, 0, canvas.width, canvas.height);
    delete bitmaps[name];
    return;
  }
  const v = view(canvas, extent), g = canvas.getContext('2d');
  canvas.view = v;
  const b = bitmaps[name];
  if (b && M.extent) {
    g.imageSmoothingEnabled = false;
    const [x0, x1, y0, y1] = b.extent;
    g.drawImage(b.img, v.X(x0), v.Y(y1), (x1 - x0) * v.s, (y1 - y0) * v.s);
  }
  const of = (only && M.robots.find(r => r.id === only)) || M;     // a robot's map shows its own joined map's frontiers
  cells(g, v, of.frontiers || [], '#ffd400', '#7a6400');
  cells(g, v, of.blocked || [], '#e03030', '#6e1010');
  for (const r of M.robots) {
    if ((only && r.id !== only) || !r.pose) continue;
    const loc = M.localization?.robots?.[r.id];
    const anchor = M.localization?.robots?.[M.robots.find(x => x.pose)?.id];
    if (!only && M.localization && !M.localization.ready && loc?.component !== anchor?.component) continue;
    line(g, v, r.trail, r.color, 1.5);
    if (r.trail.length) {                        // where it started: a circle, as in the figures
      g.beginPath(); g.arc(v.X(r.trail[0][0]), v.Y(r.trail[0][1]), 5, 0, 2 * Math.PI);
      g.fillStyle = r.color; g.fill(); g.strokeStyle = '#fff'; g.lineWidth = 1.5; g.stroke();
    }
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
      if (aim) {                                   // the forward sensor view, oriented toward the task
        g.setLineDash([4, 4]); g.lineWidth = 1.5;
        const a = -Math.atan2(aim[1] - y, aim[0] - x), half = 95 * Math.PI / 360;
        g.beginPath(); g.moveTo(v.X(x), v.Y(y)); g.arc(v.X(x), v.Y(y), M.max_range_m * v.s, a - half, a + half);
        g.closePath(); g.stroke(); g.setLineDash([]);
      }
    }
    const [x, y, h] = r.pose;
    const cov = loc?.covariance;
    if (cov && M.localization.ready) {
      const a = cov[0][0], b = cov[0][1], d = cov[1][1];
      const root = Math.hypot(a - d, 2 * b);
      const major = 2.45 * Math.sqrt(Math.max(0, (a + d + root) / 2));
      const minor = 2.45 * Math.sqrt(Math.max(0, (a + d - root) / 2));
      g.setLineDash([3, 3]); g.strokeStyle = r.color; g.lineWidth = 1;
      g.beginPath(); g.ellipse(v.X(x), v.Y(y), major * v.s, minor * v.s,
        -0.5 * Math.atan2(2 * b, a - d), 0, 2 * Math.PI); g.stroke(); g.setLineDash([]);
    }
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
    fitMaps();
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
