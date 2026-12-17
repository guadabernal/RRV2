"""Flashing schemes tried against each other with no robot: which lets a robot that shares no clock with the
emitter say which LED a light is, how soon, and how often wrongly (shape/beacons.md).

    python shape/analysis/schemes_trial.py [--only words13 blink ...] [--phases 2] [--jobs 8]

Two trials, both read by rrv2/sensing/beacons.py exactly as a run is:

paths    The runs of 2026-12-14 that had LEDs, replayed: the robot, its path and its frame times as recorded, the
         run's own ambient from the frames every LED was dark in as the background (so the robot's own ToF light
         off shiny things is in it), and on top the light each scheme would have put in each zone from the LEDs'
         true places (data/truth/<run>.json). The scheme starts START_S after Start at a random phase, on a clock
         that drifts from the robot's as the Mega's did.
course   A set course (routes/vine_pass.json) driven twice round at a steady pace, turning on the spot to each
         leg: nothing in the motion depends on the light. Background: every zone at its dark level with noise.

The light model, from the frames of the two `sequence` runs in which one LED alone was on and the robot stood
still: RISE_AT_1M / d^2 kcps/SPAD in the zone that looks at the LED, within 55 degrees of the way the LED
faces (across the vine, toward the robot's side) and a seventh of that to 90; spread over the zones beside
(PSF_DEG); a FLOOR share of it again below, where the floor shows the LED. Put back in 12_14_1739 this way, that
run's own scheme gives 3000 to 3100 lit frames and 24 to 29 curves named against the real 3805 and 32.

A 30-LED book is carried by the six LEDs there are (LEDs 2, 7, ... 27 of it), so the reader has 30 to tell apart.
Writes figures/vine/beacons_schemes.csv and .png. Needs the three runs' figures/vine/<run>/replay.npz
(analysis/vine.py). About 10 minutes on 8 processes.
"""
from __future__ import annotations

import argparse
import csv
import functools
import json
import math
from multiprocessing import Pool
from pathlib import Path
import sys
from types import SimpleNamespace

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1]), str(HERE.parents[1] / "dust" / "analysis"), str(HERE)]
from rrv2.emitters import schemes  # noqa: E402
from rrv2.link.capture import load  # noqa: E402
from rrv2.robots.profiles import profile_for  # noqa: E402
from rrv2.sensing import beacons, leds  # noqa: E402
from rrv2.sensing.pointcloud import READ_MS  # noqa: E402

SHAPE = HERE.parent
RUNS = ("12_14_1725", "12_14_1731_2", "12_14_1739")
START_S = 90.0
RISE_AT_1M, LED_UP_M, PSF_DEG, FLOOR = 100.0, 0.06, 3.5, 0.2
DRIFT = 2.6e-4              # the Mega's clock against the PC's, by the captures' syncs
SPEED_MPS, TURN_RADS = 0.06, 0.5
DARK_LEVEL, DARK_NOISE = 70.0, 8.0


# ---- the schemes ----
def gold31() -> list[str]:
    def m_sequence(taps):
        reg, out = [1, 0, 0, 0, 0], []
        for _ in range(31):
            out.append(reg[-1])
            bit = 0
            for tap in taps:
                bit ^= reg[tap - 1]
            reg = [bit] + reg[:-1]
        return np.array(out)
    u, v = m_sequence([5, 2]), m_sequence([5, 4, 3, 2])
    return ["".join(map(str, w)) for w in [u, v] + [u ^ np.roll(v, k) for k in range(31)]]


