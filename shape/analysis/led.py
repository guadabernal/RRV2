"""The website's ToF LED viewer (/tof_led.html) as paper figures: the same analysis of a ToF recording
(shape/data/tof/<run>.csv) taken while the Arduino blinks the IR LEDs through its tests.

    python shape/analysis/led.py shape/data/tof/11_16_1749.csv [more recordings...]

Writes shape/figures/<run>_*.png at IEEE column widths (3.5 in, or 7.16 in across both), 8 pt Times, 600 dpi:
  _ambient   each sensor's brightest zone over the recording, with the tests and the LEDs' commanded states
  _frame     what each sensor sees with the LEDs on: every zone's ambient and range
  _leds      top view of where the LEDs are, from each sensor's bearing and range to them
  _tests     the first 2 s of each test as the brightest sensor read it
and prints the fit and each LED's position. The LED schedule and the bracket below are the viewer's Setup
defaults. A recording the schedule does not fit (R² under 0.5 on every sensor) gets no figures.
Needs numpy and matplotlib.
"""
from __future__ import annotations

import argparse
import csv
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np

FIGURES = Path(__file__).resolve().parents[1] / "figures"

PINS = (9, 11, 6)
TESTS = ((1, 1, 1), (2, 2, 2), (5, 5, 5), (1, 2, 3), (1, 0, 1), (1, 3, 5), (0.5, 2.5, 4))   # Hz per pin, 0 = off
TEST_S, OFF_S = 5.0, 1.0
SENSORS = ("A", "B", "C")            # left, centre, right
SIDES = ("left", "centre", "right")
CENTRE_MM, WING_MM, WING_DEG, HEIGHT_MM, HOLE_MM, FOV_DEG = 25.0, 18.0, 25.0, 33.5, 41.5, 45.0
VALID = (5, 9)
MIN_FIT = 0.5

COLUMN_IN, PAGE_IN = 3.5, 7.16
IEEE = {"font.family": "serif", "font.serif": ["Times New Roman", "Times", "DejaVu Serif"], "mathtext.fontset": "stix",
        "font.size": 8, "axes.labelsize": 8, "axes.titlesize": 8, "xtick.labelsize": 7, "ytick.labelsize": 7,
        "legend.fontsize": 7, "axes.linewidth": 0.5, "lines.linewidth": 0.8, "xtick.major.width": 0.5,
        "ytick.major.width": 0.5, "xtick.major.size": 2.5, "ytick.major.size": 2.5, "savefig.dpi": 600}
INK, MUTED, BAND, GRID, INVALID = "#0b0b0b", "#52514e", "#eeedea", "#dddcd6", "#e9e8e2"
COLORS = dict(zip(SENSORS, ("#2a78d6", "#eb6834", "#1baf7a")))
AMBIENT_RAMP = ("#f1f6fd", "#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b")
RANGE_RAMP = ("#5c1f06", "#9a3a12", "#d95926", "#eb6834", "#f39a72", "#f8c3a8", "#fde8dc")
AMBIENT_SPAN, RANGE_MM = (10, 100000), 1500


