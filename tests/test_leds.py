"""LEDs flashing their words, read and placed with no clock shared; and the chain as the vine (rrv2/sensing/leds.py)."""
import math
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rrv2.emitters import schemes  # noqa: E402
from rrv2.robots.profiles import profile_for  # noqa: E402
from rrv2.sensing import beacons, leds, locate  # noqa: E402
from rrv2.sensing.cloud import chosen  # noqa: E402
from rrv2.sensing.mapping import FREE, OCC, UNKNOWN, MapConfig  # noqa: E402
from rrv2.sensing.pointcloud import READ_MS  # noqa: E402
from rrv2.sensing.team import shared_states, slam_make, slam_place, team  # noqa: E402

ROBOT = "aaaa00000001"      # no such robot: the Type A defaults
T0 = 1.8e9


def sensor_at(poses, amb, near) -> leds.Sensor:
    n = len(poses)
    s = leds.Sensor(ROBOT, 1, profile_for(ROBOT).tof_mounts[1], 10.0, T0 + 0.1 * np.arange(n), 100.0 * np.arange(n), amb, near)
    s.pose = np.asarray(poses, float)
    return s


def wall(y: float) -> leds.Grid:
    states = np.full((60, 60), UNKNOWN, np.uint8)
    grid = leds.Grid(states, -0.1, -0.1, 0.02)
    states[grid.cells(0.0, y)[0], :] = OCC
    return grid


TRUTH = np.array([[0.30, 0.50], [0.45, 0.50], [0.60, 0.50]])


def past_three_leds(patterns, dark_for: int = 0):
    """A robot standing at five places in front of three LEDs, 90 frames at each, every LED dark for the first
    `dark_for` frames: (the sensor, its poses)."""
    rng, truth = np.random.default_rng(3), TRUTH
    stood = [(0.20, 0.10), (0.45, 0.15), (0.72, 0.10), (0.33, 0.20), (0.58, 0.18)]
    poses = np.array([(x, y, math.atan2(0.5 - y, 0.45 - x)) for x, y in stood for _ in range(90)])
    mount = profile_for(ROBOT).tof_mounts[1]
    az, el = beacons.zone_angles(mount)
    n = len(poses)
    s = sensor_at(poses, np.zeros((n, 64)), np.full((n, 64), np.nan))
    eye = s.eyes()
    end = s.t - READ_MS / 1000
    emitter = end - rng.uniform(0, patterns.period)        # the emitter's clock: unknown to the reader
    amb = 20 + rng.normal(0, 3, (n, 64))
    for led, at in enumerate(truth):
        far = np.hypot(*(at - eye).T)
        off = np.hypot(beacons.wrap(az[None, :] - (np.arctan2(*(at - eye).T[::-1]) - poses[:, 2])[:, None]), el[None, :] - np.arctan2(0.05 - mount.z_m, far)[:, None])
        amb += (leds.BRIGHT_K / far ** 2 * patterns.share(led, emitter - 0.1, emitter) * (np.arange(n) >= dark_for))[:, None] * np.exp(-off ** 2 / (2 * math.radians(3.0) ** 2))
    s.amb = np.maximum(amb, 0)
    return s, poses


def test_words_are_read_and_placed_with_no_clock():
    patterns, truth = beacons.Patterns.of_scheme(schemes.build("words", range(3))), TRUTH
    s, poses = past_three_leds(patterns)
    eye = s.eyes()
    reading = beacons.read([s], patterns)
    assert len(reading.named) >= 6
    for c in reading.named:
        toward = np.median(c["az"][c["lit"]])
        i = c["i"][c["lit"]][0]
        assert c["read"]["led"] == int(np.argmin(np.abs(beacons.wrap(np.arctan2(*(truth - eye[i]).T[::-1]) - toward))))
    timeline = leds.Timeline.of_reading(reading, s.t[0], s.t[-1])
    assert timeline.source == "read from the light"
    leds.light([s], timeline)
    seen = leds.stands(leds.sightings(s, timeline))
    assert all(len(seen[led]) >= 3 for led in range(3))
    trail = leds.Trail(s.ms, poses)
    places, rests = leds.place(seen, [0, 1, 2], wall(0.5), {ROBOT: trail}, spacing=[0.15, 0.15])
    for led in range(3):
        assert math.dist(places[led].xy, truth[led]) < 0.04 and places[led].basis == "observed"
        assert places[led].sigma < 0.06


