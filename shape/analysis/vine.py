"""The vine experiment: which IR LED on the vine is which, and where each is, from one capture.

    python shape/analysis/vine.py <capture.jsonl[.gz]> [--layout vine.json] [--mission N] [--slam] [--out dir]
                                  [--reuse] [--rise kcps] [--window FROM TO] [--assume-burst-codes T0[,T1...]]

An inflated tube lies in the space with IR LEDs fixed along it, flashed by an Arduino on a schedule the PC
logs into the capture, while a robot explores, or is driven by hand, and maps. This replays the run for the
robot's poses and the map (dust/analysis/replay.py), and then, with rrv2/sensing/leds.py:
  - times every ToF frame by the PC's clock and measures the one lag left between the ambient and the schedule
  - places each LED by schedule-matched back-projection on the map: its ID is its schedule's, its place where
    the frames that show it lit while it is on cross, on or beside an obstacle; with how many frames and
    viewpoints that rests on, and the LEDs never seen. A place's light goes to one LED: the one whose schedule
    matches what was seen there best (leds.csv `match`, `next_match`, `margin`) and that the frames which tell
    it from every other LED are for (`lead`); an LED whose evidence is best at another LED's light is not seen. LEDs blinking in unison give one map with several
    peaks, named by their order along the vine
  - fits one smooth chain through them, by the layout's spacing: the vine, and a place for the LEDs not seen
  - for codes, reads each code blind (no schedule timing) and says whether it agrees
  - goes through the pulses freezing for IR would have seen: in step with an LED coming on, or not (the
    robot's own ToF light off something close), and the false-pulse rate with and without asking for that
The vine's layout (`vine` record, or --layout: the same dict in a JSON file) gives the LEDs' order, spacing
and side, and their true places if measured, against which the errors are given. Without one the LEDs are
the emitter's channels and nothing is known of their order. A capture from before the emitter was logged can
be given shape/transmitter/burst_codes' schedule with --assume-burst-codes (when its bursts began, seconds
after Start, as shape/data/notes.md has them from the red LED).

Writes shape/figures/vine/<run>/ (--out moves it): leds.csv, pulses.csv, map.png (the map, the path, each
LED's estimate with its 95% ellipse, the chain, the truth if known), scores.png (each LED's evidence over the
map), timeline.png (each sensor's brightest zone against every LED's schedule, whole run and a close-up) and
replay.npz (the poses and the map, which --reuse reads back instead of replaying: a replay is most of the
wait). Needs numpy, scipy and matplotlib.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys
import time

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1]), str(HERE.parents[1] / "dust" / "analysis"), str(HERE)]
from rrv2.figures import PAGE_IN, TOL_MUTED, panel_label, robot_names, styled  # noqa: E402
from rrv2.link.capture import load  # noqa: E402
from rrv2.robots.profiles import profile_for  # noqa: E402
from rrv2.sensing import leds  # noqa: E402
from rrv2.sensing.ir import MIN_RISE  # noqa: E402
from rrv2.sensing.mapping import FREE, OCC, SUSPECT, MapConfig  # noqa: E402
from stand import write_csv  # noqa: E402

FIGURES = HERE.parent / "figures" / "vine"
STARTS = ("spin", "route", "manual")        # a mission's first record: exploring, a set route, or driven by hand
BURST_S = 90.0                              # shape/transmitter/burst_codes: a burst every 90 of the Uno's seconds
ESTIMATE, CHAIN, TRUTH = TOL_MUTED["rose"], TOL_MUTED["green"], TOL_MUTED["indigo"]
SENSOR_COLORS = ("#2a78d6", "#eb6834", "#1baf7a")     # A, B, C as shape/analysis/led.py draws them
CLOSE_UP_S = 20.0
SHOWN = 12                                  # pulses not in step, and codes read, that the report lists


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


def scene(piece, slam: bool):
    """Replay a mission: (Grid, robot ID -> Trail, robot ID -> path (N, 2)), for the robots on the shared map."""
    import replay as dust
    from rrv2.sensing.team import shared_states
    mappers = dust.replay(piece, MapConfig(size_m=8.0, keep_hits=True), to_end=False, slam=slam)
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


def name_them(estimates, timeline, layout):
    """Which estimate is which LED: channel -> (Estimate, how its ID is known). An LED alone on its schedule
    is its schedule's; LEDs in unison are named by their order along the vine."""
    named, notes = {}, []
    index = {d["channel"]: i for i, d in enumerate(layout.leds)}
    for group in timeline.unison():
        found = [e for e in estimates if e.leds == group]
        if len(group) == 1:
            if found:
                named[group[0]] = (found[0], "schedule")
            continue
        if not found:
            continue
        inside = sorted((index[k] for k in group if k in index))
        if len(inside) < len(found) or layout.name == "none":       # nothing says which LED lies where along the vine
            along = leds.order_along(np.array([e.xy for e in found]))
            for k, i in zip(group, along):
                named[k] = (found[i], "NOTHING: in unison and not in a layout, numbered along the line they lie on")
            notes.append(f"channels {group} blink in unison and no layout says where each lies along the vine: {len(found)} peaks, "
                         "which is which CANNOT BE SAID (numbered along the line they lie on)")
            continue
        part = leds.Layout([layout.leds[i] for i in inside], layout.name, layout.material, layout.diameter_m)
        which, tied, note = leds.assign_in_order(np.array([e.xy for e in found]), part)
        for e, i in zip(found, which):
            named[part.leds[i]["channel"]] = (e, "order along the vine" + (", not the only one that fits" if tied else ""))
        notes.append(f"channels {group} blink in unison: {len(found)} peaks named {note}")
    return named, notes


