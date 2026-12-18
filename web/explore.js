// The Explore tab: Start (the ticked robots explore on their own, from wherever they were put down, drive a set route,
// or are driven by hand with the arrow keys), a card per robot, the shared map and one map per robot (all in view at
// once), and click to go. For the shape project's vine experiments: what a robot does about an IR emitter, whether it
// reads the LEDs by their code book, a label and a note for the capture, and whether the emitter's scheme (set on the
// Shape tab) starts some time into the run. STOP ALL, in the top
// bar, stops the robots and clears the maps. It polls the server only while the tab is shown.
(() => {
'use strict';
const $ = id => document.getElementById(id);
const RUNNING = new Set(['spin', 'explore', 'home', 'manual']);
const LED = '#b5175e', NEW = '#35c4d7';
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
  return text === 'ok';
}

$('ex-start').onclick = () => {
  const robots = (M ? M.robots : []).filter(r => r.connected && $('ex-card-' + r.id).querySelector('.use').checked).map(r => r.id);
  const shape = $('ex-record').value === 'shape', manual = $('ex-mode').value === 'manual', route = $('ex-mode').value === 'route';
  const body = {robots, placement: route ? 'approximate' : 'unknown', project: $('ex-record').value, mode: manual ? 'manual' : 'explore',
    route: route ? $('ex-route').value : null,
    ir_mode: shape ? $('ex-ir').value : 'off', ir_read: shape && $('ex-ir-read').checked, ir_min_rise: +$('ex-ir-rise').value || 1000,
    ir_watch_s: +$('ex-ir-watch').value || 10, ir_approach_m: (+$('ex-ir-approach').value || 0) / 100,
    keep_moving: shape && $('ex-patrol').checked};
  if (shape) {
    body.experiment = {label: $('ex-label').value.trim(), note: $('ex-notes').value.trim()};
    if ($('ex-flash').checked) body.emitter = {scheme: window.rrv2Vine.scheme(), after_s: +$('ex-flash-after').value || 0};
    if (body.ir_read) body.code_book = window.rrv2Vine.scheme();     // its words and bit time: what the robots are told of the LEDs
  }
  if (manual && robots.length === 1) $('ex-hand-robot').value = robots[0];     // by hand: the arrow keys drive it
  post('start', body);
};

// With a growing vine part of the way out, a pause is for the next LED to come out: it starts to flash with the pause.
const nextLed = () => window.rrv2Vine.connected() && outNow() !== null && outNow() < window.rrv2Vine.count() ? outNow() : null;
$('ex-pause').onclick = async () => {
  const on = !M.paused, led = nextLed();
  if (!await post('pause', {on})) return;
  M.paused = on;                // before the next poll says so: a second click is a Resume
  if (on && led !== null) window.rrv2Vine.letOut(led + 1);
};

// The vine experiments (shape/README.md): each sets what a run of it needs; change anything before Start. The set-route
// ones drive the same course every run with nothing done about the light, so one flashing scheme can be held against another.
const WORDS = {name: 'words', leds: 'all', bit_ms: 300, book: 0, bits: 0, repeat: 0};
const PRESETS = {
  'P': {label: 'pose check', mode: 'explore', ir: 'off', flash: false, patrol: true},
  '1': {label: '1 map, no LEDs', mode: 'explore', ir: 'off', flash: false},
  'D': {label: 'dark for 120 s, then words', mode: 'explore', ir: 'track', read: true, flash: true, after: 120, patrol: true, scheme: WORDS},
  'G': {label: 'growing vine', mode: 'explore', ir: 'track', read: true, flash: true, after: 0, patrol: true, scheme: WORDS, out: 0},
  'H': {label: 'growing vine, robot still', mode: 'manual', ir: 'off', read: true, flash: true, after: 0, scheme: WORDS, out: 0},
  'S': {label: 'standing still, LEDs dark', mode: 'manual', ir: 'off', flash: false},
  'N': {label: 'set route, LEDs dark', mode: 'route', route: 'shape/vine_pass', ir: 'off', flash: false},
  'W': {label: 'words, explore and read', mode: 'explore', ir: 'track', read: true, flash: true, after: 0, patrol: true, scheme: WORDS},
  'R3': {label: 'set route, words 300 ms', mode: 'route', route: 'shape/vine_pass', ir: 'off', read: true, flash: true, after: 0, scheme: WORDS},
  'R2': {label: 'set route, words 200 ms', mode: 'route', route: 'shape/vine_pass', ir: 'off', read: true, flash: true, after: 0,
         scheme: {...WORDS, bit_ms: 200}},
  'R5': {label: 'set route, 15-bit frames 500 ms', mode: 'route', route: 'shape/vine_pass', ir: 'off', read: true, flash: true, after: 0,
         scheme: {name: 'codes', leds: 'all', bit_ms: 500, frames: 0, pause_ms: 0, repeat: 0}},
};
$('ex-preset').onchange = () => {
  const p = PRESETS[$('ex-preset').value];
  if (!p) return;
  $('ex-record').value = M && M.session_project ? M.session_project : 'shape';
  $('ex-mode').value = p.mode;
  $('ex-ir').value = p.ir;
  $('ex-ir-read').checked = !!p.read;
  if (p.route && [...$('ex-route').options].some(o => o.value === p.route)) $('ex-route').value = p.route;
  $('ex-flash').checked = p.flash;
  $('ex-patrol').checked = !!p.patrol;
  if (p.after !== undefined) $('ex-flash-after').value = p.after;
  if (p.scheme) window.rrv2Vine.setScheme(p.scheme);
  $('ex-label').value = p.label;
  if (window.rrv2Vine.connected()) window.rrv2Vine.letOut(p.out === undefined ? 'all' : p.out);
  remember();
  flashText();
};

const outNow = () => window.rrv2Vine.out();
$('ex-out-less').onclick = () => window.rrv2Vine.letOut(Math.max(0, (outNow() === null ? window.rrv2Vine.count() : outNow()) - 1));
$('ex-out-more').onclick = () => window.rrv2Vine.letOut(Math.min(window.rrv2Vine.count(), (outNow() === null ? window.rrv2Vine.count() : outNow()) + 1));
$('ex-out-all').onclick = () => window.rrv2Vine.letOut('all');

function flashText() {
  $('ex-flash-text').textContent = $('ex-flash').checked ? `${window.rrv2Vine.text()} (change it on the Shape tab)` : '';
  $('ex-flash-text').className = 'note' + ($('ex-flash').checked && !window.rrv2Vine.connected() ? ' bad' : '');
  if ($('ex-flash').checked && !window.rrv2Vine.connected()) $('ex-flash-text').textContent += ': the emitter is not connected';
}
addEventListener('rrv2:scheme', flashText);

$('ex-record').onchange = () => { if ($('ex-record').value !== 'shape') $('ex-ir').value = 'off'; remember(); };   // dust runs have no emitters
const KEEP = ['ex-record', 'ex-mode', 'ex-route', 'ex-ir', 'ex-ir-rise', 'ex-ir-read', 'ex-ir-watch', 'ex-ir-approach', 'ex-preset', 'ex-label', 'ex-notes',
              'ex-patrol', 'ex-flash', 'ex-flash-after'];
KEEP.filter(id => id !== 'ex-record' && id !== 'ex-preset').forEach(id => $(id).addEventListener('change', () => { remember(); flashText(); }));

// what is set here outlasts a reload, in this browser only
const KEPT = 'rrv2.explore.settings';
function remember() {
  try {
    localStorage.setItem(KEPT, JSON.stringify(Object.fromEntries(KEEP.map(id => [id, $(id).type === 'checkbox' ? $(id).checked : $(id).value]))));
  } catch (e) { /* storage blocked: the defaults stand */ }
}
try {
  const kept = JSON.parse(localStorage.getItem(KEPT) || 'null') || {};
  for (const id of KEEP) {
    if (kept[id] === undefined) continue;
    if ($(id).type === 'checkbox') $(id).checked = !!kept[id];
    else if ($(id).tagName !== 'SELECT' || [...$(id).options].some(o => o.value === kept[id])) $(id).value = kept[id];
  }
} catch (e) { /* nothing kept, or storage blocked */ }

// the routes of every project (<project>/routes/*.json), read once: a course the robots drive the same every run
fetch('/api/routes').then(r => r.json()).then(routes => {
  const kept = (() => { try { return (JSON.parse(localStorage.getItem(KEPT) || 'null') || {})['ex-route']; } catch (e) { return null; } })();
  $('ex-route').replaceChildren(...routes.map(r => {
    const o = new Option(r.name + (r.error ? ' (unreadable)' : ''), r.name);
    o.title = r.error || r.description || '';
    o.disabled = !!r.error;
    return o;
  }));
  if (kept && routes.some(r => r.name === kept && !r.error)) $('ex-route').value = kept;
  if (!routes.length) $('ex-mode').querySelector('option[value="route"]').disabled = true;
}).catch(() => {});

// Driving by hand from this tab: the arrow keys, for the robot picked, as on the Test tab. While a key is held the
// command repeats; the server stops the robot if the repeats end.
let driving = null, onTab = false;
function hand(direction) {
  const robot = $('ex-hand-robot').value;
  if (!robot || driving === direction) return;
  driving = direction;
  drivePost(robot, direction || 'stop');
}
function drivePost(robot, direction) {
  fetch('/api/drive', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({robot, direction})}).catch(() => {});
}
setInterval(() => { if (driving && $('ex-hand-robot').value) drivePost($('ex-hand-robot').value, driving); }, 100);
const KEYS = {ArrowUp: 'forward', ArrowDown: 'back', ArrowLeft: 'left', ArrowRight: 'right'};
addEventListener('keydown', e => {
  if (!onTab || !KEYS[e.key] || !$('ex-hand-robot').value || /^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName)) return;
  e.preventDefault();
  hand(KEYS[e.key]);
});
addEventListener('keyup', e => { if (KEYS[e.key] === driving) hand(null); });
addEventListener('blur', () => hand(null));
document.addEventListener('visibilitychange', () => { if (document.hidden) hand(null); });
addEventListener('rrv2:stopall', () => hand(null));
$('ex-hand-robot').onchange = () => { driving = null; $('ex-hand-robot').blur(); };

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
  const by = $('ex-hand-robot').value;
  $('ex-hand-robot').replaceChildren(new Option('nobody', ''), ...M.robots.filter(r => r.connected).map(r => new Option(r.name, r.id)));
  if (M.robots.some(r => r.connected && r.id === by)) $('ex-hand-robot').value = by;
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
  if (M.phase === 'manual') return [r.pose ? 'by hand' : 'idle', r.pose ? 'go' : 'off'];
  if (M.paused && r.running) return ['paused', 'wait'];
  if (!r.running) return [r.state === 'done' ? 'done' : r.state === 'idle' ? 'idle' : 'stopped', 'off'];
  if (/an IR emitter$/.test(r.reason)) return [/^watching/.test(r.reason) ? 'watching IR' : 'turning to IR', 'rx'];
  if (r.state === 'learn' || r.state === 'spin') return ['looking around', 'go'];
  if (r.state === 'hold' || /^waiting/.test(r.reason)) return ['waiting', 'wait'];
  return [M.phase === 'home' ? 'going home' : 'exploring', 'go'];
}

