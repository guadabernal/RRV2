#!/usr/bin/env python3
"""Interactive HTML videos of a full collection timeline (Plotly).

Writes two self-contained HTML files into the trial directory:

- depth3d_video.html   — animated 3-D depth surface, one animation frame per
                         sensor frame, play/pause + a slider labeled seq/tag
- channels_video.html  — animated heatmaps of distance / signal / ambient
                         side by side over the same timeline (log10 color for
                         signal and ambient)

Playback speed matches capture (100 ms per frame at 10 Hz).

Usage: python main/host/marker_study/plot_video_html.py data/<trial_id> [--transform NAME] [--open]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from orient import VIEWPOINT, apply_transform, load_orientation

ZONES = 64
SIDE = 8
DIST_COLS = [f"z{i}_t0_dist" for i in range(ZONES)]
STATUS_COLS = [f"z{i}_t0_status" for i in range(ZONES)]
SIG_COLS = [f"z{i}_t0_sig" for i in range(ZONES)]
AMB_COLS = [f"z{i}_amb" for i in range(ZONES)]

FRAME_MS = 100  # capture is 10 Hz; play back in real time


def load(trial_dir: Path, tf_name: str):
    df = pd.read_csv(trial_dir / "frames.csv", low_memory=False).sort_values("seq")
    meta = json.loads((trial_dir / "meta.json").read_text())
    per_frame = []
    for _, row in df.iterrows():
        dist = row[DIST_COLS].to_numpy(dtype=float)
        status = row[STATUS_COLS].to_numpy(dtype=float)
        dist[status != 5] = np.nan
        per_frame.append({
            "seq": int(row.seq),
            "tag": str(row.tag),
            "t_s": (row.esp_ms - df.esp_ms.iloc[0]) / 1000.0,
            "dist": apply_transform(dist.reshape(SIDE, SIDE), tf_name),
            "sig": apply_transform(
                np.log10(1 + row[SIG_COLS].to_numpy(dtype=float)).reshape(SIDE, SIDE),
                tf_name),
            "amb": apply_transform(
                np.log10(1 + row[AMB_COLS].to_numpy(dtype=float)).reshape(SIDE, SIDE),
                tf_name),
        })
    return per_frame, meta


def slider_and_buttons(names, labels):
    steps = [{"args": [[n], {"frame": {"duration": 0, "redraw": True},
                             "mode": "immediate"}],
              "label": lbl, "method": "animate"} for n, lbl in zip(names, labels)]
    return {
        "updatemenus": [{
            "type": "buttons", "direction": "left",
            "x": 0.08, "y": 1.14, "xanchor": "right", "yanchor": "top",
            "buttons": [
                {"label": "▶ play", "method": "animate",
                 "args": [None, {"frame": {"duration": FRAME_MS, "redraw": True},
                                 "fromcurrent": True, "mode": "immediate"}]},
                {"label": "⏸ pause", "method": "animate",
                 "args": [[None], {"frame": {"duration": 0, "redraw": False},
                                   "mode": "immediate"}]},
            ],
        }],
        "sliders": [{"steps": steps, "x": 0.08, "len": 0.9,
                     "currentvalue": {"prefix": "frame: ", "font": {"size": 13}}}],
    }


def depth3d_video(frames, meta, tf_name, out_html: Path):
    all_d = np.concatenate([f["dist"].ravel() for f in frames])
    finite = all_d[np.isfinite(all_d)]
    zmin, zmax = (float(finite.min()), float(finite.max())) if finite.size else (0, 1)

    def surface(f):
        return go.Surface(z=f["dist"], cmin=zmin, cmax=zmax,
                          colorscale="Viridis",
                          colorbar={"title": "mm"}, connectgaps=False)

    names = [str(f["seq"]) for f in frames]
    labels = [f'{f["seq"]} {f["tag"]}' for f in frames]
    fig = go.Figure(
        data=[surface(frames[0])],
        frames=[go.Frame(data=[surface(f)], name=n)
                for f, n in zip(frames, names)],
    )
    fig.update_layout(
        title=(f'{meta.get("trial_id", "trial")} — 3D depth video '
               f'({len(frames)} frames, 10 Hz)<br>'
               f'<sup>orientation: {tf_name} | viewpoint: {VIEWPOINT} | '
               f'gray gaps = no status-5 target</sup>'),
        scene={
            "zaxis": {"title": "distance mm", "range": [zmax, zmin]},  # near = up
            "xaxis": {"title": "col"}, "yaxis": {"title": "row"},
            "aspectratio": {"x": 1, "y": 1, "z": 0.7},
        },
        margin={"l": 0, "r": 0, "t": 90, "b": 0},
        **slider_and_buttons(names, labels),
    )
    fig.write_html(out_html, include_plotlyjs=True, auto_play=False)
    print(f"[plot_video] wrote {out_html}")


def channels_video(frames, meta, tf_name, out_html: Path):
    chans = [("dist", "distance mm", "Viridis"),
             ("sig", "log10 signal", "Inferno"),
             ("amb", "log10 ambient", "Magma")]
    lims = {}
    for key, _, _ in chans:
        stack = np.concatenate([f[key].ravel() for f in frames])
        finite = stack[np.isfinite(stack)]
        lims[key] = (float(finite.min()), float(finite.max())) if finite.size else (0, 1)

    def traces(f):
        out = []
        for i, (key, _, cs) in enumerate(chans):
            out.append(go.Heatmap(
                z=f[key], colorscale=cs, zmin=lims[key][0], zmax=lims[key][1],
                showscale=True,
                colorbar={"x": 0.29 + 0.355 * i, "len": 0.75, "thickness": 12}))
        return out

    names = [str(f["seq"]) for f in frames]
    labels = [f'{f["seq"]} {f["tag"]}' for f in frames]
    fig = make_subplots(rows=1, cols=3,
                        subplot_titles=[t for _, t, _ in chans],
                        horizontal_spacing=0.09)
    for i, tr in enumerate(traces(frames[0])):
        fig.add_trace(tr, row=1, col=i + 1)
    fig.frames = [go.Frame(data=traces(f), name=n,
                           traces=[0, 1, 2]) for f, n in zip(frames, names)]
    for i in range(1, 4):
        fig.update_yaxes(autorange="reversed", scaleanchor=f"x{i}", row=1, col=i)
        fig.update_xaxes(showticklabels=False, row=1, col=i)
        fig.update_yaxes(showticklabels=False, row=1, col=i)
    fig.update_layout(
        title=(f'{meta.get("trial_id", "trial")} — channel video '
               f'({len(frames)} frames, 10 Hz)<br>'
               f'<sup>orientation: {tf_name} | viewpoint: {VIEWPOINT}</sup>'),
        margin={"t": 110},
        **slider_and_buttons(names, labels),
    )
    fig.write_html(out_html, include_plotlyjs=True, auto_play=False)
    print(f"[plot_video] wrote {out_html}")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("trial_dir", type=Path)
    ap.add_argument("--transform", default=None)
    ap.add_argument("--open", action="store_true", help="open in browser")
    args = ap.parse_args()

    tf_name = args.transform or load_orientation()
    frames, meta = load(args.trial_dir, tf_name)
    print(f"[plot_video] {len(frames)} frames, "
          f"{frames[-1]['t_s'] - frames[0]['t_s']:.1f} s of timeline")

    d3 = args.trial_dir / "depth3d_video.html"
    ch = args.trial_dir / "channels_video.html"
    depth3d_video(frames, meta, tf_name, d3)
    channels_video(frames, meta, tf_name, ch)
    if args.open:
        import subprocess
        subprocess.run(["open", str(d3), str(ch)])


if __name__ == "__main__":
    main()
