"""A vine run beside the phone video of it, sped up: the map as it grew, the ambient IR, and the LEDs' schedule.

    python shape/analysis/video.py shape/data/runs/<run>.jsonl.gz --phone <phone video> [--phone-start 17.9]
                                   [--leds history.csv] [--speed 3] [--still 120] [--cut <file>]

Left: the phone video, turned the way the arena's picture lies, from Start (--phone-start: where Start falls in it,
seconds; default: what shape/analysis/overhead.py wrote for the run) to 3 s after the stop. Right: the map, the robot and its path as the run had them at
that moment, corrections of the pose graph included when they were made; below, each sensor's brightest zone with
the stretches the robot was tracking IR shaded, and which LEDs the emitter had on. With --leds
(shape/analysis/vine.py's history.csv) each LED placed is a star with its ID, from the moment what had been seen
placed it, where that put it then: a large star for an LED observed, a small one for an LED derived from the two
observed either side of it. Each time the robot centred an LED a dashed line runs from where it stood to where it
took the LED to be. Cells where something has appeared since the place was first seen are outlined. For a run that
overhead.py has tracked, the stars and the outline of the robot as its own pose has it are drawn on the phone video
too, and the LEDs' places in the video on the map.

--still T writes one frame, T seconds after Start, as a PNG. --cut also writes the phone video cut to the run
(tone-mapped H.264), for .private/videos/<run>_phone.mov.
Writes shape/figures/vine/<run>/<run>_video.mp4. Needs numpy, scipy, matplotlib and ffmpeg (pip install imageio-ffmpeg).
"""
from __future__ import annotations

import argparse
import csv
import math
from pathlib import Path
import subprocess
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1]), str(HERE.parents[1] / "dust" / "analysis"), str(HERE)]
import replay as R  # noqa: E402
from overhead import TONE, Overhead, ffmpeg, is_hdr  # noqa: E402
from rrv2.link.capture import load  # noqa: E402
from rrv2.robots.profiles import profile_for  # noqa: E402
from rrv2.sensing import leds  # noqa: E402
from rrv2.sensing.mapping import FREE, OCC, SUSPECT, UNKNOWN, MapConfig  # noqa: E402
from rrv2.sensing.mapper import POSES  # noqa: E402
from rrv2.sensing.team import ALIGN_S, begin_gyros, feed, shared_changes, shared_states, slam_adopt, slam_place, slam_snapshot, slam_solve, team  # noqa: E402

W, H, PHONE_W, FPS = 1600, 1280, 720, 30
TAIL_S = 3.0                                # of video after the stop
FIGURES = HERE.parent / "figures" / "vine"
STARTS = ("spin", "route", "manual")
SENSOR_COLORS = ("#2a78d6", "#eb6834", "#1baf7a")     # A, B, C as shape/analysis/vine.py draws them
LED_COLORS = ("#332288", "#44AA99", "#999933", "#CC6677", "#882255", "#88CCEE", "#117733", "#AA4499")
ESTIMATE, TRUTH, TRACKING = "#b5175e", "#1f5fd0", "#f7ddb0"


def modes(piece, t0: float) -> list[tuple[float, str]]:
    """(seconds after Start, what the robot was doing) at every change."""
    names = dict(manual="Driven by hand", spin="First look round", route="Route", explore="Exploring", home="Going home",
                 done="Done", stopped="Stopped")
    out, phase = [], ""
    for r in piece:
        if r.get("event") != "mission" or "host_time" not in r:
            continue
        t = r["host_time"] - t0
        if "phase" in r:
            phase = names.get(r["phase"], r["phase"])
            out.append((t, phase))
        elif r.get("action") == "start" and "ir_track" in r:
            out.append((t, "Tracking IR"))
        elif r.get("action") == "end" and "ir_track" in r:
            out.append((t, phase))
    return out or [(0.0, "")]


def led_history(path: Path | None) -> dict:
    """vine.py's history.csv: LED -> its places in order of time, (seconds after Start, place or None, observed)."""
    out = {}
    for row in csv.DictReader(path.open(encoding="utf-8")) if path else ():
        if row["led"]:
            xy = (float(row["x_m"]), float(row["y_m"])) if row["x_m"] else None
            out.setdefault(int(row["led"]), []).append((float(row["t_s"]), xy, row["basis"] == "observed"))
    return out


