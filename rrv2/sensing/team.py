"""Several robots, each with its Mapper (rrv2/sensing/mapper.py): their maps, the map they share, and
where each map lies in the shared frame. The website's mission (rrv2/explore/world.py) and
dust/analysis/replay.py both go through here.

The frames the robots' maps take also go, in the order they were taken, into one map they share
(rrv2/sensing/mapping.py). Each robot's clock is matched to the PC's by the packet that took least
time to arrive.

Where each robot was put down is known roughly (`placement="approximate"`), or not at all
("unknown": every robot then starts at its own origin). One pose graph for the team
(rrv2/sensing/slam.py) joins the robots' maps where their clean returns say they overlap, and
corrects each robot's pose over the whole run, not only where it started: in run 11_19_1924 ccac's
heading drifted as it drove, which no one shift and turn of its whole map can take out (the graph
took it out from a wrong start and from none, and only 1.4 of its 5 degrees from the start poses
entered: dust/data/notes.md). The lowest robot ID's first pose is the origin of the shared
frame; nothing takes its later poses as right. A map not yet joined stays the robot's own: the
shared map holds only the maps joined to the lowest ID's. `slam_snapshot`, `slam_solve` and
`slam_adopt` keep the slow solve apart from the packets; in a replay `slam_place` makes the
corrections the capture recorded, without solving.

The graph's step from one pose to the next is the Mapper's pose, its scan fixes included: the
graph does not see the wheels and the scans apart, and its uncertainties come from noise assumed,
not measured.

The earlier way, one fitted shift and turn per robot's map (`align`, `due`, `adopt`, `place`, with
rrv2/sensing/align.py), is kept to compare against (`dust/analysis/replay.py --align`): a team made
with `placement="legacy"` uses it, and so does a replay of a capture with no pose graph in it, which
lays each map where its robot was put down.
"""
from __future__ import annotations

import math

import numpy as np

from rrv2.link.fleet import TOF
from rrv2.sensing import align as fitting
from rrv2.sensing.mapper import FIX_NEAR_M, Mapper
from rrv2.sensing.mapping import FREE, LiveMap, MapConfig

PLACED = (0.10, math.radians(10.0))     # how well a robot is put down by hand: one standard deviation, metres and radians
FRONT_S = 5.0           # the front of a thing that grows: what appeared of it this shortly before the latest of it
ALIGN_S = 3.0           # how often the maps are fitted to each other again (the pose graph, or the earlier rigid fit)
ALIGN_DRIFT_DPS = 0.05  # a heading may have drifted this fast since the robot started (ccac: 5 degrees in the 100 s of run 11_19_1924)
ALIGN_BETTER = 0.95     # a new fit is taken when it is this much surer than the one the map is laid by

def team(start_poses: dict[str, tuple], cfg: MapConfig | None = None, placement: str = "approximate") -> dict[str, Mapper]:
    """A Mapper per robot, each starting at its pose (x, y, heading) in the frame they share. More than
    one robot: every frame and disc that goes into a robot's map also goes into one more map, the
    shared one, in the order the frames were taken. A robot alone needs none: its map is the shared map."""
    if placement == "unknown":
        start_poses = {rid: (0.0, 0.0, 0.0) for rid in start_poses}
    shared = LiveMap(cfg) if len(start_poses) > 1 else None
    mappers = {rid: Mapper(rid, cfg, pose) for rid, pose in start_poses.items()}
    for number, mapper in enumerate(mappers.values()):
        mapper.live.also, mapper.live.who = shared, number
    if mappers:
        mappers[min(mappers)].gauge = True
    if placement != "legacy":
        from rrv2.sensing.slam import Backend
        backend = Backend(placement)
        for rid, mapper in mappers.items():
            mapper.slam = backend
            mapper.live.fuse = mapper.gauge
            mapper.live.initial_covariance = (np.zeros((3, 3)) if mapper.gauge else
                np.diag([0.10 ** 2, 0.10 ** 2, math.radians(10) ** 2]) if placement == "approximate" else
                np.diag([math.inf, math.inf, math.inf]))
    else:
        for mapper in mappers.values():
            mapper.component = min(mappers)
    return mappers


