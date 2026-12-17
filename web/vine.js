// The Shape tab's emitter panel: the Arduino Mega that switches the vine's IR LEDs (rrv2/emitters/link.py). Connect it,
// say how the LEDs are wired, play a flashing scheme or switch LEDs by hand, and keep the vine's layout. The top bar
// shows on every tab which LEDs are lit. The Explore tab asks this for the scheme set here (window.rrv2Vine) when a
// Start is to flash the LEDs.
(() => {
'use strict';
const $ = id => document.getElementById(id);
const ABOUT = {
  steady: 'The LEDs on, and left on: for the bench. A robot only notices an LED that comes on.',
  single: 'One LED flashing: pick which under LEDs.',
  sequence: 'One LED at a time, in order, each flashing the set number of times before the next: which LED is lit is known only from the emitter\'s clock, which a robot does not share. For checking the chain.',
  together: 'All the LEDs flashing in step: nothing in the light says which is which.',
  codes: 'Every LED repeats its own 15-bit frame with a sync word, all in step (7.5 s a frame at 500 ms a bit): readable from the light alone, but slowly. Kept to hold words against.',
  words: 'Every LED repeats its own word, all the time, with no start mark: no turn of one word is near a turn of another, so a robot that shares no clock with the emitter reads which LED it is from any stretch a word long.',
};
const FIELDS = {on_ms: 'vn-on', off_ms: 'vn-off', flashes: 'vn-flashes', bit_ms: 'vn-bit', frames: 'vn-frames', pause_ms: 'vn-pause', repeat: 'vn-repeat',
                book: 'vn-book', bits: 'vn-bits'};
const KEPT = 'rrv2.vine.scheme';
let E = null, shown = false, polling = false, msgTimer = 0, wiringShown = '', layoutShown = false, portsShown = '';

function say(id, text, ok) {
  $(id).textContent = text;
  $(id).className = ok ? 'ok' : 'bad';
  clearTimeout(msgTimer);
  msgTimer = setTimeout(() => { $(id).textContent = ''; }, 7000);
}

async function post(path, body, where = 'vn-msg', done = 'ok') {
  try {
    const reply = await (await fetch('/api/' + path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)})).json();
    say(where, reply.error || done, !reply.error);
    poll();
    return !reply.error && reply;
  } catch (e) {
    say(where, 'no answer from the server', false);
    return false;
  }
}

// The scheme as the form has it now: what Play sends, and what a Start on the Explore tab arms.
function scheme() {
  const name = $('vn-scheme').value, spec = {name, leds: $('vn-which').value.trim() || 'all', repeat: +$('vn-repeat').value || 0};
  for (const label of document.querySelectorAll('.vn-p')) {
    if (!label.dataset.for.split(' ').includes(name)) continue;
    const input = label.querySelector('input'), key = Object.keys(FIELDS).find(k => FIELDS[k] === input.id);
    spec[key] = +input.value || 0;
  }
  return spec;
}

function setScheme(spec) {
  if (spec.name) $('vn-scheme').value = spec.name;
  if (spec.leds !== undefined) $('vn-which').value = Array.isArray(spec.leds) ? spec.leds.join(', ') : spec.leds;
  for (const [key, id] of Object.entries(FIELDS)) if (spec[key] !== undefined) $(id).value = spec[key];
  fields();
}

function text() {
  const s = scheme(), bits = [];
  for (const [key, value] of Object.entries(s)) if (!['name', 'leds', 'repeat'].includes(key)) bits.push(`${key.replace('_ms', '')} ${value}${/_ms$/.test(key) ? ' ms' : ''}`);
  return `${s.name}, LEDs ${s.leds}${bits.length ? ', ' + bits.join(', ') : ''}`;
}

function fields() {
  const name = $('vn-scheme').value;
  document.querySelectorAll('.vn-p').forEach(label => { label.hidden = !label.dataset.for.split(' ').includes(name); });
  $('vn-about').textContent = ABOUT[name] || '';
  try { localStorage.setItem(KEPT, JSON.stringify(scheme())); } catch (e) { /* storage blocked */ }
  dispatchEvent(new Event('rrv2:scheme'));
}

function wiring(d) {
  const key = JSON.stringify(d);
  if (key === wiringShown) return;          // the form follows the driver only when the driver's wiring changes
  wiringShown = key;
  $('vn-kind').value = d.kind;
  $('vn-pin').value = d.pin;
  $('vn-count').value = d.count;
  $('vn-khz').value = d.khz || 800;
  $('vn-pins').value = (d.pins || []).join(', ');
  $('vn-mirror').value = d.mirror === undefined ? 13 : d.mirror;
  kind();
}

function kind() {
  const chain = $('vn-kind').value === 'ws';
  $('vn-pin-l').hidden = $('vn-count-l').hidden = $('vn-khz-l').hidden = !chain;
  $('vn-pins-l').hidden = chain;
}

function leds() {
  const box = $('vn-leds'), n = E.connected ? E.leds : 0;
  if (box.children.length !== n) {
    box.replaceChildren(...Array.from({length: n}, (_, i) => {
      const b = document.createElement('button');
      b.textContent = i;
      b.onclick = () => post('emitter', {action: 'toggle', led: i}, 'vn-msg', `LED ${i} switched by hand`);
      return b;
    }));
  }
  [...box.children].forEach((b, i) => b.classList.toggle('on', E.on.includes(i)));
}

function chip() {
  const el = $('emitterChip');
  if (!E || !E.connected) { el.textContent = 'emitter: not connected'; return; }
  const dots = Array.from({length: E.leds}, (_, i) => { const d = document.createElement('i'); if (E.on.includes(i)) d.className = 'on'; return d; });
  el.replaceChildren(E.armed ? `emitter: ${E.armed.text.split(':')[0]} in ${Math.ceil(E.armed.in_s)} s ` :
    E.running ? `emitter: ${E.scheme.name} ` : 'emitter: idle ', ...dots);
}

