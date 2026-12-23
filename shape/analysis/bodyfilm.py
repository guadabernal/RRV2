"""A run beside the phone video of it, sped up: the map by what it is made of and the vine's body, as the run went.

    python shape/analysis/bodyfilm.py <run> --phone <phone video> [--pose own|video] [--until S] [--speed 6]

Left: the phone video from Start, turned the way the arena's picture lies, with the vine's centreline as it had been found by
then, its tip, and the LEDs placed. Right: the map at that moment, each cell by what its returns are made of (body.py), with
the same, the robot, and (dashed) the vine's outline as the video has it. Everything drawn at a moment comes from what had been
seen by then: the cells and the line every 10 s, the LEDs from the frames up to then alone (body.py --leds-every writes them
into body.csv; without it no LED is drawn). Needs the run's overhead track.

Writes shape/figures/vine/<run>/<run>_body.mp4 (..._body_video.mp4 with --pose video). Needs numpy, scipy, Pillow and ffmpeg
(pip install imageio-ffmpeg).
"""
from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path
import subprocess
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1]), str(HERE.parents[1] / "dust" / "analysis"), str(HERE)]
import body  # noqa: E402
from overhead import TONE, ffmpeg, is_hdr  # noqa: E402
from rrv2.sensing import vinebody  # noqa: E402

FPS, PHONE, MAP = 15, (540, 960), (960, 960)
INK, PAPER = (20, 20, 20), (255, 255, 255)
LINE, PLACED, MEASURED, ROBOT = (136, 204, 238), (204, 102, 119), (51, 34, 136), (42, 120, 214)