def begin_gyros(mappers: dict[str, Mapper], start: dict):
    """In a replay: each robot's gyro as well known as it was at Start, if the mission's start record says (`gyro_bias`)."""
    for rid, (bias, doubt) in (start.get("gyro_bias") or {}).items():
        if rid in mappers:
            mappers[rid].heading.bias, mappers[rid].heading.doubt = bias, doubt


def feed(mappers: dict[str, Mapper], robot_id: str, kind: int, data: dict, uptime_ms: int, host_s: float | None = None):
    """One packet into its robot's map, the robots sharing a frame. rrv2/explore/world.py and replay() both call this."""
    mapper = mappers.get(robot_id)
    if mapper is not None:
        others = [(mapper.live.own(m.live.shared(m.live.pose)), m.profile.footprint_radius_m)
                  for rid, m in mappers.items() if rid != robot_id and
                  (mapper.slam is None or _can_mask_peer(mapper, m))]
        mapper.feed(kind, data, uptime_ms, others if kind == TOF else (), host_s)


def _can_mask_peer(ego: Mapper, peer: Mapper) -> bool:
    """Require a small *relative point* uncertainty before deleting a return.

    Ego yaw uncertainty moves a peer at a distance even when both centre
    position marginals are small. Without a calibrated cross-covariance model
    for masking, 2(C_ego + C_peer) bounds every possible cross correlation.
    Retaining a possible robot as an obstacle is safer than erasing a wall.
    """
    if ego.component != peer.component:
        return False
    a, b = ego.live.covariance_at(), peer.live.covariance_at()
    if not np.isfinite(a).all() or not np.isfinite(b).all():
        return False
    if max(np.diag(a)[:2]) >= 0.02 ** 2 or max(np.diag(b)[:2]) >= 0.02 ** 2:
        return False
    if min(np.linalg.eigvalsh(a).min(), np.linalg.eigvalsh(b).min()) < -1e-10:
        return False
    own, other = ego.live.shared(ego.live.pose), peer.live.shared(peer.live.pose)
    dx, dy = other[0] - own[0], other[1] - own[1]
    jac = np.array([[-1.0, 0.0, dy], [0.0, -1.0, -dx]])
    bound = 2.0 * (jac @ a @ jac.T + b[:2, :2])
    return float(np.linalg.eigvalsh(bound).max()) < 0.02 ** 2


def shared_states(mappers: dict[str, Mapper]):
    """The shared map of a `team`. Returns (states, nearest range each cell's returns came from)."""
    lives = [m.live for m in mappers.values()]
    if len(lives) == 1 and len(lives[0].corrections):
        return robot_states(next(iter(mappers.values())))
    shared = lives[0] if len(lives) == 1 else lives[0].also
    if shared is None:
        raise ValueError("several robots' maps with no shared map: make them with team()")
    return shared.states(), shared.near


def shared_changes(mappers: dict[str, Mapper], states: np.ndarray) -> list[dict]:
    """What has appeared on the shared map since it was first seen, and is there now (LiveMap.appeared), `states` the map
    as it is. Each patch: `cells` (K, 2) their middles, `at` (K,) when each appeared, `since` and `last`, the first and the
    latest of them, by the PC's clock, and `front`, the middle of what came in the last FRONT_S of its growth."""
    first = mappers[min(mappers)]
    if len(mappers) > 1:
        live, clock = first.live.also, 0.0
    else:
        live, clock = first._corrected_map[2] if first._corrected_map is not None and len(first.live.corrections) else first.live, first.clock or 0.0
    if live is None or not np.isfinite(live.new_at).any():
        return []
    patch, out = live.appeared(states), []
    for k in range(1, patch.max() + 1):
        iy, ix = np.nonzero(patch == k)
        at = live.new_at[iy, ix] + clock
        cells = np.column_stack([ix, iy]) * live.cfg.cell_m + live.origin + live.cfg.cell_m / 2
        out.append(dict(cells=cells, at=at, since=float(at.min()), last=float(at.max()), front=cells[at >= at.max() - FRONT_S].mean(axis=0)))
    return out


