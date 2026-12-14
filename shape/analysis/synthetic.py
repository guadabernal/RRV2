"""A pretend capture with a known answer, to check shape/analysis/vine.py against.

    python shape/analysis/synthetic.py --scheme sequence|codes|together|binary [--leds 6] [--out <file.jsonl.gz>]

A walled arena, 1.5 x 1.2 m, with a vine in the middle of it: a gently curved tube, 5 cm across, lying on the
floor, with IR LEDs along its sides at known places. One robot stands, spins, then drives a loop round the vine,
stopping to turn, go up to it and look, and turning in place at the corners with a wall 10 to 15 cm from its sensors.
What it sends is made as the real packets are, in the dicts rrv2/link/fleet.py's unpack_* give, so
dust/analysis/replay.py's `replay` rebuilds its path and the map from them:
  - STATE (20 Hz): encoder counts from the wheels' travel
  - IMU (50 Hz): the board on edge as on the Type A robots (x left, y up, z forward), heading drifting a little
  - ToF (3 sensors, 10 Hz each): every zone's range from casting its ray against the walls, the floor and the
    tube; ambient = a small noisy background, more near a wall, + each LED that is on, in view and not hidden,
    falling with the square of its distance and with the angle it is seen at, spread over a blob of 2 to 5
    zones. A few zones show the light a frame late, as the real sensors do. A lit zone often has no range.
  - own reflections: turning with a wall close by, a zone now and then jumps 1100 to 1500 kcps/SPAD for one
    frame: the false pulses of 2026-11-23
The emitter records (`snapshot`, `scheme`, `start`, `state`) and the vine's layout (`vine`, with every LED's
true place and the tube's path) are written as web/ will write them; the emitter's clock is `--lag` early, for
vine.py to find. A `synthetic` record holds what else is true (the reflections, the lag). The mission is
"manual". Captures go to shape/data/synthetic/, never to shape/data/runs/. Needs numpy and scipy.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict
import gzip
import json
import math
from pathlib import Path
import sys

import numpy as np
from scipy import ndimage
from scipy.spatial.transform import Rotation

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from rrv2.link.fleet import IMU, STATE, TOF  # noqa: E402
from rrv2.robots.profiles import profile_for  # noqa: E402
from rrv2.sensing.ir import FRAMES  # noqa: E402
from rrv2.sensing.pointcloud import FOV_DEG, POSE_LAG_MS, READ_MS, rotation, zone_rays  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "data" / "synthetic"
ROBOT = "aaaa00000001"          # no such robot: it gets the Type A defaults
ARENA_M = (1.5, 1.2)
TUBE_R = 0.025                  # the vine: 5 cm across
LOOP = ((0.18, 0.18), (1.32, 0.18), (1.32, 1.02), (0.18, 1.02))   # the corners the robot drives round, counter-clockwise
SPEED_MPS, TURN_DPS = 0.10, 45.0
LED_KCPS_M2 = 750.0             # an LED seen square on from 1 m: 3000 kcps/SPAD from 0.5 m, as the runs of 2026-11-23
BLOB_ZONES = 0.55               # the blob's spread, in zones (one standard deviation)
LATE_ZONES = (12, 37, 44, 60)   # zones that show the light a frame late
REFLECT_M = 0.16                # turning with a return nearer than this: an own reflection now and then
REFLECT_SHARE = 0.12            # ...in this share of such frames
GRID_M = 0.002                  # the tube's distance field is kept this fine


def vine_path(n: int = 200) -> np.ndarray:
    u = np.linspace(0, 1, n)
    return np.stack([0.42 + 0.66 * u, 0.60 + 0.07 * np.sin(1.5 * math.pi * u)], axis=1)


def along(path: np.ndarray, s) -> tuple[np.ndarray, np.ndarray]:
    """The points `s` metres along a path, and the path's left normal there."""
    d = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(path, axis=0).T))])
    xy = np.stack([np.interp(s, d, path[:, 0]), np.interp(s, d, path[:, 1])], axis=1)
    ahead = np.stack([np.interp(np.asarray(s) + 0.005, d, path[:, 0]), np.interp(np.asarray(s) + 0.005, d, path[:, 1])], axis=1)
    back = np.stack([np.interp(np.asarray(s) - 0.005, d, path[:, 0]), np.interp(np.asarray(s) - 0.005, d, path[:, 1])], axis=1)
    t = (ahead - back) / np.linalg.norm(ahead - back, axis=1, keepdims=True)
    return xy, np.stack([-t[:, 1], t[:, 0]], axis=1)


