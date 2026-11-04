#!/usr/bin/env python3
"""Recreate the marker study's hand-rolled 3D rotatable viewer for a full
collection timeline.

Same rendering engine as the marker rig's depth_3d.html (now at
~/dev/robot-data/marker_study/depth_3d_all_trials.html) — six synchronized
canvas panels (distance as a true FOV-projected 3D point-cloud surface with
sensor-origin rays; ambient / signal / sigma / reflectance / SPADs as
value-relief terrains), drag any panel to rotate all, scroll to zoom, hover
for per-zone values — but the LED off/on state toggle is replaced by a
play/scrub timeline over every captured frame (10 Hz playback, looping).
Hover shows the current frame's value plus the idle_pre median and delta.

Output: <trial_dir>/tof3d_video.html — fully self-contained, no libraries.

Usage: python main/host/marker_study/plot_tof3d_html.py data/<trial_id> [--transform NAME] [--open]
"""

from __future__ import annotations

import argparse
import json
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

from orient import apply_transform, load_orientation

ZONES = 64
SIDE = 8
CHANNELS = {
    "dist": [f"z{i}_t0_dist" for i in range(ZONES)],
    "amb": [f"z{i}_amb" for i in range(ZONES)],
    "sig": [f"z{i}_t0_sig" for i in range(ZONES)],
    "sigma": [f"z{i}_t0_sigma" for i in range(ZONES)],
    "refl": [f"z{i}_t0_refl" for i in range(ZONES)],
    "spads": [f"z{i}_spads" for i in range(ZONES)],
}
STATUS_COLS = [f"z{i}_t0_status" for i in range(ZONES)]


def oriented(flat: np.ndarray, tf_name: str) -> list:
    g = apply_transform(np.asarray(flat, dtype=float).reshape(SIDE, SIDE), tf_name)
    return [None if not np.isfinite(v) else round(float(v), 1) for v in g.ravel()]


def build_frames(df: pd.DataFrame, tf_name: str):
    frames, tags, seqs, ts = [], [], [], []
    t0 = df.esp_ms.iloc[0]
    for _, row in df.iterrows():
        status = row[STATUS_COLS].to_numpy(dtype=float)
        entry = {}
        for key, cols in CHANNELS.items():
            vals = row[cols].to_numpy(dtype=float)
            if key == "dist":
                vals = vals.copy()
                vals[status != 5] = np.nan
            entry[key] = oriented(vals, tf_name)
        frames.append(entry)
        tags.append(str(row.tag))
        seqs.append(int(row.seq))
        ts.append(round((row.esp_ms - t0) / 1000.0, 2))
    return frames, tags, seqs, ts


def build_ref(df: pd.DataFrame, tf_name: str):
    sel = df[df.tag == "idle_pre"]
    if sel.empty:
        sel = df
    ref = {}
    for key, cols in CHANNELS.items():
        vals = sel[cols].to_numpy(dtype=float)
        if key == "dist":
            vals = vals.copy()
            vals[sel[STATUS_COLS].to_numpy(dtype=float) != 5] = np.nan
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", category=RuntimeWarning)
            med = np.nanmedian(vals, axis=0)
        ref[key] = oriented(med, tf_name)
    return ref


def build_lims(frames, ref):
    lims = {}
    for key in CHANNELS:
        vals = [v for f in frames for v in f[key] if v is not None]
        vals += [v for v in ref[key] if v is not None]
        lims[key] = [min(vals), max(vals)] if vals else [0, 1]
    return lims