// The mission in a line: what it is doing, in a word, then the numbers, each named.
const PHASES = {idle: ['idle', 'off'], spin: ['looking around', 'go'], explore: ['exploring', 'go'], home: ['going home', 'go'],
                manual: ['driven by hand', 'go'], done: ['done', 'off'], stopped: ['stopped', 'off']};
function status(running) {
  const el = (tag, text, cls) => { const e = document.createElement(tag); e.textContent = text; if (cls) e.className = cls; return e; };
  const fact = (name, value) => { const s = el('span', name + ' '); s.append(el('b', value)); return s; };
  const count = groups => (groups || []).reduce((n, f) => n + f.length, 0);
  const receiving = M.robots.filter(r => mode(r)[1] === 'rx').map(r => r.name);
  const [doing, kind] = M.paused ? ['PAUSED: the robots stand still, the recording goes on', 'wait'] : M.patrolling ? ['map done, keeping on the move', 'go'] : PHASES[M.phase] || [M.phase, 'off'];
  const parts = [el('span', doing, 'mode ' + kind)];
  if (receiving.length) parts.push(el('span', 'receiving IR: ' + receiving.join(', '), 'mode rx'));
  if (M.reason) parts.push(el('span', M.reason));
  if (running) {
    parts.push(fact('time', `${Math.round(M.elapsed_s)} s`), fact('mapped', `${M.known_m2} m²`), fact('frontier', `${count(M.frontiers)} cells`),
                    fact('behind doubt', `${count(M.blocked)} cells`),
                    fact('plan', `${M.plan.version} (${M.plan.reason || '-'})`));
    if (M.ir_mode && M.ir_mode !== 'off') parts.push(fact('on IR', 'turn to centre it' +
      (M.ir_reading ? ', reading the LEDs' : '')));
    if (M.experiment && M.experiment.label) parts.push(fact('experiment', M.experiment.label));
  }
  if (M.vine) {
    const placed = M.vine.leds.filter(p => p.basis !== 'unsettled').map(p => p.led), open = M.vine.leds.filter(p => p.basis === 'unsettled' && p.stands).map(p => p.led);
    parts.push(fact('LEDs placed', placed.length ? placed.join(', ') : 'none yet'));
    if (open.length) parts.push(fact('seen, place still open', open.join(', ')));
    parts.push(fact('lights read', `${M.vine.read}`));
    if (M.vine.let_go) parts.push(fact('seen only through the vine', `${M.vine.let_go} cells`));
    if (M.vine.error || M.vine.dropped) parts.push(el('span', M.vine.error || `${M.vine.dropped} frames left out of the LED placing: this computer is behind`, 'bad'));
  }
  for (const c of M.changes || []) parts.push(fact('new here', `${c.cells.length} cells since ${c.since_s} s ago, the last ${c.last_s} s ago`));
  if (M.recording) parts.push(fact(running ? 'recording to' : 'last run recorded to', M.recording));
  $('ex-status').replaceChildren(...parts);
}

