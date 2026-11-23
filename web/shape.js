// The Shape tab: stand trials of the IR emitters. Fill in where the stand holds the emitter, Start trial,
// let the emitter pulse, End trial. The server marks each trial in the shape capture and, while one is
// open, runs the pulse decoder (rrv2/sensing/ir.py) on every ToF sensor of its robot to show what each
// sees; shape/analysis/stand.py decodes the capture again afterwards. It polls only while the tab is shown.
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

// "2-21" or "2,4,7-9" -> [2, 4, 7, 8, 9]; null if it is not that
function periods(text) {
  const out = new Set();
  for (const part of text.split(',').map(p => p.trim()).filter(Boolean)) {
    const [a, b = a, extra] = part.split('-').map(v => Number(v.trim()));
    if (extra !== undefined || !Number.isInteger(a) || !Number.isInteger(b) || b < a || b - a > 1000) return null;
    for (let p = a; p <= b; p++) out.add(p);
  }
  return out.size ? [...out].sort((x, y) => x - y) : null;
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
  const list = periods($('sh-periods').value);
  if (!list) { say('decoder periods: whole numbers such as 2-21 or 2,4,7', false); return; }
  post({robot: $('sh-robot').value, sensor: $('sh-sensor').value, period_slots: $('sh-period').value,
        slot_ms: $('sh-slot').value, periods: list, min_rise: $('sh-minrise').value,
        distance_m: $('sh-dist').value, azimuth_deg: $('sh-az').value, elevation_deg: $('sh-el').value,
        angle_sigma_deg: $('sh-sigma').value, role: $('sh-role').value, single_emitter: $('sh-single').checked,
        note: $('sh-note').value});
};
$('sh-end').onclick = () => post({action: 'end'});

function el(tag, text, cls) {
  const e = document.createElement(tag);
  if (text !== undefined) e.textContent = text;
  if (cls) e.className = cls;
  return e;
}
const shown = v => v === null || v === undefined ? '' : String(v);
const ids = list => list.length ? list.map(p => 'P' + p).join(', ') : 'none';

// What each sensor of the open trial's robot sees: the IDs it has confirmed, and its tracks now.
function live(s) {
  const t = s.open;
  if (!t) { $('sh-live').replaceChildren(); return; }
  // up to one period before the first pulse, then the three intervals that confirm an ID
  const needs = (4 * t.period_slots * t.slot_ms / 1000).toFixed(1);
  const parts = [el('div', `Trial ${t.trial}: ${t.robot_id} sensor ${'ABC'[t.sensor]}, P${t.period_slots} ` +
    `at ${t.slot_ms} ms slots, open ${t.seconds.toFixed(0)} s. P${t.period_slots} confirms within about ${needs} s ` +
    'of the emitter starting.', 'head')];
  for (const [label, v] of Object.entries(s.seen)) {
    const mine = label === 'ABC'[t.sensor];
    const panel = el('div', undefined, 'panel');
    panel.append(el('h3', `Sensor ${label}${mine ? ' (this trial)' : ''}`));
    const good = mine && v.confirmed.length === 1 && v.confirmed[0] === t.period_slots;
    panel.append(el('div', `confirmed: ${ids(v.confirmed)}`, v.confirmed.length ? (mine && !good ? 'bad' : 'ok') : ''));
    panel.append(el('small', `${v.frames} frames, ${v.lit} zones lit now`));
    for (const k of v.tracks)
      panel.append(el('div', `${k.period ? 'P' + k.period : 'P?'} ${k.state}: ${k.edges} edges over ${k.zones} ` +
        `zone${k.zones === 1 ? '' : 's'}` + (k.broad ? '; broad (too close or too bright: move it back or raise min rise)' : ''),
        k.broad ? 'bad' : ''));
    parts.push(panel);
  }
  $('sh-live').replaceChildren(...parts);
}

const COLUMNS = ['trial', 'robot', 'sensor', 'P', 'slot ms', 'distance m', 'azimuth', 'elevation', 'role', 'open s',
                 'confirmed', 'note'];
function table(s) {
  const head = el('tr');
  COLUMNS.forEach(c => head.append(el('th', c)));
  const rows = s.done.slice().reverse().map(t => {
    const tr = el('tr'), label = 'ABC'[t.sensor], mine = t.confirmed[label] || [];
    const good = mine.length === 1 && mine[0] === t.period_slots;
    const confirmed = Object.entries(t.confirmed).map(([k, v]) => `${k}: ${ids(v)}`).join('; ') || 'nothing decoded';
    [t.trial, t.robot_id.slice(-4), label, t.period_slots, t.slot_ms, shown(t.distance_m), shown(t.azimuth_deg),
     shown(t.elevation_deg), t.role + (t.single_emitter ? '' : ', several emitters'), t.seconds]
      .forEach(v => tr.append(el('td', String(v))));
    tr.append(el('td', confirmed, good ? 'ok' : 'bad'), el('td', t.note));
    return tr;
  });
  $('sh-trials').replaceChildren(head, ...rows);
}

function show(s) {
  $('sh-rec').textContent = s.recording ? `Trials are marked in ${s.recording}.`
    : 'Not recording: start the server with --record shape to keep trials.';
  $('sh-rec').className = s.recording ? 'note' : 'note bad';
  $('sh-start').disabled = !!s.open || !s.recording;
  $('sh-end').disabled = !s.open;
  live(s);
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
