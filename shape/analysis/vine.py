"""The vine experiment: which IR LED on the vine is which, and where each is, from one capture.

    python shape/analysis/vine.py <capture.jsonl[.gz]> [--emitter-clock] [--book words,leds=6,bit_ms=300]
                                  [--layout vine.json] [--mission N] [--window FROM TO] [--slam] [--reuse] [--out dir]

An inflated tube lies in the space with IR LEDs fixed along it, flashed by one controller, while a robot that
shares no clock with it explores, or is driven by hand, and maps. This replays the run for the robot's poses and
the map (dust/analysis/replay.py), and then:
  - reads the LEDs from the light alone (rrv2/sensing/beacons.py): every light curve held on its bearing, whose
    word it flashes, and from the curves read the emitter's clock. All it is given is the code book: from the
    mission's start record (`beacons`), else the scheme the emitter recorded (its words, not its timing), else
    --book (a scheme of rrv2/emitters/schemes.py and its settings)
  - rebuilds the schedule from that clock and the book. --emitter-clock takes the schedule from the emitter's own
    record instead, which a robot in the field does not have: for schemes that cannot be read from the light
    (one LED at a time, all flashing alike). When the capture has the emitter's record it is otherwise used
    only to check the reading: how far the clock read is from it, and whose light each curve really was
  - places every LED (rrv2/sensing/leds.py): one bearing from each place a sensor stood and saw it, its range
    from how bright it was, and all the LEDs together as a chain, neighbours the layout's distance apart
    (or about 15 cm). An LED is placed only where it was observed, or between two that were (`basis`: observed
    or derived); one that was not, or whose place is left open by what was seen, is not placed
  - does the same as the run went, with nothing but what had been seen by then (rrv2/sensing/locate.py, the code
    the live page runs), every 2 s: history.csv, when each LED was first placed and how its place moved; and
    changes.csv, what had appeared by then where the map had been free (a vine that grows), and where it came to last
  - takes the chain, from the first LED seen to the last, as the vine: flags the ToF returns from behind it and
    gives the map with those let go and the tube's strip occupied
The vine's layout (`vine` record, or --layout: the same dict in a JSON file) gives the LEDs' order and spacing,
the tube's width, and their true places if measured. For a run filmed from above (shape/analysis/overhead.py) the
places and the robot's pose are compared against the video's, which are never used to place.

Writes shape/figures/vine/<run>/ (--out moves it): leds.csv, curves.csv, map.png (the map, the path, each LED
with its 95% ellipse, the chain, the truth if known), history.csv, let_out.csv (a growing vine: how long after each LED
came out of the tip it was named, and placed), timeline.png (each sensor's brightest zone against the
schedule), corridor.png (the map before and after the vine is taken into account) and replay.npz (the poses
and the map, which --reuse reads back instead of replaying: a replay is most of the wait). Needs numpy, scipy
and matplotlib.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path
import sys
import time

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1]), str(HERE.parents[1] / "dust" / "analysis"), str(HERE)]
from overhead import Overhead  # noqa: E402
from rrv2.emitters import schemes  # noqa: E402
from rrv2.figures import PAGE_IN, TOL_MUTED, panel_label, robot_names, styled  # noqa: E402
from rrv2.link.capture import load  # noqa: E402
from rrv2.link.fleet import TOF  # noqa: E402
from rrv2.robots.profiles import profile_for  # noqa: E402
from rrv2.sensing import beacons, leds, locate  # noqa: E402
from rrv2.sensing.mapping import MapConfig  # noqa: E402
from rrv2.sensing.team import shared_changes  # noqa: E402

FIGURES = HERE.parent / "figures" / "vine"
STARTS = ("spin", "route", "manual")        # a mission's first record: exploring, a set route, or driven by hand
PLACED, CHAIN, MEASURED, BEHIND = TOL_MUTED["rose"], TOL_MUTED["green"], TOL_MUTED["indigo"], TOL_MUTED["cyan"]
SENSOR_COLORS = ("#2a78d6", "#eb6834", "#1baf7a")     # A, B, C as shape/analysis/led.py draws them
CLOSE_UP_S = 20.0
SAID_FIT = 0.6                              # a curve follows an LED's recorded on-times at least this well, or the record says nothing of it


def write_csv(path: Path, rows: list[dict]):
    columns = list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def missions(records) -> list[list[dict]]:
    """dust/analysis/replay.py's `missions`, with hand driving ("manual") a start too."""
    pieces, head = [], []
    for r in records:
        if r.get("event") == "mission" and r.get("phase") in STARTS:
            pieces.append([r])
        elif pieces:
            pieces[-1].append(r)
        else:
            head.append(r)
    return pieces or [head]