class Grown:
    """The run replayed as it is drawn: after `to(t)`, the map, the robot and its path are as the run had them then."""

    def __init__(self, piece, t0: float):
        self.records, self.t0, self.at = piece, t0, 0
        start = piece[0]
        self.mappers = team(start["start_poses"], MapConfig(size_m=8.0), placement=start.get("placement", "approximate"))
        begin_gyros(self.mappers, start)
        self.mapper = self.mappers[min(self.mappers)]
        self.own, self.solve_at = start.get("poses") == POSES, t0 + ALIGN_S     # corrections recorded for other poses are solved again (replay.py)

    def to(self, t: float):
        while self.at < len(self.records) and self.records[self.at].get("host_time", 0.0) <= self.t0 + t:
            r, self.at = self.records[self.at], self.at + 1
            if r.get("event") == "rx":
                feed(self.mappers, r["robot_id"], r["kind"], r["data"], r["uptime_ms"], r["host_time"])
                if not self.own and r["host_time"] >= self.solve_at:
                    self.solve_at = r["host_time"] + ALIGN_S
                    slam_adopt(self.mappers, slam_solve(slam_snapshot(self.mappers)))
            elif r.get("event") == "mission" and "slam" in r:
                if self.own:
                    slam_place(self.mappers, r["slam"])
            elif r.get("event") == "mission" and r.get("look") in self.mappers:
                live, target = self.mappers[r["look"]].live, r.get("look_at")
                live.look(live.own((*target, 0.0))[:2] if target is not None else None)
            elif r.get("event") == "mission" and r.get("phase") in ("done", "stopped"):
                self.at = len(self.records)
        live, states = self.mapper.live, shared_states(self.mappers)[0]
        new = [c["cells"] for c in shared_changes(self.mappers, states)]
        return states, np.array(live.shared_path()).reshape(-1, 2), live.shared(live.pose), np.vstack(new) if new else np.zeros((0, 2))