TEMPLATE = r"""<!doctype html>
<html><head><meta charset="utf-8">
<title>__TITLE__</title>
<style>
  body { margin: 0; font-family: system-ui, sans-serif; background: #fff; color: #1f2933; }
  header { padding: 12px 20px 4px; }
  h1 { font-size: 16px; margin: 0 0 3px; }
  .sub { font-size: 12px; color: #616e7c; }
  .bar { display: flex; gap: 12px; align-items: center; padding: 8px 20px; }
  button { font: 13px system-ui; padding: 6px 14px; border: 1px solid #cbd2d9; border-radius: 6px;
           background: #fff; color: #1f2933; cursor: pointer; }
  button.act { background: #1f2933; color: #fff; border-color: #1f2933; }
  input[type=range] { flex: 1; max-width: 520px; }
  #flabel { font-size: 12.5px; color: #1f2933; min-width: 260px; }
  .grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px 10px; padding: 0 12px 12px; }
  .cell { border: 1px solid #e4e7eb; border-radius: 8px; padding: 8px 10px 4px; }
  .ptitle { font-size: 12.5px; font-weight: 600; }
  .pcap { display: flex; align-items: center; gap: 8px; font-size: 10.5px; color: #616e7c; margin: 2px 0 2px; }
  .pbar { width: 90px; height: 7px; border-radius: 4px; }
  canvas { width: 100%; height: 255px; display: block; cursor: grab; }
  #tip { position: fixed; display: none; background: #1f2933; color: #fff; font-size: 12px;
         padding: 6px 9px; border-radius: 6px; pointer-events: none; line-height: 1.5; z-index: 5; }
</style></head>
<body>
<header>
  <h1>__TITLE__</h1>
  <div class="sub">drag any panel to rotate them all &middot; scroll to zoom &middot; hover for values &middot;
  __SUB__ &middot; relief pushes toward the sensor as the value grows</div>
</header>
<div class="bar">
  <button id="bPlay" class="act">&#9654; play</button>
  <input type="range" id="scrub" min="0" max="0" value="0" step="1">
  <span id="flabel"></span>
</div>
<div class="grid">
<div class="cell"><div class="ptitle">distance (mm) — true 3D shape</div><div class="pcap"><span id="cap0"></span><div class="pbar" id="bar0"></div></div><canvas id="cv0"></canvas></div>
<div class="cell"><div class="ptitle">ambient IR (kcps/SPAD)</div><div class="pcap"><span id="cap1"></span><div class="pbar" id="bar1"></div></div><canvas id="cv1"></canvas></div>
<div class="cell"><div class="ptitle">active signal (kcps/SPAD)</div><div class="pcap"><span id="cap2"></span><div class="pbar" id="bar2"></div></div><canvas id="cv2"></canvas></div>
<div class="cell"><div class="ptitle">range sigma (mm)</div><div class="pcap"><span id="cap3"></span><div class="pbar" id="bar3"></div></div><canvas id="cv3"></canvas></div>
<div class="cell"><div class="ptitle">reflectance (%)</div><div class="pcap"><span id="cap4"></span><div class="pbar" id="bar4"></div></div><canvas id="cv4"></canvas></div>
<div class="cell"><div class="ptitle">enabled SPADs</div><div class="pcap"><span id="cap5"></span><div class="pbar" id="bar5"></div></div><canvas id="cv5"></canvas></div>
</div>
<div id="tip"></div>
<script>
'use strict';
const FRAMES = __FRAMES__;
const REF = __REF__;
const LIMS = __LIMS__;
const TAGS = __TAGS__;
const SEQS = __SEQS__;
const TS = __TS__;
const FRAME_MS = __FRAME_MS__;
const F = FRAMES.length;

const N = 8, STEP = 45 / N * Math.PI / 180;
const RAMPS = {
  Blues:  ['#f7fbff','#deebf7','#c6dbef','#9ecae1','#6baed6','#4292c6','#2171b5','#08519c','#08306b'],
  Oranges:['#fff5eb','#fee6ce','#fdd0a2','#fdae6b','#fd8d3c','#f16913','#d94801','#a63603','#7f2704'],
  Purples:['#fcfbfd','#efedf5','#dadaeb','#bcbddc','#9e9ac8','#807dba','#6a51a3','#54278f','#3f007d'],
  Greens: ['#f7fcf5','#e5f5e0','#c7e9c0','#a1d99b','#74c476','#41ab5d','#238b45','#006d2c','#00441b'],
  Greys:  ['#fafafa','#f0f0f0','#d9d9d9','#bdbdbd','#969696','#737373','#525252','#373737','#252525'],
  Reds:   ['#fff5f0','#fee0d2','#fcbba1','#fc9272','#fb6a4a','#ef3b2c','#cb181d','#a50f15','#67000d'],
};
const PANELS = [
  { key:'dist',  title:'distance (mm)', ramp:'Blues',   geom:'world' },
  { key:'amb',   title:'ambient IR', ramp:'Oranges', geom:'terrain' },
  { key:'sig',   title:'active signal', ramp:'Purples', geom:'terrain' },
  { key:'sigma', title:'range sigma', ramp:'Greens',  geom:'terrain' },
  { key:'refl',  title:'reflectance', ramp:'Greys',   geom:'terrain' },
  { key:'spads', title:'enabled SPADs', ramp:'Reds',    geom:'terrain' },
];
const view = { yaw: -0.65, pitch: 0.38, zoom: 1.0 };
let fi = 0;
const tip = document.getElementById('tip');

function rampColor(rampName, t, shade) {
  const ramp = RAMPS[rampName].map(h => [1,3,5].map(i => parseInt(h.slice(i,i+2),16)));
  t = Math.max(0, Math.min(1, t)) * (ramp.length - 1);
  const i = Math.min(ramp.length - 2, Math.floor(t)), f = t - i;
  const rgb = ramp[i].map((v,k) => v + (ramp[i+1][k] - v) * f);
  return `rgb(${rgb.map(v => Math.round(v*shade)).join(',')})`;
}
function xform(p, cx, cy, cz) {
  let x = p[0]-cx, y = p[1]-cy, z = p[2]-cz;
  const x1 =  x*Math.cos(view.yaw) + z*Math.sin(view.yaw);
  const z1 = -x*Math.sin(view.yaw) + z*Math.cos(view.yaw);
  const y1 =  y*Math.cos(view.pitch) - z1*Math.sin(view.pitch);
  const z2 =  y*Math.sin(view.pitch) + z1*Math.cos(view.pitch);
  return [x1, y1, z2];
}

function worldPoints(g) {
  const pts = [];
  for (let r = 0; r < N; r++) for (let c = 0; c < N; c++) {
    const d = g[r*N+c];
    if (d == null || !isFinite(d)) { pts.push(null); continue; }
    const dir = [Math.tan((c-3.5)*STEP), Math.tan((3.5-r)*STEP), 1];
    const n = Math.hypot(dir[0], dir[1], dir[2]);
    pts.push([dir[0]/n*d, dir[1]/n*d, dir[2]/n*d]);
  }
  return pts;
}
// fixed pivot for the world panel: centroid of the idle_pre reference cloud
let wcx = 0, wcy = 0, wcz = 0, wn = 0;
for (const p of worldPoints(REF.dist)) if (p) { wcx += p[0]; wcy += p[1]; wcz += p[2]; wn++; }
if (wn) { wcx /= wn; wcy /= wn; wcz /= wn; }

function terrainPoints(g, lo, hi) {
  const pts = [];
  const span = (hi - lo) || 1;
  for (let r = 0; r < N; r++) for (let c = 0; c < N; c++) {
    const v = g[r*N+c];
    if (v == null || !isFinite(v)) { pts.push(null); continue; }
    pts.push([(c-3.5)*110, (3.5-r)*110, 120 - ((v-lo)/span)*240]);
  }
  return pts;
}

const panels = PANELS.map((cfg, idx) => {
  const cv = document.getElementById('cv' + idx);
  const [lo, hi] = LIMS[cfg.key];
  document.getElementById('cap' + idx).textContent = `${lo} … ${hi}`;
  const bar = document.getElementById('bar' + idx);
  bar.style.background = `linear-gradient(90deg, ${RAMPS[cfg.ramp].join(',')})`;
  return { cfg, cv, ctx: cv.getContext('2d'), lo, hi, projected: [] };
});

function drawPanel(p) {
  const { cfg, cv, ctx, lo, hi } = p;
  const W = cv.clientWidth, H = cv.clientHeight, dpr = window.devicePixelRatio || 1;
  if (cv.width !== Math.round(W*dpr)) { cv.width = W*dpr; cv.height = H*dpr; }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, W, H);
  const g = FRAMES[fi][cfg.key];
  const pts = cfg.geom === 'world' ? worldPoints(g) : terrainPoints(g, lo, hi);
  const [cx, cy, cz] = cfg.geom === 'world' ? [wcx, wcy, wcz] : [0, 0, 0];
  const T = pts.map(pt => pt && xform(pt, cx, cy, cz));
  const cam = 2400 / view.zoom, f = 780;
  p.projected = T.map(t => t && [W/2 + t[0]*f/(t[2]+cam), H/2 - t[1]*f/(t[2]+cam)]);

  if (cfg.geom === 'world') {
    const o = xform([0,0,0], cx, cy, cz);
    const os = [W/2 + o[0]*f/(o[2]+cam), H/2 - o[1]*f/(o[2]+cam)];
    ctx.strokeStyle = 'rgba(97,110,124,0.4)'; ctx.lineWidth = 1;
    for (const i of [0, 7, 56, 63]) if (p.projected[i]) {
      ctx.beginPath(); ctx.moveTo(os[0], os[1]); ctx.lineTo(p.projected[i][0], p.projected[i][1]); ctx.stroke();
    }
    ctx.fillStyle = '#1f2933'; ctx.beginPath(); ctx.arc(os[0], os[1], 3.5, 0, 7); ctx.fill();
  }
  const span = (hi - lo) || 1;
  const quads = [];
  for (let r = 0; r < N-1; r++) for (let c = 0; c < N-1; c++) {
    const ids = [r*N+c, r*N+c+1, (r+1)*N+c+1, (r+1)*N+c];
    if (ids.some(i => !T[i])) continue;
    const zmean = ids.reduce((s,i) => s + T[i][2], 0) / 4;
    const vmean = ids.reduce((s,i) => s + g[i], 0) / 4;
    const a = T[ids[0]], b = T[ids[1]], d2 = T[ids[3]];
    const u = [b[0]-a[0], b[1]-a[1], b[2]-a[2]], v = [d2[0]-a[0], d2[1]-a[1], d2[2]-a[2]];
    const nz = u[0]*v[1] - u[1]*v[0];
    const nl = Math.hypot(u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], nz) || 1;
    quads.push({ ids, zmean, fill: rampColor(cfg.ramp, (vmean-lo)/span, 0.86 + 0.14*Math.abs(nz/nl)) });
  }
  quads.sort((q1, q2) => q2.zmean - q1.zmean);
  for (const q of quads) {
    ctx.beginPath();
    q.ids.forEach((id, k) => { const pr = p.projected[id]; k ? ctx.lineTo(pr[0], pr[1]) : ctx.moveTo(pr[0], pr[1]); });
    ctx.closePath(); ctx.fillStyle = q.fill; ctx.fill();
    ctx.strokeStyle = 'rgba(255,255,255,0.55)'; ctx.lineWidth = 1; ctx.stroke();
  }
}
function drawAll() { panels.forEach(drawPanel); }

const scrub = document.getElementById('scrub');
const flabel = document.getElementById('flabel');
scrub.max = F - 1;
function setFrame(i) {
  fi = ((i % F) + F) % F;
  scrub.value = fi;
  flabel.textContent = `frame ${fi+1}/${F} · seq ${SEQS[fi]} · ${TAGS[fi]} · t=${TS[fi].toFixed(1)} s`;
  drawAll();
}
let playTimer = null;
const bPlay = document.getElementById('bPlay');
function play() {
  if (playTimer) return;
  playTimer = setInterval(() => setFrame(fi + 1), FRAME_MS);
  bPlay.classList.add('act'); bPlay.innerHTML = '&#9208; pause';
}
function pause() {
  if (!playTimer) return;
  clearInterval(playTimer); playTimer = null;
  bPlay.classList.remove('act'); bPlay.innerHTML = '&#9654; play';
}
bPlay.onclick = () => playTimer ? pause() : play();
scrub.addEventListener('input', () => { pause(); setFrame(parseInt(scrub.value, 10)); });

let dragging = false, lx = 0, ly = 0;
for (const p of panels) {
  p.cv.addEventListener('mousedown', e => { dragging = true; lx = e.clientX; ly = e.clientY; });
  p.cv.addEventListener('wheel', e => {
    e.preventDefault();
    view.zoom = Math.max(0.4, Math.min(3.5, view.zoom * (e.deltaY < 0 ? 1.08 : 0.93)));
    drawAll();
  }, { passive: false });
  p.cv.addEventListener('mousemove', e => {
    if (dragging) { tip.style.display = 'none'; return; }
    const rect = p.cv.getBoundingClientRect();
    const mx = e.clientX - rect.left, my = e.clientY - rect.top;
    let best = -1, bd = 15;
    p.projected.forEach((pr, i) => {
      if (!pr) return;
      const d = Math.hypot(pr[0]-mx, pr[1]-my);
      if (d < bd) { bd = d; best = i; }
    });
    if (best < 0) { tip.style.display = 'none'; return; }
    const now = FRAMES[fi][p.cfg.key][best], ref = REF[p.cfg.key][best];
    const dv = (now != null && ref != null) ? (now - ref) : null;
    tip.style.display = 'block';
    tip.style.left = (e.clientX + 14) + 'px'; tip.style.top = (e.clientY + 14) + 'px';
    tip.innerHTML = `${p.cfg.title} · zone r${Math.floor(best/N)} c${best%N}` +
      `<br>now (${TAGS[fi]}): <b>${now}</b> &nbsp; idle ref: <b>${ref}</b>` +
      (dv === null ? '' : `<br>&Delta; ${dv > 0 ? '+' : ''}${Math.round(dv*10)/10}`);
  });
  p.cv.addEventListener('mouseleave', () => tip.style.display = 'none');
}
window.addEventListener('mouseup', () => dragging = false);
window.addEventListener('mousemove', e => {
  if (!dragging) return;
  view.yaw += (e.clientX - lx) * 0.008;
  view.pitch = Math.max(-1.4, Math.min(1.4, view.pitch + (e.clientY - ly) * 0.008));
  lx = e.clientX; ly = e.clientY;
  drawAll();
});
window.addEventListener('resize', drawAll);
setFrame(0);
play();
</script>
</body></html>
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("trial_dir", type=Path)
    ap.add_argument("--transform", default=None)
    ap.add_argument("--open", action="store_true")
    args = ap.parse_args()

    df = pd.read_csv(args.trial_dir / "frames.csv", low_memory=False).sort_values("seq")
    meta = json.loads((args.trial_dir / "meta.json").read_text())
    tf_name = args.transform or load_orientation()

    frames, tags, seqs, ts = build_frames(df, tf_name)
    ref = build_ref(df, tf_name)
    lims = build_lims(frames, ref)
    print(f"[tof3d] {len(frames)} frames, {ts[-1]:.1f} s of timeline")

    trial_id = meta.get("trial_id", args.trial_dir.name)
    title = (f"What the sensor sees — full collection as video "
             f"(VL53L5CX 8×8, {len(frames)} frames @ 10 Hz) — {trial_id}")
    sub = (f"orientation {tf_name}"
           + (" (uncalibrated)" if tf_name == "identity" else " (calibrated)")
           + " &middot; timeline: "
           + " &rarr; ".join(dict.fromkeys(tags))
           + " &middot; hover shows current value vs idle_pre median")

    html = (TEMPLATE
            .replace("__TITLE__", title)
            .replace("__SUB__", sub)
            .replace("__FRAMES__", json.dumps(frames))
            .replace("__REF__", json.dumps(ref))
            .replace("__LIMS__", json.dumps(lims))
            .replace("__TAGS__", json.dumps(tags))
            .replace("__SEQS__", json.dumps(seqs))
            .replace("__TS__", json.dumps(ts))
            .replace("__FRAME_MS__", "100"))

    out = args.trial_dir / "tof3d_video.html"
    out.write_text(html, encoding="utf-8")
    print(f"[tof3d] wrote {out} ({out.stat().st_size // 1024} KB)")
    if args.open:
        import subprocess
        subprocess.run(["open", str(out)])


if __name__ == "__main__":
    main()