def evidence(mapper: Mapper):
    """What a robot's map is compared by (the earlier rigid fit, and replay's report): (its clean returns (N, 3), the centres (K, 2)
    of the cells it holds free), in the frame the team shares, laid as the map is now."""
    live = mapper.live
    if len(live.corrections):
        marks = []
        for entry in live.log:
            if entry[0] != "frame":
                continue
            _, pose, cloud, keep, _ = entry
            points = cloud.points[cloud.clean(keep, FIX_NEAR_M)]
            if not len(points):
                continue
            p = live.shared(pose, cloud.t_ms)
            xy, eye = live.to_world(points, p), live.to_world(cloud.origin[None], p)[0]
            marks.append(np.c_[xy, np.arctan2(xy[:, 1] - eye[1], xy[:, 0] - eye[0])])
        marks = fitting.thin(np.vstack(marks)) if marks else np.zeros((0, 3))
        state, _ = robot_states(mapper)
        iy, ix = np.nonzero(state == FREE)
        free = np.stack([live.origin + (ix + 0.5) * live.cfg.cell_m, live.origin + (iy + 0.5) * live.cfg.cell_m], axis=1)
        return marks, free
    marks = fitting.thin(np.vstack(mapper.returns)) if mapper.returns else np.zeros((0, 3))
    iy, ix = np.nonzero(live.states() == FREE)
    free = np.stack([live.origin + (ix + 0.5) * live.cfg.cell_m, live.origin + (iy + 0.5) * live.cfg.cell_m], axis=1)
    if live.anchor is not None:
        marks, free = fitting.moved(live.anchor, marks), fitting.moved(live.anchor, free)
    return marks, free


def drifted(mapper: Mapper) -> float:
    """How far a robot's heading may have drifted since its first clean return, radians."""
    return math.radians(ALIGN_DRIFT_DPS) * ((mapper.seen_ms[1] - mapper.seen_ms[0]) & 0xFFFFFFFF) / 1000 if mapper.seen_ms else 0.0


def due(mappers: dict[str, Mapper]) -> dict:
    """What `align` needs: robot ID -> (evidence, whether the others may be laid against it). Empty when no
    fit could still be better than the one a map is laid by: the drift alone is by now more than its doubt."""
    if not any(not m.gauge and (m.unsure is None or drifted(m) < m.unsure) for m in mappers.values()):
        return {}
    return {rid: (evidence(m), m.gauge or m.laid is not None, m.gauge) for rid, m in mappers.items()}


def align(given: dict) -> dict:
    """Where each robot's map lies in the shared frame, fitted against everything the robots laid in it
    already have seen (`given`: from `due`). Returns robot ID -> align.Fit for those there was enough to
    fit; a Fit's `move` is on top of how the map lies now. Slow (a second): call it without the lock."""
    fits = {}
    for rid, (ours, _, gauge) in sorted(given.items()):
        rest = [e for other, (e, laid, _) in given.items() if other != rid and laid]
        if not gauge and rest:
            fits[rid] = fitting.estimate((np.vstack([e[0] for e in rest]), np.vstack([e[1] for e in rest])), ours, PLACED)
    return {rid: fit for rid, fit in fits.items() if fit is not None}


def adopt(mappers: dict[str, Mapper], fits: dict) -> dict:
    """Lay each map by its fit if the fit is sure, and surer than the one the map is laid by, counting what
    the heading may have drifted by since the robot started. Returns robot ID -> its map's anchor, for the
    maps moved: what the capture records and `place` takes."""
    anchors = {}
    for rid, fit in fits.items():
        m = mappers[rid]
        age = ((m.seen_ms[1] - m.seen_ms[0]) & 0xFFFFFFFF) / 1000 if m.seen_ms else 0.0
        m.fit, unsure = (fit, age), math.hypot(fit.sigma[2], drifted(m))
        if fit.sure and (m.unsure is None or unsure < ALIGN_BETTER * m.unsure):
            anchors[rid], m.laid, m.unsure = fitting.then(fit.move, m.live.anchor or (0.0, 0.0, 0.0)), (fit, age), unsure
    if anchors:
        place(mappers, anchors)
    return anchors


