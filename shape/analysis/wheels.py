"""How well the wheels carried the robot in a run: what they and the gyro say it did, second by second, against the overhead video.

    python shape/analysis/wheels.py <run>[:<end s>] ... [--old <run> ...]

For one wheel set against another: `--old` names runs on the wheels to compare with, and each other run is then held against
every stretch of the same length of those, since a short run can look better or worse than a long one by chance alone.
`:<end s>` leaves out a run's end (a wheel came off, the robot was lifted out). A run needs its track (`overhead.py track`);
one that was not filmed gets only its stalls by the IMU.

Every second the wheels' travel is laid along the gyro's heading and compared with where the video saw the robot go:
D = c A + b B, with A the wheel steps summed along the heading, B the change of the heading's unit vector, c the true travel a
metre of wheel turn (times the turn from the gyro's frame to the arena's) and b where the tracked point sits off the axle, both
fitted over the run. The gyro's own slow drift against the video's directions of travel is taken out first, so that what is
left is the wheels'.

    travel        metres gone for a metre of wheel turn (the wheel's true size over the profile's), in the middle
    spread        how far a second's travel is from that, in the middle (1.48 MAD), percent
    short         seconds that made under 90% of it, percent
    sideways      travel across the way the robot faces, cm a metre
    turn          on the spot: the robot's turn over the wheels' (the profile's track width is right at 1), and its spread
    creep         how far the robot's middle wanders in a full turn on the spot, cm
    blind 10 s    wheels and gyro alone over 10 s, against the video: the error in the middle, cm
    stalls        the wheels drive and the robot stands, 0.75 s or longer: by the video, and by the IMU alone
                  (`stalls_imu`: forward acceleration as quiet as at rest for two half seconds running)
    shaking       turning rate off the upright axis while driving, deg/s rms; and the up-and-down acceleration, m/s2

The scale of a video is the arena's 880 px/m, itself from the robots' own travel on the first wheels: `travel` is good for one
wheel set against another, not as a size in millimetres. Needs numpy; nothing here is given to a robot.
"""
from __future__ import annotations

import argparse
import math
from pathlib import Path
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1]), str(HERE.parents[1] / "dust" / "analysis"), str(HERE)]

DRIVE_M = 0.03          # a second with this much wheel travel along the heading is driving
SPIN_M, SPIN_RAD = 0.006, math.radians(10)      # under this much travel and over this much turn in a second: turning on the spot
STALL_MPS, STALL_SHARE, STALL_S = 0.02, 0.15, 0.75      # the wheels drive over this, the video sees under this share of it, for this long
QUIET_MPS, QUIET_MS2, QUIET_N = 0.03, 0.045, 2  # by the IMU: the wheels drive over this, the forward acceleration's spread over half a
                                                # second is under this (rolling: 0.065 at its 1st percentile, 0.135 in the middle), this many running
LOOK = dict(spread="spread_pct", short="short_pct", sideways="sideways_cm_m", turn_spread="turn_spread_pct", creep="creep_cm_turn", blind="blind_10s_cm")