// The legend beside the shared map, as the figures draw theirs (dust/analysis/replay.py): the map's states as
// patches, each robot's path in its colour, the start; then what only the live map shows.
function legend() {
  const key = M.robots.filter(r => r.pose).map(r => r.id + r.color).join() + !!M.vine + !!(M.changes || []).length;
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
    ...(M.vine ? [[svg(`<circle cx="15" cy="7" r="4.5" fill="${LED}" stroke="#fff"/>`), 'LED observed'],
      [svg(`<circle cx="15" cy="7" r="4" fill="#fff" stroke="${LED}" stroke-width="2"/>`), 'LED derived, between two'],
      [stroke(LED, 1.5), 'the vine between them']] : []),
    ...((M.changes || []).length ? [[cell(NEW, '#0b5f6b'), 'appeared since first seen'],
      [svg(`<circle cx="15" cy="7" r="5.5" fill="none" stroke="#0b5f6b" stroke-width="2"/>`), 'where it came to last']] : []),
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
       t.utility === null ? (M.patrolling ? ', keeping on the move' : ' sent by hand') : `, utility ${t.utility}, cost ${t.cost}`);
    card.querySelector('.log').textContent = r.log;
    card.querySelector('.use').disabled = running;
    card.querySelector('.go').classList.toggle('on', pick === r.id);
  }
  status(running);
  legend();
  if (M.session_project) $('ex-record').value = M.session_project;     // --record: the server's capture takes every start
  $('ex-pause').hidden = M.phase !== 'explore';
  const says = M.paused ? 'Resume' : nextLed() === null ? 'Pause' : `Pause, LED ${nextLed()} on`;
  if ($('ex-pause').textContent !== says) {       // only when it changes: Safari drops a click on a button redrawn under it
    $('ex-pause').textContent = says;
    $('ex-pause').className = M.paused ? 'primary' : '';
  }
  $('ex-record').disabled = running || !!M.session_project;
  const dust = $('ex-record').value !== 'shape';       // dust runs have no IR emitters: all of this is the shape project's
  const manual = $('ex-mode').value === 'manual', ir = dust || manual ? 'off' : $('ex-ir').value;
  $('ex-mode').disabled = running;
  $('ex-ir').disabled = running || dust || manual;
  $('ex-ir-rise').disabled = running || ir === 'off';
  $('ex-ir-read').disabled = running || dust || manual;
  $('ex-route-label').hidden = $('ex-mode').value !== 'route';
  $('ex-route').disabled = running;
  document.querySelectorAll('.ex-track').forEach(label => { label.hidden = ir !== 'track'; });
  $('ex-shape-bar').hidden = dust;
  $('ex-grow').hidden = dust || !window.rrv2Vine.connected();
  $('ex-out').textContent = outNow() === null ? 'all' : `${outNow()} of ${window.rrv2Vine.count()}`;
  for (const id of ['ex-preset', 'ex-label', 'ex-notes', 'ex-flash', 'ex-flash-after']) $(id).disabled = running;
  $('ex-patrol').disabled = running || manual;
  const name = pick && (M.robots.find(r => r.id === pick) || {}).name;
  $('ex-sharedinfo').textContent = name ? `- click a map to send ${name} there` :
    M.extent && M.localization && !M.localization.ready ? '- separate maps: the robots wait until what they see overlaps' :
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
  for (const c of M.changes || []) {           // what appeared since the place was first seen, and where it came to last
    cells(g, v, [c.cells], NEW, '#0b5f6b');
    g.strokeStyle = '#0b5f6b'; g.lineWidth = 2.5; g.beginPath(); g.arc(v.X(c.front[0]), v.Y(c.front[1]), 9, 0, 2 * Math.PI); g.stroke();
  }
  cells(g, v, M.frontiers || [], '#ffd400', '#7a6400');
  cells(g, v, M.blocked || [], '#e03030', '#6e1010');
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
  vine(g, v, only);
}