def load(path: Path):
    """({sensor: frames}, zones per side). Zones are laid out as the sensor sees them: zone 0 top right."""
    frames, side = {}, 0
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row["target"] != "0":
                continue
            side = max(side, int(round(int(row["resolution"]) ** 0.5)))
            frame = frames.setdefault(row["sensor"], {}).setdefault(int(row["frame_seq"]), (int(row["esp_millis"]) / 1000, []))
            frame[1].append((int(row["zone"]), float(row["ambient_kcps_per_spad"]), float(row["distance_mm"]), int(row["status"])))
    sensors = {}
    for name, by_seq in frames.items():
        rows = [by_seq[seq] for seq in sorted(by_seq)]
        amb = np.zeros((len(rows), side, side))
        dist, status = np.zeros_like(amb), np.full(amb.shape, 255)
        for i, (_, zones) in enumerate(rows):
            for zone, a, d, st in zones:
                if zone < side * side:
                    at = (i, zone % side, side - 1 - zone // side)
                    amb[at], dist[at], status[at] = a, d, st
        sensors[name] = SimpleNamespace(t=np.array([t for t, _ in rows]), amb=amb, dist=dist, status=status,
                                        peak=amb.max(axis=(1, 2)))
    return sensors, side


def lit(t, pin: int, start: float, spacing: float):
    """Whether the schedule has LED `pin` on at each time t."""
    k = np.floor((t - start) / spacing).astype(int)
    tau = t - start - k * spacing
    hz = np.array(TESTS)[np.clip(k, 0, len(TESTS) - 1), pin]
    return (k >= 0) & (k < len(TESTS)) & (tau < TEST_S) & (hz > 0) & (np.floor(tau * 2 * hz) % 2 == 0)


def coverage(t, start: float, spacing: float, frame_s: float, samples: int = 8):
    """(LED, frame): the share of each frame's exposure that LED was commanded on."""
    during = t[:, None] - frame_s * np.arange(samples) / (samples - 1)
    return np.stack([lit(during, pin, start, spacing).mean(axis=1) for pin in range(len(PINS))])


def analyse(sensors, side: int):
    """Fit the schedule to the recording, regress each zone's ambient on the LEDs, and place each LED."""
    missing = [s for s in SENSORS if s not in sensors]
    if missing:
        raise ValueError(f"no sensor {', '.join(missing)} in this recording")
    t0 = min(sensors[s].t[0] for s in SENSORS)
    for s in SENSORS:
        sensors[s].t = sensors[s].t - t0
    frame_s = float(np.median(np.diff(sensors[SENSORS[1]].t)))
    rate = 1 / frame_s
    step = FOV_DEG / side
    azimuth = -FOV_DEG / 2 + step * (np.arange(side) + 0.5)
    elevation = FOV_DEG / 2 - step * (np.arange(side) + 0.5)
    base = {s: float(np.sort(sensors[s].peak)[int(0.1 * (len(sensors[s].peak) - 1))]) for s in SENSORS}
    top = {s: float(sensors[s].peak.max()) for s in SENSORS}
    level = {s: (sensors[s].peak - base[s]) / (top[s] - base[s]) for s in SENSORS}

    def fit(start, spacing):
        cost, r2 = 0.0, {}
        for s in SENSORS:
            y = level[s]
            x = np.column_stack([np.ones(len(y)), coverage(sensors[s].t, start, spacing, frame_s).T])
            a, b = x.T @ x + 1e-6 * np.eye(x.shape[1]), x.T @ y
            beta = np.linalg.solve(a, b)
            left = (y @ y - 2 * beta @ b + beta @ a @ beta) / (y @ y - y.sum() ** 2 / len(y))
            r2[s], cost = 1 - left, cost + left
        return cost, r2

    # test 1 starts about where a sensor first lights up (every LED starts on); search around it
    first = min(float(sensors[s].t[np.argmax(sensors[s].peak > base[s] + 0.2 * (top[s] - base[s]))]) for s in SENSORS)
    best = None

    def search(spacing, spacing_to, spacing_by, start_from, start_to, start_by):
        nonlocal best
        while spacing <= spacing_to + 1e-9:
            start = start_from
            while start <= start_to:
                cost, r2 = fit(start, spacing)
                if best is None or cost < best[0]:
                    best = (cost, start, spacing, r2)
                start += start_by
            spacing += spacing_by
    search(TEST_S + OFF_S, TEST_S + OFF_S + 0.05, 0.002, first - 0.3, first + 0.05, 0.01)
    _, start, spacing, _ = best
    search(spacing - 0.002, spacing + 0.002, 0.0002, start - 0.012, start + 0.012 + 1e-9, 0.001)
    _, start, spacing, r2 = best

    covered = {s: coverage(sensors[s].t, start, spacing, frame_s) for s in SENSORS}

    # each LED's footprint on each sensor, leaving out tests that blink near half the frame rate
    nyquist = 0.45 * rate
    aliased = [any(hz >= nyquist for hz in test) for test in TESTS]
    footprint = {}
    for s in SENSORS:
        k = np.floor((sensors[s].t - start) / spacing).astype(int)
        keep = ~((k >= 0) & (k < len(TESTS)) & np.array(aliased)[np.clip(k, 0, len(TESTS) - 1)])
        x = np.column_stack([np.ones(keep.sum()), covered[s][:, keep].T])
        a = x.T @ x
        a += 1e-6 * np.trace(a) * np.eye(len(a))
        footprint[s] = (np.linalg.inv(a) @ (x.T @ sensors[s].amb[keep].reshape(keep.sum(), -1)))[1:].reshape(-1, side, side)

    wing = math.radians(WING_DEG)
    out = CENTRE_MM / 2 + WING_MM / 2 * math.cos(wing)
    back = -WING_MM / 2 * math.sin(wing)
    mounts = dict(zip(SENSORS, ((-out, back, -WING_DEG), (0.0, 0.0, 0.0), (out, back, WING_DEG))))
    reach = CENTRE_MM / 2 + WING_MM * math.cos(wing)
    bracket = [(-reach, -WING_MM * math.sin(wing)), (-CENTRE_MM / 2, 0), (CENTRE_MM / 2, 0), (reach, -WING_MM * math.sin(wing))]

    leds = []
    for pin in range(len(PINS)):
        brightest = max(footprint[s][pin].max() for s in SENSORS)
        views = []
        for s in SENSORS:
            c, cov = footprint[s][pin], covered[s]
            peak = c.max()
            if not (peak >= 1000 and peak >= 0.15 * brightest):
                continue
            r, q = np.unravel_index(np.argmax(c), c.shape)
            rows, cols = slice(max(0, r - 1), r + 2), slice(max(0, q - 1), q + 2)
            weight = np.where(c[rows, cols] > 0.05 * peak, c[rows, cols], 0.0)
            az = float((weight * azimuth[cols]).sum() / weight.sum())
            el = float((weight * elevation[rows][:, None]).sum() / weight.sum())
            edge = q in (0, side - 1)
            valid = np.isin(sensors[s].status[:, r, q], VALID)
            ranges = sensors[s].dist[(cov == 0).all(axis=0) & valid, r, q]      # ranged while every LED is dark
            full = cov[pin] >= 0.99
            x, y, yaw = mounts[s]
            views.append(SimpleNamespace(
                sensor=s, peak=float(peak), az=az, el=el, edge=edge, strong=not (edge and peak < 0.5 * brightest),
                bearing=yaw + az, range=float(np.median(ranges)) if len(ranges) > 5 else None, x=x, y=y, yaw=yaw,
                blanked=float((~valid[full]).mean()) if full.any() else None))
        if not views:
            leds.append(SimpleNamespace(pin=PINS[pin], found=False))
            continue

        def cost(px, py):
            e = np.zeros(np.broadcast(px, py).shape)
            for v in views:
                dx, dy = px - v.x, py - v.y
                bearing = np.degrees(np.arctan2(dx, dy))
                rel = bearing - v.yaw
                if not v.edge:
                    e = e + ((bearing - v.bearing) / 2) ** 2
                else:       # an edge zone cuts the footprint off: the LED is at or beyond its centroid
                    e = e + (np.minimum(0, rel - v.az if v.az > 0 else v.az - rel) / 3) ** 2
                    e = e + (np.maximum(0, np.abs(rel) - (FOV_DEG / 2 + 12)) / 3) ** 2
                if v.strong and v.range is not None:
                    e = e + ((np.hypot(dx, dy) - v.range) / 15) ** 2
                e = np.where(dy <= 5, 1e9, e)
            return e

        def lowest(xs, ys):
            e = cost(xs[:, None], ys[None, :])
            i, j = np.unravel_index(np.argmin(e), e.shape)
            return float(e[i, j]), float(xs[i]), float(ys[j])
        found = lowest(np.arange(-400, 401, 4.0), np.arange(20, 901, 4.0))
        finer = lowest(found[1] + np.arange(-6, 6.25, 0.5), found[2] + np.arange(-6, 6.25, 0.5))
        _, x, y = finer if finer[0] < found[0] else found
        strong = [v for v in views if v.strong]
        ranged = [v for v in strong if v.range is not None]
        up = math.hypot(x, y) * math.tan(math.radians(np.mean([v.el for v in strong]))) if strong else 0.0
        leds.append(SimpleNamespace(pin=PINS[pin], index=pin, found=True, x=x, y=y, height=HEIGHT_MM + up, views=views,
                                    confidence="good" if len(strong) >= 2 else "fair" if ranged else "low"))
    return SimpleNamespace(sensors=sensors, side=side, length=max(float(sensors[s].t[-1]) for s in SENSORS), rate=rate,
                           start=start, spacing=spacing, r2=r2, base=base, top=top, level=level, nyquist=nyquist,
                           mounts=mounts, bracket=bracket, leds=leds)


def report(name: str, a) -> list[str]:
    lines = [f"{name}: {a.length:.1f} s at {a.rate:.1f} Hz; test 1 starts {a.start:.3f} s in, then every {a.spacing:.4f} s; "
             "fit R² " + ", ".join(f"{s} {a.r2[s]:.2f}" for s in SENSORS)]
    for led in a.leds:
        if not led.found:
            lines.append(f"  pin {led.pin}: not seen by any sensor")
            continue
        seen = ", ".join(v.sensor + ("" if v.strong else " (edge)") for v in led.views)
        lines.append(f"  pin {led.pin}: x {led.x:+.1f} mm, y {led.y:.1f} mm, {math.hypot(led.x, led.y):.0f} mm from centre at "
                     f"{math.degrees(math.atan2(led.x, led.y)):+.1f} deg, about {led.height:.0f} mm up; seen by {seen}; "
                     f"confidence {led.confidence}")
    blanked = [f"pin {led.pin} in {v.sensor} {100 * v.blanked:.0f}%" for led in a.leds if led.found
               for v in led.views if v.strong and v.blanked is not None]
    if blanked:
        lines.append("  frames with the LED fully on where its zone has no valid range: " + ", ".join(blanked))
    return lines


def tests(a):
    return [(i, a.start + i * a.spacing, a.start + i * a.spacing + TEST_S) for i in range(len(TESTS))]


def draw_ambient(a, png: Path):
    import matplotlib.pyplot as plt
    from matplotlib.ticker import MaxNLocator
    fig, axes = plt.subplots(len(SENSORS) + 1, 1, figsize=(PAGE_IN, 3.1), sharex=True, layout="constrained",
                             gridspec_kw={"height_ratios": [1] * len(SENSORS) + [0.75]})
    for ax in axes:
        for i, begin, end in tests(a):
            if begin < a.length:
                ax.axvspan(begin, min(end, a.length), color=BAND, linewidth=0, zorder=0)
                if ax is axes[0]:
                    ax.annotate(f"T{i + 1}", ((begin + min(end, a.length)) / 2, 1), xycoords=("data", "axes fraction"),
                                xytext=(0, 2), textcoords="offset points", ha="center", va="bottom", fontsize=7)
        ax.spines[["top", "right"]].set_visible(False)
    for ax, s, side in zip(axes, SENSORS, SIDES):
        ax.step(a.sensors[s].t, a.sensors[s].peak / 1000, where="post", color=COLORS[s])
        ax.set_ylim(0, a.top[s] * 1.05 / 1000)
        ax.yaxis.set_major_locator(MaxNLocator(3))
        ax.text(1.006, 0.5, f"{s}\n({side})", transform=ax.transAxes, va="center", fontsize=7)
    axes[1].set_ylabel("Peak ambient (Mcps/SPAD)")
    leds, on_at = axes[-1], np.arange(0, a.length, 0.005)
    for row, pin in enumerate(PINS):
        on = np.diff(np.concatenate([[0], lit(on_at, row, a.start, a.spacing).astype(int), [0]]))
        begins, ends = np.flatnonzero(on == 1) * 0.005, np.flatnonzero(on == -1) * 0.005
        leds.broken_barh(list(zip(begins, ends - begins)), (len(PINS) - 1 - row - 0.32, 0.64), color=MUTED, linewidth=0)
    leds.set_yticks(range(len(PINS)), [f"pin {pin}" for pin in reversed(PINS)])
    leds.set_ylim(-0.6, len(PINS) - 0.4)
    leds.tick_params(axis="y", length=0)
    leds.set_ylabel("LED on")
    leds.set_xlim(0, a.length)
    leds.set_xlabel("Time (s)")
    fig.align_ylabels(axes)
    fig.savefig(png)
    plt.close(fig)


def draw_frame(a, png: Path):
    import matplotlib.pyplot as plt
    from matplotlib.colors import LinearSegmentedColormap, LogNorm, Normalize
    from matplotlib.lines import Line2D
    from matplotlib.patches import Rectangle
    at = min(a.length, max(0.0, a.start + 0.25))        # a moment into test 1, every LED on
    half = FOV_DEG / 2
    ambient, ranged = LinearSegmentedColormap.from_list("ambient", AMBIENT_RAMP), LinearSegmentedColormap.from_list("range", RANGE_RAMP)
    ranged.set_bad(INVALID)
    fig, axes = plt.subplots(2, len(SENSORS), figsize=(COLUMN_IN, 2.4), sharex=True, sharey=True, layout="constrained")
    for col, (s, side) in enumerate(zip(SENSORS, SIDES)):
        frames = a.sensors[s]
        f = max(0, int(np.searchsorted(frames.t, at, side="right")) - 1)
        valid = np.isin(frames.status[f], VALID)
        top, bottom = axes[0][col], axes[1][col]
        seen = top.imshow(np.maximum(frames.amb[f], AMBIENT_SPAN[0]), cmap=ambient, norm=LogNorm(*AMBIENT_SPAN),
                          extent=(-half, half, -half, half), interpolation="nearest")
        far = bottom.imshow(np.where(valid, frames.dist[f], np.nan), cmap=ranged, norm=Normalize(0, RANGE_MM),
                            extent=(-half, half, -half, half), interpolation="nearest")
        zone = FOV_DEG / a.side
        if frames.peak[f] > a.base[s] + 0.06 * (a.top[s] - a.base[s]):
            r, q = np.unravel_index(np.argmax(frames.amb[f]), frames.amb[f].shape)
            top.add_patch(Rectangle((-half + q * zone, half - (r + 1) * zone), zone, zone, fill=False, edgecolor=INK, linewidth=0.9))
        rows, cols = np.nonzero(~valid)
        bottom.plot(-half + (cols + 0.5) * zone, half - (rows + 0.5) * zone, ".", color=MUTED, markersize=1.6)
        top.set_title(f"{s} ({side})", pad=3)
        for ax in (top, bottom):
            ax.set_xticks([-20, 0, 20]); ax.set_yticks([-20, 0, 20])
    fig.colorbar(seen, ax=axes[0], shrink=0.92, pad=0.03).set_label("Ambient (kcps/SPAD)", fontsize=7)
    fig.colorbar(far, ax=axes[1], shrink=0.92, pad=0.03, extend="max").set_label("Range (mm)", fontsize=7)
    axes[1][1].set_xlabel("Azimuth (deg)")
    fig.supylabel("Elevation (deg)", fontsize=8)
    fig.legend(handles=[Line2D([], [], marker="s", linestyle="", markerfacecolor="none", markeredgecolor=INK, markersize=5, label="brightest zone"),
                        Line2D([], [], marker="s", linestyle="", markerfacecolor=INVALID, markeredgecolor=MUTED, markeredgewidth=0.4, markersize=5, label="no valid range")],
               loc="outside lower center", ncols=2, frameon=False, handletextpad=0.3, columnspacing=1.5)
    fig.savefig(png)
    plt.close(fig)


def draw_leds(a, png: Path):
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.patches import Polygon, Rectangle
    from matplotlib.transforms import Affine2D
    found = [led for led in a.leds if led.found]
    xs = [led.x for led in found] + [-40, 40]
    y0, y1 = -HOLE_MM - 14, max([150] + [led.y for led in found]) + 45
    middle, half = (min(xs) + max(xs)) / 2, max(0.52 * (y1 - y0), (max(xs) - min(xs)) / 2 + 40)
    fig, ax = plt.subplots(figsize=(COLUMN_IN, 3.3), layout="constrained")
    ax.set_aspect("equal")
    ax.set_xlim(middle - half, middle + half); ax.set_ylim(y0, y1)
    ax.grid(color=GRID, linewidth=0.4); ax.set_axisbelow(True)
    far = 2000
    for s in SENSORS:
        x, y, yaw = a.mounts[s]
        rim = [(x + far * math.sin(math.radians(yaw + d)), y + far * math.cos(math.radians(yaw + d))) for d in (-FOV_DEG / 2, FOV_DEG / 2)]
        ax.add_patch(Polygon([(x, y)] + rim, facecolor=COLORS[s], alpha=0.07, linewidth=0))
        ax.add_patch(Polygon([(x, y)] + rim, fill=False, edgecolor=COLORS[s], alpha=0.5, linewidth=0.5))
    for led in found:
        for v in led.views:
            ax.plot([v.x, led.x], [v.y, led.y], color=COLORS[v.sensor], linewidth=0.9, linestyle="-" if v.strong else (0, (3, 2)))
    ax.plot(*zip(*a.bracket), color=MUTED, linewidth=2, solid_joinstyle="round", solid_capstyle="round")
    ax.plot(0, -HOLE_MM, "o", markerfacecolor="none", markeredgecolor=MUTED, markersize=3.5, markeredgewidth=0.6)
    ax.annotate("mount hole", (0, -HOLE_MM), xytext=(5, 0), textcoords="offset points", va="center", fontsize=7, color=MUTED)
    for s in SENSORS:
        x, y, yaw = a.mounts[s]
        ax.add_patch(Rectangle((-7, -3.5), 14, 7, facecolor=COLORS[s], linewidth=0, zorder=3,
                               transform=Affine2D().rotate_deg(-yaw).translate(x, y) + ax.transData))
        ax.annotate(s, (x, y), xytext=(-7 if yaw < 0 else 7 if yaw > 0 else 0, -9 if yaw else -11), textcoords="offset points",
                    ha="right" if yaw < 0 else "left" if yaw > 0 else "center", va="center", fontweight="bold")
    for led in found:
        ax.plot(led.x, led.y, "o", markerfacecolor="white", markeredgecolor=INK, markersize=5, markeredgewidth=1, zorder=4)
        ax.annotate(f"pin {led.pin}", (led.x, led.y), xytext=(0, 6), textcoords="offset points", ha="center", va="bottom", fontsize=7)
    ax.set_xlabel("x, to the right (mm)"); ax.set_ylabel("y, ahead (mm)")
    if any(not v.strong for led in found for v in led.views):
        ax.legend(handles=[Line2D([], [], color=MUTED, linewidth=0.9, label="clear view of the LED"),
                           Line2D([], [], color=MUTED, linewidth=0.9, linestyle=(0, (3, 2)), label="LED at the edge of view")],
                  loc="lower left", frameon=False, handlelength=1.8)
    fig.savefig(png)
    plt.close(fig)


def draw_tests(a, png: Path):
    import matplotlib.pyplot as plt
    best = max(SENSORS, key=lambda s: a.top[s])
    frames = a.sensors[best]
    fig, axes = plt.subplots(len(TESTS), 1, figsize=(COLUMN_IN, 3.3), sharex=True, sharey=True, layout="constrained")
    for ax, (i, begin, _) in zip(axes, tests(a)):
        shown = (frames.t >= begin - 0.25) & (frames.t <= begin + 2.05)
        ax.axhline(0, color=GRID, linewidth=0.5)
        ax.step(frames.t[shown] - begin, np.minimum(1.05, a.level[best][shown]), where="post", color=COLORS[best])
        ax.set_ylim(-0.08, 1.12); ax.set_yticks([0, 1]); ax.set_xlim(-0.25, 2.05)
        ax.spines[["top", "right"]].set_visible(False)
        ax.text(-0.13, 0.5, f"T{i + 1}", transform=ax.transAxes, ha="right", va="center")
        ax.text(1.02, 0.5, " / ".join(f"{hz:g}" if hz else "off" for hz in TESTS[i]), transform=ax.transAxes, va="center", fontsize=7)
    axes[0].text(1.02, 1.25, f"Pins {' / '.join(map(str, PINS))} (Hz)", transform=axes[0].transAxes, va="bottom", fontsize=7)
    axes[-1].set_xlabel("Time since the test began (s)")
    fig.supylabel(f"Normalized peak ambient, sensor {best}", fontsize=8)
    fig.savefig(png)
    plt.close(fig)


def draw(path: Path, out: Path) -> list[Path]:
    import matplotlib
    matplotlib.use("Agg")
    name = path.name.split(".")[0]
    try:
        a = analyse(*load(path))
    except ValueError as e:
        print(f"{name}: {e}")
        return []
    print("\n".join(report(name, a)))
    if max(a.r2.values()) < MIN_FIT:
        print("  the LED schedule does not fit this recording: no figures")
        return []
    out.mkdir(parents=True, exist_ok=True)
    pngs = []
    with matplotlib.rc_context(IEEE):
        for what, drawing in (("ambient", draw_ambient), ("frame", draw_frame), ("leds", draw_leds), ("tests", draw_tests)):
            pngs.append(out / f"{name}_{what}.png")
            drawing(a, pngs[-1])
    return pngs


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("recordings", type=Path, nargs="+")
    ap.add_argument("--out", type=Path, default=FIGURES, help="figure folder (default: shape/figures)")
    a = ap.parse_args()
    for path in a.recordings:
        for png in draw(path, a.out):
            print("  wrote", png)


if __name__ == "__main__":
    main()