def render(capture: Path, phone: Path, phone_start: float, speed: int, out: Path, overhead: Overhead | None, history: Path | None,
           still: float | None, cut: Path | None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.patheffects as pe
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch, Polygon

    records = list(load(capture))
    pieces = [i for i, r in enumerate(records) if r.get("event") == "mission" and r.get("phase") in STARTS]
    piece = records[pieces[-1]:]
    t0 = piece[0]["host_time"]
    stop = next((r["host_time"] for r in piece if r.get("event") == "mission" and r.get("phase") in ("done", "stopped")), piece[-1]["host_time"]) - t0
    ff = ffmpeg()
    tone = (TONE + ",") if is_hdr(phone) else ""
    if cut:
        subprocess.run([ff, "-v", "error", "-y", "-ss", f"{phone_start:.3f}", "-i", str(phone), "-t", f"{stop + TAIL_S:.3f}",
                        "-vf", tone + "format=yuv420p", "-c:v", "libx264", "-crf", "20", "-preset", "medium", "-c:a", "aac",
                        "-movflags", "+faststart", str(cut)], check=True)
        print("wrote", cut)

    mappers = R.replay(piece, MapConfig(size_m=8.0, keep_hits=True), to_end=False)
    rid = min(mappers)
    live, profile, trail_of = mappers[rid].live, profile_for(rid), leds.Trail.of(mappers[rid])
    pose_at = lambda t: trail_of.at(np.array([(t0 + t - mappers[rid].clock) * 1000]))[0]        # noqa: E731
    turned, to_picture, truth = "", None, None
    if overhead is not None:
        fit, (vw, vh) = overhead.fit(mappers[rid].clock + trail_of.ms / 1000 - t0, trail_of.xyh), overhead.info["video_px"]
        way = np.array(overhead.info["video_to_arena"])
        quarter = round(math.degrees(math.atan2(way[1, 0], way[0, 0])) / 90) % 4
        turned = ("", "transpose=1,", "hflip,vflip,", "transpose=2,")[quarter]
        turn = np.array([[[1, 0, 0], [0, 1, 0]], [[0, -1, vh], [1, 0, 0]], [[-1, 0, vw], [0, -1, vh]], [[0, 1, 0], [-1, 0, vw]]][quarter] + [[0, 0, 1]], float)
        pw, ph = (vh, vw) if quarter % 2 else (vw, vh)
        to_picture = np.diag([PHONE_W / pw, H / ph, 1.0]) @ turn @ fit.to_video()
        truth = fit.to_map(overhead.leds) if len(overhead.leds) else None
    x0, x1, y0, y1 = R.corrected_extent(mappers)
    c, o = live.cfg.cell_m, live.origin
    image_extent = (o, -o, o, -o)
    grown = Grown(piece, t0)

    # the ambient and the schedule
    amb = {}
    for robot, _, sensor, t, r in leds.tof_frames(piece):
        amb.setdefault(sensor, []).append((t - t0, max(r["data"]["amb"])))
    amb = {k: np.array(v) for k, v in sorted(amb.items())}
    timeline = leds.Timeline.of(records)
    flashing = bool(timeline.leds) and bool(timeline.on[timeline.t >= t0].any()) if len(timeline.t) else False
    tracks = [(r["host_time"] - t0, r) for r in piece if r.get("event") == "mission" and "ir_track" in r]
    shaded, began = [], None
    for t, r in tracks:
        if r["action"] == "start":
            began = t
        elif r["action"] == "end" and began is not None:
            shaded.append((began, t))
            began = None
    lines = [(t, pose_at(t), r["ahead_m"]) for t, r in tracks if r["action"] == "centred" and r.get("ahead_m")]
    places = led_history(history) if flashing else {}
    mode = modes(piece, t0)

    fig = plt.figure(figsize=(W / 100, H / 100), dpi=100)
    phone_ax = fig.add_axes([0, 0, PHONE_W / W, 1])
    phone_ax.set_axis_off()
    phone_img = phone_ax.imshow(np.zeros((H, PHONE_W, 3), np.uint8), aspect="auto")
    phone_ax.set_xlim(0, PHONE_W)
    phone_ax.set_ylim(H, 0)
    label = dict(color="white", fontsize=46, fontweight="bold", path_effects=[pe.withStroke(linewidth=5, foreground="black")])
    name = dict(color=ESTIMATE, fontsize=15, fontweight="bold", path_effects=[pe.withStroke(linewidth=3, foreground="white")])
    phone_ax.text(PHONE_W - 40, H - 40, f"{speed}x", ha="right", va="bottom", **label)
    big = fig.add_axes([0.534, 0.37, 0.426, 0.554])
    image = big.imshow(R.picture(np.full((live.n, live.n), UNKNOWN)), origin="lower", extent=image_extent, interpolation="nearest")
    big.set_xlim(x0, x1)
    big.set_ylim(y0, y1)
    big.set_aspect("equal")
    big.set_xlabel("x (m)", fontsize=11)
    big.set_ylabel("y (m)", fontsize=11)
    big.set_title("map", fontsize=13)
    big.tick_params(labelsize=10)
    color = R.ROBOT_COLORS[0]
    trail, = big.plot([], [], color=color, linewidth=1.5)
    big.plot(*live.start[:2], "o", color=color, markersize=6)
    outline = np.array(profile.outline_m) if profile.outline_m else np.full(16, profile.footprint_radius_m)
    angles = np.arange(len(outline)) * 2 * math.pi / len(outline)
    body = big.add_patch(Polygon(np.zeros((len(outline), 2)), closed=True, facecolor="#9a9a9a", edgecolor="#3c3c3c", linewidth=1.2, alpha=0.9, zorder=4))
    head, = big.plot([], [], color="#3c3c3c", linewidth=1.5, zorder=5)
    big.text(0.97, 0.03, f"{speed}x", transform=big.transAxes, ha="right", va="bottom", **label)
    if truth is not None:
        big.plot(truth[:, 0], truth[:, 1], "s", color=TRUTH, markersize=7, markerfacecolor="none", markeredgewidth=1.8, zorder=6)
    drawn = []
    for t, pose, ahead in lines:
        ray, = big.plot([pose[0], pose[0] + ahead * math.cos(pose[2])], [pose[1], pose[1] + ahead * math.sin(pose[2])],
                        color=ESTIMATE, linewidth=1.6, linestyle=(0, (3, 2)), visible=False, zorder=6)
        drawn.append((t, [ray]))
    stars = {}
    for led in places:
        stars[led] = [big.plot([], [], "*", color=ESTIMATE, markerfacecolor="white", markeredgewidth=1.8, zorder=7)[0],
                      big.text(0, 0, f"ID: {led}", ha="center", va="bottom", visible=False, zorder=7, **{**name, "fontsize": 11})]
        if to_picture is not None:
            stars[led] += [phone_ax.plot([], [], "*", color=ESTIMATE, markerfacecolor="white", markeredgewidth=2)[0],
                           phone_ax.text(0, 0, f"ID: {led}", ha="center", va="bottom", visible=False, **name)]

    def on_phone(points) -> np.ndarray:
        q = np.column_stack([points, np.ones(len(points))]) @ to_picture.T
        return q[:, :2] / q[:, 2:]

    own = phone_ax.add_patch(Polygon(np.zeros((len(outline), 2)), closed=True, facecolor="none", edgecolor=color, linewidth=2.2, visible=to_picture is not None))
    new_at, = big.plot([], [], "s", color="#0b8fa0", markersize=4.5, markerfacecolor="none", markeredgewidth=0.9, zorder=5)

    def show_stars(t: float):
        for led, artists in stars.items():
            _, xy, observed = next((h for h in reversed(places[led]) if h[0] <= t), (0.0, None, False))
            for a in artists:
                a.set_visible(xy is not None)
            if xy is None:
                continue
            artists[0].set_data([xy[0]], [xy[1]])
            artists[0].set_markersize(17 if observed else 11)
            artists[1].set_position((xy[0], xy[1] + 0.035))
            if to_picture is not None:
                (u, v), = on_phone([xy])
                artists[2].set_data([u], [v])
                artists[2].set_markersize(19 if observed else 13)
                artists[3].set_position((u, v - 22))

    low = fig.add_axes([0.51, 0.176, 0.473, 0.129])
    for (sensor, a), c in zip(amb.items(), SENSOR_COLORS):
        low.plot(a[:, 0], np.maximum(a[:, 1], 1), color=c, linewidth=0.8, label=f"sensor {'ABC'[sensor]}")
    for k, (a, b) in enumerate(shaded):
        low.axvspan(a, b, color=TRACKING, label="tracking IR" if k == 0 else None)
    low.set_yscale("log")
    low.set_xlim(0, stop)
    low.set_ylabel("ambient\n(kcps/SPAD)", fontsize=9)
    low.set_title("measured response", fontsize=10)
    low.tick_params(labelsize=9, labelbottom=False)
    low.legend(loc="upper left", ncol=4, fontsize=8, frameon=False, handlelength=2.5, borderaxespad=0.2)
    sched = fig.add_axes([0.51, 0.05, 0.473, 0.085])
    if flashing:
        edges = np.append(timeline.t, t0 + stop) - t0
        for j, led in enumerate(timeline.leds):
            spans = [(edges[i], edges[i + 1] - edges[i]) for i in range(len(timeline.t)) if timeline.on[i, j] and edges[i + 1] > 0]
            sched.broken_barh(spans, (j - 0.35, 0.7), color=LED_COLORS[j % len(LED_COLORS)])
        sched.set_yticks(range(len(timeline.leds)), [f"ID {led}" for led in timeline.leds], fontsize=8)
        sched.set_ylim(len(timeline.leds) - 0.4, -0.6)
        sched.set_title("LEDs on (the emitter's own record)", fontsize=10)
    else:
        sched.set_yticks([])
        sched.text(0.5, 0.5, "no LEDs on in this run", transform=sched.transAxes, ha="center", va="center", fontsize=10, color="#52514e")
        sched.set_title("LEDs on", fontsize=10)
    sched.set_xlim(0, stop)
    sched.set_xlabel("time (s)", fontsize=10)
    sched.tick_params(axis="x", labelsize=9)
    cursors = [ax.axvline(0, color="black", linewidth=1.2) for ax in (low, sched)]

    handles = [Patch(facecolor=R.STATE_COLORS[s], edgecolor="#9a9a9a", label=n) for s, n in
               ((OCC, "occupied"), (SUSPECT, "suspect"), (FREE, "free"), (UNKNOWN, "unknown"))]
    handles.append(Line2D([], [], color=color, linewidth=2, label=profile.name))
    if stars:
        handles.append(Line2D([], [], marker="*", color=ESTIMATE, linestyle="", markersize=13, markerfacecolor="white", markeredgewidth=1.5, label="LED placed"))
    if truth is not None:
        handles.append(Line2D([], [], marker="s", color=TRUTH, linestyle="", markersize=7, markerfacecolor="none", markeredgewidth=1.8, label="LED (video)"))
    fig.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.725, 1.0), ncol=len(handles), frameon=False, fontsize=10.5,
               handlelength=1.5, columnspacing=0.9, handletextpad=0.4)
    clock = fig.text(0.51, 0.945, "", fontsize=12)
    doing = fig.text(0.983, 0.945, "", fontsize=12, ha="right")

    def draw(t: float):
        states, path, (x, y, h), new = grown.to(min(t, stop))
        new_at.set_data(new[:, 0], new[:, 1])
        image.set_data(R.picture(states))
        trail.set_data(path[::5, 0], path[::5, 1])
        body.set_xy(np.column_stack([x + outline * np.cos(angles + h), y + outline * np.sin(angles + h)]))
        if to_picture is not None:
            own.set_xy(on_phone(body.get_xy()))
        head.set_data([x, x + outline[0] * math.cos(h)], [y, y + outline[0] * math.sin(h)])
        show_stars(min(t, stop))
        for since, artists in drawn:
            for a in artists:
                a.set_visible(t >= since)
        for c in cursors:
            c.set_xdata([min(t, stop), min(t, stop)])
        clock.set_text(f"{min(t, stop):.1f} s")
        doing.set_text("Mode: " + [m for s, m in mode if s <= t][-1])

    if still is not None:
        raw = subprocess.run([ff, "-v", "error", "-ss", f"{phone_start + still:.3f}", "-i", str(phone), "-frames:v", "1", "-an",
                              "-vf", f"{tone}{turned}scale={PHONE_W}:{H}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
        phone_img.set_data(np.frombuffer(raw, np.uint8).reshape(H, PHONE_W, 3))
        draw(still)
        fig.savefig(out)
        plt.close(fig)
        return
    video = subprocess.Popen([ff, "-v", "error", "-ss", f"{phone_start:.3f}", "-i", str(phone), "-an",
                              "-vf", f"setpts=PTS/{speed},fps={FPS},{tone}{turned}scale={PHONE_W}:{H}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                             stdout=subprocess.PIPE)
    encoder = subprocess.Popen([ff, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
                                "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "21", "-preset", "slow",
                                "-movflags", "+faststart", str(out)], stdin=subprocess.PIPE)
    last = None
    for k in range(math.ceil((stop + TAIL_S) * FPS / speed)):
        raw = video.stdout.read(PHONE_W * H * 3)
        if len(raw) == PHONE_W * H * 3:
            last = np.frombuffer(raw, np.uint8).reshape(H, PHONE_W, 3)
        if last is not None:
            phone_img.set_data(last)
        draw(k * speed / FPS)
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
    ap.add_argument("--phone-start", type=float, help="where Start falls in the phone video, seconds (default: as overhead.py has it)")
    ap.add_argument("--leds", type=Path, help="shape/analysis/vine.py's history.csv for the run: the LEDs as they were placed")
    ap.add_argument("--speed", type=int, default=3)
    ap.add_argument("--still", type=float, help="write one frame, this many seconds after Start, as a PNG")
    ap.add_argument("--cut", type=Path, help="also write the phone video cut to the run, from Start to 3 s after the stop")
    ap.add_argument("--out", type=Path, help="video file (default: shape/figures/vine/<run>/<run>_video.mp4)")
    a = ap.parse_args()
    run = R.run_name(a.capture)
    overhead = Overhead(run) if Overhead.exists(run) else None
    start = a.phone_start if a.phone_start is not None else overhead.info["start_in_video_s"] if overhead else None
    if start is None:
        raise SystemExit("where does Start fall in the phone video? --phone-start, or track the run with shape/analysis/overhead.py first")
    out = a.out or FIGURES / run / (f"{run}_video.mp4" if a.still is None else f"{run}_video_at_{a.still:g}s.png")
    out.parent.mkdir(parents=True, exist_ok=True)
    render(a.capture, a.phone, start, a.speed, out, overhead, a.leds, a.still, a.cut)
    print("wrote", out)


if __name__ == "__main__":
    main()