def test_nothing_is_placed_before_it_has_been_seen():
    patterns, dark_for = beacons.Patterns.of_scheme(schemes.build("words", range(3))), 180
    s, poses = past_three_leds(patterns, dark_for)
    locator, first = locate.Locator(patterns, spacing=[0.15, 0.15]), {}
    for i in range(len(poses)):
        locator.frame(ROBOT, 1, s.mount, s.t[i], s.ms[i], s.hz, s.amb[i], s.near[i], poses[i])
        if i % 10 == 9:
            out = locator.update([dict(name="shared", grid=wall(0.5), robots={ROBOT: np.zeros((0, 4))})])[0]
            for led, p in out["places"].items():
                if p.basis != "unsettled":
                    first.setdefault(led, i)
                    assert math.dist(p.xy, TRUTH[led]) < 0.06
    assert set(first) == {0, 1, 2}
    assert min(first.values()) >= dark_for + patterns.period * s.hz        # a word has to have gone by first
    assert len(out["chains"]) == 1 and len(out["chains"][0]) == 3 and out["tube"].any()


def stand(led, eye, at, t=0.0):
    d = np.subtract(at, eye)
    return leds.Stand(led, ROBOT, 1, np.array(eye, float), math.atan2(d[1], d[0]), 0.0, leds.BRIGHT_K / float(d @ d), math.nan, 50, 0.0, t)


def test_an_led_never_seen_is_placed_only_between_two_that_were():
    seen = {led: [stand(led, eye, at) for eye in ((at[0] - 0.1, 0.1), (at[0] + 0.2, 0.2))] for led, at in ((1, (0.30, 0.5)), (3, (0.60, 0.5)))}
    trail = leds.Trail(np.arange(4.0), np.array([[0.2, 0.1, 0], [0.5, 0.2, 0], [0.5, 0.1, 0], [0.8, 0.2, 0]]))
    places, _ = leds.place(seen, [0, 1, 2, 3, 4], wall(0.5), {ROBOT: trail}, spacing=[0.15] * 4)
    assert {led: p.basis for led, p in places.items()} == {1: "observed", 2: "derived", 3: "observed"}
    assert math.dist(places[2].xy, (0.45, 0.5)) < 0.04 and math.dist(places[1].xy, (0.30, 0.5)) < 0.04
    assert leds.place({}, [0, 1, 2], wall(0.5), {ROBOT: trail})[0] == {}
    assert [len(c) for c in leds.chains(places, [0, 1, 2, 3, 4])] == [3]


def test_two_maps_are_laid_on_each_other_by_the_leds_both_observed():
    turn, shift = 2.1, np.array([0.7, -1.2])
    c, s = math.cos(turn), math.sin(turn)
    place = lambda led, xy: leds.Place(led, np.array(xy), np.eye(2) * 0.02 ** 2, True, 3, 90, 40.0, 0.5, 300.0, "observed")      # noqa: E731
    theirs = {led: place(led, xy) for led, xy in enumerate(((0.1, 0.2), (0.25, 0.2), (0.38, 0.28)))}
    ours = {led: place(led, np.array([[c, -s], [s, c]]) @ p.xy + shift) for led, p in theirs.items()}
    assert np.allclose(locate.lay(theirs, ours), (*shift, turn))
    assert locate.lay({0: theirs[0]}, ours) is None
    ours[1].xy = ours[1].xy + 0.3
    assert locate.lay(theirs, ours) is None


