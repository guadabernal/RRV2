"""A run's maps as they were built, beside the phone video of it, sped up.

    python dust/analysis/video.py dust/data/runs/<run>.jsonl.gz --phone .private/<run>_phone.mov --phone-from 3.3
    python dust/analysis/video.py ... --slam      # the maps laid by the pose graph, solved afresh (5 min for 11_19_1924)

Left: the phone video from --phone-from seconds after Start. Right: the shared map and each robot's own map,
every frame going in when the run took it. The maps are laid as the mission laid them or, with --slam, by the
pose graph's corrections at the end of the run: what the graph makes of the whole run, not what the robots
had while driving. Writes dust/figures/<run>_video.mp4 (with --slam, <run>_video_pose_graph.mp4).
Needs numpy, scipy, matplotlib and ffmpeg (on the PATH, or pip install imageio-ffmpeg).
"""
from __future__ import annotations

import argparse
import math
from pathlib import Path
import shutil
import subprocess
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import replay as R  # noqa: E402
from rrv2.link.capture import load  # noqa: E402
from rrv2.sensing.mapping import FREE, OCC, SUSPECT, UNKNOWN, LiveMap, MapConfig  # noqa: E402

W, H, PHONE_W, FPS = 1600, 1280, 720, 30


def ffmpeg() -> str:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        found = shutil.which("ffmpeg")
        if not found:
            raise SystemExit("needs ffmpeg: put it on the PATH, or pip install imageio-ffmpeg")
        return found