class World:
    """The arena as a distance field: how far any point is from the nearest wall, floor or tube."""

    def __init__(self, path: np.ndarray):
        nx, ny = int(ARENA_M[0] / GRID_M) + 1, int(ARENA_M[1] / GRID_M) + 1
        gx, gy = np.meshgrid(np.arange(nx) * GRID_M, np.arange(ny) * GRID_M)
        p, a, b = np.stack([gx, gy], axis=-1)[:, :, None], path[None, None, :-1], path[None, None, 1:]
        t = np.clip(((p - a) * (b - a)).sum(-1) / ((b - a) ** 2).sum(-1), 0, 1)
        self.flat = np.linalg.norm(p - (a + t[..., None] * (b - a)), axis=-1).min(axis=-1)      # to the tube's centreline, on the floor

    def distance(self, p: np.ndarray) -> np.ndarray:
        x, y = np.clip(p[:, 0], 0, ARENA_M[0]), np.clip(p[:, 1], 0, ARENA_M[1])
        flat = ndimage.map_coordinates(self.flat, [y / GRID_M, x / GRID_M], order=1, mode="nearest")
        tube = np.hypot(flat, p[:, 2] - TUBE_R) - TUBE_R
        walls = np.minimum(np.minimum(p[:, 0], ARENA_M[0] - p[:, 0]), np.minimum(p[:, 1], ARENA_M[1] - p[:, 1]))
        return np.minimum(np.minimum(tube, walls), p[:, 2])

    def cast(self, origin: np.ndarray, unit: np.ndarray, most=None) -> np.ndarray:
        """How far each ray goes before it meets something (or `most`, for rays to a known point)."""
        reach = np.zeros(len(origin))
        most = np.full(len(origin), 4.0) if most is None else most
        for _ in range(80):
            d = self.distance(origin + reach[:, None] * unit)
            reach = np.minimum(reach + np.where(d > 0.0005, d, 0.0), most)
        return reach


def drive() -> np.ndarray:
    """The robot's true pose every millisecond: (N, 5) x, y, heading, distance driven, turned."""
    x, y = LOOP[0]
    rows, state = [], [x, y, 0.0, 0.0, 0.0]

    def stand(seconds):
        rows.extend([tuple(state)] * int(seconds * 1000))

    def turn(deg):
        for _ in range(int(abs(deg) / TURN_DPS * 1000)):
            step = math.radians(math.copysign(TURN_DPS, deg)) / 1000
            state[2] += step
            state[4] += step
            rows.append(tuple(state))

    def forward(to):
        for _ in range(int(math.hypot(to[0] - state[0], to[1] - state[1]) / SPEED_MPS * 1000)):
            state[0] += SPEED_MPS / 1000 * math.cos(state[2])
            state[1] += SPEED_MPS / 1000 * math.sin(state[2])
            state[3] += SPEED_MPS / 1000
            rows.append(tuple(state))

    def creep(metres):          # straight on, or straight back
        for _ in range(int(abs(metres) / SPEED_MPS * 1000)):
            step = math.copysign(SPEED_MPS, metres) / 1000
            state[0], state[1], state[3] = state[0] + step * math.cos(state[2]), state[1] + step * math.sin(state[2]), state[3] + step
            rows.append(tuple(state))

    def look(seconds, nearer):  # turn to face the vine, go up to it (a 5 cm tube is mapped only from near), stand, come back
        turn(90), creep(nearer), stand(seconds), creep(-nearer), turn(-90)

    stand(2.5), turn(360), stand(0.5)
    forward((0.55, 0.18)), look(10, 0.17), forward((0.95, 0.18)), look(10, 0.17), forward(LOOP[1]), turn(90)
    forward((1.32, 0.60)), look(4, 0.08), forward(LOOP[2]), turn(90)
    forward((0.95, 1.02)), look(10, 0.17), forward((0.55, 1.02)), look(10, 0.17), forward(LOOP[3]), turn(90)
    forward((0.18, 0.60)), look(4, 0.08), forward(LOOP[0]), turn(90), stand(1.0)
    return np.array(rows)