# ---- figures ----
def _ellipse(ax, xy, cov, color):
    from matplotlib.patches import Ellipse
    values, vectors = np.linalg.eigh(cov)
    wide, high = 2 * math.sqrt(5.991) * np.sqrt(np.maximum(values[::-1], 0))        # 95% of a two-dimensional bell
    ax.add_patch(Ellipse(xy, wide, high, angle=math.degrees(math.atan2(vectors[1, 1], vectors[0, 1])), facecolor="none",
                         edgecolor=color, linewidth=0.7))


def _smooth(points: np.ndarray) -> np.ndarray:
    """A smooth line through the chain's points, for drawing."""
    from scipy.interpolate import make_interp_spline
    if len(points) < 3:
        return points
    along = np.concatenate([[0.0], np.cumsum(np.maximum(np.hypot(*np.diff(points, axis=0).T), 1e-6))])
    return make_interp_spline(along, points, k=min(3, len(points) - 1))(np.linspace(0, along[-1], 20 * len(points)))


@styled
def draw_map(grid, paths, rows, chain, layout, png: Path):
    """The map as dust/analysis/replay.py draws it, with the LEDs: estimates and their 95% ellipses, the chain, the truth."""
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.patheffects import withStroke
    import replay as dust
    fig, ax = dust.plan_view(grid.extent, beside=1.12)
    ax.imshow(dust.picture(grid.states), origin="lower", extent=grid.extent, interpolation="nearest")
    ax.grid(False)
    for path, color, line in zip(paths.values(), dust.ROBOT_COLORS, dust.ROBOT_LINES):
        dust.draw_path(ax, path, color, line=line)
    handles = dust.state_handles() + dust.path_handles(robot_names(len(paths)))
    if layout.path is not None:
        ax.plot(*layout.path.T, color=TRUTH, linewidth=0.7, linestyle=(0, (1, 1)))
    if chain is not None:
        ax.plot(*_smooth(chain["centre"]).T, color=CHAIN, linewidth=0.9)
        ax.plot(*chain["leds"].T, "s", color=CHAIN, markersize=2.2, markeredgewidth=0)
        handles.append(Line2D([], [], color=CHAIN, marker="s", markersize=2.2, markeredgewidth=0, label="Chain fit"))
    truth = np.array([[r["truth_x_m"], r["truth_y_m"]] for r in rows if r.get("truth_x_m") is not None])
    if len(truth):
        ax.plot(*truth.T, "+", color=TRUTH, markersize=4, markeredgewidth=0.7)
        handles.append(Line2D([], [], color=TRUTH, marker="+", linestyle=(0, (1, 1)) if layout.path is not None else "", linewidth=0.7,
                              markersize=4, markeredgewidth=0.7, label="Measured"))
    for r in rows:
        if r["x_m"] is not None:
            xy = np.array([r["x_m"], r["y_m"]])
            _ellipse(ax, xy, np.array([[r["cov_xx"], r["cov_xy"]], [r["cov_xy"], r["cov_yy"]]]), ESTIMATE)
            ax.plot(*xy, "o", color=ESTIMATE, markersize=2.4, markeredgewidth=0)
        at = xy if r["x_m"] is not None else (np.array([r["chain_x_m"], r["chain_y_m"]]) if r.get("chain_x_m") is not None else None)
        if at is not None:
            ax.annotate(str(r["id"]), at, xytext=(2.5, 2.5), textcoords="offset points", fontsize=6,
                        color=ESTIMATE if r["x_m"] is not None else CHAIN, path_effects=[withStroke(linewidth=1.2, foreground="white")])
    handles.append(Line2D([], [], color=ESTIMATE, marker="o", markersize=2.4, markeredgewidth=0, linewidth=0.7, label="LED, 95%"))
    dust.beside_legend(ax, handles)
    fig.savefig(png)
    plt.close(fig)