def rgb(color: str) -> tuple:
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run")
    ap.add_argument("--phone", type=Path, required=True)
    ap.add_argument("--pose", choices=("own", "video"), default="own")
    ap.add_argument("--until", type=float)
    ap.add_argument("--speed", type=float, default=6.0)
    a = ap.parse_args()
    from matplotlib import get_data_path
    from PIL import Image, ImageDraw, ImageFont
    font = lambda size, bold=False: ImageFont.truetype(str(Path(get_data_path()) / "fonts" / "ttf" / ("DejaVuSerif-Bold.ttf" if bold else "DejaVuSerif.ttf")), size)      # noqa: E731
    name = "body" if a.pose == "own" else "body_video"
    out = body.FIGURES / a.run
    setup = body.load(a.run, a.pose, a.until)
    until, r = setup["until"], setup["returns"]
    laid = body.Laid(a.run, a.pose, setup["pose_t"], setup["poses"])
    leds_at = {}
    table = out / f"{name}.csv"
    if table.exists():
        for row in csv.DictReader(table.open(encoding="utf-8")):
            if row.get("leds_over_time"):
                leds_at[int(round(float(row["t_s"]) / body.EVERY_S)) - 1] = {int(k): v for k, v in json.loads(row["leds_over_time"]).items()}
    found = body.follow(setup, laid, {led: dict(xy=np.array(xy)) for led, xy in leds_at[max(leds_at)].items()} if leds_at else None)
    cells = found["cells"]
    things, through = cells.over_time(r, r["thing"] & (r["z"] < 0.12)), cells.through(r, over_time=True)
    whats = [body.material(cells, found["vine"][k], found["wall"][k], things[k], through[k])[0] for k in range(cells.slices)]

    rows, cols = np.nonzero(whats[-1] != body.UNKNOWN)
    pad = int(0.12 / body.CELL_M)
    r0, r1, c0, c1 = max(0, rows.min() - pad), min(cells.ny, rows.max() + pad + 1), max(0, cols.min() - pad), min(cells.nx, cols.max() + pad + 1)
    zoom = min(MAP[0] / (c1 - c0), (MAP[1] - 110) / (r1 - r0))
    wide, high = int((c1 - c0) * zoom), int((r1 - r0) * zoom)
    left, top = PHONE[0] + (MAP[0] - wide) // 2, 60 + (MAP[1] - 110 - high) // 2
    on_map = lambda xy: np.column_stack([left + (np.atleast_2d(xy)[:, 0] - cells.x0 - c0 * body.CELL_M) / body.CELL_M * zoom,      # noqa: E731
                                         top + high - (np.atleast_2d(xy)[:, 1] - cells.y0 - r0 * body.CELL_M) / body.CELL_M * zoom])
    palette = np.array([rgb(body.COLORS[k]) for k in range(5)], np.uint8)

    info = laid.video.info
    to_video = np.linalg.inv(np.array(info["video_to_arena"]))
    full = info["video_px"]
    turns = int(round(math.degrees(math.atan2(to_video[1, 0], to_video[0, 0])) / 90)) % 4       # quarter turns that lay the video as the arena's picture lies

    def on_phone(xy):
        px = np.column_stack([laid.to_px(xy), np.ones(len(np.atleast_2d(xy)))]) @ to_video.T
        u, v = px[:, 0] / px[:, 2], px[:, 1] / px[:, 2]
        w, h = full
        u, v = [(u, v), (h - 1 - v, u), (w - 1 - u, h - 1 - v), (v, w - 1 - u)][turns]       # as np.rot90(frame, -turns) moves a pixel
        scale = PHONE[0] / (w if turns % 2 == 0 else h)
        return np.column_stack([u * scale, v * scale])

    tone = (TONE + ",") if is_hdr(a.phone) else ""
    shape = (PHONE if turns % 2 == 0 else PHONE[::-1])
    reader = subprocess.Popen([ffmpeg(), "-v", "error", "-ss", f"{info['start_in_video_s']:.3f}", "-i", str(a.phone), "-t", f"{until:.3f}", "-an",
                               "-vf", f"fps={FPS / a.speed},{tone}scale={shape[0]}:{shape[1]},format=rgb24", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
    film = out / f"{a.run}_{name}.mp4"
    writer = subprocess.Popen([ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{PHONE[0] + MAP[0]}x{MAP[1]}", "-r", str(FPS), "-i", "-",
                               "-c:v", "libx264", "-crf", "21", "-preset", "medium", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(film)], stdin=subprocess.PIPE)
    small, big, bold = font(20), font(26), font(26, True)

    def dashed(draw, pts, color, on=10, off=7):
        for a_, b_ in zip(pts[:-1], pts[1:]):
            far = float(np.hypot(*(b_ - a_)))
            for s in np.arange(0, far, on + off):
                draw.line([tuple(a_ + (b_ - a_) * s / far), tuple(a_ + (b_ - a_) * min(s + on, far) / far)], fill=color, width=2)

    n, frame_bytes = 0, shape[0] * shape[1] * 3
    while len(raw := reader.stdout.read(frame_bytes)) == frame_bytes:
        t = n * a.speed / FPS
        n += 1
        k = int(t // body.EVERY_S) - 1
        canvas = Image.new("RGB", (PHONE[0] + MAP[0], MAP[1]), PAPER)
        canvas.paste(Image.fromarray(np.rot90(np.frombuffer(raw, np.uint8).reshape(shape[1], shape[0], 3), -turns).copy()), (0, 0))
        what = whats[k] if k >= 0 else np.full_like(whats[0], body.UNKNOWN)
        canvas.paste(Image.fromarray(palette[what[r0:r1, c0:c1]][::-1]).resize((wide, high), Image.NEAREST), (left, top))
        draw = ImageDraw.Draw(canvas)
        if laid.vine is not None:
            dashed(draw, on_map(laid.outline(t)), MEASURED)
        line = found["lines"].get(k) if k >= 0 else None
        if line is not None:
            for place, width in ((on_map, 5), (on_phone, 4)):
                pts = place(line)
                draw.line([tuple(p) for p in pts], fill=LINE, width=width, joint="curve")
                x, y = pts[-1]
                draw.ellipse([x - 8, y - 8, x + 8, y + 8], fill=LINE, outline=PAPER, width=2)
        for led, xy in (next((leds_at[j] for j in sorted(leds_at, reverse=True) if j <= k), {}) if leds_at else {}).items():
            for place in (on_map, on_phone):
                x, y = place(np.array(xy))[0]
                draw.ellipse([x - 6, y - 6, x + 6, y + 6], fill=PLACED, outline=PAPER, width=1)
                draw.text((x + 9, y - 22), str(led), font=small, fill=PLACED, stroke_width=3, stroke_fill=PAPER)
        pose = [float(np.interp(t, setup["pose_t"], setup["poses"][:, j])) for j in range(3)]
        centre = on_map(np.array(pose[:2]))[0]
        radius = setup["profile"].footprint_radius_m / body.CELL_M * zoom
        draw.ellipse([centre[0] - radius, centre[1] - radius, centre[0] + radius, centre[1] + radius], outline=ROBOT, width=3)
        draw.line([tuple(centre), (centre[0] + 1.5 * radius * math.cos(pose[2]), centre[1] - 1.5 * radius * math.sin(pose[2]))], fill=ROBOT, width=3)
        draw.text((PHONE[0] + 20, 14), f"{t:5.0f} s", font=bold, fill=INK)
        if line is not None:
            draw.text((PHONE[0] + 150, 14), f"vine found: {100 * (len(line) - 1) * vinebody.STEP_M:.0f} cm", font=big, fill=INK)
        x = PHONE[0] + 20
        for state in (body.VINE, body.WALL, body.OTHER, body.FREE):
            draw.rectangle([x, MAP[1] - 40, x + 24, MAP[1] - 16], fill=rgb(body.COLORS[state]), outline=(150, 150, 150))
            draw.text((x + 32, MAP[1] - 42), body.NAMES[state], font=small, fill=INK)
            x += 50 + int(draw.textlength(body.NAMES[state], font=small))
        for label, color in (("Centreline, tip", LINE), ("LED", PLACED), ("Vine, video", MEASURED)):
            draw.line([(x, MAP[1] - 28), (x + 26, MAP[1] - 28)], fill=color, width=4)
            draw.text((x + 34, MAP[1] - 42), label, font=small, fill=INK)
            x += 52 + int(draw.textlength(label, font=small))
        writer.stdin.write(canvas.tobytes())
    reader.wait()
    writer.stdin.close()
    writer.wait()
    print(f"wrote {film}: {n} frames, {n / FPS:.0f} s at {a.speed:g}x")


if __name__ == "__main__":
    main()
