// The Shape tab: the angle test, stand trials of an IR emitter at 5 cm and 10 cm. Say where the stand holds the
// emitter, Start trial, let the emitter pulse, End trial. The server records each trial in a capture of its own
// and, while one is open, says how brightly each ToF sensor of its robot sees the emitter and over how many
// zones; shape/analysis/stand.py works on the captures afterwards. It polls only while the tab is shown.
(() => {
'use strict';
const $ = id => document.getElementById(id);
let timers = [], polling = false, msgTimer = 0;

function say(text, ok) {
  $('sh-msg').textContent = text;
  $('sh-msg').className = ok ? 'ok' : 'bad';
  clearTimeout(msgTimer);
  msgTimer = setTimeout(() => { $('sh-msg').textContent = ''; }, 6000);
}

async function post(body) {
  try {
    const r = await fetch('/api/trial', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
    const reply = await r.json();
    if (reply.error) { say(reply.error, false); return; }
    say(body.action === 'end' ? 'trial ended' : 'trial started', true);
    show(reply);
  } catch (e) {
    say('no answer from the server', false);
  }
}

$('sh-start').onclick = () => {
  post({robot: $('sh-robot').value, sensor: $('sh-sensor').value,
        distance_m: $('sh-dist').value, azimuth_deg: $('sh-az').value, elevation_deg: $('sh-el').value,
        role: $('sh-role').value, note: $('sh-note').value});
};
$('sh-end').onclick = () => post({action: 'end'});

function el(tag, text, cls) {
  const e = document.createElement(tag);
  if (text !== undefined) e.textContent = text;
  if (cls) e.className = cls;
  return e;
}
const shown = v => v === null || v === undefined ? '' : String(v);
const seen = v => `peak ${v.peak} kcps/SPAD over ${v.zones} zone${v.zones === 1 ? '' : 's'}`;

// What each sensor of the open trial's robot sees: the emitter's peak over the dark level, and the zones it lights.
function live(s) {
  const t = s.open;
  if (!t) { $('sh-live').replaceChildren(); return; }
  const parts = [el('div', `Trial ${t.trial}: ${t.robot_id} sensor ${'ABC'[t.sensor]}, open ${t.seconds.toFixed(0)} s. ` +
    'Ten seconds or so of the emitter pulsing is enough.', 'head')];
  for (const [label, v] of Object.entries(s.seen)) {
    const mine = label === 'ABC'[t.sensor];
    const panel = el('div', undefined, 'panel');
    panel.append(el('h3', `Sensor ${label}${mine ? ' (this trial)' : ''}`));
    panel.append(el('div', seen(v), mine && v.peak < 50 ? 'bad' : ''));
    panel.append(el('small', `${v.frames} frames`));
    parts.push(panel);
  }
  $('sh-live').replaceChildren(...parts);
}

// How many placements each sensor has at each distance, of the trials since the server started.
function counts(s) {
  const n = {};
  for (const t of s.done) {
    const key = `${t.robot_id.slice(-4)} ${'ABC'[t.sensor]}`, at = `${Math.round(100 * t.distance_m)} cm ${t.role}`;
    (n[key] = n[key] || {})[at] = (n[key][at] || 0) + 1;
  }
  const columns = ['5 cm training', '5 cm validation', '10 cm training', '10 cm validation'];
  const head = el('tr');
  ['sensor', ...columns].forEach(c => head.append(el('th', c)));
  const rows = Object.keys(n).sort().map(key => {
    const tr = el('tr');
    tr.append(el('td', key));
    columns.forEach(c => tr.append(el('td', String(n[key][c] || 0), /training/.test(c) ? ((n[key][c] || 0) >= 3 ? 'ok' : 'bad') : '')));
    return tr;
  });
  $('sh-count').replaceChildren(head, ...rows);
}

const COLUMNS = ['trial', 'robot', 'sensor', 'distance m', 'azimuth', 'elevation', 'for', 'open s', 'seen', 'note'];
function table(s) {
  const head = el('tr');
  COLUMNS.forEach(c => head.append(el('th', c)));
  const rows = s.done.slice().reverse().map(t => {
    const tr = el('tr'), label = 'ABC'[t.sensor], mine = t.seen[label];
    [t.trial, t.robot_id.slice(-4), label, shown(t.distance_m), shown(t.azimuth_deg),
     shown(t.elevation_deg), t.role, t.seconds]
      .forEach(v => tr.append(el('td', String(v))));
    tr.append(el('td', mine ? seen(mine) : 'no frames', mine && mine.peak >= 50 ? 'ok' : 'bad'), el('td', t.note));
    return tr;
  });
  $('sh-trials').replaceChildren(head, ...rows);
}

function show(s) {
  $('sh-rec').textContent = s.blocked ? `This session records to ${s.blocked}: start the server without --record, or with --record shape.`
    : s.recording ? `${s.open ? 'Recording to' : 'Last trial recorded to'} ${s.recording}.` : '';
  $('sh-rec').className = s.blocked ? 'note bad' : 'note';
  $('sh-start').disabled = !!s.open || !!s.blocked;
  $('sh-end').disabled = !s.open;
  live(s);
  counts(s);
  table(s);
}

async function poll() {
  if (polling) return;
  polling = true;
  try {
    show(await (await fetch('/api/trial')).json());
  } catch (e) {
    $('sh-rec').textContent = 'no answer from the server';
    $('sh-rec').className = 'note bad';
  } finally {
    polling = false;
  }
}

// The connected robots; the one picked stays picked.
async function robots() {
  let list;
  try {
    list = (await (await fetch('/api/state')).json()).robots;
  } catch (e) {
    return;
  }
  const sel = $('sh-robot'), was = sel.value;
  if (sel.dataset.shown === list.map(r => r.id).join()) return;
  sel.dataset.shown = list.map(r => r.id).join();
  sel.replaceChildren(...list.map(r => new Option(`${r.name} (${r.id})`, r.id)));
  if (list.some(r => r.id === was)) sel.value = was;
}

addEventListener('rrv2:tab', e => {
  timers.forEach(clearInterval);
  timers = [];
  if (e.detail !== 'shape') return;
  timers = [setInterval(poll, 300), setInterval(robots, 1000)];
  robots().then(poll);
});
})();
