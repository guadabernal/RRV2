"""What the overhead phone video says of a run: where the robot was, which way it faced, and where the LEDs are.

    python shape/analysis/overhead.py track <run> --video <phone video> --start 18.0 [--seconds 305] [--pictures 60 180]
                                             [--arena arena] [--px-per-m 880]
    python shape/analysis/overhead.py score [run ...] [--out shape/figures/overhead]

A filmed run needs no repeated course to be judged: the video gives the robot's true path, whatever it did. The
camera may stand anywhere above the arena, any way up.

`track` finds the robot in the video ten times a second, from Start (--start: where it falls in the video,
seconds, to half a second) to the stop. The robot is the dark thing that moves; its heading is how far its picture
in the first frame, standing, has to be turned to fit. The picture is laid on the arena's own (data/truth/arena.jpg)
by what does not move in both, so that every run is in one frame whatever the camera's place. Writes
data/truth/<run>_track.csv (t_s, x_px, y_px, heading_deg, fit: pixels of arena.jpg) and data/truth/<run>.json, whose
`leds_px` (the LED boards, LED 0 first, in pixels of arena.jpg) are then read off by eye from <run>_arena.jpg,
the run's own picture laid on the arena's, which it writes beside them. For a vine that grows or is steered, --pictures
writes more of them, at those seconds after Start (<run>_arena_60.jpg), and `leds_px` says from when each set of places
holds, null for an LED that has not come out: {"0": [null, null], "60": [[220, 1216], null], "180": [[220, 1216], [234,
1114]]}. Needs OpenCV (pip install opencv-python-headless).

Another place filmed is another --arena, by any name: its first run gives it its picture (data/truth/<name>.jpg) and its
scale, worked out from how far the robot itself says it went. --px-per-m is then about how many pixels of the video a
metre is (the longer side 1920), by which the robot is looked for: a higher camera sees it smaller.

`score` replays each run and holds its pose against the track: the position error with the whole path laid on the
track's as well as it goes (one shift and one turn; the scale is the arena's), and the heading's error over the run.
It prints a row a run, and writes score.csv and score.png, the errors over time: (a) the heading of the IMU alone,
(b) the pose's heading, (c) its position.

Nothing here is ever given to a robot, or used to place an LED. Needs numpy, scipy and matplotlib.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
import csv
import json
import math
from pathlib import Path
import re
import subprocess
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1]), str(HERE.parents[1] / "dust" / "analysis"), str(HERE)]
from rrv2.figures import COLUMN_IN, TOL_MUTED, styled  # noqa: E402

TRUTH = HERE.parent / "data" / "truth"
RUNS = HERE.parent / "data" / "runs"
FIGURES = HERE.parent / "figures" / "overhead"
PX_PER_M = 880.0        # arena.jpg at the height of the robot's top and the LEDs (6 to 7 cm): the robots' own travel says, 880, 880 and 890 on three runs
HZ = 10
HALF_PX = 56            # the robot's picture is cut this far round its middle, at PX_PER_M
DARK = 45               # darker than the empty floor by this much (of 255): the robot, if it is this big:
AREA_PX = (2200, 14000)
STEP_DEG = 3
GOOD_FIT = 0.55         # a frame whose best turn fits worse than this is not used
FLOOR_PCT = 80          # the empty floor is each pixel's brightness at this percentile over the video: the robot is darker than the
                        # floor, so it may stand in one place for most of a short video and still not be taken for floor
# iPhone video is HLG: to ordinary video, keeping the white floor from burning out
TONE = "zscale=t=linear:npl=400,format=gbrpf32le,zscale=p=bt709,tonemap=reinhard:param=0.6,zscale=t=bt709:m=bt709:r=tv"
START_S = 8.0           # errors of heading are taken from the run's first seconds


# ---- the truth of a run ----
class Overhead:
    """data/truth/<run>.json and its track."""

    def __init__(self, run: str):
        self.run, self.info = run, json.loads((TRUTH / f"{run}.json").read_text(encoding="utf-8"))
        self.scale, self.arena = self.info.get("px_per_m", PX_PER_M), TRUTH / f"{self.info.get('arena', 'arena')}.jpg"
        rows = np.array([[float(v or "nan") for v in row] for row in list(csv.reader((TRUTH / f"{run}_track.csv").open(encoding="utf-8")))[1:]])
        rows = rows[np.isfinite(rows[:, 1]) & (rows[:, 4] >= GOOD_FIT)]
        self.t, self.xy = rows[:, 0], np.column_stack([rows[:, 1], -rows[:, 2]]) / self.scale      # metres, y up
        self.heading = np.unwrap(np.radians(rows[:, 3]))
        given = self.info.get("leds_px") or []
        self.laid = sorted((float(t), np.array([p or (np.nan, np.nan) for p in places], float).reshape(-1, 2))
                           for t, places in (given.items() if isinstance(given, dict) else [(0, given)]))
        self.leds = self.laid[-1][1]

    def leds_at(self, t: float) -> np.ndarray:
        """Where the LEDs were `t` seconds after Start, in pixels of arena.jpg; nan for one not out yet."""
        return next((places for since, places in reversed(self.laid) if since <= t), np.full_like(self.leds, np.nan))

    @staticmethod
    def exists(run: str) -> bool:
        return (TRUTH / f"{run}.json").exists() and (TRUTH / f"{run}_track.csv").exists()

    def fit(self, t: np.ndarray, poses: np.ndarray) -> "Fit":
        """The run's map laid on the arena: `poses` (N, 3) at `t`, seconds after Start."""
        inside = (self.t >= t[0]) & (self.t <= t[-1])
        own = np.column_stack([np.interp(self.t[inside], t, v) for v in (poses[:, 0], poses[:, 1], np.unwrap(poses[:, 2]))])
        return Fit(self, self.t[inside], own, self.xy[inside], self.heading[inside])