class Follower:
    """The run as it went: every frame into a locate.Locator when the run had it, and the places asked for every
    locate.UPDATE_S, on the map as it was then. `rows`: each LED's place whenever it changed (history.csv)."""

    def __init__(self, locator: locate.Locator, t0: float, t1: float):
        self.locator, self.t0, self.t1, self.due, self.rows, self.was = locator, t0, t1, t0 + locate.UPDATE_S, [], {}
        self.changes = []           # (changes.csv) what had appeared on the map at each update, while there was anything

    def __call__(self, r: dict, mappers: dict):
        if r["host_time"] > self.t1:
            return
        mapper = mappers.get(r["robot_id"])
        frame = locate.framed(mapper, r["data"]) if mapper is not None and r["kind"] == TOF else None
        if frame is not None:
            self.locator.frame(*frame)
        if r["host_time"] >= self.due:
            self.due = r["host_time"] + locate.UPDATE_S
            views = locate.views(mappers)[:1]
            places = self.locator.update(views)[0]["places"]
            for c in shared_changes(mappers, views[0]["grid"].states):
                self.changes.append(dict(t_s=round(r["host_time"] - self.t0, 1), cells=len(c["cells"]), since_s=round(c["since"] - self.t0, 1), last_s=round(c["last"] - self.t0, 1),
                                         front_x_m=round(float(c["front"][0]), 3), front_y_m=round(float(c["front"][1]), 3)))
            for led in sorted({*places, *self.was}):
                p = places.get(led)
                row = dict(t_s=round(r["host_time"] - self.t0, 1), led=led, basis=p.basis if p else "unsettled")
                if p and p.basis != "unsettled":
                    row.update(x_m=round(float(p.xy[0]), 4), y_m=round(float(p.xy[1]), 4), sigma_m=round(p.sigma, 4), stands=p.stands, frames=p.frames)
                was = self.was.get(led)
                if was is None or was["basis"] != row["basis"] or ("x_m" in row and math.hypot(row["x_m"] - was["x_m"], row["y_m"] - was["y_m"]) >= 0.003):
                    self.was[led] = row
                    self.rows.append(row)


def scene(piece, slam: bool, watch=None):
    """Replay a mission: (Grid, robot ID -> Trail, robot ID -> path (N, 2)), for the robots on the shared map."""
    import replay as dust
    from rrv2.sensing.team import shared_states
    mappers = dust.replay(piece, MapConfig(size_m=8.0, keep_hits=True), to_end=False, slam=slam, watch=watch)
    if not any(m.live.track for m in mappers.values()):
        raise SystemExit("no robot's pose in this mission")
    first = mappers[min(mappers)]
    states = shared_states(mappers)[0]
    x0, x1, y0, y1 = dust.corrected_extent(mappers, states, margin_m=0.20)
    c, o = first.live.cfg.cell_m, first.live.origin
    ix0, ix1, iy0, iy1 = (int(round((v - o) / c)) for v in (x0, x1, y0, y1))
    on_map = {rid: m for rid, m in mappers.items() if m.component == first.component and m.live.track}
    return (leds.Grid(states[iy0:iy1, ix0:ix1].copy(), x0, y0, c), {rid: leds.Trail.of(m) for rid, m in on_map.items()},
            {rid: np.array(m.live.shared_path()) for rid, m in on_map.items()})


def keep(path: Path, grid, trails, paths):
    np.savez_compressed(path, states=grid.states, at=[grid.x0, grid.y0, grid.cell], robots=json.dumps(sorted(trails)),
                        **{f"ms_{rid}": t.ms for rid, t in trails.items()}, **{f"xyh_{rid}": t.xyh for rid, t in trails.items()},
                        **{f"path_{rid}": p for rid, p in paths.items()})


def kept(path: Path):
    z = np.load(path)
    robots = json.loads(str(z["robots"]))
    return (leds.Grid(z["states"], *(float(v) for v in z["at"])), {rid: leds.Trail(z[f"ms_{rid}"], z[f"xyh_{rid}"]) for rid in robots},
            {rid: z[f"path_{rid}"] for rid in robots})