def load(run: str) -> dict:
    """A run's wheels, gyro heading and accelerations on one clock, seconds after Start; its track when it has one."""
    from overhead import RUNS, Overhead
    from rrv2.link.capture import load as records
    from rrv2.link.fleet import IMU, STATE
    from rrv2.robots.profiles import profile_for
    from rrv2.sensing.mapper import up_in_board
    from rrv2.sensing.odometry import Heading, count_delta, yaw_from_quat
    from vine import missions
    piece = missions(list(records(next(RUNS.glob(f"{run}.jsonl*")))))[-1]
    start = piece[0]["host_time"]
    rx = [r for r in piece if r.get("event") == "rx"]
    rx = [r for r in rx if r["robot_id"] == rx[0]["robot_id"]]
    p, clock = profile_for(rx[0]["robot_id"]), min(r["host_time"] - r["uptime_ms"] / 1000 for r in rx)
    heading, counts, still, state, imu = Heading(), None, None, [], []
    for r in rx:        # the heading as the pose has it: the gyro's rate, its bias learned whenever the wheels rest
        d = r["data"]
        if r["kind"] == STATE:
            now = (d["encoder_left"], d["encoder_right"])
            if now != counts or still is None:
                counts, still = now, r["uptime_ms"]
            state.append((r["uptime_ms"], *now))
        elif r["kind"] == IMU and d.get("gyro_rads") is not None:
            up = up_in_board(d["quat"])
            yaw = heading.feed(r["uptime_ms"], yaw_from_quat(*d["quat"]), float(np.dot(d["gyro_rads"], up)), (r["uptime_ms"] - still) & 0xFFFFFFFF if still is not None else 0)
            imu.append((r["uptime_ms"], p.imu_yaw_sign * yaw, *d["gyro_rads"], *d["accel_ms2"], *up))
    state, imu = np.array(state, float), np.array(imu, float)
    metre = math.pi * p.wheel_diameter_m
    steps = [np.array([count_delta(int(b), int(a)) for a, b in zip(state[:-1, k], state[1:, k])]) * sign * metre / per
             for k, sign, per in ((1, p.encoder_sign_left, p.counts_per_rev_left), (2, p.encoder_sign_right, p.counts_per_rev_right))]
    left, right = (np.concatenate([[0.0], np.cumsum(s)]) for s in steps)
    up = imu[:, 8:11]
    rest = np.median(up[:max(50, len(up) // 100)], axis=0)
    rest /= np.linalg.norm(rest)
    forward = np.array(p.imu_forward or (0.0, 0.0, 1.0)) - np.dot(p.imu_forward or (0.0, 0.0, 1.0), rest) * rest
    return dict(run=run, profile=p, ts=clock + state[:, 0] / 1000 - start, left=left, right=right, ti=clock + imu[:, 0] / 1000 - start, yaw=np.unwrap(imu[:, 1]),
                gyro=imu[:, 2:5], accel=imu[:, 5:8], up=up, forward=forward / np.linalg.norm(forward), truth=Overhead(run) if Overhead.exists(run) else None)


def at(t, x, y):
    return np.interp(t, x, y.real) + 1j * np.interp(t, x, y.imag) if np.iscomplexobj(y) else np.interp(t, x, y)


def windows(d: dict, win: float, step: float, end: float | None = None, yaw: np.ndarray | None = None) -> dict:
    """Stretches `win` long every `step`: A, B, D of the module's text, the turn, the wheels' travel, and whether the track holds."""
    truth, ts, yaw = d["truth"], d["ts"], d["yaw"] if yaw is None else yaw
    mid = (np.diff(d["left"]) + np.diff(d["right"])) / 2
    along = np.concatenate([[0], np.cumsum(mid * np.exp(1j * np.interp((ts[1:] + ts[:-1]) / 2, d["ti"], yaw)))])
    path = np.concatenate([[0], np.cumsum(np.abs(mid))])
    t = np.arange(max(ts[0], d["ti"][0], truth.t[0], 0.0), min(ts[-1], d["ti"][-1], truth.t[-1], end or math.inf) - win, step)
    y0, y1, z = np.interp(t, d["ti"], yaw), np.interp(t + win, d["ti"], yaw), truth.xy @ [1, 1j]
    good = np.ones(len(t), bool)
    for a, b in zip(truth.t[:-1], truth.t[1:]):
        if b - a > 0.3:         # the track lost for a while: nothing is said of the stretches that hold it
            good &= ~((t < b) & (t + win > a))
    change = lambda x, v: at(t + win, x, v) - at(t, x, v)       # noqa: E731
    return dict(t=t, A=change(ts, along), B=np.exp(1j * y1) - np.exp(1j * y0), D=change(truth.t, z), turn=y1 - y0, path=change(ts, path),
                left=change(ts, d["left"]), right=change(ts, d["right"]), good=good)


def fit(w: dict, use: np.ndarray | None = None) -> np.ndarray:
    """(c, b) by least squares over the stretches, those far off weighed down."""
    use = w["good"] if use is None else use & w["good"]
    x, y, weight = np.column_stack([w["A"], w["B"]])[use], w["D"][use], np.ones(int(use.sum()))
    for _ in range(12):
        found = np.linalg.lstsq(x * weight[:, None], y * weight, rcond=None)[0]
        off = np.abs(y - x @ found)
        weight = np.sqrt(np.minimum(1.0, 2 * (1.48 * np.median(off) + 1e-9) / np.maximum(off, 1e-12)))
    return found


def level(d: dict, end: float | None, chunk: float = 60.0) -> tuple:
    """(the gyro's heading with its slow drift against the video taken out, that drift over the run in degrees)."""
    w, when, angle = windows(d, 1.0, 1.0, end), [], []
    for a in np.arange(w["t"][0], w["t"][-1], chunk / 2):
        here = (w["t"] >= a) & (w["t"] < a + chunk)
        if (here & w["good"] & (np.abs(w["A"]) > DRIVE_M)).sum() >= 8:
            when.append(a + chunk / 2)
            angle.append(np.angle(fit(w, here)[0]))
    if len(when) < 2:
        return d["yaw"], 0.0
    angle = np.unwrap(angle)
    return d["yaw"] + np.interp(d["ti"], when, angle - angle[0]), math.degrees(angle[-1] - angle[0])


def seconds(d: dict, end: float | None) -> dict:
    """What every second, and every 10 s, of a run says: the arrays the measures are made of."""
    yaw, drift = level(d, end)
    w = windows(d, 1.0, 1.0, end, yaw)
    c, b = fit(w)
    drive = w["good"] & (np.abs(w["A"]) > DRIVE_M)
    share = ((w["D"] - b * w["B"]) * np.conj(c * w["A"]) / np.maximum(np.abs(c * w["A"]) ** 2, 1e-12))[drive]
    spin = w["good"] & (np.abs(w["A"]) < SPIN_M) & (np.abs(w["turn"]) > SPIN_RAD) & (w["left"] * w["right"] < 0)
    by_wheels = np.abs(w["right"] - w["left"])[spin] / d["profile"].track_width_m
    long = windows(d, 10.0, 5.0, end, yaw)
    moved = long["good"] & (long["path"] > 0.05)
    return dict(drift=drift, travel=share.real * abs(c), across=np.abs(share.imag), metres=np.abs(w["A"])[drive], made=np.abs(w["turn"])[spin] / by_wheels,
                creep=np.abs(w["D"] - (c * w["A"] + b * w["B"]))[spin], turned=np.abs(w["turn"])[spin], blind=np.abs(long["D"] - (c * long["A"] + b * long["B"]))[moved])


def measures(s: dict, i=slice(None), j=slice(None), k=slice(None)) -> dict:
    """The measures of the module's text, over the driving seconds `i`, the turning seconds `j` and the 10 s stretches `k`."""
    travel, across, metres, made = s["travel"][i], s["across"][i], s["metres"][i], s["made"][j]
    mid, out = float(np.median(travel)) if len(travel) else math.nan, {}
    if len(travel) >= 5:
        out.update(travel=mid, spread_pct=100 * 1.48 * float(np.median(np.abs(travel - mid))) / mid, short_pct=100 * float(np.mean(travel < 0.9 * mid)),
                   sideways_cm_m=100 * float(np.sum(across * metres) / metres.sum()))
    if len(made) >= 5:
        out.update(turn=float(np.median(made)), turn_spread_pct=100 * 1.48 * float(np.median(np.abs(made - np.median(made))) / np.median(made)),
                   creep_cm_turn=100 * float(s["creep"][j].sum() / s["turned"][j].sum() * 2 * math.pi))
    if len(s["blind"][k]):
        out["blind_10s_cm"] = 100 * float(np.median(s["blind"][k]))
    return out


def runs_of(flag: np.ndarray, least: int) -> list:
    """(first, one past the last) of every run of `least` or more True in a row."""
    edges = np.flatnonzero(np.diff(np.concatenate([[False], flag, [False]]).astype(int)))
    return [(a, b) for a, b in zip(edges[::2], edges[1::2]) if b - a >= least]


def stalls_video(d: dict, end: float | None, step: float = 0.25) -> list:
    """(seconds after Start, how long, cm the wheels turned) of every stall the video shows."""
    truth = d["truth"]
    t = np.arange(max(0.0, truth.t[0]), min(truth.t[-1], d["ts"][-1], end or math.inf) - step, step)
    wheels = (np.interp(t + step, d["ts"], d["left"]) - np.interp(t, d["ts"], d["left"]) + np.interp(t + step, d["ts"], d["right"]) - np.interp(t, d["ts"], d["right"])) / 2
    seen = np.abs(at(t + step, truth.t, truth.xy @ [1, 1j]) - at(t, truth.t, truth.xy @ [1, 1j]))
    turn = np.interp(t + step, d["ti"], d["yaw"]) - np.interp(t, d["ti"], d["yaw"])
    stall = (np.abs(wheels) > STALL_MPS * step) & (seen < STALL_SHARE * np.abs(wheels)) & (np.abs(turn) < math.radians(8) * step)
    return [(float(t[a]), (b - a) * step, 100 * float(np.abs(wheels[a:b]).sum())) for a, b in runs_of(stall, round(STALL_S / step))]


def stalls_imu(d: dict, end: float | None, step: float = 0.5) -> list:
    """The same by the IMU alone: no video needed."""
    t = np.arange(0.0, min(d["ts"][-1], d["ti"][-1], end or math.inf) - step, step)
    left, right = (np.interp(t + step, d["ts"], d[k]) - np.interp(t, d["ts"], d[k]) for k in ("left", "right"))
    pushed, edges = d["accel"] @ d["forward"], np.searchsorted(d["ti"], np.concatenate([t, [t[-1] + step]]))
    unrest = np.array([np.std(pushed[a:b]) if b - a >= 15 else math.nan for a, b in zip(edges[:-1], edges[1:])])
    quiet = (np.abs(left + right) / 2 > QUIET_MPS * step) & (left * right > 0) & (unrest < QUIET_MS2)
    return [(float(t[a]), (b - a) * step, 100 * float(np.abs(left + right)[a:b].sum() / 2)) for a, b in runs_of(quiet, QUIET_N)]


def shaking(d: dict, end: float | None) -> tuple:
    speed = np.abs(np.gradient(np.interp(d["ti"], d["ts"], d["left"]), d["ti"])) + np.abs(np.gradient(np.interp(d["ti"], d["ts"], d["right"]), d["ti"]))
    driving = (speed > 0.02) & (d["ti"] > 0) & (d["ti"] < (end or math.inf))
    off = d["gyro"] - d["up"] * np.einsum("ij,ij->i", d["gyro"], d["up"])[:, None]
    return (math.degrees(float(np.sqrt(np.mean(np.sum(off[driving] ** 2, axis=1))))), float(np.std(np.einsum("ij,ij->i", d["accel"], d["up"])[driving]))) if driving.any() else (math.nan, math.nan)


def said(events: list) -> str:
    return f"{len(events)}" + (" (" + ", ".join(f"{t:.0f} s for {s:.1f} s, {cm:.0f} cm of wheel" for t, s, cm in events) + ")" if events else "")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("runs", nargs="+", help="<run> or <run>:<end s>")
    ap.add_argument("--old", nargs="*", default=[], help="runs on the wheels to compare with")
    a = ap.parse_args()
    old = {}
    for spec in [*a.old, *a.runs]:
        run, _, end = spec.partition(":")
        end = float(end) if end else None
        d = load(run)
        shake = shaking(d, end)
        print(f"{run}: stalls by the IMU {said(stalls_imu(d, end))}; shaking {shake[0]:.1f} deg/s, up and down {shake[1]:.3f} m/s2; IMU {1 / np.median(np.diff(d['ti'])):.0f} a second")
        if d["truth"] is None:
            print("  not filmed: no more can be said")
            continue
        s = seconds(d, end)
        m = measures(s)
        print(f"  {len(s['travel'])} s of driving, {s['metres'].sum():.1f} m; {len(s['made'])} s of turning on the spot; the gyro drifted {s['drift']:+.1f} deg against the video")
        print("  " + "; ".join(f"{k} {v:.3f}" if k in ("travel", "turn") else f"{k} {v:.1f}" for k, v in m.items()))
        print(f"  stalls by the video {said(stalls_video(d, end))}")
        if spec in a.old:
            old[run] = s
            continue
        if not old:
            continue
        n = [len(s["travel"]), len(s["made"]), len(s["blind"])]
        got = {k: [] for k in LOOK.values()}
        for ref in old.values():        # every stretch of the old-wheel runs as long as this run, a quarter of it apart
            for first in range(0, len(ref["travel"]) - n[0], max(1, n[0] // 4)):
                share = first / len(ref["travel"])
                j, k = int(share * max(1, len(ref["made"]) - n[1])), int(share * max(1, len(ref["blind"]) - n[2]))
                for key, v in measures(ref, slice(first, first + n[0]), slice(j, j + n[1]), slice(k, k + n[2])).items():
                    if key in got:
                        got[key].append(v)
        if not next(iter(got.values())):
            print("  longer than the runs on the old wheels: not held against their stretches")
            continue
        print(f"  against {len(next(iter(got.values())))} stretches of the same length on the old wheels (less is better in each):")
        for name, key in LOOK.items():
            v = np.array(got[key])
            if key in m and len(v):
                print(f"    {name:12s} {m[key]:5.1f}   old {np.percentile(v, 10):4.1f} to {np.percentile(v, 90):4.1f}, {np.median(v):4.1f} in the middle; {100 * np.mean(v <= m[key]):3.0f}% of the old stretches as good or better")


if __name__ == "__main__":
    main()