class Fit:
    """`turn` and `shift` lay the map on the arena. `position` (m) and `heading` (rad): the pose's error at `t`."""

    def __init__(self, truth, t, own, xy, heading):
        self.truth, self.t = truth, t
        a, b, w = own[:, 0] + 1j * own[:, 1], xy[:, 0] + 1j * xy[:, 1], np.ones(len(t))
        for _ in range(8):                      # a stretch where the pose, or the track, is lost does not turn the rest
            ma, mb = np.average(a, weights=w), np.average(b, weights=w)
            k = np.sum(w * np.conj(a - ma) * (b - mb))
            self.turn = k / abs(k)
            self.shift = mb - self.turn * ma
            self.position = np.abs(self.turn * a + self.shift - b)
            most = 1.5 * np.median(self.position) + 1e-6
            w = np.where(self.position < most, 1.0, most / np.maximum(self.position, 1e-9))
        off = own[:, 2] - heading
        off = np.unwrap((off - np.median(off[:40]) + np.pi) % (2 * np.pi) - np.pi)
        # Seen at a slant, the robot's picture turns a little with the way it faces: that part goes with the heading, not with time.
        ways, when = np.column_stack([f(n * heading) for n in (1, 2) for f in (np.cos, np.sin)]), np.column_stack([(t / t[-1]) ** n for n in range(6)])
        every, use = np.column_stack([ways, when]), np.ones(len(t), bool)
        for _ in range(4):
            c = np.linalg.lstsq(every[use], off[use], rcond=None)[0]
            left = np.abs(off - every @ c)
            use = left < 3 * 1.48 * np.median(left) + 1e-9
        self.heading = off - ways @ c[:4]
        self.heading -= np.median(self.heading[t < t[0] + START_S])

    def to_map(self, px) -> np.ndarray:
        """Pixels of arena.jpg, in the run's map."""
        px = np.atleast_2d(np.asarray(px, float))
        z = ((px[:, 0] - 1j * px[:, 1]) / self.truth.scale - self.shift) * np.conj(self.turn)
        return np.column_stack([z.real, z.imag])

    def to_arena(self) -> np.ndarray:
        """(3, 3): a place (x, y, 1) of the map, to a pixel of arena.jpg."""
        a, b, s, m = self.turn.real, self.turn.imag, self.shift, self.truth.scale
        return np.array([[m * a, -m * b, m * s.real], [-m * b, -m * a, -m * s.imag], [0, 0, 1.0]])

    def to_video(self) -> np.ndarray:
        """...to a pixel of the run's video (as it plays, 1920 long)."""
        return np.linalg.inv(np.array(self.truth.info["video_to_arena"])) @ self.to_arena()

    def summary(self) -> dict:
        late = np.degrees(np.abs(self.heading))
        return dict(position_rms_cm=round(100 * float(np.sqrt(np.mean(self.position ** 2))), 1), position_95_cm=round(100 * float(np.percentile(self.position, 95)), 1),
                    heading_rms_deg=round(math.degrees(float(np.sqrt(np.mean(self.heading ** 2)))), 1), heading_end_deg=round(math.degrees(float(np.median(self.heading[-50:]))), 1),
                    heading_worst_deg=round(float(np.percentile(late, 99)), 1))