def place(mappers: dict[str, Mapper], anchors: dict):
    """Lay each robot's map in the shared frame by its anchor (robot ID -> (x, y, turn), on top of where it was
    placed by hand), and make the shared map again from every robot's log, in the order the frames were taken."""
    for rid, anchor in anchors.items():
        mappers[rid].live.anchor = tuple(float(v) for v in anchor)
    lives = [m.live for m in mappers.values()]
    old = lives[0].also
    if old is None:
        return
    shared = LiveMap(old.cfg)
    entries = []
    for live in lives:
        when = -math.inf
        for k, entry in enumerate(live.log):        # a disc goes in with the frame before it
            when = entry[4] if entry[0] == "frame" else when
            entries.append((when, live.who, k, live, entry))
    for _, _, _, live, entry in sorted(entries, key=lambda e: e[:3]):
        if entry[0] == "frame":
            shared._integrate(live.shared(entry[1], entry[2].t_ms), entry[2], entry[3], live.who, entry[4])
        else:
            shared._disc(*live.shared((entry[1], entry[2], 0.0), entry[4])[:2], entry[3])
    for live in lives:
        live.also = shared


def slam_snapshot(mappers: dict[str, Mapper], finalize: bool = False):
    """What `slam_solve` needs, taken under World's lock: the logs as they stand (entries are never changed,
    only added). `finalize`: the run is over, so its last unfinished stretch counts too. None without a graph."""
    if not mappers:
        return None
    backend = next(iter(mappers.values())).slam
    if backend is None:
        return None
    robots = {rid: {"log": tuple(m.live.log), "latest_ms": m.live.poses[-1][0] if m.live.poses else 0.0,
                    "start": m.live.start, "finalize": finalize} for rid, m in mappers.items()}
    return backend, robots


def slam_solve(snapshot):
    """Solve the pose graph for a `slam_snapshot`. Slow (up to seconds): call it without the lock."""
    return snapshot[0].solve(snapshot[1]) if snapshot is not None else {}


def slam_adopt(mappers: dict[str, Mapper], solution: dict, made=None):
    """Take a solve's corrections (`slam_place`), and return them: what the capture records."""
    if solution:
        slam_place(mappers, solution, made)
    return solution


def _replay_corrected(live, target, who=None, start=0):
    """Put a map's log from entry `start` on into `target`, each entry laid by its own correction."""
    for e in live.log[start:]:
        if e[0] == "frame":
            target._integrate(live.shared(e[1], e[2].t_ms), e[2], e[3], who, e[4] if who is not None else e[2].t_ms / 1000)
        else:
            target._disc(*live.shared((e[1], e[2], 0.0), e[4])[:2], e[3])


def robot_states(mapper: Mapper):
    """(states, nearest range) of one robot's own map, laid as its corrected trail is: remade from its log
    when the corrections change, and added to as the log grows. The map itself when there is nothing to correct."""
    live = mapper.live
    if ((not len(live.corrections) or np.all(np.abs(live.corrections[:, 1:]) < 1e-12)) and
            (live.anchor is None or np.all(np.abs(live.anchor) < 1e-12))):
        return live.states(), live.near
    key = (live.revision, live.anchor)
    cached = mapper._corrected_map
    if cached is None or cached[0] != key:
        rendered = LiveMap(live.cfg)
        _replay_corrected(live, rendered)
    else:
        rendered = cached[2]
        _replay_corrected(live, rendered, start=cached[1])
    mapper._corrected_map = key, len(live.log), rendered
    return rendered.states(), rendered.near


def _laid(knots: np.ndarray, pose, ms) -> tuple:
    """A pose of a robot's own map at its uptime `ms`, laid by `knots` (K, 4): uptime, x, y and the turn, unwrapped."""
    if not len(knots):
        return tuple(pose)
    ax, ay, turn = (float(np.interp(ms, knots[:, 0], knots[:, j])) for j in (1, 2, 3))
    c, s = math.cos(turn), math.sin(turn)
    return c * pose[0] - s * pose[1] + ax, s * pose[0] + c * pose[1] + ay, pose[2] + turn