def render(capture: Path, phone: Path, phone_from: float, speed: int, slam: bool, out: Path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.patheffects as pe
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.patches import Circle, Patch

    piece = R.missions(list(load(capture)))[-1]
    mappers = R.replay(piece, MapConfig(size_m=8.0, keep_hits=True), to_end=False, slam=slam)
    t0 = piece[0]["host_time"]
    phases = [(r["host_time"] - t0, r["phase"]) for r in piece if r.get("event") == "mission" and "phase" in r and "host_time" in r]
    rids = sorted(mappers)
    reference = mappers[rids[0]].component
    x0, x1, y0, y1 = R.corrected_extent(mappers)
    colors = dict(zip(rids, R.ROBOT_COLORS))
    tracks = {rid: np.array([(ms, *m.live.shared(m.live.in_map(x, y, h), ms)) for ms, x, y, h in m.live.track])
              for rid, m in mappers.items()}
    entries = []
    for rid in rids:
        live, when = mappers[rid].live, -math.inf
        for k, e in enumerate(live.log):
            when = e[4] if e[0] == "frame" else when
            entries.append((when, live.who, k, rid, e))
    entries.sort(key=lambda e: e[:3])
    cfg = mappers[rids[0]].live.cfg
    shared_map, own = LiveMap(cfg), {rid: LiveMap(cfg) for rid in rids}
    size = shared_map.n * cfg.cell_m
    image_extent = (shared_map.origin, shared_map.origin + size, shared_map.origin, shared_map.origin + size)
    laid = "laid by the pose graph" if slam else "as the mission laid it"

    fig = plt.figure(figsize=(W / 100, H / 100), dpi=100)
    phone_ax = fig.add_axes([0, 0, PHONE_W / W, 1])
    phone_ax.set_axis_off()
    phone_img = phone_ax.imshow(np.zeros((H, PHONE_W, 3), np.uint8), aspect="auto")
    card = phone_ax.text(PHONE_W / 2, H / 2, f"video starts {phone_from:.1f} s after Start", color="white", fontsize=22,
                         ha="center", va="center")
    label = dict(color="white", fontsize=46, fontweight="bold", path_effects=[pe.withStroke(linewidth=5, foreground="black")])
    phone_ax.text(PHONE_W - 40, H - 40, f"{speed}x", ha="right", va="bottom", **label)
    big = fig.add_axes([0.5175, 0.40, 0.437, 0.53])
    small = {rid: fig.add_axes([left, 0.06, 0.23, 0.28]) for rid, left in zip(rids, (0.494, 0.7475))}
    panels = {None: big, **small}
    images, trails, discs, heads = {}, {}, {}, {}
    blank = R.picture(np.full((shared_map.n, shared_map.n), UNKNOWN))
    for key, ax in panels.items():
        images[key] = ax.imshow(blank, origin="lower", extent=image_extent, interpolation="nearest")
        ax.set_xlim(x0, x1)
        ax.set_ylim(y0, y1)
        ax.set_aspect("equal")
        ax.tick_params(labelsize=10 if key is None else 9)
        for rid in (rids if key is None else [key]):
            trails[key, rid], = ax.plot([], [], color=colors[rid], linewidth=1.5)
            discs[key, rid] = ax.add_patch(Circle((0, 0), mappers[rid].profile.footprint_radius_m, fill=False,
                                                  color=colors[rid], linewidth=2))
            heads[key, rid], = ax.plot([], [], color=colors[rid], linewidth=2)
    big.set_xlabel("x (m)", fontsize=11)
    big.set_ylabel("y (m)", fontsize=11)
    big.set_title(f"shared map, {laid}", fontsize=13)
    for rid, ax in small.items():
        ax.set_title(f"{mappers[rid].profile.name}: its own map, {laid}", fontsize=10.5)
    big.text(0.97, 0.03, f"{speed}x", transform=big.transAxes, ha="right", va="bottom", **label)
    handles = [Patch(facecolor=R.STATE_COLORS[s], edgecolor="#9a9a9a", label=n) for s, n in
               ((OCC, "occupied"), (SUSPECT, "suspect"), (FREE, "free"), (UNKNOWN, "unknown"))]
    handles += [Line2D([], [], color=colors[rid], linewidth=2, label=mappers[rid].profile.name) for rid in rids]
    fig.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.725, 1.0), ncol=6, frameon=False, fontsize=11,
               handlelength=1.8, columnspacing=1.2)
    clock = fig.text(0.497, 0.945, "", fontsize=12)
    phase = fig.text(0.978, 0.945, "", fontsize=12, ha="right")

    ff = ffmpeg()
    video = subprocess.Popen([ff, "-v", "error", "-i", str(phone), "-an", "-vf", f"setpts=PTS/{speed},fps={FPS},scale={PHONE_W}:{H}",
                              "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
    encoder = subprocess.Popen([ff, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
                                "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "21", "-preset", "slow",
                                "-movflags", "+faststart", str(out)], stdin=subprocess.PIPE)
    frames = math.ceil((phases[-1][0] + 1.1) * FPS / speed)
    lead, last, done = round(phone_from * FPS / speed), None, 0
    for k in range(frames):
        t = k * speed / FPS
        while done < len(entries) and entries[done][0] <= t0 + t:
            _, who, _, rid, e = entries[done]
            live, fused = mappers[rid].live, mappers[rid].component == reference
            if e[0] == "frame":
                p = live.shared(e[1], e[2].t_ms)
                if fused:
                    shared_map._integrate(p, e[2], e[3], who, e[4])
                own[rid]._integrate(p, e[2], e[3])
            else:
                p = live.shared((e[1], e[2], 0.0), e[4])
                if fused:
                    shared_map._disc(p[0], p[1], e[3])
                own[rid]._disc(p[0], p[1], e[3])
            done += 1
        images[None].set_data(R.picture(shared_map.states()))
        for rid in rids:
            images[rid].set_data(R.picture(own[rid].states()))
            track, radius = tracks[rid], mappers[rid].profile.footprint_radius_m
            i = max(0, int(np.searchsorted(track[:, 0], (t0 + t - mappers[rid].clock) * 1000, side="right")) - 1)
            x, y, h = track[i, 1:4]
            for key in (None, rid):
                trails[key, rid].set_data(track[:i + 1:5, 1], track[:i + 1:5, 2])
                discs[key, rid].center = (x, y)
                heads[key, rid].set_data([x, x + radius * math.cos(h)], [y, y + radius * math.sin(h)])
        clock.set_text(f"{t:.1f} s after Start")
        phase.set_text([p for s, p in phases if s <= t][-1])
        if k >= lead:
            raw = video.stdout.read(PHONE_W * H * 3)
            if len(raw) == PHONE_W * H * 3:
                last = np.frombuffer(raw, np.uint8).reshape(H, PHONE_W, 3)
            card.set_visible(False)
            if last is not None:
                phone_img.set_data(last)
        fig.canvas.draw()
        encoder.stdin.write(np.asarray(fig.canvas.buffer_rgba())[..., :3].tobytes())
    encoder.stdin.close()
    encoder.wait()
    video.kill()
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("capture", type=Path)
    ap.add_argument("--phone", type=Path, required=True, help="the phone video of the run")
    ap.add_argument("--phone-from", type=float, default=0.0, help="seconds after Start the phone video begins")
    ap.add_argument("--speed", type=int, default=3)
    ap.add_argument("--slam", action="store_true", help="lay the maps by the pose graph, solved afresh")
    ap.add_argument("--out", type=Path, help="video file (default: dust/figures/<run>_video[_pose_graph].mp4)")
    a = ap.parse_args()
    out = a.out or R.FIGURES / f"{R.run_name(a.capture)}_video{'_pose_graph' if a.slam else ''}.mp4"
    render(a.capture, a.phone, a.phone_from, a.speed, a.slam, out)
    print("wrote", out)


if __name__ == "__main__":
    main()