def let_out(records: list, reading, history: Path, true_at, t0: float) -> list:
    """A growing vine (the emitter's `out` records): for each LED let out during the run, when that was, when its light
    was first named and when it was first placed (seconds after Start), and how far off it was then. `true_at(t)`: the
    LEDs' true places at that moment, as far as they are known."""
    count, out = 0, {}
    for r in records:
        if r.get("event") == "emitter" and r.get("action") in ("snapshot", "out"):
            now = r.get("leds", 0) if (said := r.get("out" if r["action"] == "snapshot" else "count")) is None else said
            if r["action"] == "out":
                for led in range(count, now):
                    out.setdefault(led, r["host_time"] - t0)
            count = now
    if not out or not history.exists():
        return []
    placed = {}
    with history.open(encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if r["x_m"] and int(r["led"]) in out and float(r["t_s"]) >= out[int(r["led"])]:
                placed.setdefault(int(r["led"]), r)
    found = []
    for led, at in sorted(out.items()):
        named = [float(c["t"][-1] - t0) for c in (reading.curves if reading is not None else []) if c["read"]["led"] == led and c["t"][-1] - t0 > at]
        first = placed.get(led)
        true = true_at(float(first["t_s"])).get(led) if first else None
        found.append(dict(led=led, out_s=round(at, 1), named_s=round(min(named), 1) if named else None, placed_s=float(first["t_s"]) if first else None,
                          first_error_m=round(math.hypot(float(first["x_m"]) - true[0], float(first["y_m"]) - true[1]), 4) if true else None))
    return found


def book(records, start: dict, asked: str | None) -> tuple:
    """(the code book as beacons.Patterns, where it came from), or (None, why there is none)."""
    if asked:
        name, *settings = asked.split(",")
        given = {key: int(value) for key, value in (item.split("=") for item in settings)}
        scheme = schemes.build(name, range(given.pop("leds", 6)), **given)
        return beacons.Patterns.of_scheme(scheme), f"--book: {schemes.describe(scheme)}"
    told = start.get("beacons")
    if told and told.get("words"):
        return (beacons.Patterns.of_words({int(led): word for led, word in told["words"].items()}, told["bit_ms"] / 1000, told.get("name", "")),
                "the mission's start record")
    scheme = next((r["scheme"] for r in reversed(records) if r.get("event") == "emitter" and r.get("action") in ("scheme", "snapshot") and r.get("scheme")), None)
    if scheme:
        return beacons.Patterns.of_scheme(scheme), f"the scheme the emitter recorded ({schemes.describe(scheme)}): its words, not its timing"
    return None, "no code book: the capture has none (`beacons` in the mission's start, or an emitter's scheme); give one with --book"


# ---- figures ----
def _ellipse(ax, xy, cov, color):
    from matplotlib.patches import Ellipse
    values, vectors = np.linalg.eigh(cov)
    wide, high = 2 * math.sqrt(5.991) * np.sqrt(np.maximum(values[::-1], 0))        # 95% of a two-dimensional bell
    ax.add_patch(Ellipse(xy, wide, high, angle=math.degrees(math.atan2(vectors[1, 1], vectors[0, 1])), facecolor="none",
                         edgecolor=color, linewidth=0.7))


@styled
def draw_map(grid, paths, rows, chains, layout, png: Path):
    """The map as dust/analysis/replay.py draws it, with the LEDs placed: each place and its 95% ellipse (filled:
    observed; open: derived), the chain through neighbours, and the truth."""
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.patheffects import withStroke
    import replay as dust
    fig, ax = dust.plan_view(grid.extent, beside=1.3)
    ax.imshow(dust.picture(grid.states), origin="lower", extent=grid.extent, interpolation="nearest")
    ax.grid(False)
    for path, color, line in zip(paths.values(), dust.ROBOT_COLORS, dust.ROBOT_LINES):
        dust.draw_path(ax, path, color, line=line)
    handles = dust.state_handles() + dust.path_handles(robot_names(len(paths)))
    if layout.path is not None:
        ax.plot(*layout.path.T, color=MEASURED, linewidth=0.7, linestyle=(0, (1, 1)))
    for chain in chains:
        ax.plot(*chain.T, color=CHAIN, linewidth=0.9)
    handles.append(Line2D([], [], color=CHAIN, linewidth=0.9, label="Chain"))
    truth = np.array([[r["truth_x_m"], r["truth_y_m"]] for r in rows if r.get("truth_x_m") is not None])
    if len(truth):
        ax.plot(*truth.T, "+", color=MEASURED, markersize=4, markeredgewidth=0.7)
        handles.append(Line2D([], [], color=MEASURED, marker="+", linestyle=(0, (1, 1)) if layout.path is not None else "", linewidth=0.7,
                              markersize=4, markeredgewidth=0.7, label="Measured"))
    for r in rows:
        if r["x_m"] is None:
            continue
        xy = np.array([r["x_m"], r["y_m"]])
        _ellipse(ax, xy, np.array([[r["cov_xx"], r["cov_xy"]], [r["cov_xy"], r["cov_yy"]]]), PLACED)
        ax.plot(*xy, "o", color=PLACED, markersize=2.6, markeredgewidth=0.6, markerfacecolor=PLACED if r["basis"] == "observed" else "white")
        ax.annotate(str(r["id"]), xy, xytext=(2.5, 2.5), textcoords="offset points", fontsize=6, color=PLACED,
                    path_effects=[withStroke(linewidth=1.2, foreground="white")])
    handles += [Line2D([], [], color=PLACED, marker="o", markersize=2.6, markeredgewidth=0, linewidth=0.7, label="LED observed, 95%"),
                Line2D([], [], color=PLACED, marker="o", markersize=2.6, markeredgewidth=0.6, markerfacecolor="white", linestyle="", label="LED derived")]
    dust.beside_legend(ax, handles)
    fig.savefig(png)
    plt.close(fig)


@styled
def draw_corridor(grid, after, hits, chains, png: Path):
    """(a) the map as the robot made it, with the returns from behind the vine; (b) with those let go and the tube's strip occupied."""
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    import replay as dust
    x0, x1, y0, y1 = grid.extent
    fig, axes = plt.subplots(1, 2, figsize=(PAGE_IN, PAGE_IN / 2 * (y1 - y0) / (x1 - x0) + 0.75), layout="constrained")
    for ax, states in zip(axes, (grid.states, after)):
        ax.imshow(dust.picture(states), origin="lower", extent=grid.extent, interpolation="nearest")
        ax.grid(False)
        for chain in chains:
            ax.plot(*chain.T, color=CHAIN, linewidth=0.9, marker="o", markersize=2.2, markeredgewidth=0)
        ax.set_xlabel("x (m)")
        ax.set_aspect("equal")
        ax.set_xlim(x0, x1)
        ax.set_ylim(y0, y1)
    hits = hits[(hits[:, 0] > x0) & (hits[:, 0] < x1) & (hits[:, 1] > y0) & (hits[:, 1] < y1)]
    if len(hits):
        axes[0].plot(*hits[::max(1, len(hits) // 4000)].T, ".", color=BEHIND, markersize=1.2, markeredgewidth=0)
    axes[0].set_ylabel("y (m)")
    panel_label(axes[0], "(a)")
    panel_label(axes[1], "(b)")
    fig.legend(handles=dust.state_handles() + [Line2D([], [], color=CHAIN, marker="o", markersize=2.2, markeredgewidth=0, linewidth=0.9, label="LED chain"),
                                               Line2D([], [], color=BEHIND, marker=".", linestyle="", markersize=3, label="Return from behind the chain")],
               loc="outside lower center", ncols=6)
    fig.savefig(png)
    plt.close(fig)


@styled
def draw_timeline(sensors, timeline, rows, seen, t0: float, t1: float, lag: float, png: Path):
    """The rise of each sensor's brightest zone over its dark level, above every LED's schedule (bars: on; ticks: its
    stands). (a) the whole run, (b) the CLOSE_UP_S in which most was seen."""
    import matplotlib.pyplot as plt
    when = np.array([v.t for found in seen.values() for v in found]) - t0
    if len(when):
        counts, edges = np.histogram(when, bins=np.arange(0, max(t1 - t0, CLOSE_UP_S) + 1, 1.0))
        most = int(np.argmax(np.convolve(counts, np.ones(int(CLOSE_UP_S)), mode="valid")))
        close = (edges[most], edges[most] + CLOSE_UP_S)
    else:
        close = (0.0, min(CLOSE_UP_S, t1 - t0))
    drawn = [r for r in rows if r["channel"] in timeline.leds]
    fig, axes = plt.subplots(4, 1, figsize=(PAGE_IN, 3.0 + 0.24 * len(drawn)), layout="constrained",
                             height_ratios=[1.5, 0.22 * len(drawn) + 0.2] * 2)
    for (top, below), (a, b) in zip((axes[:2], axes[2:]), ((0.0, t1 - t0), close)):
        for s in sensors:
            inside = (s.t - t0 >= a) & (s.t - t0 <= b)
            top.plot(s.t[inside] - t0, np.maximum(s.rise[inside].max(axis=1), 1.0), color=SENSOR_COLORS[s.index % 3], linewidth=0.6,
                     label=f"Sensor {'ABC'[s.index]}" if len({x.robot for x in sensors}) == 1 else None)
        top.set_yscale("log")
        top.set_ylim(10, None)
        top.set_ylabel("Rise (kcps/SPAD)")
        top.set_xlim(a, b)
        top.tick_params(labelbottom=False)
        for row, r in enumerate(drawn):
            on = timeline.on[:, timeline.leds.index(r["channel"])]
            starts, ends = timeline.t[on] + lag - t0, np.append(timeline.t[1:], t1)[on] + lag - t0
            below.barh(np.full(len(starts), row), ends - starts, left=starts, height=0.7, color="#c9c8c2", linewidth=0)
            stood = np.array([v.t for v in seen.get(r["channel"], [])]) - t0
            below.plot(stood, np.full(len(stood), row), "|", color=PLACED, markersize=3.5, markeredgewidth=0.5)
        below.set_yticks(range(len(drawn)), [str(r["id"]) for r in drawn])
        below.set_ylim(len(drawn) - 0.4, -0.6)
        below.set_ylabel("LED")
        below.set_xlim(a, b)
        below.grid(axis="y", visible=False)
    fig.legend(*axes[0].get_legend_handles_labels(), loc="outside upper center", ncols=3)
    axes[1].tick_params(labelbottom=True)
    axes[3].set_xlabel("Time (s)")
    fig.align_ylabels(axes)
    panel_label(axes[0], "(a)")
    panel_label(axes[2], "(b)")
    fig.savefig(png)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("capture", type=Path)
    ap.add_argument("--emitter-clock", action="store_true",
                    help="take the schedule from the emitter's own record, not from the light: for schemes that cannot be read from it")
    ap.add_argument("--book", help="the code book, when the capture has none: a scheme and its settings, e.g. words,leds=6,bit_ms=300")
    ap.add_argument("--layout", type=Path, help="the vine's layout as a JSON file, when the capture has none (or to replace it)")
    ap.add_argument("--mission", type=int, help="which Start in the capture, from 1; default: the last")
    ap.add_argument("--window", type=float, nargs=2, metavar=("FROM", "TO"), help="use only the frames between these seconds after Start")
    ap.add_argument("--slam", action="store_true", help="solve the pose graph afresh (dust/analysis/replay.py --slam)")
    ap.add_argument("--reuse", action="store_true", help="read the poses and the map from the run folder's replay.npz, not a replay")
    ap.add_argument("--out", type=Path, default=FIGURES, help="folder for the run's folder (default: shape/figures/vine)")
    a = ap.parse_args()
    run = a.capture.name.split(".")[0]
    out = a.out / run
    out.mkdir(parents=True, exist_ok=True)
    began = time.perf_counter()
    records = list(load(a.capture))
    pieces = missions(records)
    piece = pieces[(a.mission or len(pieces)) - 1]
    start = piece[0] if piece and piece[0].get("event") == "mission" else {}
    times = [r["host_time"] for r in piece if r.get("event") == "rx"]
    if not times:
        raise SystemExit(f"{run}: no packets in this mission")
    t0 = start.get("host_time", times[0])
    t1 = next((r["host_time"] for r in piece if r.get("event") == "mission" and r.get("phase") in ("done", "stopped")), times[-1])
    print(f"== {run}: " + (f"mission {pieces.index(piece) + 1} of {len(pieces)} ({start['phase']})" if start else "no mission: the whole capture") + f", {t1 - t0:.0f} s")
    if start.get("experiment"):
        print(f"experiment: {start['experiment'].get('label', '')} {start['experiment'].get('note', '')}".rstrip())

    # The code book and the layout: what is known before the run.
    patterns, told = book(records, start, a.book)
    print(f"code book: {told}")
    recorded = leds.Timeline.of(records)
    recorded = recorded if len(recorded.t) and recorded.leds and recorded.on[recorded.t <= t1].any() else None
    if a.emitter_clock and recorded is None:
        raise SystemExit(f"{run}: --emitter-clock, and the capture has no emitter's record")
    if not a.emitter_clock and (patterns is None or not patterns.readable):
        raise SystemExit(f"{run}: the schedule cannot be read from the light: " + (told if patterns is None else "every LED of this book flashes alike, in turn")
                         + ("; --emitter-clock takes it from the emitter's record" if recorded else ""))
    described = json.loads(a.layout.read_text(encoding="utf-8")) if a.layout else next(
        (r["layout"] for r in reversed(records) if r.get("event") == "vine" and r.get("layout")), None)
    described = described.get("layout", described) if described else None
    layout = leds.Layout.of(described, (recorded if a.emitter_clock else patterns).leds)
    order = [d["channel"] for d in layout.leds]

    # The poses, the map, the frames; and the places as the run went.
    here = [r for r in records if t0 - 6 <= r.get("host_time", 0.0) <= t1 + 1]
    lag, stretches = leds.measure_lag(leds.read_sensors(here, {r["robot_id"]: profile_for(r["robot_id"]) for r in here if r.get("event") == "rx"}, t0, t1),
                                      recorded) if a.emitter_clock else (0.0, 0)
    if a.reuse and (out / "replay.npz").exists():
        grid, trails, paths = kept(out / "replay.npz")
        print(f"poses and map: from {out / 'replay.npz'}")
    else:
        follower = Follower(locate.Locator(None if a.emitter_clock else patterns, order, layout.spacing, layout.diameter_m,
                                           schedule=recorded if a.emitter_clock else None, lag=lag), t0, t1)
        grid, trails, paths = scene(piece, a.slam, follower)
        write_csv(out / "history.csv", follower.rows or [dict.fromkeys(("t_s", "led", "basis", "x_m", "y_m", "sigma_m", "stands", "frames"))])
        if follower.changes:
            write_csv(out / "changes.csv", follower.changes)
            print(f"something appeared on the map where it had been free, from {min(c['since_s'] for c in follower.changes):.0f} s on: {max(c['cells'] for c in follower.changes)} cells at most (changes.csv)")
        else:
            (out / "changes.csv").unlink(missing_ok=True)
            print("nothing appeared on the map where it had been free")
        first = {r["led"]: r for r in reversed(follower.rows) if r["basis"] != "unsettled"}
        print("placed as the run went (history.csv): " + (", ".join(f"LED {led} from {r['t_s']:.0f} s ({r['basis']})" for led, r in sorted(first.items())) or "none"))
        keep(out / "replay.npz", grid, trails, paths)
        print(f"poses and map: replayed in {time.perf_counter() - began:.0f} s")
    profiles = {rid: profile_for(rid) for rid in trails}
    since, until = (t0 + a.window[0], t0 + a.window[1]) if a.window else (t0, t1)
    clocks = {rid: min(r["host_time"] - r["uptime_ms"] / 1000 for r in here if r.get("event") == "rx" and r["robot_id"] == rid) for rid in trails}
    sensors = leds.posed(leds.read_sensors(here, profiles, since, until), trails)
    if not sensors:
        raise SystemExit(f"{run}: no ToF frames of a robot on the map")

    # The curves and the schedule.
    began = time.perf_counter()
    reading = beacons.read(sensors, patterns) if patterns is not None else None
    read = leds.Timeline.of_reading(reading, t0, t1) if reading is not None and patterns.readable else None
    if reading is not None:
        named = reading.named
        print(f"light curves: {len(reading.curves)}; {len(named)} given an LED's name ({sum(c['read']['how'] == 'clock' for c in named)} of them against the clock "
              f"the others gave); not named: " + (", ".join(f"{n} {why}" for why, n in sorted(
                  {w: sum(c["read"]["why"] == w for c in reading.curves) for w in {c["read"]["why"] for c in reading.curves} - {None}}.items(), key=lambda p: -p[1])) or "none"))
    if a.emitter_clock:
        timeline = recorded
        print(f"schedule: the emitter's record (--emitter-clock): {len(timeline.leds)} LEDs; the ambient shows it {1000 * lag:+.0f} ms late ({stretches} stretches)")
    elif read is not None:
        timeline = read
        print(f"schedule: read from the light: {len(timeline.leds)} LEDs, the clock from {len(reading.shifts)} curves read alone")
    else:
        raise SystemExit(f"{run}: the schedule cannot be read from the light: no curve followed a word of the book"
                         + ("; --emitter-clock takes it from the emitter's record" if recorded else ""))
    for c in (reading.curves if reading is not None else []):
        c["said"] = leds.said(recorded, c, c["hz"]) if recorded is not None else (None, 0.0)
    checked = None
    if recorded is not None and reading is not None and reading.named:
        told_apart = [c for c in reading.named if c["said"][0] is not None and c["said"][1] >= SAID_FIT]
        checked = dict(right=sum(c["read"]["led"] == c["said"][0] for c in told_apart), wrong=sum(c["read"]["led"] != c["said"][0] for c in told_apart),
                       untold=len(reading.named) - len(told_apart))
        print(f"against the emitter's record: of the curves named, {checked['right']} are the LED whose recorded on-times they follow, {checked['wrong']} another, "
              f"{checked['untold']} follow no LED's record well enough to say")
        if read is not None:
            off = read.apart(recorded, max(t0, read.known_from), t1)
            if len(off):
                checked.update(clock_ms=1000 * float(np.median(off)), clock_95_ms=1000 * float(np.percentile(np.abs(off - np.median(off)), 95)))
                print(f"  the clock read from the light: its LEDs come on {checked['clock_ms']:+.0f} ms from the record's (the record is of the command, the light "
                      f"of what the sensor saw), 95% within {checked['clock_95_ms']:.0f} ms of that")
    leds.light(sensors, timeline, lag)
    frames = sum(len(s.t) for s in sensors)
    print(f"frames: {frames} ToF frames of {len(sensors)} sensors; {sum(int((s.lit.any(axis=1) & s.usable).sum()) for s in sensors)} with a zone lit")

    # The layout, the stands, the places.
    truth = {d["channel"]: d["xy"] for d in layout.leds if d["xy"] is not None}
    true_at = lambda t: truth      # noqa: E731
    if not truth and Overhead.exists(run):
        video, rid = Overhead(run), min(trails)
        laid = video.fit(clocks[rid] + trails[rid].ms / 1000 - t0, trails[rid].xyh)
        true_at = lambda t: {k: xy.tolist() for k, xy in enumerate(laid.to_map(video.leds_at(t))) if np.isfinite(xy).all()}      # noqa: E731
        truth = true_at(math.inf)
        print("against the overhead video (never used to place): " + ", ".join(f"{k} {v}" for k, v in laid.summary().items()))
    print("layout: " + (f"'{layout.name}', {len(layout.leds)} LEDs, tube {100 * layout.diameter_m:g} cm"
                        + (f", spacing {', '.join(f'{100 * v:.1f}' for v in layout.spacing)} cm" if layout.spaced else ", spacing not given")
                        if described else f"none: the LEDs are taken to lie along the vine in their order, about {100 * leds.SPACING_M:g} cm apart, the tube {100 * layout.diameter_m:g} cm"))
    seen = leds.stands([o for s in sensors for o in leds.sightings(s, timeline)])
    places, rests = leds.place(seen, order, grid, trails, layout.spacing)
    print(f"placing: {sum(len(v) for v in seen.values())} stands; {rests['points']} places tried; rise x distance^2 = {rests['bright']:.0f} kcps/SPAD m^2 "
          + ("(set by this run's own stands)" if rests["refit"] else "(the constant: too few LEDs seen over a wide angle for the run to set its own)") + f"; {time.perf_counter() - began:.0f} s")
    for led, when in rests["moved"].items():
        print(f"  LED {led} moved about {when - t0:.0f} s after Start: placed by what was seen of it since")
    rows = []
    for d in layout.leds:
        p = places.get(d["channel"])
        row = dict(id=d["id"], channel=d["channel"], basis=p.basis if p else "not placed", x_m=None, y_m=None, sigma_m=None, cov_xx=None, cov_xy=None, cov_yy=None,
                   stands=p.stands if p else 0, frames=p.frames if p else 0, arc_deg=round(p.arc_deg) if p and p.seen else None,
                   fit=round(p.fit, 2) if p and p.seen else None, rise_kcps=round(p.rise) if p and p.seen else None,
                   schedule=timeline.source, truth_x_m=None, truth_y_m=None, error_m=None)
        if p and p.basis != "unsettled":
            row.update(x_m=round(float(p.xy[0]), 4), y_m=round(float(p.xy[1]), 4), sigma_m=round(p.sigma, 4),
                       cov_xx=round(float(p.cov[0, 0]), 7), cov_xy=round(float(p.cov[0, 1]), 7), cov_yy=round(float(p.cov[1, 1]), 7))
        if d["channel"] in truth:
            tx, ty = truth[d["channel"]]
            row.update(truth_x_m=tx, truth_y_m=ty)
            if row["x_m"] is not None:
                row.update(error_m=round(math.hypot(p.xy[0] - tx, p.xy[1] - ty), 4))
        rows.append(row)
        if p is None:
            print(f"  LED {row['id']}: not placed: never seen, and not between two that were")
            continue
        print(f"  LED {row['id']}: " + (f"{p.basis} at ({row['x_m']:+.3f}, {row['y_m']:+.3f}) m +-{100 * row['sigma_m']:.1f} cm" if row["x_m"] is not None
                                        else f"not placed: what is known leaves it anywhere within +-{100 * p.sigma:.0f} cm")
              + (f"; {p.stands} stands ({p.frames} frames) over {row['arc_deg']} deg, {row['rise_kcps']} kcps/SPAD, bearings miss by {row['fit']:.1f} sigma" if p.seen
                 else "; never seen: from the LEDs either side of it")
              + (f"; {100 * row['error_m']:.1f} cm from its measured place" if row["error_m"] is not None else ""))
    errors = [r["error_m"] for r in rows if r["error_m"] is not None]
    if errors:
        inside = sum(float((np.array([r["x_m"] - r["truth_x_m"], r["y_m"] - r["truth_y_m"]]) @ np.linalg.inv(places[r["channel"]].cov)
                            @ np.array([r["x_m"] - r["truth_x_m"], r["y_m"] - r["truth_y_m"]]))) <= 5.991 for r in rows if r["error_m"] is not None)
        print(f"against the measured places: {100 * np.median(errors):.1f} cm median, {100 * max(errors):.1f} cm at most over {len(errors)} LEDs; "
              f"{inside} of them inside their 95% ellipse")

    # The chain as the vine.
    chains, after, hits = leds.chains(places, order), None, np.zeros((0, 2))
    if chains:
        corridor = leds.Corridor(grid, chains, layout.diameter_m)
        hits = np.concatenate([leds.returns(s)[1][:, :, :2][corridor.add(grid, s)] for s in sensors])
        eyes, tube = np.array([v.eye for stood in seen.values() for v in stood]), np.zeros(grid.states.shape, bool)
        for chain in chains:
            tube |= leds.strip(grid, chain, eyes, layout.diameter_m)
        after, let_go = corridor.corrected(grid, tube)
        show = lambda states: ", ".join(f"{n} {name}" for name, n in leds.census(states).items())      # noqa: E731
        print(f"the chain as the vine ({100 * layout.diameter_m:g} cm tube, {' and '.join(str(len(c)) for c in chains)} LEDs in a row): {corridor.flagged_returns} returns "
              f"from behind it; {let_go.sum()} cells they alone held let go, {(tube & (grid.states != leds.OCC)).sum()} cells of the tube's strip made occupied")
        print(f"  map: {show(grid.states)} -> {show(after)}; under the strip: {show(grid.states[tube])} -> {show(after[tube])}")

    write_csv(out / "leds.csv", rows)
    growth = let_out(here, reading, out / "history.csv", true_at, t0)
    if growth:
        write_csv(out / "let_out.csv", growth)
        for r in growth:
            print(f"  LED {r['led']} let out at {r['out_s']:.0f} s: " + ", ".join(
                f"{name} {r[key] - r['out_s']:.0f} s later" if r[key] is not None else f"never {name}" for name, key in (("named", "named_s"), ("placed", "placed_s")))
                + (f", first {100 * r['first_error_m']:.1f} cm off" if r["first_error_m"] is not None else ""))
    if reading is not None:
        write_csv(out / "curves.csv", [dict(t_s=round(float(c["t"][0] - t0), 2), lasts_s=round(float(c["t"][-1] - c["t"][0]), 2), robot=c["robot"], sensor="ABC"[c["sensor"]],
                                            bearing_deg=round(math.degrees(float(np.median(c["az"][c["lit"]]))) % 360, 1),
                                            up_deg=round(math.degrees(float(np.median(c["el"][c["lit"]]))), 1), lit_frames=int(c["lit"].sum()),
                                            rise_kcps=round(float(np.nanmedian(c["y"][c["lit"]]))), read=c["read"]["led"], how=c["read"]["how"], why_not=c["read"]["why"],
                                            fit=round(c["read"]["fit"], 2), next=round(c["read"]["next"], 2), best=c["read"]["best"],
                                            recorded_led=c["said"][0] if c["said"][1] >= SAID_FIT else None, recorded_fit=round(c["said"][1], 2) if recorded is not None else None)
                                       for c in reading.curves])
    import matplotlib
    matplotlib.use("Agg")
    draw_map(grid, paths, rows, chains, layout, out / "map.png")
    draw_timeline(sensors, timeline, rows, seen, t0, t1, lag, out / "timeline.png")
    if chains:
        draw_corridor(grid, after, hits, chains, out / "corridor.png")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