@styled
def draw_scores(grid, maps, rows, png: Path):
    """Each LED's evidence over the map (LEDs in unison share a panel), as a share of its best cell."""
    import matplotlib.pyplot as plt
    by_channel = {r["channel"]: r for r in rows}
    across = min(3, len(maps))
    down = math.ceil(len(maps) / across)
    x0, x1, y0, y1 = grid.extent
    wide = (PAGE_IN - 0.9) / across
    fig, axes = plt.subplots(down, across, figsize=(PAGE_IN, 0.45 + down * wide * (y1 - y0) / (x1 - x0)), squeeze=False,
                             sharex=True, sharey=True, layout="constrained")
    solid = np.ma.masked_where(~np.isin(grid.states, (OCC, SUSPECT)), np.ones(grid.states.shape))
    image = None
    for ax, (group, score, _) in zip(axes.flat, maps):
        ax.imshow(np.where(grid.states == FREE, 1.0, 0.93), origin="lower", extent=grid.extent, cmap="gray", vmin=0, vmax=1, interpolation="nearest")
        best = score.max()
        image = ax.imshow(np.ma.masked_less_equal(score / best if best > 0 else score * 0, 0.02), origin="lower", extent=grid.extent,
                          cmap="magma_r", vmin=0, vmax=1, interpolation="nearest")
        ax.imshow(solid, origin="lower", extent=grid.extent, cmap="gray", vmin=0, vmax=2.2, alpha=0.55, interpolation="nearest")
        named = [by_channel[k] for k in group if k in by_channel]
        for r in named:
            if r["x_m"] is not None:
                ax.plot(r["x_m"], r["y_m"], "o", markersize=4, markerfacecolor="none", markeredgecolor=TOL_MUTED["teal"], markeredgewidth=0.7)
        ids = [str(r["id"]) for r in named] or [str(k) for k in group]
        ax.annotate("LED " + (ids[0] if len(ids) == 1 else f"{ids[0]} to {ids[-1]}"), (0, 1), xycoords="axes fraction", xytext=(3, -3),
                    textcoords="offset points", ha="left", va="top", fontsize=7)
        ax.set_aspect("equal")
        ax.grid(False)
    for ax in axes.flat[len(maps):]:
        ax.set_visible(False)
    for ax in axes[-1]:
        ax.set_xlabel("x (m)")
    for ax in axes[:, 0]:
        ax.set_ylabel("y (m)")
    if image is not None:
        fig.colorbar(image, ax=axes, shrink=0.8, pad=0.02, label="Evidence (share of the best cell)")
    fig.savefig(png)
    plt.close(fig)