def test_the_chain_flags_what_is_behind_it():
    mount = profile_for(ROBOT).tof_mounts[1]
    az, el = beacons.zone_angles(mount)
    level = int(np.argmin(np.hypot(az, el - 0.02)))        # the zone that looks straight ahead, just above level
    near = np.full((2, 64), np.nan)
    near[0, level], near[1, level] = 400, 850           # mm: short of the chain, and well beyond it
    s = sensor_at([(0.5, 0.0, math.pi / 2)] * 2, np.zeros((2, 64)), near)
    chain, grid = np.array([[0.3, 0.5], [0.5, 0.5], [0.7, 0.5]]), wall(0.9)
    corridor = leds.Corridor(grid, [chain], tube_m=0.12)
    behind = corridor.add(grid, s)
    assert not behind[0].any() and behind[1, level] and behind[1].sum() == 1
    tube = leds.strip(grid, chain, np.array([[0.5, 0.0], [0.6, 0.0]]), 0.12)
    assert tube[grid.cells(0.5, 0.56)[:2]] and not tube[grid.cells(0.5, 0.40)[:2]]
    states, _ = corridor.corrected(grid, tube)
    assert corridor.flagged_returns == 1 and (states[tube] == OCC).all()


def test_a_frame_with_two_targets_gives_the_strongest_usable():
    dist, status = [[900, 400]] * 64, [[5, 9]] * 64
    dist[3], status[3] = [900, 400], [255, 5]
    assert leds.ranges(dict(dist=dist, status=status))[2:4].tolist() == [900.0, 400.0]
    assert [chosen(dict(dist=dist, status=status, sigma=[[1, 2]] * 64), z) for z in (2, 3)] == [1, 2]


def test_maps_made_ahead_and_added_to_equal_maps_made_at_once():
    poses = {ROBOT: (0.0, 0.0, 0.0), "aaaa00000002": (0.0, 0.0, 0.0)}
    mappers = team(poses, MapConfig(size_m=2.0), placement="unknown")
    for rid, m in mappers.items():
        m.live.log += [("disc", 0.1 * k, 0.0, 0.05, 1000.0 * k) for k in range(5)]
    knots = [[0.0, 0.2, 0.1, 0.3], [4000.0, 0.25, 0.1, 0.35]]
    solution = dict(version=1, revision=1, geometry_changed=True, robots={
        rid: dict(knots=knots, covariances=np.zeros((2, 3, 3)).tolist(), component=ROBOT) for rid in poses})
    part = slam_make(mappers, solution, {rid: m.live.log[:3] for rid, m in mappers.items()})
    slam_place(mappers, solution, part)
    ahead = shared_states(mappers)[0].copy()
    slam_place(mappers, solution)
    assert (ahead == shared_states(mappers)[0]).all() and (ahead == FREE).any()


def test_an_led_carried_aside_is_placed_where_it_is_now():
    grid = wall(0.5)
    grid.states[grid.cells(0.0, 0.64)[0], :] = OCC
    eyes, before, after = ((0.2, 0.1), (0.5, 0.15), (0.8, 0.1)), {0: (0.30, 0.5), 1: (0.45, 0.5), 2: (0.60, 0.5)}, {0: (0.30, 0.5), 1: (0.43, 0.64), 2: (0.56, 0.64)}
    seen = {led: [stand(led, eye, at[led], t + 10 * k) for t, at in ((0.0, before), (200.0, after)) for k, eye in enumerate(eyes)] for led in before}
    trail = {ROBOT: leds.Trail(np.arange(3.0), np.array([[*eye, 0.0] for eye in eyes]))}
    places, rests = leds.place(seen, [0, 1, 2], grid, trail, spacing=[0.17, 0.15])
    assert set(rests["moved"]) == {1, 2} and all(20 < t < 200 for t in rests["moved"].values())
    assert all(math.dist(places[led].xy, after[led]) < 0.03 for led in after)
    still = {led: stood[:3] for led, stood in seen.items()}
    assert leds.place(still, [0, 1, 2], grid, trail, spacing=[0.15, 0.15])[1]["moved"] == {}


def test_the_glow_of_a_near_led_in_another_sensor_is_not_a_sighting():
    near = dict(led=0, robot=ROBOT, sensor=1, t=5.0, ms=0.0, eye=np.zeros(2), az=0.0, el=0.0, rise=9000.0, range_m=math.nan, frames=40, edge=False)
    glow = dict(near, sensor=0, az=0.6, rise=120.0, t=5.4)
    assert [v.sensor for v in leds.stands([near, glow])[0]] == [1]
    assert len(leds.stands([near, dict(glow, t=60.0)])[0]) == 2