def book(kind: str, total: int) -> beacons.Patterns:
    """The scheme `kind` for `total` LEDs, as the reader is told it."""
    if kind.startswith("words"):                # words13, words9@200: cyclic words (rrv2/emitters/schemes.py)
        bits, _, ms = kind[5:].partition("@")
        bits = 13 if total > 6 and int(bits) < 13 else int(bits)
        return beacons.Patterns.of_words(dict(enumerate(schemes.words(total, bits))), int(ms or 300) / 1000)
    if kind.startswith("frames"):               # frames@500: 15-bit frames with a sync word (`codes`)
        return beacons.Patterns.of_words(dict(enumerate(schemes.frames(total))), int(kind[7:]) / 1000)
    if kind == "gold":
        return beacons.Patterns.of_words(dict(enumerate(gold31()[:total])), 0.3)
    if kind == "blink":                         # each LED its own rate, 0.4 to 2.5 Hz
        rates = np.linspace(0.4, 2.5, total)
        return beacons.Patterns({k: (1 / f, [(0.0, 0.5 / f)]) for k, f in enumerate(rates)})
    if kind == "slots":                         # all flash together 0.6 s, dark 0.3 s, then a 300 ms slot each
        period = 0.9 + 0.3 * total
        return beacons.Patterns({k: (period, [(0.0, 0.6), (0.9 + 0.3 * k, 1.2 + 0.3 * k)]) for k in range(total)}, bit_s=0.3)
    if kind == "turns":                         # `sequence` as run on 2026-12-14: 10 flashes of 1 s each, one LED at a time
        return beacons.Patterns({k: (20.0 * total, [(20.0 * k + 2 * j, 20.0 * k + 2 * j + 1) for j in range(10)]) for k in range(total)}, bit_s=1.0)
    if kind == "handover":                      # three quick flashes of all mark the start; then each in turn, 4 flashes, 2 s of dark handing over
        turn = 4 * 0.8 + 2.0
        mark = [(0.0, 0.2), (0.4, 0.6), (0.8, 1.0)]
        return beacons.Patterns({k: (2.0 + total * turn, mark + [(2.0 + k * turn + 0.8 * j, 2.4 + k * turn + 0.8 * j) for j in range(4)])
                                 for k in range(total)}, bit_s=0.4)
    if kind == "sets":                          # three neighbours at a time, each its own 15-bit word twice over, then the next three
        words, bit = schemes.words(total, 15), 0.3
        dwell = 30 * bit + 1.0
        spans = {k: [(k // 3 * dwell + i * bit, k // 3 * dwell + (i + 1) * bit) for i, ch in enumerate(words[k] * 2) if ch == "1"] for k in range(total)}
        return beacons.Patterns({k: (math.ceil(total / 3) * dwell, s) for k, s in spans.items()}, bit_s=bit, read_s=17 * bit)
    raise ValueError(kind)


VINE_ENDS = ((0.167, 0.229), (0.790, -0.169))      # LEDs 0 and 5 in the frame routes/vine_pass.json is drawn in
SCHEMES = (("turns", "One LED at a time, 10 flashes of 1 s"),
           ("handover", "One at a time after a start mark, 2 s of dark handing over"),
           ("slots", "All flash together, then a 300 ms slot each"),
           ("blink", "Each LED its own blink rate, 0.4 to 2.5 Hz"),
           ("frames@500", "15-bit frames with a sync word, 500 ms a bit"),
           ("frames@300", "15-bit frames with a sync word, 300 ms a bit"),
           ("sets", "Sets of three in turn, 15-bit words"),
           ("gold", "Gold codes, 31 bits, 300 ms a bit"),
           ("words9@200", "Cyclic words, 9 bits (13 for 30 LEDs), 200 ms a bit"),
           ("words9@300", "Cyclic words, 9 bits (13 for 30 LEDs), 300 ms a bit"),
           ("words9@500", "Cyclic words, 9 bits (13 for 30 LEDs), 500 ms a bit"),
           ("words13@300", "Cyclic words, 13 bits, 300 ms a bit"),
           ("words15@300", "Cyclic words, 15 bits, 300 ms a bit"))


# ---- the paths ----
def recorded(run: str) -> dict:
    """A run as it was: its sensors (frame times, ambient, the robot's pose at each frame), the LEDs' true places,
    and for each sensor which frames had every LED dark by the emitter's own record."""
    import vine
    records = list(load(SHAPE / "data" / "runs" / f"{run}.jsonl.gz"))
    piece = vine.missions(records)[-1]
    t0 = piece[0]["host_time"]
    t1 = next(r["host_time"] for r in piece if r.get("event") == "mission" and r.get("phase") in ("done", "stopped"))
    _, trails, _ = vine.kept(SHAPE / "figures" / "vine" / run / "replay.npz")
    sensors = leds.read_sensors([r for r in records if t0 - 6 <= r.get("host_time", 0.0) <= t1 + 1], {rid: profile_for(rid) for rid in trails}, t0, t1)
    timeline = leds.Timeline.of(records)
    for s in sensors:
        s.pose = trails[s.robot].at(s.ms)
        end = s.t - READ_MS / 1000
        s.dark = timeline.fractions(end - 2 / s.hz, end).max(axis=1, initial=0.0) == 0
    return dict(t0=t0, sensors=sensors, truth=places(run, records, trails, t0), path=next(iter(trails.values())).xyh[:, :2])


def places(run: str, records: list, trails: dict, t0: float) -> np.ndarray:
    """(LEDs, 2): where the overhead video shows the LEDs, in the run's map (overhead.py)."""
    from overhead import Overhead
    rid, video = min(trails), Overhead(run)
    clock = min(r["host_time"] - r["uptime_ms"] / 1000 for r in records if r.get("event") == "rx" and r["robot_id"] == rid and r["host_time"] >= t0)
    return video.fit(clock + trails[rid].ms / 1000 - t0, trails[rid].xyh).to_map(video.leds)


def course(seed: int) -> dict:
    """The set course driven twice round, in the frame and with the LEDs of 12_14_1739."""
    route = json.loads((SHAPE / "routes" / "vine_pass.json").read_text(encoding="utf-8"))["robots"][0]
    x, y, h = route["start"][0], route["start"][1], math.radians(route["start"][2])
    rows, t, step = [], 0.0, 1 / 30
    for px, py in route["waypoints"] * 2:
        want = math.atan2(py - y, px - x)
        turn = float(beacons.wrap(want - h))
        for k in range(int(abs(turn) / TURN_RADS / step) + 1):
            rows.append((t, x, y, h + math.copysign(min(abs(turn), k * TURN_RADS * step), turn)))
            t += step
        h, far = want, math.hypot(px - x, py - y)
        for k in range(int(far / SPEED_MPS / step) + 1):
            f = min(1.0, k * SPEED_MPS * step / far)
            rows.append((t, x + f * (px - x), y + f * (py - y), h))
            t += step
        x, y = px, py
    path, rng, t0 = np.array(rows), np.random.default_rng(seed), 1.8e9
    rid = "ccac39d9b4dc"
    sensors = []
    for index, mount in sorted(profile_for(rid).tof_mounts.items()):
        at = t0 + np.arange(0.2 + 0.03 * index, path[-1, 0], 0.1)
        pose = np.column_stack([np.interp(at - t0, path[:, 0], path[:, 1]), np.interp(at - t0, path[:, 0], path[:, 2]),
                                np.interp(at - t0, path[:, 0], np.unwrap(path[:, 3]))])
        sensors.append(SimpleNamespace(robot=rid, index=index, mount=mount, hz=10.0, t=at, pose=pose,
                                       amb=DARK_LEVEL + rng.normal(0, DARK_NOISE, (len(at), 64)), dark=np.ones(len(at), bool)))
    return dict(t0=t0, sensors=sensors, truth=on_course("12_14_1739"), path=path[:, 1:3])


@functools.lru_cache
def on_course(run: str) -> np.ndarray:
    """A run's LEDs where the set course was drawn for them: turned and moved so that the first and last lie at VINE_ENDS."""
    lie, (a, b) = recorded(run)["truth"] @ [1, 1j], np.array(VINE_ENDS) @ [1, 1j]
    way = (b - a) / (lie[-1] - lie[0])
    laid = (lie - (lie[0] + lie[-1]) / 2) * way / abs(way) + (a + b) / 2
    return np.column_stack([laid.real, laid.imag])


# ---- the light a scheme would add ----
def with_scheme(scene: dict, patterns: beacons.Patterns, ids: list, start_s: float, seed: int):
    """The scene's sensors' ambient as it would have been with `patterns` playing (the six LEDs carrying `ids`), and
    for each sensor which LED of the book is behind each zone's light in each frame (-1: none)."""
    rng = np.random.default_rng(seed)
    truth = scene["truth"]
    along = np.gradient(truth, axis=0)
    along /= np.linalg.norm(along, axis=1, keepdims=True)
    face = np.column_stack([-along[:, 1], along[:, 0]])
    face *= np.sign(((scene["path"].mean(axis=0) - truth) * face).sum(axis=1))[:, None]
    scatter, phase = np.exp(rng.normal(0, 0.3, len(truth))), rng.uniform(0, 60)
    out = []
    for s in scene["sensors"]:
        az, el = beacons.zone_angles(s.mount)
        c, sn = np.cos(s.pose[:, 2]), np.sin(s.pose[:, 2])
        eye = np.column_stack([s.pose[:, 0] + c * s.mount.x_m - sn * s.mount.y_m, s.pose[:, 1] + sn * s.mount.x_m + c * s.mount.y_m])
        dark = np.flatnonzero(s.dark)
        nearest = np.clip(np.searchsorted(dark, np.arange(len(s.t))) + rng.integers(-2, 3, len(s.t)), 0, len(dark) - 1)
        amb = s.amb[np.where(s.dark, np.arange(len(s.t)), dark[nearest])].copy()
        end = s.t - READ_MS / 1000
        e0, e1 = ((v - scene["t0"] - start_s) * (1 + DRIFT) + phase for v in (end - 1 / s.hz, end))
        playing = end - 1 / s.hz - scene["t0"] >= start_s
        best, who = np.zeros((len(s.t), 64)), np.full((len(s.t), 64), -1)
        for k, place in enumerate(truth):
            dx, dy = place[0] - eye[:, 0], place[1] - eye[:, 1]
            far = np.maximum(np.hypot(dx, dy), 0.05)
            off = np.degrees(np.arccos(np.clip(-(dx * face[k, 0] + dy * face[k, 1]) / far, -1, 1)))
            rise = RISE_AT_1M * np.interp(off, [0, 55, 70, 90, 91], [1, 1, 0.15, 0.15, 0.0]) / far ** 2 * scatter[k]
            rise = rise * patterns.share(ids[k], e0, e1) * playing
            way = beacons.wrap(np.arctan2(dy, dx) - s.pose[:, 2])
            light = np.zeros((len(s.t), 64))
            for up, share in ((LED_UP_M, 1.0), (-LED_UP_M, FLOOR)):
                rise_at = np.arctan2(up - s.mount.z_m, far)
                light += share * rise[:, None] * np.exp(-(beacons.wrap(az[None, :] - way[:, None]) ** 2 + (el[None, :] - rise_at[:, None]) ** 2)
                                                        / (2 * math.radians(PSF_DEG) ** 2))
            amb += light
            who = np.where((light > best) & (light >= 0.5 * beacons.DETECT), ids[k], who)
            best = np.maximum(best, light)
        out.append((SimpleNamespace(robot=s.robot, index=s.index, mount=s.mount, hz=s.hz, t=s.t, pose=s.pose, amb=amb), who))
    return out


def read(scene: dict, patterns: beacons.Patterns, total: int, start_s: float, seed: int) -> dict:
    """One trial: every light curve read, against the LED truly behind it."""
    ids = list(range(6)) if total == 6 else [2, 7, 12, 17, 22, 27]
    made = with_scheme(scene, patterns, ids, start_s, seed)
    reading = beacons.read([s for s, _ in made], patterns) if patterns.readable else None
    who = {s.index: w for s, w in made}
    curves = reading.curves if reading else [dict(c, sensor=s.index) for s, _ in made for c in
                                             beacons.light_curves(s.t, s.amb, s.pose[:, 2], *beacons.zone_angles(s.mount), s.hz, patterns.dark_s())]
    out = dict(seen=set(), named=set(), right=0, wrong=0, unread=0, false=0, waits=[], lit=0, lit_named=0, first={})
    for c in curves:
        behind = who[c["sensor"]][c["i"][c["lit"]], c["zone"][c["lit"]]]
        leds_behind = behind[behind >= 0]
        true = int(np.bincount(leds_behind).argmax()) if 2 * len(leds_behind) >= len(behind) and len(leds_behind) else -1
        led = c["read"]["led"] if reading else None
        if true < 0:
            out["false"] += led is not None
            continue
        out["seen"].add(true)
        out["lit"] += int(c["lit"].sum())
        if led is None:
            out["unread"] += 1
        elif led == true:
            out["right"] += 1
            out["named"].add(led)
            out["lit_named"] += int(c["lit"].sum())
            out["waits"].append(waited(patterns, c))
            out["first"].setdefault(led, float(c["t"][-1] - scene["t0"] - start_s))
        else:
            out["wrong"] += 1
    return out


def waited(patterns: beacons.Patterns, c: dict) -> float:
    """How long after a curve began it could first be named: the curve read again as it grew, four frames at a time."""
    shift = c["read"]["shift"] if c["read"]["how"] == "clock" else None
    for n in range(12, len(c["t"]), 4):
        part = {key: value[:n] for key, value in c.items() if isinstance(value, np.ndarray)}
        if beacons.decode(patterns, part, c["hz"], shift)["led"] is not None:
            return float(c["t"][n - 1] - c["t"][0])
    return float(c["t"][-1] - c["t"][0])


def one(job):
    kind, label, total, phases = job
    patterns = book(kind, total)
    paths = [read(recorded(run), patterns, total, START_S, seed) for run in RUNS for seed in range(phases)]
    rounds = [read(course(seed), patterns, total, 0.0, seed) for seed in range(phases + 1)]
    lit = float(np.mean([p[2][-1] / p[0] for p in patterns.leds.values()]))
    total_of = lambda rows, key: sum(r[key] for r in rows)
    waits = [w for r in paths for w in r["waits"]]
    return dict(scheme=label, kind=kind, leds=total, lit_share=round(lit, 2),
                paths_leds_named=sum(len(r["named"]) for r in paths), paths_leds_seen=sum(len(r["seen"]) for r in paths), paths_trials=6 * len(paths),
                paths_right=total_of(paths, "right"), paths_wrong=total_of(paths, "wrong"), paths_unread=total_of(paths, "unread"),
                paths_not_led_named=total_of(paths, "false"), paths_wait_s=round(float(np.median(waits)), 1) if waits else None,
                paths_lit_named=total_of(paths, "lit_named"), paths_lit=total_of(paths, "lit"),
                course_leds_named=round(float(np.mean([len(r["named"]) for r in rounds])), 1), course_right=total_of(rounds, "right"),
                course_wrong=total_of(rounds, "wrong"), course_unread=total_of(rounds, "unread"))


def draw(rows: list, png: Path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from rrv2.figures import IEEE, PAGE_IN, TOL_MUTED
    with matplotlib.rc_context(IEEE):
        labels = [label for _, label in SCHEMES if any(r["scheme"] == label for r in rows)]
        fig, axes = plt.subplots(1, 2, figsize=(PAGE_IN, 0.24 * len(labels) + 0.9), sharey=True)
        at = np.arange(len(labels))[::-1]
        for ax, key, of, name in ((axes[0], "paths_leds_named", "paths_trials", "Named, recorded paths (%)"),
                                  (axes[1], "course_leds_named", None, "Named, set course (of 6)")):
            for total, color, shift in ((6, TOL_MUTED["indigo"], 0.2), (30, TOL_MUTED["sand"], -0.2)):
                values = []
                for label in labels:
                    r = next((r for r in rows if r["scheme"] == label and r["leds"] == total), None)
                    values.append(0.0 if r is None else 100 * r[key] / r[of] if of else r[key])
                ax.barh(at + shift, values, height=0.38, color=color, label=f"Book of {total} LEDs")
            ax.set_xlabel(name)
            ax.grid(axis="y", visible=False)
        axes[0].set_yticks(at, labels)
        fig.tight_layout(rect=(0, 0, 1, 0.94))
        handles, names = axes[0].get_legend_handles_labels()
        fig.legend(handles, names, loc="upper right", ncol=2, frameon=False)
        for ax, tag in zip(axes, "ab"):
            ax.annotate(f"({tag})", (0, 1), xycoords="axes fraction", xytext=(0, 3), textcoords="offset points", ha="left", va="bottom",
                        fontsize=9, fontweight="bold")
        fig.savefig(png)
        plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", nargs="*", help="scheme kinds: " + ", ".join(kind for kind, _ in SCHEMES))
    ap.add_argument("--phases", type=int, default=2, help="random phases a path (and one more a course)")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--draw", action="store_true", help="only draw the figure again from the table already written")
    a = ap.parse_args()
    out = SHAPE / "figures" / "vine"
    if a.draw:
        with (out / "beacons_schemes.csv").open(encoding="utf-8") as fh:
            rows = [{k: (float(v) if k.startswith(("paths_", "course_", "lit")) and v else v) if k != "leds" else int(v) for k, v in row.items()} for row in csv.DictReader(fh)]
        draw(rows, out / "beacons_schemes.png")
        print("wrote", out / "beacons_schemes.png")
        return
    jobs = [(kind, label, total, a.phases) for kind, label in SCHEMES if not a.only or kind in a.only for total in (6, 30)]
    with Pool(min(a.jobs, len(jobs))) as pool:
        rows = []
        for row in pool.imap_unordered(one, jobs):
            rows.append(row)
            print(f"{row['scheme'][:58]:58s} {row['leds']:2d} LEDs: paths {row['paths_leds_named']}/{row['paths_trials']} named, curves {row['paths_right']} right "
                  f"{row['paths_wrong']} wrong {row['paths_unread']} unread, {row['paths_not_led_named']} not LEDs named; course {row['course_leds_named']} of 6, "
                  f"{row['course_right']} right {row['course_wrong']} wrong", flush=True)
    order = {label: i for i, (_, label) in enumerate(SCHEMES)}
    rows.sort(key=lambda r: (order[r["scheme"]], r["leds"]))
    with (out / "beacons_schemes.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    if not a.only:
        draw(rows, out / "beacons_schemes.png")
    print("wrote", out / "beacons_schemes.csv")


if __name__ == "__main__":
    main()