function show() {
  chip();
  if (!$('vn-scheme').options.length) {     // whichever tab is shown: a Start on the Explore tab asks for the scheme
    $('vn-scheme').replaceChildren(...E.schemes.map(name => new Option(name, name)));
    $('vn-scheme').value = 'sequence';
    try { setScheme(JSON.parse(localStorage.getItem(KEPT) || '{}')); } catch (e) { /* nothing kept */ }
    fields();
  }
  if (!shown) return;
  $('vn-state').textContent = E.connected ? `${E.firmware} on ${E.port}, ${E.leds} LEDs` : 'not connected';
  $('vn-state').className = E.connected ? 'ok' : 'bad';
  $('vn-connect').textContent = E.connected ? 'Disconnect' : 'Connect';
  const ports = [{device: 'auto', description: 'find the Mega'}, ...E.ports, {device: 'sim', description: 'a pretend one, no board'}];
  const key = ports.map(p => p.device).join();
  if (key !== portsShown) {
    portsShown = key;
    const was = $('vn-port').value;
    $('vn-port').replaceChildren(...ports.map(p => new Option(`${p.device}${p.description ? ' (' + p.description + ')' : ''}`, p.device)));
    if (ports.some(p => p.device === was)) $('vn-port').value = was;
  }
  wiring(E.driver);
  leds();
  const clock = E.connected && E.clock.offset_s !== null ?
    ` Clocks in step to ${E.clock.rtt_ms} ms; the Mega's runs ${((1 / E.clock.rate - 1) * 100).toFixed(2)}% ${E.clock.rate < 1 ? 'fast' : 'slow'}.` : '';
  $('vn-playing').textContent = (E.error ? E.error + '. ' : '') +
    (E.armed ? `Armed: ${E.armed.text}, starting in ${Math.ceil(E.armed.in_s)} s. ` : '') +
    (E.running && E.scheme ? `Playing ${E.scheme.text}.` : E.connected ? (E.on.length ? `LEDs ${E.on.join(', ')} on, by hand.` : 'All dark.') : '') +
    clock + (E.log ? ` The emitter's own log: ${E.log}.` : '');
  $('vn-playing').className = E.error ? 'note bad' : 'note';
  for (const id of ['vn-setup', 'vn-play', 'vn-stop']) $(id).disabled = !E.connected;
  if (!layoutShown) {
    layoutShown = true;
    $('vn-layout').value = E.vine ? JSON.stringify(E.vine, null, 1) : '';
    $('vn-layout').placeholder = `no layout yet (${E.vine_file}): fill in a template below, edit it, Save layout`;
  }
}

async function poll() {
  if (polling) return;
  polling = true;
  try {
    E = await (await fetch('/api/emitter')).json();
    show();
  } catch (e) {
    $('emitterChip').textContent = '';
  } finally {
    polling = false;
  }
}

$('vn-connect').onclick = () => post('emitter', E && E.connected ? {action: 'disconnect'} : {action: 'connect', port: $('vn-port').value},
                                     'vn-msg', E && E.connected ? 'disconnected' : 'connected');
$('vn-kind').onchange = kind;
$('vn-setup').onclick = () => {
  const chain = $('vn-kind').value === 'ws';
  const driver = chain ? {kind: 'ws', pin: +$('vn-pin').value, count: +$('vn-count').value, khz: +$('vn-khz').value}
    : {kind: 'pins', pins: $('vn-pins').value.split(/[\s,]+/).filter(Boolean).map(Number)};
  wiringShown = '';
  post('emitter', {action: 'setup', driver: {...driver, mirror: +$('vn-mirror').value}}, 'vn-msg', 'wiring set, all dark');
};
$('vn-play').onclick = () => post('emitter', {action: 'play', scheme: scheme()}, 'vn-msg', 'playing');
$('vn-stop').onclick = () => post('emitter', {action: 'stop'}, 'vn-msg', 'all dark');
document.querySelectorAll('#vn-scheme, #vn-which, .vn-p input, #vn-repeat').forEach(el => el.addEventListener('change', fields));

$('vn-save').onclick = async () => {
  let layout;
  try {
    layout = JSON.parse($('vn-layout').value);
  } catch (e) {
    say('vn-layout-msg', 'not JSON: ' + e.message, false);
    return;
  }
  const reply = await post('vine', {layout}, 'vn-layout-msg', 'layout saved');
  if (reply) $('vn-layout').value = JSON.stringify(reply.vine, null, 1);
};
$('vn-template').onclick = () => {
  const n = +$('vn-n').value || 1, gap = (+$('vn-gap').value || 10) / 100;
  $('vn-layout').value = JSON.stringify({
    name: '', material: 'clear', diameter_m: 0.05,
    leds: Array.from({length: n}, (_, i) => ({id: i, channel: i, s_m: +(gap * (i + 1)).toFixed(3), side: 'left', height_m: null, xy: null})),
    path: null, note: ''}, null, 1);
};

window.rrv2Vine = {scheme, setScheme, text, connected: () => !!(E && E.connected), count: () => E && E.connected ? E.leds : 0,
  out: () => E && E.out !== undefined ? E.out : null, letOut: count => post('emitter', {action: 'out', count}, 'ex-out-msg', 'set')};
addEventListener('rrv2:tab', e => { shown = e.detail === 'shape'; if (shown) poll(); });
setInterval(() => { if (shown || !document.hidden) poll(); }, 700);
poll();
})();