// The vine's LEDs as placed so far, on the shared map or on the map of a robot not joined to it yet: a filled dot for one
// observed, an open one for one derived from the two either side, its 95% ellipse, and the chain between neighbours.
function vine(g, v, only) {
  if (!M.vine) return;
  const own = M.vine.own || {}, leds = only && own[only] ? own[only] : M.vine.leds;
  if (!(only && own[only])) for (const c of M.vine.chains) line(g, v, c, LED, 1.5, true);
  for (const p of leds) {
    if (p.basis === 'unsettled') continue;
    const [a, b, d] = p.cov, root = Math.hypot(a - d, 2 * b);
    g.strokeStyle = LED; g.lineWidth = 1;
    g.beginPath(); g.ellipse(v.X(p.x), v.Y(p.y), 2.45 * Math.sqrt(Math.max(0, (a + d + root) / 2)) * v.s, 2.45 * Math.sqrt(Math.max(0, (a + d - root) / 2)) * v.s,
      -0.5 * Math.atan2(2 * b, a - d), 0, 2 * Math.PI); g.stroke();
    g.beginPath(); g.arc(v.X(p.x), v.Y(p.y), 4.5, 0, 2 * Math.PI);
    g.fillStyle = p.basis === 'observed' ? LED : '#fff'; g.fill();
    g.strokeStyle = p.basis === 'observed' ? '#fff' : LED; g.lineWidth = p.basis === 'observed' ? 1.5 : 2; g.stroke();
    g.font = 'bold 12px sans-serif'; g.lineWidth = 3; g.strokeStyle = '#fff'; g.strokeText(p.led, v.X(p.x) + 6, v.Y(p.y) - 6);
    g.fillStyle = LED; g.fillText(p.led, v.X(p.x) + 6, v.Y(p.y) - 6);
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
  onTab = e.detail === 'explore';
  if (!onTab) { hand(null); return; }
  flashText();
  timers = [setInterval(poll, 200), setInterval(maps, 1000)];
  poll().then(maps);
});
})();
