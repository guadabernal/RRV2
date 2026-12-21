"""A vine that grows, against the overhead video: what the map held to have appeared, and where the vine truly was.

    python shape/analysis/growth.py <run> [--out shape/figures/vine/<run>]

The run needs its track (`overhead.py track`) and, in data/truth/<run>.json, `vine`: the vine's outline over time, read off
the video by eye. `axis_px`: two points of arena.jpg along the vine, the first toward its base; a place is then s pixels along
that line and c across it. `tip`: [seconds after Start, s of the tip] wherever it changed. `across_px`: the c the tube lies
between; `from_px`: the s where it comes into the arena; `near_side_px`: the c of the side the robot drives along.

The run is replayed, and every 2 s the cells the map holds to have appeared where it had been free (rrv2/sensing/mapping.py
`new_at`) are laid on the arena and sorted: on the vine as it had grown by then, on the vine that lay there from the Start,
ahead of the tip, or elsewhere. A cell is laid by the stretch of the run it appeared in, a stretch being from one stall to the
next (`wheels.py`): a stall moves the pose, and with one laying for the whole run the walls drawn after it would not lie
on the arena's. Printed, for each growth: when the vine moved, when its new stretch was first held to have appeared, and how much of
its near side stands occupied on the map by the next growth. growth.csv has the counts every 2 s, growth.png (a) the tip, true
and as the farthest cell held to have appeared on the vine, (b) the cells held to have appeared, on the vine and elsewhere, (c) the
pose's distance from the video, each stretch laid by itself. Stalls are the grey lines.

The LEDs of a growing vine (let out, named, placed) are `vine.py`'s let_out.csv. Nothing here is given to a robot.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1]), str(HERE.parents[1] / "dust" / "analysis"), str(HERE)]
from rrv2.figures import COLUMN_IN, MUTED, TOL_MUTED, styled  # noqa: E402

EVERY_S = 2.0
AHEAD_PX = 20           # a cell this far past the tip is still the tip's: the map's cells are 2 cm
SETTLE_S = 3.0          # a stretch begins this long after the stall before it
EDGE_PX, REACH_PX = 10, 18      # the near side is asked about every this far along, and is occupied where a cell lies within this
PAUSE_S = 8.0           # the vine standing for less than this in the middle of a growth is the same growth


def replayed(run: str) -> tuple:
    """(what the map held to have appeared, every EVERY_S; seconds after Start and poses of the trail)."""
    import replay as dust
    from overhead import ends
    from rrv2.link.fleet import STATE
    from rrv2.sensing import leds
    from rrv2.sensing.mapping import OCC, SUSPECT, MapConfig
    piece, start, _ = ends(run)
    shots, due = [], [0.0]

    def watch(r, mappers):
        if r.get("kind") != STATE or r["host_time"] - start < due[0]:
            return
        due[0] = r["host_time"] - start + EVERY_S
        live = mappers[min(mappers)].live
        states = live.states()
        middle = lambda iy, ix: np.column_stack([ix, iy]) * live.cfg.cell_m + live.origin + live.cfg.cell_m / 2     # noqa: E731
        iy, ix = np.nonzero(np.isfinite(live.new_at) & np.isin(states, (OCC, SUSPECT)))
        shots.append(dict(t=r["host_time"] - start, up=r["uptime_ms"] / 1000, xy=middle(iy, ix), at=live.new_at[iy, ix], told=live.appeared(states)[iy, ix] > 0,
                          occupied=middle(*np.nonzero(states == OCC))))

    mappers = dust.replay(piece, MapConfig(size_m=8.0, keep_hits=True), to_end=False, watch=watch)
    mapper = mappers[min(mappers)]
    trail = leds.Trail.of(mapper)
    return shots, mapper.clock + trail.ms / 1000 - start, trail.xyh


class Laid:
    """The map on the arena, a stretch of the run at a time."""

    def __init__(self, run: str, t: np.ndarray, poses: np.ndarray, vine: dict):
        import wheels
        from overhead import Overhead
        self.truth = Overhead(run)
        self.stalls = [(at, lasts) for at, lasts, _ in wheels.stalls_video(wheels.load(run), self.truth.t[-1])]
        edges = [t[0], *(at for at, _ in self.stalls), min(t[-1], self.truth.t[-1])]
        begins = [t[0], *(at + lasts + SETTLE_S for at, lasts in self.stalls)]
        self.stretches = [(a, b) for a, b in zip(begins, edges[1:]) if b - a > 20]
        self.fits = []
        for a, b in self.stretches:
            here = (t >= a) & (t <= b)
            self.fits.append(self.truth.fit(t[here], poses[here]))
        p0, p1 = (np.array(p, float) for p in vine["axis_px"])
        self.p0, self.u = p0, (p1 - p0) / np.linalg.norm(p1 - p0)
        self.v = np.array([-self.u[1], self.u[0]])

    def stretch(self, when: float) -> int:
        return next((k for k, (_, b) in enumerate(self.stretches) if when <= b), len(self.stretches) - 1)

    def along(self, xy: np.ndarray, when) -> np.ndarray:
        """Map points (K, 2), each of the moment `when` (K,) or one for all: (K, 2) s and c."""
        xy, out = np.atleast_2d(xy), np.zeros((len(np.atleast_2d(xy)), 2))
        which = np.array([self.stretch(w) for w in np.broadcast_to(when, (len(xy),))])
        for k, fit in enumerate(self.fits):
            here = which == k
            if here.any():
                z = fit.turn * (xy[here] @ [1, 1j]) + fit.shift
                px = np.column_stack([z.real, -z.imag]) * self.truth.scale - self.p0
                out[here] = np.column_stack([px @ self.u, px @ self.v])
        return out

    def error(self, t: np.ndarray, poses: np.ndarray) -> tuple:
        """(seconds, the pose's distance from the video in metres), each stretch laid by itself."""
        when, off = [], []
        for (a, b), fit in zip(self.stretches, self.fits):
            when.append(fit.t)
            off.append(fit.position)
        return np.concatenate(when), np.concatenate(off)


@styled
def draw(rows: np.ndarray, tip, laid: Laid, error: tuple, scale: float, png: Path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from overhead import smooth
    fig, axes = plt.subplots(3, 1, figsize=(COLUMN_IN, 4.6), layout="constrained", sharex=True)
    t, cm = rows[:, 0], 100 / scale
    axes[0].plot(t, [tip(v) * cm for v in t], color=TOL_MUTED["indigo"], label="Video")
    axes[0].plot(t, rows[:, 6] * cm, color=TOL_MUTED["rose"], linewidth=0.8, label="Map")
    axes[0].set_ylabel("Vine tip (cm)")
    axes[0].legend(loc="lower right")
    axes[1].plot(t, rows[:, 1], color=TOL_MUTED["green"], label="On the new vine")
    axes[1].plot(t, rows[:, 5], color=TOL_MUTED["wine"], label="Elsewhere")
    axes[1].set_ylabel("New cells")
    axes[1].legend(loc="upper left", bbox_to_anchor=(0.09, 1.0))
    axes[2].plot(error[0][::10], 100 * smooth(error[1])[::10], color=TOL_MUTED["indigo"], linewidth=0.8)
    axes[2].set_ylabel("Position (cm)")
    axes[2].set_xlabel("Time (s)")
    axes[2].set_ylim(0, None)
    for ax, letter in zip(axes, "abc"):
        for at, _ in laid.stalls:
            ax.axvline(at, color=MUTED, linewidth=0.5, alpha=0.6)
        ax.text(0.015, 0.95, f"({letter})", transform=ax.transAxes, ha="left", va="top", fontweight="bold")
    fig.savefig(png)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    from overhead import TRUTH
    from vine import write_csv
    vine = json.loads((TRUTH / f"{a.run}.json").read_text(encoding="utf-8")).get("vine")
    if not vine:
        raise SystemExit(f"data/truth/{a.run}.json has no `vine`: the vine's outline over time, read off the video (see this file's top)")
    out = a.out or HERE.parent / "figures" / "vine" / a.run
    knots = np.array(vine["tip"], float)
    tip = lambda when: float(np.interp(when, knots[:, 0], knots[:, 1]))      # noqa: E731
    first, (low, high), (near_low, near_high) = vine["from_px"], vine["across_px"], vine.get("near_side_px", vine["across_px"])
    shots, t, poses = replayed(a.run)
    laid = Laid(a.run, t, poses, vine)
    clock = shots[0]["up"] - shots[0]["t"]
    began, rows = knots[0, 1] + 15, []
    for shot in shots:
        when = shot["at"] - clock
        sc = laid.along(shot["xy"], when) if len(shot["xy"]) else np.zeros((0, 2))
        s, c, now = sc[:, 0], sc[:, 1], tip(shot["t"])
        on = (c >= low) & (c <= high) & (s >= first)
        new = on & (s > began) & (s <= now + AHEAD_PX)
        rows.append((shot["t"], int(new.sum()), int((on & (s <= began)).sum()), int((on & (s > now + AHEAD_PX)).sum()), int((~on).sum()), int((~on & shot["told"]).sum()),
                     float(s[new].max()) if new.any() else math.nan))
    rows = np.array(rows)
    scale = laid.truth.scale
    print(f"{a.run}: {len(laid.stalls)} stalls by the video ({', '.join(f'{at:.0f} s' for at, _ in laid.stalls)}); laid on the arena in {len(laid.stretches)} stretches")
    moves = []          # (first, last) knots each growth rises from: rises less than PAUSE_S apart are one growth
    for i in np.flatnonzero(np.diff(knots[:, 1]) > 0):
        if moves and knots[i, 0] - knots[moves[-1][1] + 1, 0] <= PAUSE_S:
            moves[-1] = (moves[-1][0], int(i))
        else:
            moves.append((int(i), int(i)))
    for n, (i, j) in enumerate(moves):
        (g0, s0), (g1, s1) = knots[i], knots[j + 1]
        found = None
        for shot in shots:
            if shot["t"] < g0 - EVERY_S or not len(shot["xy"]):
                continue
            when = shot["at"] - clock
            sc = laid.along(shot["xy"], when)
            here = (sc[:, 0] > s0 + 10) & (sc[:, 0] <= s1 + AHEAD_PX) & (sc[:, 1] >= low) & (sc[:, 1] <= high) & (when >= g0 - EVERY_S)
            if here.sum() >= 3:
                found = float(np.sort(when[here])[2])
                break
        until = knots[moves[n + 1][0], 0] - 3 if n + 1 < len(moves) else shots[-1]["t"]
        shot = min(shots, key=lambda x: abs(x["t"] - until))
        occupied = laid.along(shot["occupied"], shot["t"])
        edge = np.arange(s0 + 10, s1, EDGE_PX)
        stands = np.mean([np.any((np.abs(occupied[:, 0] - e) <= REACH_PX) & (occupied[:, 1] >= near_low) & (occupied[:, 1] <= near_high)) for e in edge])
        print(f"  growth {n + 1}: the vine moves from {g0:.0f} to {g1:.0f} s, {(s1 - s0) / scale * 100:.1f} cm at {(s1 - s0) / scale * 100 / (g1 - g0):.1f} cm/s; "
              + (f"first held to have appeared {found - g0:.0f} s after it began to move" if found is not None else "never held to have appeared")
              + f"; by {until:.0f} s {100 * stands:.0f}% of its near side stands occupied")
    quiet = rows[:, 0] < (laid.stalls[0][0] if laid.stalls else math.inf)
    still = rows[:, 0] < knots[moves[0][0], 0] if moves else np.ones(len(rows), bool)
    print(f"  cells told as new off the vine: {int(rows[still, 5].max())} at most before the vine first moved, {int(rows[quiet, 5].max())} before the first stall, {int(rows[:, 5].max())} in the whole run")
    print(f"  the farthest cell held to have appeared on the vine, at the end of each growth, from the true tip: "
          + ", ".join(f"{(rows[np.argmin(np.abs(rows[:, 0] - (knots[moves[n + 1][0], 0] - 3 if n + 1 < len(moves) else rows[-1, 0]))), 6] - knots[j + 1, 1]) / scale * 100:+.1f} cm" for n, (i, j) in enumerate(moves)))
    out.mkdir(parents=True, exist_ok=True)
    write_csv(out / "growth.csv", [dict(t_s=round(r[0], 1), tip_true_cm=round(tip(r[0]) / scale * 100, 1), tip_map_cm=None if math.isnan(r[6]) else round(r[6] / scale * 100, 1),
                                        new_vine=int(r[1]), old_vine=int(r[2]), ahead=int(r[3]), elsewhere=int(r[4]), elsewhere_told=int(r[5])) for r in rows])
    draw(rows, tip, laid, laid.error(t, poses), scale, out / "growth.png")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