# ---- finding the robot in a video ----
def ffmpeg() -> str:
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def is_hdr(video: Path) -> bool:
    told = subprocess.run([ffmpeg(), "-hide_banner", "-i", str(video)], capture_output=True, text=True).stderr
    return "arib-std-b67" in told or "smpte2084" in told


def size(video: Path) -> tuple:
    """(width, height) as it plays, the longer side 1920."""
    told = subprocess.run([ffmpeg(), "-hide_banner", "-i", str(video)], capture_output=True, text=True).stderr
    w, h = map(int, re.search(r"Video:.*?(\d{3,4})x(\d{3,4})", told).groups())
    turned = re.search(r"rotation of (-?[\d.]+)", told)
    if turned and round(abs(float(turned.group(1)))) % 180 == 90:
        w, h = h, w
    return int(w * 1920 / max(w, h)), int(h * 1920 / max(w, h))


def frames(video: Path, hz: float, shape: tuple, start: float = 0.0, seconds: float | None = None):
    pipe = subprocess.Popen([ffmpeg(), "-v", "error", "-ss", f"{start:.3f}", "-i", str(video), *(["-t", f"{seconds:.3f}"] if seconds else []), "-an",
                             "-vf", f"fps={hz},scale={shape[0]}:{shape[1]}", "-f", "rawvideo", "-pix_fmt", "gray", "-"], stdout=subprocess.PIPE)
    n = shape[0] * shape[1]
    while len(raw := pipe.stdout.read(n)) == n:
        yield np.frombuffer(raw, np.uint8).reshape(shape[1], shape[0])
    pipe.wait()


def follow(cv2, video: Path, start: float, seconds: float, px_per_m: float = PX_PER_M):
    """(rows (t, x, y, heading, fit) in the video's pixels, the empty floor). Heading: counter-clockwise from where it faced in the first frame."""
    shape = size(video)
    floor = np.percentile(np.array(list(frames(video, 0.25, shape))), FLOOR_PCT, axis=0).astype(np.float32)
    r, big = round(HALF_PX * px_per_m / PX_PER_M), [v * (px_per_m / PX_PER_M) ** 2 for v in AREA_PX]
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    disc = (np.hypot(xx, yy) <= r - 4).astype(np.float32)
    rows, last, way, bank = [], None, None, None

    def found(gray):
        mask = cv2.morphologyEx(((floor - gray) > DARK).astype(np.uint8), cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
        _, _, stats, middles = cv2.connectedComponentsWithStats(cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8)))
        fits = [i for i in range(1, len(stats)) if big[0] < stats[i, 4] < big[1]]
        return middles[min(fits, key=lambda i: -stats[i, 4] if last is None else np.hypot(*(middles[i] - last)))] if fits else None

    for i, gray in enumerate(frames(video, HZ, shape, start, seconds)):
        at = found(gray)
        if at is None:
            rows.append((i / HZ, math.nan, math.nan, math.nan, 0.0))
            continue
        cut = lambda reach: cv2.getRectSubPix(gray.astype(np.float32), (2 * reach + 1,) * 2, (float(at[0]), float(at[1])))      # noqa: E731
        if bank is None:
            own = cut(r)
            bank = {a: cv2.warpAffine(own, cv2.getRotationMatrix2D((r, r), a, 1), (2 * r + 1,) * 2, borderMode=cv2.BORDER_REPLICATE) for a in range(0, 360, STEP_DEG)}
        last, wide, fits = np.array(at), cut(r + 8), {}

        def held(angles):
            for a in angles:
                if a not in fits:
                    _, fit, _, where = cv2.minMaxLoc(np.nan_to_num(cv2.matchTemplate(wide, bank[a], cv2.TM_CCOEFF_NORMED, mask=disc)))
                    fits[a] = fit, where
            return max(fits, key=lambda a: fits[a][0])

        best = held(range(0, 360, STEP_DEG) if way is None else [(round(way / STEP_DEG) * STEP_DEG + d) % 360 for d in range(-45, 46, STEP_DEG)])
        if fits[best][0] < 0.6:
            best = held(range(0, 360, STEP_DEG))
        before, here, after = (fits.get((best + d) % 360, (fits[best][0] - 0.02,))[0] for d in (-STEP_DEG, 0, STEP_DEG))
        bend = before - 2 * here + after
        way = (best + (STEP_DEG * 0.5 * (before - after) / bend if bend < 0 else 0.0)) % 360
        rows.append((i / HZ, at[0] + fits[best][1][0] - 8, at[1] + fits[best][1][1] - 8, way, here))
    return np.array(rows), floor