@styled
def draw_timeline(sensors, timeline, rows, t0: float, t1: float, lag: float, png: Path):
    """The rise of each sensor's brightest zone over its dark level, above every LED's schedule (bars: on, moved
    by the lag to where the ambient shows it; ticks: frames that showed it lit at its place). (a) the whole run, (b) the CLOSE_UP_S in which most was seen."""
    import matplotlib.pyplot as plt
    seen = np.concatenate([r["_seen_t"] for r in rows if r.get("_seen_t") is not None] or [np.zeros(0)]) - t0
    if len(seen):
        counts, edges = np.histogram(seen, bins=np.arange(0, max(t1 - t0, CLOSE_UP_S) + 1, 1.0))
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
            j = timeline.leds.index(r["channel"])
            on = timeline.on[:, j]
            starts, ends = timeline.t[on] + lag - t0, np.append(timeline.t[1:], t1)[on] + lag - t0
            below.barh(np.full(len(starts), row), ends - starts, left=starts, height=0.7, color="#c9c8c2", linewidth=0)
            if r.get("_seen_t") is not None:
                below.plot(r["_seen_t"] - t0, np.full(len(r["_seen_t"]), row), "|", color=ESTIMATE, markersize=3.5, markeredgewidth=0.5)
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
    ap.add_argument("--layout", type=Path, help="the vine's layout as a JSON file, when the capture has none (or to replace it)")
    ap.add_argument("--mission", type=int, help="which Start in the capture, from 1; default: the last")
    ap.add_argument("--slam", action="store_true", help="solve the pose graph afresh (dust/analysis/replay.py --slam)")
    ap.add_argument("--out", type=Path, default=FIGURES, help="folder for the run's folder (default: shape/figures/vine)")
    ap.add_argument("--reuse", action="store_true", help="read the poses and the map from the run folder's replay.npz, not a replay")
    ap.add_argument("--rise", type=float, default=leds.LIT_RISE, help=f"kcps/SPAD over its dark level that makes a zone lit (default {leds.LIT_RISE:g})")
    ap.add_argument("--window", type=float, nargs=2, metavar=("FROM", "TO"), help="use only the frames between these seconds after Start")
    ap.add_argument("--assume-burst-codes", metavar="T0[,T1...]",
                    help="no emitter records: take shape/transmitter/burst_codes' schedule, its bursts beginning these seconds after "
                         "Start (one value: that and every 90 Uno seconds after)")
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
    code = next((r["code"] for r in records if r.get("event") == "host"), "unknown")
    print(f"== {run}: " + (f"mission {pieces.index(piece) + 1} of {len(pieces)} ({start['phase']})" if start else "no mission: the whole capture")
          + f", {t1 - t0:.0f} s, recorded by code {code}")
    if start.get("experiment"):
        print(f"experiment: {start['experiment'].get('label', '')} {start['experiment'].get('note', '')}".rstrip())

    # The schedule and the layout.
    if a.assume_burst_codes:
        given = [float(v) for v in a.assume_burst_codes.split(",")]
        bursts = given if len(given) > 1 else list(np.arange(given[0], t1 - t0, BURST_S * 1.0013))
        timeline = leds.Timeline.burst_codes(t0, bursts)
        print(f"emitter: ASSUMED, not recorded: burst_codes, {len(bursts)} bursts beginning " + ", ".join(f"{b:.1f}" for b in bursts) + " s after Start")
    else:
        timeline = leds.Timeline.of(records)
    if not len(timeline.t) or not timeline.leds:
        raise SystemExit(f"{run}: no emitter records in this capture (for the runs of 2026-11-23: --assume-burst-codes)")
    scheme = timeline.scheme_at(t1)
    changes = int(((timeline.t >= t0) & (timeline.t <= t1)).sum())
    print(f"schedule: {len(timeline.leds)} LEDs (channels {', '.join(map(str, timeline.leds))}), {changes} changes in the run"
          + (f"; scheme '{scheme['name']}'" + (f", a cycle of {scheme['cycle_ms'] / 1000:g} s" if scheme.get("cycle_ms") else "") if scheme else "; no scheme recorded")
          + (f"; {len(timeline.schemes)} schemes in the capture" if len(timeline.schemes) > 1 else ""))
    for at, action, extra in timeline.notes:
        if action not in ("assumed", "sync"):
            print(f"  {at - t0:8.1f} s  emitter {action}" + "".join(f", {k} {v}" for k, v in extra.items() if v is not None and k != "offset_s"))
    syncs = [extra["offset_s"] for _, action, extra in timeline.notes if action == "sync" and extra.get("offset_s") is not None]
    if syncs:
        print(f"  emitter clock: {len(syncs)} syncs, its offset from the PC's within {1000 * (max(syncs) - min(syncs)):.1f} ms over the capture")
    told = [f"{key} {start[key]}" for key in ("ir_mode", "ir_gate", "ir_min_rise", "keep_moving", "ir_track_settings") if key in start]
    if told:
        print("start: " + ", ".join(told))
    tracks = [r for r in piece if r.get("event") == "mission" and "ir_track" in r]
    if tracks:
        print(f"IR tracking: {sum(r.get('action') == 'start' for r in tracks)} started, {sum(r.get('action') == 'centred' for r in tracks)} centred, "
              f"{sum(r.get('action') == 'end' for r in tracks)} ended; starts at " + ", ".join(f"{r['host_time'] - t0:.0f}" for r in tracks if r.get("action") == "start") + " s")
    patrols = sum(r.get("event") == "mission" and "patrol" in r for r in piece)
    if patrols:
        print(f"patrol: {patrols} places sent to")
    described = json.loads(a.layout.read_text(encoding="utf-8")) if a.layout else next(
        (r["layout"] for r in reversed(records) if r.get("event") == "vine" and r.get("layout")), None)
    described = described.get("layout", described) if described else None
    layout = leds.Layout.of(described, timeline.leds)
    if described:
        print(f"layout: '{layout.name}', {layout.material}, {100 * layout.diameter_m:g} cm across, {len(layout.leds)} LEDs"
              + (f" over {layout.leds[-1]['s_m'] - layout.leds[0]['s_m']:.2f} m" if layout.spaced else ", spacing not given")
              + ("; true places given" if any(d["xy"] is not None for d in layout.leds) else ""))
    else:
        print("layout: none: the LEDs are the emitter's channels, and nothing is known of their order or spacing")

    # The poses and the map.
    if a.reuse and (out / "replay.npz").exists():
        grid, trails, paths = kept(out / "replay.npz")
        print(f"poses and map: from {out / 'replay.npz'}")
    else:
        grid, trails, paths = scene(piece, a.slam)
        keep(out / "replay.npz", grid, trails, paths)
        print(f"poses and map: replayed in {time.perf_counter() - began:.0f} s")
    profiles = {rid: profile_for(rid) for rid in trails}
    counts = np.bincount(grid.states.reshape(-1), minlength=4)
    print(f"map: {counts[OCC]} cells occupied, {counts[SUSPECT]} suspect, {counts[FREE]} free, {100 * grid.cell:g} cm cells")

    # The frames, their timing, what is lit.
    since, until = (t0 + a.window[0], t0 + a.window[1]) if a.window else (t0, t1)
    near = [r for r in records if t0 - 6 <= r.get("host_time", 0.0) <= t1 + 1]
    sensors = leds.read_sensors(near, profiles, since, until)
    if not sensors:
        raise SystemExit(f"{run}: no ToF frames of a robot on the map")
    lag, stretches = leds.measure_lag(sensors, timeline, a.rise)
    leds.light(sensors, timeline, lag, a.rise)
    frames = sum(len(s.t) for s in sensors)
    print(f"frames: {frames} ToF frames of {len(sensors)} sensors; {sum(int(s.usable.sum()) for s in sensors)} usable, "
          f"{sum(int((s.lit.any(axis=1) & s.usable).sum()) for s in sensors)} with a zone lit ({a.rise:g} kcps/SPAD or more over its dark level); "
          f"dark level from all-dark frames for {100 * sum(int(s.scheduled.sum()) for s in sensors) / frames:.0f}%")
    print(f"timing: each robot's clock matched to the PC's by its quickest packet; ambient {1000 * lag:+.0f} ms after the schedule "
          + (f"(the middle of {stretches} stretches of {leds.LAG_WINDOW_S:g} s in which a zone follows an LED's on-times)" if stretches
             else "(NOT MEASURED: no zone follows the schedule; taken as nought)"))

    # Where each LED is.
    began = time.perf_counter()
    through = layout.diameter_m + grid.cell if layout.material == "clear" else leds.THROUGH_M
    apart = leds.APART_M
    if layout.spaced:           # LEDs in unison: two peaks are no nearer than most of the least distance between neighbours
        s_m, side = np.array([d["s_m"] for d in layout.leds]), layout.offsets()
        apart = max(apart, 0.6 * float(np.hypot(np.diff(s_m), np.diff(side)).min()))
    estimates, maps, refused = leds.locate(sensors, trails, grid, timeline, through, apart)
    named, notes = name_them(estimates, timeline, layout)
    print(f"back-projection: {time.perf_counter() - began:.1f} s")
    for note in notes:
        print("  " + note)
    order = layout
    if not described and len(named) > 1:        # no layout: a chain through the estimates in the order they lie in
        channels = sorted(named)
        along = leds.order_along(np.array([named[k][0].xy for k in channels]))
        order = leds.Layout([dict(id=channels[i], channel=channels[i], s_m=None, side=None, height_m=None, xy=None) for i in along], name="none")
    index = {d["channel"]: i for i, d in enumerate(order.leds)}
    chain = leds.fit_chain({index[k]: (e.xy, e.cov) for k, (e, _) in named.items() if k in index}, order, grid)

    seen = leds.detect(near, start.get("ir_min_rise") or MIN_RISE, t0, t1)
    blind = leds.blind_check(seen, timeline, lag, t0)
    places = {d["channel"]: chain["leds"][index[d["channel"]]] for d in order.leds} if chain is not None else {}
    places.update({k: e.xy for k, (e, _) in named.items()})
    pulses = leds.pulse_table(seen, near, timeline, lag, t1, profiles, trails, places)

    # The table.
    on_share = timeline.fractions([max(t0, timeline.known_from)], [t1])[0]
    ids = {d["channel"]: d["id"] for d in layout.leds}
    rows = []
    for d in layout.leds + [dict(id=f"ch{k}", channel=k, s_m=None, side=None, height_m=None, xy=None)
                            for k in timeline.leds if k not in {d["channel"] for d in layout.leds}]:
        k = d["channel"]
        e, how = named.get(k, (None, None))
        reads = [b for b in blind if b["schedule"] == k]
        tried = max((r for r in refused if k in r.leds), key=lambda r: r.score, default=None) if e is None else None
        judged = e or tried         # the peak this LED's schedule was held against: its own, or the best of those refused
        row = dict(id=d["id"], channel=k, side=d["side"], s_m=d["s_m"],
                   on_share=round(float(on_share[timeline.leds.index(k)]), 3) if k in timeline.leds else 0.0, seen=e is not None, id_from=how,
                   x_m=round(float(e.xy[0]), 4) if e else None, y_m=round(float(e.xy[1]), 4) if e else None,
                   sigma_m=round(e.sigma, 4) if e else None, cov_xx=round(float(e.cov[0, 0]), 7) if e else None,
                   cov_xy=round(float(e.cov[0, 1]), 7) if e else None, cov_yy=round(float(e.cov[1, 1]), 7) if e else None,
                   frames=e.frames if e else 0, viewpoints=e.viewpoints if e else 0, arc_deg=round(e.spread_deg) if e else None,
                   on_obstacle=e.on_obstacle if e else None, height_m=round(e.height_m, 3) if e else None,
                   rise_kcps=round(e.rise) if e else None,
                   match=round(judged.match, 3) if judged else None, next_match=round(judged.rival_match, 3) if judged else None,
                   next_led=ids.get(judged.rival, judged.rival) if judged else None,
                   margin=round(judged.match - judged.rival_match, 3) if judged else None,
                   lead=round(judged.lead, 3) if judged else None, lead_over=ids.get(judged.closest, judged.closest) if judged else None,
                   refused_x_m=round(float(tried.xy[0]), 4) if tried else None, refused_y_m=round(float(tried.xy[1]), 4) if tried else None,
                   chain_x_m=None, chain_y_m=None, chain_sigma_m=None,
                   truth_x_m=d["xy"][0] if d["xy"] else None, truth_y_m=d["xy"][1] if d["xy"] else None, error_m=None, chain_error_m=None,
                   blind_codes=f"{sum(b['blind'] == k for b in reads)}/{len(reads)}" if reads else "",
                   blind_other_led=sum(b["blind"] not in (k, None) for b in reads) if reads else None, _seen_t=e.seen_t if e else None)
        if chain is not None and k in index:
            row.update(chain_x_m=round(float(chain["leds"][index[k], 0]), 4), chain_y_m=round(float(chain["leds"][index[k], 1]), 4),
                       chain_sigma_m=round(float(chain["sigma"][index[k]]), 4))
        if d["xy"]:
            row["error_m"] = round(math.hypot(e.xy[0] - d["xy"][0], e.xy[1] - d["xy"][1]), 4) if e else None
            row["chain_error_m"] = (round(math.hypot(row["chain_x_m"] - d["xy"][0], row["chain_y_m"] - d["xy"][1]), 4)
                                    if row["chain_x_m"] is not None else None)
        rows.append(row)

    print("LEDs, from the schedule and the map alone:")
    for r in rows:
        if r["seen"]:
            print(f"  LED {r['id']} (channel {r['channel']}): ({r['x_m']:+.3f}, {r['y_m']:+.3f}) m +-{100 * r['sigma_m']:.1f} cm, "
                  f"{'on an obstacle' if r['on_obstacle'] else 'in open space'}; {r['frames']} frames from {r['viewpoints']} places over "
                  f"{r['arc_deg']} deg; {r['rise_kcps']} kcps/SPAD, {100 * r['height_m']:.0f} cm up by its zones"
                  + f"; its schedule matches the light there {r['match']:.2f}"
                  + (f", the next LED's ({r['next_led']}) {r['next_match']:.2f}" if r["next_led"] is not None else "")
                  + (f", and {100 * r['lead']:.0f}% of the frames that tell it from LED {r['lead_over']} are for it" if r["lead_over"] is not None else "")
                  + (f"; {100 * r['error_m']:.1f} cm from its measured place" if r["error_m"] is not None else "")
                  + ("" if r["id_from"] == "schedule" else f"; ID by {r['id_from']}"))
        else:
            print(f"  LED {r['id']} (channel {r['channel']}): NOT SEEN" + (" (never on)" if not r["on_share"] else f" (on {100 * r['on_share']:.0f}% of the run)")
                  + (f"; its evidence is best at ({r['refused_x_m']:+.3f}, {r['refused_y_m']:+.3f}), REFUSED: its schedule matches the light there "
                     f"{r['match']:.2f}" + (f", LED {r['next_led']}'s {r['next_match']:.2f}" if r["next_led"] is not None else "")
                     + (f"; {100 * r['lead']:.0f}% of the frames that tell it from LED {r['lead_over']} are for it" if r["lead_over"] is not None else "")
                     if r["refused_x_m"] is not None else ""))
    if chain is not None:
        print("chain fit" + ("" if described else " (no layout: through the estimates in the order they lie in, bending little)") + ":")
        for r in rows:
            if r["chain_x_m"] is not None:
                print(f"  LED {r['id']}: ({r['chain_x_m']:+.3f}, {r['chain_y_m']:+.3f}) m +-{100 * r['chain_sigma_m']:.1f} cm"
                      + ("" if r["seen"] else ", from the chain alone")
                      + (f"; {100 * r['chain_error_m']:.1f} cm from its measured place" if r["chain_error_m"] is not None else ""))
    else:
        print("chain fit: none (it takes two LEDs seen)")
    errors = [r["error_m"] for r in rows if r["error_m"] is not None]
    if errors:
        after = [r["chain_error_m"] for r in rows if r["chain_error_m"] is not None]
        print(f"against the measured places: {100 * np.mean(errors):.1f} cm mean, {100 * max(errors):.1f} cm at most over {len(errors)} LEDs seen"
              + (f"; by the chain {100 * np.mean(after):.1f} cm mean, {100 * max(after):.1f} cm at most over {len(after)}" if after else ""))
    if blind:
        agree = sum(b["blind"] == b["schedule"] for b in blind)
        unread = sum(b["blind"] is None for b in blind)
        print(f"codes read blind: {len(blind)} read, {agree} the LED the schedule says, {unread} no LED, {len(blind) - agree - unread} another LED")
        for b in blind[:SHOWN]:
            print(f"  {b['t'] - t0:7.1f} s {b['robot'][:4]} {'ABC'[b['sensor']]} {b['word']} "
                  + (f"LED channel {b['blind']}" if b["blind"] is not None else f"no LED ({b['errors']} bits from the nearest)")
                  + f"; by the schedule channel {b['schedule']} ({100 * b['match']:.0f}% of its frames, the next LED {100 * b['next']:.0f}%)")
        if len(blind) > SHOWN:
            print(f"  ... and {len(blind) - SHOWN} more")
    elif scheme and scheme.get("codes") and scheme.get("name") == "codes":
        print("codes read blind: none read (a code is read from a robot standing through all of it)")

    summary = leds.pulse_summary(pulses, timeline, t0, t1)
    rise = start.get("ir_min_rise") or MIN_RISE
    print(f"pulses as freezing for IR sees them (rise {rise:g}): {summary['pulses']} in {summary['seconds']:.0f} s"
          + (f", and {summary['unknown']} before the emitter's first record" if summary["unknown"] else ""))
    if summary["pulses"]:
        print(f"  {summary['in_step']} in step with an LED coming on; {summary['in_view']} not in step but toward an LED that was on (it came into view, "
              f"or crossed zones, as the robot moved); {summary['false']} false: {summary['all_dark']} with every LED dark, "
              f"{summary['false'] - summary['all_dark']} with an LED on but none that way")
        print(f"  without the gate {summary['false']} of {summary['pulses']} pulses are false ({100 * summary['false'] / summary['pulses']:.0f}%, "
              f"{summary['false_per_min']:.1f} a minute); with it (in step with the schedule) those are refused, and so are the {summary['in_view']} "
              f"of an LED in view. A gate is open {100 * summary['gate_share']:.0f}% of the run, so {summary['chance']:.1f} more false pulses "
              f"are to be expected among the {summary['in_step']} in step, by chance")
    false = [r for r in pulses if r["step"] == "all dark" or (r["step"] == "led on" and r["toward"] is None)]
    for r in false[:SHOWN]:
        print(f"  {r['t'] - t0:7.1f} s {r['robot'][:4]} {'ABC'[r['sensor']]} zone {r['zone']}: +{r['rise']:.0f}, {r['step']}; range in the zone "
              + (f"{r['range_mm']:.0f} mm" if math.isfinite(r["range_mm"]) else "none") + ", nearest not on the floor "
              + (f"{r['nearest_mm']:.0f} mm" if math.isfinite(r["nearest_mm"]) else "none") + f"; {'turning' if r['turning'] else 'not turning'}"
              + f" ({r['gyro_rads']:.2f} rad/s)")
    if len(false) > SHOWN:
        print(f"  ... and {len(false) - SHOWN} more: pulses.csv")
    made = next((r for r in records if r.get("event") == "synthetic"), None)
    if made:        # a capture of shape/analysis/synthetic.py says which pulses it made false
        truth = [(t, "ABC".index(sensor), zone) for t, sensor, zone in made["reflections"]]
        match = lambda r: any(abs(r["t"] - t0 - t) < 0.25 and r["sensor"] == sensor for t, sensor, _ in truth)     # noqa: E731
        caught = [r for r in pulses if match(r)]
        print(f"  synthetic truth: {len(truth)} own reflections were made; {len(caught)} set the detector off; of those {sum(r in false for r in caught)} "
              f"are called false here, {sum(r['step'] == 'in step' for r in caught)} fell in step with the schedule, "
              f"{sum(r['step'] == 'led on' and r['toward'] is not None for r in caught)} looked toward a lit LED; "
              f"{sum(not match(r) for r in false)} pulses called false were not made as reflections")

    write_csv(out / "leds.csv", [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows])
    if pulses:
        write_csv(out / "pulses.csv", [dict(t_s=round(r["t"] - t0, 2), robot=r["robot"], sensor="ABC"[r["sensor"]], zone=r["zone"], zones=r["zones"],
                                            rise_kcps=round(r["rise"]), step=r["step"],
                                            toward_led=ids.get(r["toward"], r["toward"]), leds_came_on=" ".join(str(ids.get(k, k)) for k in r["leds_came_on"]),
                                            after_s=round(r["after_s"], 3) if math.isfinite(r["after_s"]) else None,
                                            range_mm=round(r["range_mm"]) if math.isfinite(r["range_mm"]) else None,
                                            nearest_mm=round(r["nearest_mm"]) if math.isfinite(r["nearest_mm"]) else None,
                                            gyro_rads=round(r["gyro_rads"], 3), turning=r["turning"], broad=r["broad"]) for r in pulses])
    import matplotlib
    matplotlib.use("Agg")
    draw_map(grid, paths, rows, chain, layout, out / "map.png")
    draw_scores(grid, maps, rows, out / "scores.png")
    draw_timeline(sensors, timeline, rows, t0, t1, lag, out / "timeline.png")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