def slam_make(mappers: dict[str, Mapper], solution: dict, logs: dict | None = None, onto=None):
    """The shared map and each robot's own, made from the robots' logs with every entry laid by its correction in
    `solution`. It changes nothing the mappers hold, so it can run without the lock: `logs` (robot ID -> its log as
    it stood). `onto`: what an earlier call made, to add the entries logged since to. Returns (shared map or None
    for a robot alone, robot ID -> its map, robot ID -> how many entries of its log are in)."""
    root, robots = min(mappers), solution.get("robots", {})
    on = {rid: str(robots[rid]["component"]) if rid in robots else m.component for rid, m in mappers.items()}
    if onto is None:
        onto = (LiveMap(mappers[root].live.cfg) if len(mappers) > 1 else None, {rid: LiveMap(m.live.cfg) for rid, m in mappers.items()},
                dict.fromkeys(mappers, 0))
    shared, individual, counts = onto
    entries, knots = [], {}
    for rid, m in mappers.items():
        k = np.asarray(robots[rid]["knots"], float).reshape(-1, 4).copy() if rid in robots else m.live.corrections.copy()
        k[:, 3] = np.unwrap(k[:, 3])
        knots[rid] = k
        log, when = (logs or {}).get(rid, m.live.log), -math.inf
        for i, e in enumerate(log):         # a disc goes in with the frame before it
            when = e[4] if e[0] == "frame" else when
            if i >= counts[rid]:
                entries.append((when, m.live.who, i, rid, e))
        counts[rid] = len(log)
    for _, who, _, rid, e in sorted(entries, key=lambda item: item[:3]):
        fused = shared is not None and on[rid] == on[root]      # only maps joined to the lowest ID's go into the shared map
        if e[0] == "frame":
            at = _laid(knots[rid], e[1], e[2].t_ms)
            if fused:
                shared._integrate(at, e[2], e[3], who, e[4])
            individual[rid]._integrate(at, e[2], e[3], at=e[2].t_ms / 1000)
        else:
            at = _laid(knots[rid], (e[1], e[2], 0.0), e[4])
            if fused:
                shared._disc(*at[:2], e[3])
            individual[rid]._disc(*at[:2], e[3])
    return shared, individual, counts


def slam_place(mappers: dict[str, Mapper], solution: dict, made=None):
    """Take a pose graph's corrections (from `slam_solve`, or as a capture recorded them), and lay the shared map
    and each robot's own by them: `made` (`slam_make`, worked out beforehand) with what was logged since added, or
    made here."""
    if solution.get("version") != 1:
        raise ValueError("unsupported SLAM event version")
    for rid, result in solution.get("robots", {}).items():
        if rid not in mappers:
            continue
        m, live = mappers[rid], mappers[rid].live
        knots = np.asarray(result["knots"], float).reshape(-1, 4)
        covs = np.asarray(result["covariances"], float).reshape(-1, 3, 3)
        if len(knots) != len(covs) or not np.isfinite(knots).all() or not np.isfinite(covs).all():
            raise ValueError("invalid temporal pose corrections")
        live.corrections, live.correction_covariances = knots, covs
        live.correction_raw_poses = np.asarray(result.get("raw_poses", []), float).reshape(-1, 3)
        live.correction_graph_poses = np.asarray(result.get("graph_poses", []), float).reshape(-1, 3)
        live.revision = int(solution["revision"])
        live.anchor = tuple(knots[0, 1:]) if len(knots) else None
        m.component = str(result["component"])
        m.cross_covariances = solution.get("cross_covariances", {}).get(rid, {})
    if not mappers:
        return
    reference = mappers[min(mappers)].component
    if not solution.get("geometry_changed", True):
        # Only the uncertainties changed: every entry already lies where it should. Nothing is made again
        # (a moving robot is not held up for it); the remade maps are kept as they are.
        for m in mappers.values():
            if m._corrected_map:
                m._corrected_map = (m.live.revision, m.live.anchor), *m._corrected_map[1:]
        return
    shared, individual, counts = slam_make(mappers, solution, onto=made)
    for rid, m in mappers.items():
        m.live.fuse = m.component == reference
        m.live.also = shared
        m._corrected_map = (m.live.revision, m.live.anchor), counts[rid], individual[rid]