def colour(video: Path, at: float, shape: tuple) -> np.ndarray:
    tone = TONE + "," if is_hdr(video) else ""
    raw = subprocess.run([ffmpeg(), "-v", "error", "-ss", f"{at:.2f}", "-i", str(video), "-frames:v", "1", "-vf", f"{tone}scale={shape[0]}:{shape[1]},format=bgr24",
                          "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], capture_output=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(shape[1], shape[0], 3)


def laid_on_arena(cv2, picture: np.ndarray, arena: Path) -> tuple:
    """(3x3 from the picture's pixels to the arena's, how many places agree, how well in pixels)."""
    arena, sift, even = cv2.imread(str(arena)), cv2.SIFT_create(6000), cv2.createCLAHE(3, (12, 12))
    (ka, da), (kb, db) = (sift.detectAndCompute(even.apply(cv2.cvtColor(p, cv2.COLOR_BGR2GRAY)), None) for p in (picture, arena))
    pairs = [m for m, n in cv2.BFMatcher().knnMatch(da, db, k=2) if m.distance < 0.75 * n.distance]
    a, b = np.float32([ka[m.queryIdx].pt for m in pairs]), np.float32([kb[m.trainIdx].pt for m in pairs])
    h, good = cv2.findHomography(a, b, cv2.USAC_MAGSAC, 4.0)
    off = np.hypot(*(cv2.perspectiveTransform(a[None], h)[0] - b).T)[good[:, 0] > 0]
    return h, len(off), float(np.median(off))


def ends(run: str) -> tuple:
    """(the capture's records of its last mission, Start, how long it ran)."""
    from rrv2.link.capture import load
    from vine import missions
    piece = missions(list(load(next(RUNS.glob(f"{run}.jsonl*")))))[-1]
    start = piece[0]["host_time"]
    stop = next((r["host_time"] for r in piece if r.get("event") == "mission" and r.get("phase") in ("done", "stopped")), piece[-1].get("host_time", start))
    return piece, start, stop - start


def track(run: str, video: Path, start: float, seconds: float | None, pictures: list, name: str = "arena", px_per_m: float | None = None):
    try:
        import cv2
    except ImportError:
        raise SystemExit("finding the robot needs OpenCV: pip install opencv-python-headless")
    seconds = seconds or ends(run)[2]
    shape = size(video)
    arena, known = TRUTH / f"{name}.jpg", PX_PER_M if name == "arena" else next(
        (i["px_per_m"] for i in (json.loads(p.read_text(encoding="utf-8")) for p in sorted(TRUTH.glob("*.json"))) if i.get("arena") == name and i.get("px_per_m") and i["run"] != run), None)
    if not arena.exists():
        cv2.imwrite(str(arena), colour(video, start, shape), [cv2.IMWRITE_JPEG_QUALITY, 88])
        print(f"the first run of this arena: its picture is the arena's from now on ({arena})")
    rows, _ = follow(cv2, video, start, seconds, px_per_m or known or PX_PER_M)
    picture = colour(video, start + seconds / 2, shape)
    h, n, off = laid_on_arena(cv2, picture, arena)
    for which, shot in (("", picture), *((f"_{at:g}", colour(video, start + at, shape)) for at in pictures)):
        cv2.imwrite(str(TRUTH / f"{run}_arena{which}.jpg"), cv2.warpPerspective(shot, h, cv2.imread(str(arena)).shape[1::-1]), [cv2.IMWRITE_JPEG_QUALITY, 88])
    way = -np.radians(rows[:, 3])
    tip = rows[:, 1:3] + 20 * np.column_stack([np.cos(way), np.sin(way)])
    on = lambda p: (lambda q: q[:, :2] / q[:, 2:])(np.column_stack([p, np.ones(len(p))]) @ h.T)        # noqa: E731
    at = on(rows[:, 1:3])
    toward = np.degrees(np.arctan2(*((on(tip) - at) * [1, -1]).T[::-1]))
    with (TRUTH / f"{run}_track.csv").open("w", newline="", encoding="utf-8") as fh:
        out = csv.writer(fh)
        out.writerow(["t_s", "x_px", "y_px", "heading_deg", "fit"])
        out.writerows([f"{t:.1f}", *((f"{x:.1f}", f"{y:.1f}", f"{a:.1f}") if math.isfinite(x) else ("", "", "")), f"{fit:.2f}"] for t, (x, y), a, fit in zip(rows[:, 0], at, toward, rows[:, 4]))
    path = TRUTH / f"{run}.json"
    info = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    info.update(run=run, arena=name, px_per_m=known or px_per_m or PX_PER_M, video=video.name, start_in_video_s=start, video_px=list(shape), video_to_arena=np.round(h, 9).tolist())
    info.setdefault("leds_px", None)
    path.write_text(json.dumps(info, indent=1) + "\n", encoding="utf-8")
    if known is None:
        info["px_per_m"] = round(own_scale(run), 1)
        path.write_text(json.dumps(info, indent=1) + "\n", encoding="utf-8")
        print(f"a new arena: {info['px_per_m']:g} pixels a metre, by the robot's own travel")
    seen = rows[:, 4] >= GOOD_FIT
    print(f"{run}: the robot found in {100 * seen.mean():.0f}% of {len(rows)} frames; laid on the arena by {n} places, to {off:.1f} px")
    shifted = shift_of(run)
    if shifted is not None:
        print(f"  Start falls {shifted:+.2f} s from where --start put it, by how the robot turned: " + ("as good as it gets" if abs(shifted) < 0.06 else f"run it again with --start {start + shifted:.2f}"))
    print(f"  wrote {path.name}, {run}_track.csv, {run}_arena.jpg" + ("" if info["leds_px"] else ": now read the LED boards' pixels off the picture into leds_px"))


# ---- a run's pose against it ----
def own_scale(run: str) -> float:
    """Pixels of the arena's picture a metre, by how far the robot's own pose says it went."""
    t, pose, _ = replayed(run)
    truth = Overhead(run)
    inside = (truth.t >= t[0]) & (truth.t <= t[-1])
    a, b = (np.interp(truth.t[inside], t, pose[:, k]) for k in (0, 1))
    own, seen, w = a + 1j * b, (truth.xy[inside] @ [1, 1j]) * truth.scale, np.ones(inside.sum())
    for _ in range(8):
        ma, mb = np.average(own, weights=w), np.average(seen, weights=w)
        k = np.sum(w * np.conj(own - ma) * (seen - mb)) / np.sum(w * np.abs(own - ma) ** 2)
        off = np.abs(k * (own - ma) + mb - seen)
        w = np.minimum(1.0, 1.5 * np.median(off) / np.maximum(off, 1e-9))
    return float(abs(k))


def replayed(run: str) -> tuple:
    """(seconds after Start, poses (N, 3)) of a run's robot, replayed, as laid at its end; and the same with the heading the IMU
    gives by itself (its chip's, from which nothing has been taken)."""
    import replay as dust
    from rrv2.link.fleet import IMU
    from rrv2.sensing import leds
    from rrv2.sensing.mapping import MapConfig
    from rrv2.sensing.odometry import yaw_from_quat
    piece, start, _ = ends(run)
    mappers = dust.replay(piece, MapConfig(size_m=8.0, keep_hits=True), to_end=False)
    mapper = mappers[min(mappers)]
    trail = leds.Trail.of(mapper)
    chip = np.array([(r["uptime_ms"], yaw_from_quat(*r["data"]["quat"])) for r in piece if r.get("event") == "rx" and r["kind"] == IMU and r["robot_id"] == mapper.id])
    alone = trail.xyh.copy()
    alone[:, 2] = mapper.profile.imu_yaw_sign * np.interp(trail.ms, chip[:, 0], np.unwrap(chip[:, 1]))
    return mapper.clock + trail.ms / 1000 - start, trail.xyh, alone


def shift_of(run: str) -> float | None:
    """How far Start is from where the track has it: the shift that makes the robot's turning agree best."""
    from rrv2.link.fleet import IMU
    from rrv2.sensing.odometry import yaw_from_quat
    piece, start, _ = ends(run)
    got = [(r["uptime_ms"] / 1000, r["host_time"], yaw_from_quat(*r["data"]["quat"])) for r in piece if r.get("event") == "rx" and r["kind"] == IMU]
    if len(got) < 100:
        return None
    up, host, yaw = np.array(got).T
    t, yaw, truth = up + (host - up).min() - start, np.unwrap(yaw), Overhead(run)
    rate = np.diff(truth.heading)
    shifts = np.arange(-1.5, 1.51, 0.02)
    best = [min(float(np.minimum(np.abs(s * np.diff(np.interp(truth.t + d, t, yaw)) - rate), 0.1).sum()) for s in (1, -1)) for d in shifts]
    return -float(shifts[int(np.argmin(best))])


@styled
def draw(fits: dict, chips: dict, png: Path):
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(3, 1, figsize=(COLUMN_IN, 4.6), layout="constrained", sharex=True)
    colors = [c for name, c in TOL_MUTED.items() if name != "grey"]
    for (run, fit), color in zip(fits.items(), colors):
        every = slice(None, None, 10)
        axes[0].plot(fit.t[every], np.degrees(smooth(chips[run].heading))[every], color=color, linewidth=0.8, label=run)
        axes[1].plot(fit.t[every], np.degrees(smooth(fit.heading))[every], color=color, linewidth=0.8)
        axes[2].plot(fit.t[every], 100 * smooth(fit.position)[every], color=color, linewidth=0.8)
    axes[0].set_ylabel("Heading (deg)")
    axes[1].set_ylabel("Heading (deg)")
    axes[2].set_ylabel("Position (cm)")
    axes[2].set_xlabel("Time (s)")
    axes[2].set_ylim(0, None)
    low, high = min(ax.get_ylim()[0] for ax in axes[:2]), max(ax.get_ylim()[1] for ax in axes[:2])
    for ax in axes[:2]:
        ax.set_ylim(low, high)
    for ax, letter in zip(axes, "abc"):
        ax.text(0.015, 0.95, f"({letter})", transform=ax.transAxes, ha="left", va="top", fontweight="bold")
    fig.legend(loc="outside upper center", ncols=3)
    fig.savefig(png)
    plt.close(fig)


def smooth(v: np.ndarray, n: int = 31) -> np.ndarray:
    from scipy.ndimage import median_filter
    return median_filter(v, n, mode="nearest")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    what = ap.add_subparsers(dest="what", required=True)
    one = what.add_parser("track", help="find the robot in a run's video")
    one.add_argument("run")
    one.add_argument("--video", type=Path, required=True)
    one.add_argument("--start", type=float, required=True, help="where Start falls in the video, seconds")
    one.add_argument("--seconds", type=float, help="how long to follow it; default: to the stop")
    one.add_argument("--pictures", type=float, nargs="*", default=[], help="more pictures of the arena, at these seconds after Start")
    one.add_argument("--arena", default="arena", help="which place was filmed (data/truth/<name>.jpg); a new name starts a new one")
    one.add_argument("--px-per-m", type=float, help="a new arena: about how many pixels of the video a metre is")
    many = what.add_parser("score", help="hold the replayed pose against the video's")
    many.add_argument("runs", nargs="*", help="default: every run with a track")
    many.add_argument("--out", type=Path, default=FIGURES)
    a = ap.parse_args()
    if a.what == "track":
        track(a.run, a.video, a.start, a.seconds, a.pictures, a.arena, a.px_per_m)
        return
    runs = a.runs or sorted(p.name[:-len("_track.csv")] for p in TRUTH.glob("*_track.csv"))
    fits, chips, rows = {}, {}, []
    with ProcessPoolExecutor() as pool:
        poses = dict(zip(runs, pool.map(replayed, runs)))
    for run in runs:
        t, pose, alone = poses[run]
        fits[run], chips[run] = Overhead(run).fit(t, pose), Overhead(run).fit(t, alone)
        rows.append(dict(run=run, seconds=round(float(fits[run].t[-1])), **fits[run].summary(), imu_alone_end_deg=chips[run].summary()["heading_end_deg"]))
        print("  ".join(f"{k} {v}" for k, v in rows[-1].items()), flush=True)
    from vine import write_csv
    a.out.mkdir(parents=True, exist_ok=True)
    write_csv(a.out / "score.csv", rows)
    import matplotlib
    matplotlib.use("Agg")
    draw(fits, chips, a.out / "score.png")
    print(f"wrote {a.out}")


if __name__ == "__main__":
    main()