def scheme_of(name: str, leds: list[int], rng) -> dict:
    if name == "sequence":
        params = dict(on_ms=300, off_ms=100)
        steps = [step for k in leds for step in ([1 << k, params["on_ms"]], [0, params["off_ms"]])]
        return dict(name=name, params=params, leds=leds, steps=steps, repeat=0, cycle_ms=sum(ms for _, ms in steps))
    if name == "together":
        params, mask = dict(on_ms=300, off_ms=300), sum(1 << k for k in leds)
        return dict(name=name, params=params, leds=leds, steps=[[mask, 300], [0, 300]], repeat=0, cycle_ms=600)
    if name == "codes":
        frames = list(FRAMES)
        while len(frames) < len(leds):      # more of the same make: sync 111, 0, ten bits of even parity with no 111, 0
            payload = "".join(rng.choice(["0", "1"], 10))
            frame = "1110" + payload + "0"
            if payload.count("1") % 2 == 0 and "111" not in payload and all(sum(a != b for a, b in zip(frame, f)) >= 4 for f in frames):
                frames.append(frame)
        params, codes = dict(bit_ms=300), {str(k): frames[i] for i, k in enumerate(leds)}
        steps = [[sum(1 << k for k in leds if codes[str(k)][bit] == "1"), params["bit_ms"]] for bit in range(len(frames[0]))]
        return dict(name=name, params=params, leds=leds, steps=steps, repeat=0, cycle_ms=sum(ms for _, ms in steps), codes=codes)
    if name == "binary":        # as rrv2/emitters/schemes.py: all on once, then a flash for each bit of the LED's number, from 1
        params, width = dict(on_ms=300, off_ms=200), (max(leds) + 1).bit_length()
        codes = {str(k): "1" + f"{k + 1:0{width}b}" for k in leds}
        steps = [step for bit in range(width + 1)
                 for step in ([sum(1 << k for k in leds if codes[str(k)][bit] == "1"), params["on_ms"]], [0, params["off_ms"]])]
        return dict(name=name, params=params, leds=leds, steps=steps, repeat=0, cycle_ms=sum(ms for _, ms in steps), codes=codes)
    raise SystemExit(f"no such scheme: {name}")


def lit_share(changes, mask_bit: int, t0: np.ndarray, t1: np.ndarray) -> np.ndarray:
    """The share of each stretch t0..t1 an LED is on, from the emitter's (time, mask) changes."""
    t = np.array([c[0] for c in changes] + [changes[-1][0] + 1e6])
    on = np.array([bool(c[1] & mask_bit) for c in changes], float)
    total = np.concatenate([[0.0], np.cumsum(on * np.diff(t))])
    return (np.interp(t1, t, total) - np.interp(t0, t, total)) / (t1 - t0)


def make(scheme_name: str, n_leds: int, seed: int, lag_s: float, uneven: bool) -> list[dict]:
    rng = np.random.default_rng(seed)
    profile = profile_for(ROBOT)
    path = vine_path()
    world = World(path)
    length = float(np.hypot(*np.diff(path, axis=0).T).sum())
    s = np.linspace(0.07, length - 0.07, n_leds)
    if uneven:      # the gaps grow from 0.6 to 1.4 of the even one, base to tip
        s = s[0] + np.concatenate([[0.0], np.cumsum(np.linspace(0.6, 1.4, n_leds - 1))]) * (s[-1] - s[0]) / (n_leds - 1)
    sides = np.where(np.arange(n_leds) % 2 == 0, 1.0, -1.0)       # left, right, left, ...
    centre, normal = along(path, s)
    led_xy = centre + (sides * (TUBE_R + 0.003))[:, None] * normal
    led_out = np.column_stack([sides[:, None] * normal, np.zeros(n_leds)])      # the way each LED faces
    led_at = np.column_stack([led_xy, np.full(n_leds, TUBE_R)])
    channels = list(range(n_leds))

    true = drive()
    T0, UP0 = 1.8e9, 60000                      # PC time and robot uptime (ms) when the robot's record begins
    clock = T0 - UP0 / 1000                     # PC time less robot uptime, seconds
    end_s = len(true) / 1000
    pose = lambda ms: true[np.clip(np.asarray(ms, int) - UP0, 0, len(true) - 1)]       # noqa: E731

    # The emitter: its scheme over and over, from 2 s before the robot's record.
    scheme = scheme_of(scheme_name, channels, rng)
    changes, t, step, cycle = [], T0 - 2.0, 0, 0
    while t < T0 + end_s + 1:
        mask, ms = scheme["steps"][step]
        changes.append((t, mask, step, cycle))
        t, step = t + ms / 1000, step + 1
        if step == len(scheme["steps"]):
            step, cycle = 0, cycle + 1

    records = [dict(host_time=T0 - 3.0, event="host", code="synthetic"),
               dict(host_time=T0 - 3.0, event="hello", robot_id=ROBOT, session_id=1, build="synthetic", capabilities=15,
                    calibration=profile.version, profile=asdict(profile)),
               dict(host_time=T0 - 3.0, event="emitter", action="snapshot", leds=max(8, n_leds), scheme=None, running=False,
                    on=[], mask=0, offset_s=0.0, rtt_ms=2.0, driver=dict(name="synthetic")),
               dict(host_time=T0 - 2.5, event="vine", layout=dict(
                   name="synthetic", material="fabric", diameter_m=2 * TUBE_R, note="made by shape/analysis/synthetic.py",
                   leds=[dict(id=k + 1, channel=k, s_m=round(float(s[k]), 4), side="left" if sides[k] > 0 else "right",
                              height_m=TUBE_R, xy=[round(float(v), 4) for v in led_xy[k]]) for k in channels],
                   path=[[round(float(v), 4) for v in p] for p in path[::8]])),
               dict(host_time=T0 - 2.2, event="emitter", action="scheme", scheme=scheme),
               dict(host_time=T0 - 2.0, event="emitter", action="start")]
    records += [dict(host_time=when - lag_s, event="emitter", action="state", on=[k for k in channels if mask >> k & 1],
                     mask=mask, mega_ms=int(round((when - T0 + 2.0) * 1000)), step=step, cycle=cycle,
                     arrived=when - lag_s + 0.004, source="sequence") for when, mask, step, cycle in changes]
    records.append(dict(host_time=T0, event="mission", phase="manual", robots=[ROBOT],
                        start_poses={ROBOT: [LOOP[0][0], LOOP[0][1], 0.0]}, placement="approximate", ir_mode="off",
                        ir_gate=False, ir_min_rise=1000.0, experiment=dict(label="synthetic", note=scheme_name)))

    packets = []        # (uptime ms, kind, data)
    metres = math.pi * profile.wheel_diameter_m
    for ms in range(UP0, UP0 + len(true), 50):          # the pose a packet tells of runs POSE_LAG_MS late, as the robots' does
        x, y, heading, driven, turned = pose(ms - POSE_LAG_MS)
        left, right = driven - turned * profile.track_width_m / 2, driven + turned * profile.track_width_m / 2
        packets.append((ms, STATE, dict(encoder_left=int(round(left / metres * profile.counts_per_rev_left)),
                                        encoder_right=int(round(right / metres * profile.counts_per_rev_right)),
                                        pwm_left=0, pwm_right=0, rssi_dbm=-50, sensor_online=True, streaming=True,
                                        free_heap_bytes=240000, tof_seq=(ms - UP0) // 100)))
    board = Rotation.from_matrix([[0, 0, 1], [1, 0, 0], [0, 1, 0]])     # the board's x, y, z in the robot's axes: left, up, forward
    for n, ms in enumerate(range(UP0 + 7, UP0 + len(true), 20)):
        heading = pose(ms - POSE_LAG_MS)[2] + math.radians(0.02) * (ms - UP0) / 1000        # the IMU's heading drifts
        rate = (pose(ms - POSE_LAG_MS + 10)[2] - pose(ms - POSE_LAG_MS - 10)[2]) / 0.02
        quat = (Rotation.from_euler("z", heading) * board).as_quat()
        packets.append((ms, IMU, dict(seq=n, quat=[float(v) for v in quat],
                                      gyro_rads=[float(v) for v in np.array([0, rate, 0]) + rng.normal(0, 0.002, 3)],
                                      accel_ms2=[float(v) for v in np.array([0, 9.81, 0]) + rng.normal(0, 0.03, 3)], accuracy=3)))

    # ToF: every frame of every sensor at once.
    step = math.radians(FOV_DEG / 8)
    reflections = []
    for sensor, mount in sorted(profile.tof_mounts.items()):
        times = np.arange(UP0 + 100 + 33 * sensor, UP0 + len(true), 100)
        at = pose(times - READ_MS - 50)                                      # the middle of each frame's 100 ms
        c, sn = np.cos(at[:, 2]), np.sin(at[:, 2])
        eye = np.column_stack([at[:, 0] + c * mount.x_m - sn * mount.y_m, at[:, 1] + sn * mount.x_m + c * mount.y_m,
                               np.full(len(at), mount.z_m)])
        v = np.array([ray for ray, _ in zone_rays(mount, 8)])                 # body frame, the point at depth d is eye + d v
        world_v = np.stack([c[:, None] * v[:, 0] - sn[:, None] * v[:, 1], sn[:, None] * v[:, 0] + c[:, None] * v[:, 1],
                            np.broadcast_to(v[:, 2], (len(at), 64))], axis=-1)
        scale = np.linalg.norm(v, axis=1)
        reach = world.cast(np.repeat(eye, 64, axis=0), (world_v / scale[None, :, None]).reshape(-1, 3)).reshape(-1, 64)
        depth = reach / scale * 1000 * (1 + rng.normal(0, 0.006, reach.shape)) + rng.normal(0, 1.5, reach.shape)
        amb = 12 + 8 * rng.random(64)[None] + rng.normal(0, 3, reach.shape) + 250 * np.exp(-reach / 0.08)
        light = np.zeros_like(amb)
        R = np.array(rotation(mount))
        rows, cols = np.divmod(np.arange(64), 8)
        late = np.where(np.isin(np.arange(64), LATE_ZONES), 0.1, 0.0)
        for k in channels:
            to = led_at[k] - eye
            far = np.linalg.norm(to, axis=1)
            seen = world.cast(eye, to / far[:, None], far) >= far - 0.004
            facing = np.clip(-(to / far[:, None]) @ led_out[k], 0, None)
            body = np.stack([c * to[:, 0] + sn * to[:, 1], -sn * to[:, 0] + c * to[:, 1], to[:, 2]], axis=1) @ R   # in the sensor's frame
            ahead = body[:, 0] > 0.01
            row = np.arctan2(body[:, 1], np.maximum(body[:, 0], 1e-6)) / step + 3.5
            col = 3.5 - np.arctan2(body[:, 2], np.maximum(body[:, 0], 1e-6)) / step
            blob = np.exp(-((rows[None] - row[:, None]) ** 2 + (cols[None] - col[:, None]) ** 2) / (2 * BLOB_ZONES ** 2))
            read = clock + (times - READ_MS) / 1000
            share = np.stack([lit_share(changes, 1 << k, read - 0.1 - d, read - d) for d in (0.0, 0.1)], axis=1)
            share = np.where(late[None] > 0, share[:, 1:2], share[:, 0:1])
            light += (LED_KCPS_M2 * facing / far ** 2 * (seen & ahead))[:, None] * blob * share
        turning = np.abs(pose(times)[:, 2] - pose(times - 100)[:, 2]) > 0.01
        level = np.where(v[:, 2] >= 0, 1.0, np.inf)[None] * reach              # not the zones that look at the floor
        for f in np.flatnonzero(turning & (level.min(axis=1) < REFLECT_M) & (rng.random(len(times)) < REFLECT_SHARE)):
            zone = int(np.argmin(level[f]))
            amb[f, zone] += rng.uniform(1100, 1500)
            reflections.append([round(float(clock + times[f] / 1000 - T0), 2), "ABC"[sensor], zone])
        amb = np.maximum(amb + light, 0)
        blind = (light > 1000) & (rng.random(light.shape) < 0.4)             # a lit zone often gives no range
        for f, ms in enumerate(times):
            packets.append((int(ms), TOF, dict(
                sensor=sensor, seq=f + 1, esp_millis=int(ms), ranging_hz=10, resolution=64, targets_per_zone=1,
                amb=[int(a) for a in amb[f].round()], spads=[3840] * 64, ntgt=[0 if b else 1 for b in blind[f]],
                sig=[[200]] * 64, sigma=[[2]] * 64, dist=[[int(d)] for d in depth[f].round()],
                status=[[255 if b else 5] for b in blind[f]], refl=[[40]] * 64)))
    order = {STATE: 0, IMU: 1, TOF: 2}
    arrived = 0.0
    for seq, (ms, kind, data) in enumerate(sorted(packets, key=lambda p: (p[0], order[p[1]])), start=1):
        arrived = max(arrived + 1e-5, clock + ms / 1000 + 0.006 + float(rng.exponential(0.004)))     # in the order sent
        records.append(dict(host_time=arrived, robot_id=ROBOT, session_id=1, event="rx", kind=kind, seq=seq,
                            uptime_ms=ms, data=data))
    records.append(dict(host_time=T0 + end_s + 0.2, event="mission", phase="stopped", reason="synthetic"))
    records.append(dict(host_time=T0 + end_s + 0.3, event="synthetic", lag_s=lag_s, reflections=reflections,
                        leds={k + 1: [float(v) for v in led_xy[k]] for k in channels}))
    return sorted(records, key=lambda r: r["host_time"])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scheme", default="sequence", choices=("sequence", "codes", "together", "binary"))
    ap.add_argument("--leds", type=int, default=6, help="LEDs along the vine (default 6)")
    ap.add_argument("--uneven", action="store_true", help="space the LEDs unevenly: unison blinking can then tell the vine's ends apart")
    ap.add_argument("--lag", type=float, default=0.04, help="how early the emitter's records are, seconds (default 0.04)")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out", type=Path, help="the capture to write (default: shape/data/synthetic/<scheme>.jsonl.gz)")
    a = ap.parse_args()
    out = a.out or OUT / f"{a.scheme}.jsonl.gz"
    if out.resolve().parent == (OUT.parent / "runs").resolve():
        raise SystemExit("not into shape/data/runs/: that holds what the robots really did")
    records = make(a.scheme, a.leds, a.seed, a.lag, a.uneven)
    out.parent.mkdir(parents=True, exist_ok=True)
    with (gzip.open(out, "wt", encoding="utf-8") if out.suffix == ".gz" else out.open("w", encoding="utf-8")) as fh:
        for r in records:
            fh.write(json.dumps(r, separators=(",", ":")) + "\n")
    truth = next(r for r in records if r["event"] == "synthetic")
    print(f"wrote {out}: {len(records)} records, {a.leds} LEDs blinking '{a.scheme}', {len(truth['reflections'])} own reflections")


if __name__ == "__main__":
    main()
