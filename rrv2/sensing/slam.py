"""Where every robot's map lies, and how each pose drifted: one pose graph for the team.

Each robot's log (rrv2/sensing/mapping.py) is cut into SUBMAP_S stretches, and each stretch has one
pose to solve for. From one stretch of a robot to its next is the step its own pose says it took,
unsure by ODOM_TRANS_PER_M of the way driven and ODOM_YAW_PER_S of the time. Between stretches that
saw the same walls is a match of their clean returns, scored as rrv2/sensing/align.py scores them:
the same side only, a mark deep in what the other holds free against. So a robot's map is not one
rigid thing: how its start is laid can differ from how its way home is (ccac's heading drifted 5
degrees in run 11_19_1924). A map is bent so only if, bent, it lies on held-out returns at least
0.5 mm closer on average: there that took out ccac's drift from a wrong start and from none, and
refused it by under 0.2 mm from the start poses entered (dust/data/notes.md).

A match is taken only when it is sure: enough marks, no other place nearly as good, walls seen in
two directions (two walls of a corridor say nothing of where along it), and nothing laid where the
other robot saw free space. No match, no correction. Two robots' maps are joined only by such a
match, checked against everything else both have seen. With "approximate" start poses the search
starts at the entered pose, which also pulls gently, less than a sure match does
(PLACEMENT_SWITCH_PRIOR); with "unknown", or when that search fails, both maps are searched whole.
The solve can switch off a match that disagrees with the rest (Sünderhauf and Protzel, switchable
constraints, 2012), and a join that later disagrees is undone.

Every third 400 ms block of returns is kept out of the matching, to check a bend of a robot's path
before it is taken: a bend that does not make those returns agree better is dropped. Those returns
have still been through mapper.py's own pose checks, so this is a check, not an independent test.

The uncertainties come from the matches and the noise assumed here, none of it measured yet. The
shape follows Cartographer (Hess et al. 2016: short submaps in one graph); more in docs/slam.md.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math

import numpy as np
from scipy import ndimage, optimize, signal, spatial

from rrv2.sensing import align

SUBMAP_S = 6.0              # a robot's log is cut into stretches this long, one pose each
MIN_MARKS = 45              # a stretch with fewer clean returns than this is not matched...
MAX_MARKS = 450             # ...and at most this many of them are scored
MATCH_RANGE_M = 0.8         # only returns this near the sensor are matched
MATCH_SIGMA_M = 0.02        # a mark this far from the other's counts for little (align.SIGMA_M)
MATCH_TEMPERATURE = 12.0    # agreeing marks that make one unit of log-likelihood (align.TEMPERATURE)
LOCAL_HALF_M = 0.075        # a match is looked for this far each way from where it is expected: less than a
LOCAL_HALF_RAD = math.radians(9.0)  # maze cell, so the cell next door is not taken for it. Never widened
PROPOSED_HALF = (0.12, math.radians(15.0))      # ...and this far each way from where the LEDs two maps share put it
MATCH_FLOOR = np.array([0.012, 0.012, math.radians(1.0)])  # no match is taken as surer than this (m, m, rad)
ODOM_TRANS_PER_M = 0.05     # a step between stretches is unsure by this much of the way driven...
ODOM_YAW_PER_S = math.radians(0.20)  # ...and its heading by this much a second
SWITCH_PRIOR = 9.0          # what switching off a match costs the solve...
PLACEMENT_SWITCH_PRIOR = 1.0    # ...and an entered start pose: less, since a robot put down by hand can be off
REMAKE = (0.004, math.radians(0.25))    # corrections that moved no more than this (m, rad) since the maps were last made are
                            # not worth making them again for, which stops the robots: a cell is 2 cm. The last solve always is


class DeferredSolve(RuntimeError):
    """A numerical solution is not safe to publish; keep the previous estimate."""


def wrap(x):
    return np.arctan2(np.sin(x), np.cos(x))


def relative(a, b):
    return np.asarray(align.then(align.undo(a), b), float)


def _sample(a, most=MAX_MARKS):
    return a[np.linspace(0, len(a) - 1, most).astype(int)] if len(a) > most else a


def _origin_covariance(cov, pivot, yaw):
    """Convert covariance of [transformed pivot, yaw] to [origin, yaw]."""
    c, s = math.cos(yaw), math.sin(yaw)
    j = np.eye(3)
    j[:2, 2] = (s * pivot[0] + c * pivot[1], -c * pivot[0] + s * pivot[1])
    return j @ cov @ j.T


def _two_normal_directions(reference, moving, transform):
    """Do overlapping surface normals constrain both translations?

    Merely matching the ends of a finite *observed* strip of a corridor must
    not turn an unobserved longitudinal coordinate into a confident estimate.
    Estimate normals locally, excluding corner/noisy neighborhoods, and require
    supporting surfaces in two directions. This is deliberately conservative.
    """
    target = np.unique(np.round(reference[:, :2] / 0.005), axis=0) * 0.005
    if len(target) < 12:
        return False
    queries = align.moved(transform, _sample(moving))[:, :2]
    tree = spatial.cKDTree(target)
    distances, indices = tree.query(queries, k=8)
    neighborhoods = target[indices]
    centered = neighborhoods - neighborhoods.mean(axis=1, keepdims=True)
    covariance = np.einsum("nki,nkj->nij", centered, centered) / 8
    values, vectors = np.linalg.eigh(covariance)
    good = (distances[:, 0] < 0.04) & (distances[:, -1] < 0.10)
    good &= (values[:, 1] > 1e-6) & (values[:, 0] < 0.2 * values[:, 1])
    normals = vectors[good, :, 0]
    if len(normals) < 20:
        return False
    spectrum = np.linalg.eigvalsh(normals.T @ normals / len(normals))
    return bool(spectrum[0] >= 0.04)


@dataclass
class Match:
    transform: np.ndarray
    covariance: np.ndarray
    agreement: float
    conflict: float
    rival: float
    accepted: bool
    reason: str


def match(ours, theirs, predicted=(0.0, 0.0, 0.0),
          half=(LOCAL_HALF_M, LOCAL_HALF_RAD), min_marks=MIN_MARKS, pivot=None) -> Match | None:
    """Bidirectional same-side correlation, with no odometry/placement prior.

    The search prior is only a bounded proposal window; it is *not* multiplied
    into the measurement likelihood and then counted a second time in the
    graph.  Check rival modes, boundaries and unconstrained directions before
    returning a usable factor.  A corridor ridge must remain uncertain.
    """
    aa, bb = align.thin(ours[0]), align.thin(theirs[0])
    if min(len(aa), len(bb)) < min_marks:
        return None
    a, b = _sample(aa), _sample(bb)
    pivot = b[:, :2].mean(axis=0) if pivot is None else np.asarray(pivot, float)
    reach = half[0] + float(np.ptp(b[:, :2], axis=0).max()) * half[1] + 0.15
    fa, fb = align.Field(aa, ours[1], reach), align.Field(bb, theirs[1], reach)
    step = (max(0.01, half[0] / 10), max(math.radians(1.0), half[1] / 10))
    poses, good, bad = align._volume(fa, a, fb, b, tuple(predicted), pivot, half, step, max(MATCH_SIGMA_M, step[0]))
    scores = good - 2.0 * bad
    k = int(np.argmax(scores))
    n = 2 * max(1, round(half[0] / step[0])) + 1
    cube = scores.reshape(-1, n, n)
    ki = np.array(np.unravel_index(k, cube.shape))
    boundary = bool(np.any((ki == 0) | (ki == np.array(cube.shape) - 1)))
    # A rival is any high local maximum separated in physically meaningful
    # coordinates. A flat ridge consequently contains many rivals.
    peaks = (cube == ndimage.maximum_filter(cube, size=3, mode="nearest")).reshape(-1)
    delta = poses - poses[k]
    far = (np.linalg.norm(align.moved_pivot(poses, pivot) - align.moved_pivot(poses[k:k+1], pivot), axis=1) > 0.045)
    far |= np.abs(wrap(delta[:, 2])) > math.radians(4.0)
    rivals = peaks & far
    rival = float(max(0.0, scores[rivals].max()) / max(scores[k], 1e-9)) if rivals.any() else 0.0
    fine, g, c = align._volume(fa, a, fb, b, tuple(poses[k]), pivot,
                              (1.5 * step[0], 1.5 * step[1]), (0.005, math.radians(0.5)), MATCH_SIGMA_M)
    logp = (g - 2.0 * c) / MATCH_TEMPERATURE
    prob = np.exp(logp - logp.max())
    prob /= prob.sum()
    states = np.column_stack((align.moved_pivot(fine, pivot), fine[:, 2]))
    mean = (states * prob[:, None]).sum(axis=0)
    d = states - mean
    d[:, 2] = wrap(d[:, 2])
    cov_pivot = np.einsum("n,ni,nj->ij", prob, d, d)
    cov_pivot += np.diag(MATCH_FLOOR ** 2)
    co, si = math.cos(mean[2]), math.sin(mean[2])
    estimate = np.array([mean[0] - co * pivot[0] + si * pivot[1],
                         mean[1] - si * pivot[0] - co * pivot[1], wrap(mean[2])])
    agree, conflict = align._scores(fa, a, fb, b, estimate, np.zeros((1, 2)), MATCH_SIGMA_M)
    fraction = float(agree[0] / (len(a) + len(b)))
    conflict_fraction = float(conflict[0] / (len(a) + len(b)))
    # A narrow fine window does not prove identifiability. Check the entire
    # coarse volume for a near-optimal ridge as well as separated modes.
    near = scores >= scores[k] - MATCH_TEMPERATURE
    spread = align.moved_pivot(poses[near], pivot)
    broad = bool(len(spread) and (np.ptp(spread, axis=0).max() > 0.10 or
                                  np.ptp(poses[near, 2]) > math.radians(12)))
    observable = _two_normal_directions(aa, bb, estimate)
    reason = ("search_boundary" if boundary else "rival_mode" if rival > 0.92 else
              "unobservable" if not observable else
              "unobservable" if broad else "too_little_overlap" if agree[0] < min_marks or fraction < 0.24 else
              "free_space_conflict" if conflict_fraction > 0.05 else "accepted")
    return Match(estimate, _origin_covariance(cov_pivot, pivot, mean[2]), fraction,
                 conflict_fraction, rival, reason == "accepted", reason)


def global_proposals(ours, theirs, max_proposals=12):
    """Rotation/translation proposals with no shared starting frame.

    FFT correlation at 4 cm / 10 degrees only proposes hypotheses.  All are
    rechecked by the same bidirectional, same-side, free-space-aware matcher.
    A repeated maze may remain ambiguous; returning no merge is correct.
    """
    a, b = ours[0], theirs[0]
    if min(len(a), len(b)) < MIN_MARKS:
        return []
    cell = 0.04
    lo = a[:, :2].min(axis=0) - 2 * cell
    ij = np.floor((a[:, :2] - lo) / cell).astype(int)
    shape = tuple((ij.max(axis=0) + 3)[::-1])
    ga = np.zeros(shape)
    ga[ij[:, 1], ij[:, 0]] = 1
    ga = ndimage.gaussian_filter(ga, 0.7)
    candidates = []
    for theta in np.arange(-math.pi, math.pi, math.radians(10)):
        rb = align.moved((0, 0, theta), b)
        lb = rb[:, :2].min(axis=0) - 2 * cell
        ijb = np.floor((rb[:, :2] - lb) / cell).astype(int)
        gb = np.zeros(tuple((ijb.max(axis=0) + 3)[::-1]))
        gb[ijb[:, 1], ijb[:, 0]] = 1
        corr = signal.fftconvolve(ga, gb[::-1, ::-1], mode="full")
        peak = corr == ndimage.maximum_filter(corr, size=5)
        indices = np.flatnonzero(peak)
        indices = indices[np.argsort(corr.ravel()[indices])[-4:]]
        for index in indices:
            iy, ix = np.unravel_index(index, corr.shape)
            shift = (np.array([ix, iy]) - (np.array(gb.shape)[::-1] - 1)) * cell + lo - lb
            candidates.append((float(corr[iy, ix]), np.r_[shift, theta]))
    selected = []
    for score, pose in sorted(candidates, key=lambda item: item[0], reverse=True):
        if any(np.linalg.norm(pose[:2] - q[:2]) < 0.10 and abs(wrap(pose[2] - q[2])) < math.radians(15) for q in selected):
            continue
        selected.append(pose)
        if len(selected) >= max_proposals:
            break
    return selected


def global_match(ours, theirs):
    candidates = []
    for proposed in global_proposals(ours, theirs):
        result = match(ours, theirs, proposed, (0.10, math.radians(12)))
        if result and result.accepted:
            candidates.append(result)
    candidates.sort(key=lambda m: m.agreement - 2 * m.conflict, reverse=True)
    if not candidates:
        return None
    best = candidates[0]
    for rival in candidates[1:]:
        delta = relative(best.transform, rival.transform)
        if np.linalg.norm(delta[:2]) > 0.08 or abs(delta[2]) > math.radians(6):
            ratio = (rival.agreement - 2 * rival.conflict) / max(best.agreement - 2 * best.conflict, 1e-9)
            if ratio > 0.85:
                best.accepted, best.reason, best.rival = False, "global_rival", ratio
            break
    return best


@dataclass
class Submap:
    key: tuple
    ms: float
    pose: np.ndarray
    marks: np.ndarray
    free: np.ndarray
    duration_s: float
    travel_m: float
    validation_marks: np.ndarray = field(default_factory=lambda: np.zeros((0, 3)))
    validation_free: np.ndarray = field(default_factory=lambda: np.zeros((0, 2)))

    @property
    def evidence(self):
        return self.marks, self.free


@dataclass
class Factor:
    a: tuple
    b: tuple
    measurement: np.ndarray
    covariance: np.ndarray
    kind: str
    weight: float = 1.0
    support: tuple = ()


def make_submap(rid, number, entries):
    frames = [e for e in entries if e[0] == "frame"]
    middle = frames[len(frames) // 2]
    pose, ms = np.asarray(middle[1], float), float(middle[2].t_ms)
    marks, free = [[], []], [[], []]
    for entry in frames:
        _, at, cloud, keep, _ = entry
        # Entire 400 ms blocks (all sensors together), every third block, are
        # held out of the matcher and optimizer's measurement construction.
        holdout = int((cloud.t_ms - frames[0][2].t_ms) // 400) % 3 == 2
        good = cloud.clean(keep, MATCH_RANGE_M)
        if not good.any():
            continue
        body = cloud.points[good]
        rel = relative(pose, at)
        xy = align.moved(rel, body[:, :2])
        eye = align.moved(rel, cloud.origin[None, :2])[0]
        marks[holdout].append(np.c_[xy, np.arctan2(xy[:, 1] - eye[1], xy[:, 0] - eye[0])])
        # Conservative free samples only on clean rays crossing the body-height
        # band. A cloud above the chassis cannot clear a low obstacle.
        fractions = np.arange(0.15, 0.90, 0.10)
        z = cloud.origin[2] + (body[:, 2] - cloud.origin[2])[:, None] * fractions
        rays = eye + (xy - eye)[:, None, :] * fractions[None, :, None]
        valid = (z > 0.02) & (z < 0.08)
        free[holdout].append(rays[valid])
    points, zeros = [], []
    for marked, cleared in zip(marks, free):
        points.append(align.thin(np.vstack(marked)) if marked else np.zeros((0, 3)))
        empty = np.vstack(cleared) if cleared else np.zeros((0, 2))
        zeros.append(np.unique(np.floor(empty / 0.025), axis=0) * 0.025 + 0.0125 if len(empty) else empty)
    p = np.array([e[1] for e in frames])
    travel = float(np.linalg.norm(np.diff(p[:, :2], axis=0), axis=1).sum())
    duration = (frames[-1][2].t_ms - frames[0][2].t_ms) / 1000
    return Submap((rid, number), ms, pose, points[0], zeros[0], duration, travel, points[1], zeros[1])


class Backend:
    def __init__(self, placement="approximate"):
        if placement not in ("approximate", "unknown"):
            raise ValueError("placement must be approximate or unknown")
        self.placement = placement
        self.submaps = {}
        self.factors = {}
        self.tested = set()
        self.registration = {}
        self.registration_support = []
        self.registration_sizes = {}
        self.pending = {}
        self.estimates = {}
        self.rejected = {}
        self.revision = 0
        self.last_solution = None
        self.laid = None            # the last solution that moved the maps
        self.cross_covariances = {}
        self.validation = {}
        self.registration_conflicts = {}
        self.proposed = {}          # robot -> where the LEDs two maps share say its map lies in the lowest ID's (locate.lay)

    def _extract(self, robots):
        fresh = []
        for rid, data in sorted(robots.items()):
            entries = data["log"]
            frames = [e for e in entries if e[0] == "frame"]
            if not frames:
                continue
            start = frames[0][2].t_ms
            end = data["latest_ms"]
            groups = {}
            for e in frames:
                number = int(max(0, e[2].t_ms - start) // (SUBMAP_S * 1000))
                groups.setdefault(number, []).append(e)
            for number, group in groups.items():
                key = (rid, number)
                # Finished submaps are immutable; never convert another fit of
                # the same observations into an independent graph edge.
                if key in self.submaps or (not data.get("finalize", False) and end < start + (number + 1) * SUBMAP_S * 1000):
                    continue
                node = make_submap(rid, number, group)
                self.submaps[key] = node
                fresh.append(key)
            nodes = sorted((s for s in self.submaps.values() if s.key[0] == rid), key=lambda s: s.ms)
            for a, b in zip(nodes, nodes[1:]):
                key = (a.key, b.key, "odometry")
                if key in self.factors:
                    continue
                movement = relative(a.pose, b.pose)
                dt = max(0.1, (b.ms - a.ms) / 1000)
                distance = max(np.linalg.norm(movement[:2]), (a.travel_m + b.travel_m) / 2)
                sd = np.array([0.008 + ODOM_TRANS_PER_M * distance,
                               0.008 + ODOM_TRANS_PER_M * distance,
                               math.radians(0.4) + ODOM_YAW_PER_S * dt])
                self.factors[key] = Factor(a.key, b.key, movement, np.diag(sd ** 2), "odometry")
        return fresh

    def _robot_evidence(self, rid, limit=3, offset=None, corrected=False, validation=False):
        all_nodes = sorted((s for s in self.submaps.values() if s.key[0] == rid), key=lambda s: s.ms)
        limit = len(all_nodes) if limit is None else limit
        offset = max(0, len(all_nodes) - limit) if offset is None else offset
        nodes = all_nodes[offset:offset + limit]
        if not nodes:
            return None
        marks = [align.moved(self._initial(s) if corrected else s.pose, s.validation_marks if validation else s.marks) for s in nodes]
        free = [align.moved(self._initial(s) if corrected else s.pose, s.validation_free if validation else s.free) for s in nodes]
        return (align.thin(np.vstack(marks)), np.vstack(free)), nodes

    def _verify_registration(self, rid, connected, transform):
        """A partial-window proposal must agree with *all* held-out history.

        Unknown space is neutral. Contradiction with another robot's observed
        free space rejects a maze-cell alias even if one local patch fits well.
        """
        other = self._robot_evidence(rid, limit=None, validation=True)
        references = [self._robot_evidence(r, limit=None, corrected=True, validation=True) for r in connected if r != rid]
        references = [r for r in references if r is not None]
        if other is None or not references:
            return False, {"reason": "no_independent_registration_evidence"}
        ours = (np.vstack([r[0][0] for r in references]), np.vstack([r[0][1] for r in references]))
        theirs = other[0]
        if min(len(ours[0]), len(theirs[0])) < MIN_MARKS:
            return False, {"reason": "no_independent_registration_evidence"}
        fa, fb = align.Field(ours[0], ours[1], 0.15), align.Field(theirs[0], theirs[1], 0.15)
        a, b = _sample(ours[0], 1200), _sample(theirs[0], 1200)
        qb = align.moved(transform, b)
        qa = align.moved(align.undo(transform), a)
        ga, ba = fa.score(qb[:, :2], align.sides(qb[:, 2]), MATCH_SIGMA_M)
        gb, bb = fb.score(qa[:, :2], align.sides(qa[:, 2]), MATCH_SIGMA_M)
        conflict = max(float(ba.mean()), float(bb.mean()))
        overlap = min(float(ga.mean()), float(gb.mean()))
        accepted = conflict <= 0.02 and overlap >= 0.10
        return accepted, {"reason": "accepted" if accepted else "heldout_registration_conflict" if conflict > 0.02 else "heldout_registration_overlap",
                          "heldout_conflict": conflict, "heldout_overlap": overlap}

    def _register(self, robots):
        rids = sorted(robots)
        if not rids:
            return
        gauge = rids[0]
        components = self._components(robots, list(self.factors.values()))
        connected = [r for r in rids if components[r] == components[gauge]]
        for rid in rids[1:]:
            refining = rid in self.registration
            if refining and self.registration_sizes.get(rid, 3) >= 3:
                continue
            other = self._robot_evidence(rid, offset=0 if refining else None)
            if other is None or len(other[1]) < 2:
                continue
            stamp = (tuple(s.key for s in other[1]), tuple(k for k in self.submaps if k[0] in connected), self.proposed.get(rid))
            if self.pending.get(rid, {}).get("stamp") == stamp:
                continue
            result, ref = None, None
            for reference in (r for r in connected if r != rid):
                count = sum(k[0] == reference for k in self.submaps)
                offsets = sorted(set([0, max(0, count - 3), *range(3, count - 2, 3)]), reverse=True)
                for offset in offsets:
                    candidate = self._robot_evidence(reference, offset=offset, corrected=True)
                    if candidate is None or len(candidate[1]) < 2:
                        continue
                    # The LEDs say where to look, and nothing more: what the returns then show is held to the same tests.
                    trial, checked, audit = None, False, {}
                    if rid in self.proposed:
                        trial = match(candidate[0], other[0], self.proposed[rid], PROPOSED_HALF)
                        checked, audit = (self._verify_registration(rid, connected, trial.transform)
                                          if trial and trial.accepted else (False, {}))
                    if not checked:
                        trial = (global_match(candidate[0], other[0]) if self.placement == "unknown" else
                                 match(candidate[0], other[0], (0, 0, 0), (0.30, math.radians(30)), min_marks=120,
                                       pivot=robots[rid]["start"][:2]))
                        checked, audit = (self._verify_registration(rid, connected, trial.transform)
                                          if trial and trial.accepted else (False, {}))
                    # A supplied pose is a soft prior, not a hard exclusion of
                    # other physical locations. Search globally when it fails.
                    if self.placement == "approximate" and not checked:
                        trial = global_match(candidate[0], other[0])
                        checked, audit = (self._verify_registration(rid, connected, trial.transform)
                                          if trial and trial.accepted else (False, {}))
                    if trial and trial.accepted and not checked:
                        trial.accepted, trial.reason = False, audit.get("reason", "heldout_registration_conflict")
                    result, ref = trial, candidate
                    if result and result.accepted:
                        break
                if result and result.accepted:
                    break
            self.pending[rid] = {"stamp": stamp, "reason": result.reason if result else "too_little_overlap"}
            if result is None or not result.accepted:
                continue
            a, b = ref[1][0], other[1][0]
            # The aggregated registration anchors the beginning, not every node
            # of the other trajectory. Drift inside the registration interval
            # enters the measurement covariance rather than being set to zero.
            measured = relative(self._initial(a), align.then(result.transform, b.pose))
            co, si = math.cos(result.transform[2]), math.sin(result.transform[2])
            jac = np.eye(3)
            jac[:2, 2] = (-si * b.pose[0] - co * b.pose[1], co * b.pose[0] - si * b.pose[1])
            cov = jac @ result.covariance @ jac.T
            yaw_noise = ODOM_YAW_PER_S * max(ref[1][-1].duration_s, other[1][-1].duration_s)
            cov += np.diag([0.008 ** 2, 0.008 ** 2, yaw_noise ** 2])
            ca, sa = math.cos(self._initial(a)[2]), math.sin(self._initial(a)[2])
            rotation = np.array([[ca, sa, 0], [-sa, ca, 0], [0, 0, 1]])
            cov = rotation @ cov @ rotation.T
            # Refinement replaces the previous measurement even when the best
            # supporting window/reference changed; it is not independent data.
            for key, factor in list(self.factors.items()):
                if factor.kind == "registration" and factor.b[0] == rid:
                    del self.factors[key]
            self.factors[(a.key, b.key, "registration")] = Factor(a.key, b.key, measured, cov, "registration")
            self.registration[rid] = result.transform
            self.registration_sizes[rid] = len(other[1])
            self.registration_support.append((frozenset(s.key for s in ref[1]),
                                              frozenset(s.key for s in other[1])))
            if rid not in connected:
                connected.append(rid)
            for key, f in list(self.factors.items()):
                if f.kind == "loop" and any((f.a in left and f.b in right) or (f.b in left and f.a in right)
                                           for left, right in self.registration_support):
                    del self.factors[key]
            for node in self.submaps.values():
                if node.key[0] == rid:
                    self.estimates[node.key] = np.asarray(align.then(result.transform, node.pose))

    def _initial(self, node):
        if node.key in self.estimates:
            return self.estimates[node.key]
        previous = [k for k in self.estimates if k[0] == node.key[0] and self.submaps[k].ms < node.ms]
        if previous:
            last = max(previous, key=lambda k: self.submaps[k].ms)
            correction = align.then(self.estimates[last], align.undo(self.submaps[last].pose))
            return np.asarray(align.then(correction, node.pose))
        return np.asarray(align.then(self.registration.get(node.key[0], (0, 0, 0)), node.pose))

    def _loops(self, fresh):
        for key in fresh:
            b = self.submaps[key]
            if len(b.marks) < MIN_MARKS:
                continue
            candidates = []
            bp = self._initial(b)
            for a in self.submaps.values():
                if a.key == key or len(a.marks) < MIN_MARKS:
                    continue
                same = a.key[0] == b.key[0]
                if not same:
                    # Partial sparse ToF patches can share a maze-cell alias
                    # or correlated material bias. Initial robot registration
                    # is independently checked on the whole held-out history;
                    # additional inter-robot temporal factors await independent
                    # multi-constraint verification, rather than being guessed.
                    continue
                if a.ms >= b.ms - 2 * SUBMAP_S * 1000:
                    continue
                edge = (a.key, b.key, "loop")
                if edge in self.tested:
                    continue
                if any((a.key in left and b.key in right) or (b.key in left and a.key in right)
                       for left, right in self.registration_support):
                    # These very observations already supplied the aggregate
                    # registration factor. Refitting the pair is not new data.
                    continue
                pred = relative(self._initial(a), bp)
                distance = float(np.linalg.norm(pred[:2]))
                if distance < 1.1:
                    candidates.append((distance, a, pred, edge))
            # Bounded work and at most one factor per new submap; correlated
            # repeats do not create unlimited confidence.
            tried = 0
            for _, a, pred, edge in sorted(candidates, key=lambda item: item[0]):
                if tried >= 3:
                    break
                tried += 1
                self.tested.add(edge)
                result = match(a.evidence, b.evidence, pred)
                if result is None or not result.accepted:
                    why = result.reason if result else "too_few_marks"
                    self.rejected[why] = self.rejected.get(why, 0) + 1
                    continue
                innovation = relative(pred, result.transform)
                # This gate protects against a false maze-cell loop even when
                # its optimum falls just inside a rotated search window.
                if np.linalg.norm(innovation[:2]) > 0.12 or abs(innovation[2]) > math.radians(12):
                    self.rejected["innovation"] = self.rejected.get("innovation", 0) + 1
                    continue
                cov = result.covariance + np.diag([0.01 ** 2, 0.01 ** 2, math.radians(0.75) ** 2])
                self.factors[edge] = Factor(a.key, b.key, result.transform, cov, "loop")
                break

    def _components(self, robots, factors):
        parent = {rid: rid for rid in robots}
        def find(r):
            while parent[r] != r:
                r = parent[r]
            return r
        for f in factors:
            if f.a[0] != f.b[0] and f.weight >= 0.5:
                a, b = find(f.a[0]), find(f.b[0])
                parent[max(a, b)] = min(a, b)
        return {r: find(r) for r in robots}

    @staticmethod
    def _bundle(nodes, anchor):
        marks = np.vstack([align.moved(relative(anchor.pose, n.pose), n.marks) for n in nodes])
        free = np.vstack([align.moved(relative(anchor.pose, n.pose), n.free) for n in nodes])
        return align.thin(marks), free

    def _revisit_bundles(self, fresh):
        """Use several adjacent views when one sparse patch cannot close a loop.

        A compact revisit (robot centres within 25 cm) is compared with older,
        non-overlapping compact windows. No home position, desired end pose or
        experiment timestamp is used. Bundles replace factors sharing their
        query observations instead of creating repeated independent evidence.
        """
        for key in fresh:
            b = self.submaps[key]
            nodes = sorted((n for n in self.submaps.values() if n.key[0] == key[0]), key=lambda n: n.ms)
            bi = next(i for i, n in enumerate(nodes) if n.key == key)
            query = [n for n in nodes[max(0, bi-2):bi+1]
                     if b.ms - n.ms <= 18_000 and np.linalg.norm(n.pose[:2] - b.pose[:2]) <= 0.25]
            if len(query) < 2:
                continue
            evidence_b = self._bundle(query, b)
            if len(evidence_b[0]) < 90:
                continue
            tried = 0
            for ai, a in enumerate(nodes):
                if a.ms >= query[0].ms - 12_000:
                    break
                if np.linalg.norm(a.pose[:2] - b.pose[:2]) > 0.30:
                    continue
                reference = [n for n in nodes[ai:ai+3] if n.ms < query[0].ms - 6000 and
                             n.ms - a.ms <= 18_000 and np.linalg.norm(n.pose[:2] - a.pose[:2]) <= 0.25]
                if len(reference) < 2:
                    continue
                token = (tuple(n.key for n in reference), tuple(n.key for n in query), "bundle")
                if token in self.tested:
                    continue
                self.tested.add(token)
                tried += 1
                result = match(self._bundle(reference, a), evidence_b,
                               relative(self._initial(a), self._initial(b)), min_marks=90, pivot=(0.0, 0.0))
                if result and result.accepted:
                    span = max(reference[-1].ms - reference[0].ms, query[-1].ms - query[0].ms) / 1000
                    cov = result.covariance + np.diag([0.01 ** 2, 0.01 ** 2, (ODOM_YAW_PER_S * span / 2) ** 2])
                    query_keys = {n.key for n in query}
                    for old_key, old in list(self.factors.items()):
                        if old.kind == "loop" and old.b[0] == key[0] and (old.b in query_keys or query_keys.intersection(old.support)):
                            del self.factors[old_key]
                    self.factors[(a.key, b.key, "bundle")] = Factor(a.key, b.key, result.transform, cov, "loop",
                                                                                  support=tuple(query_keys))
                    break
                if tried >= 3:
                    break

    def _validate_temporal(self, robots, poses):
        """Geometric guard using blocks excluded from graph scan fitting.

        Match construction never reads validation blocks. Compare reobserved
        held-out surfaces at least two submaps apart against the rigid local
        trajectory, on the *same* set of query points. Do not censor large
        post-update errors or count disappearances as an improvement.
        """
        refused, diagnostics = [], {}
        for rid in robots:
            active = [f for f in self.factors.values() if f.kind == "loop" and f.a[0] == rid and f.b[0] == rid and f.weight >= 0.5]
            if not active:
                continue
            nodes = sorted((s for s in self.submaps.values() if s.key[0] == rid), key=lambda s: s.ms)
            before_all, after_all = [], []
            pairs = 0
            for b in nodes:
                query = _sample(b.validation_marks, 180)
                if len(query) < 20:
                    continue
                choices = []
                for a in nodes:
                    if a.ms >= b.ms - 2 * SUBMAP_S * 1000 or len(a.validation_marks) < 20:
                        continue
                    if np.linalg.norm(a.pose[:2] - b.pose[:2]) > 1.2:
                        continue
                    sides = align.sides(a.validation_marks[:, 2])
                    trees = {k: spatial.cKDTree(a.validation_marks[np.isin(sides, ((k-1) % 8, k, (k+1) % 8)), :2])
                             for k in range(8) if np.isin(sides, ((k-1) % 8, k, (k+1) % 8)).any()}
                    def distances(transform):
                        points = align.moved(transform, query)
                        point_sides = align.sides(points[:, 2])
                        result = np.full(len(points), np.inf)
                        for k, tree in trees.items():
                            mask = point_sides == k
                            if mask.any():
                                result[mask] = tree.query(points[mask, :2])[0]
                        return result
                    old = distances(relative(a.pose, b.pose))
                    observed = old < 0.08
                    if observed.sum() < 25 or observed.mean() < 0.35:
                        continue
                    new = distances(relative(poses[a.key], poses[b.key]))
                    # The reference choice is made only from pre-correction
                    # data. A candidate cannot choose easier validation data.
                    choices.append((a.ms, -int(observed.sum()), old[observed], new[observed]))
                if choices:
                    _, _, old, new = min(choices, key=lambda v: (v[0], v[1]))
                    before_all.extend(old)
                    after_all.extend(new)
                    pairs += 1
            before, after = np.asarray(before_all), np.asarray(after_all)
            lost_matches = int((~np.isfinite(after)).sum())
            finite_after = after[np.isfinite(after)]
            # Crossing a quantized view-direction boundary can remove a side
            # lookup even though the point still exists. Retain that query at
            # the *full matching range* cost (80 cm, versus the 8 cm reference
            # selection gate), rather than discard it or make one lookup's
            # infinity veto every other observation. Report the loss explicitly.
            after = np.where(np.isfinite(after), after, MATCH_RANGE_M)
            if len(before) < 50:
                accepted, reason = False, "insufficient_heldout_reobservation"
                summary = {}
            else:
                old_mean, new_mean = float(before.mean()), float(after.mean())
                old90, new90 = float(np.percentile(before, 90)), float(np.percentile(after, 90))
                # Millimetre tolerance prevents voxel/sample noise from being
                # promoted into evidence of a useful correction. Thresholds
                # are guardrails, not claimed calibrated confidence levels.
                accepted = new_mean + 0.0005 < old_mean and new90 <= old90 + 0.003
                reason = "accepted" if accepted else "heldout_temporal_not_better"
                summary = {"rigid_mean_m": old_mean, "candidate_mean_m": new_mean,
                           "rigid_p90_m": old90, "candidate_p90_m": new90,
                           "candidate_finite_mean_m": float(finite_after.mean()) if len(finite_after) else None,
                           "candidate_finite_max_m": float(finite_after.max()) if len(finite_after) else None}
            diagnostics[rid] = {"accepted": accepted, "reason": reason, "points": len(before), "pairs": pairs,
                                "lost_side_matches": lost_matches, "missing_match_penalty_m": MATCH_RANGE_M, **summary}
            if not accepted:
                refused.append(rid)
        return refused, diagnostics

    def _audit_components(self, robots, poses, components):
        """Later contradictory observations can invalidate an earlier merge.

        Audit corrected held-out histories, so a useful temporal correction is
        not mistaken for a bad rigid start. Require two successive new-submap
        updates with >3% deep-free conflicts before disconnecting a component.
        Low overlap alone does not undo an established coordinate relationship.
        """
        data, diagnostics, detach = {}, {}, []
        for rid in robots:
            nodes = [s for s in self.submaps.values() if s.key[0] == rid and s.key in poses]
            if nodes:
                data[rid] = (align.thin(np.vstack([align.moved(poses[s.key], s.validation_marks) for s in nodes])),
                             np.vstack([align.moved(poses[s.key], s.validation_free) for s in nodes]))
        gauge = min(robots)
        for rid, theirs in data.items():
            if rid == gauge or components[rid] != components[gauge]:
                continue
            references = [v for other, v in data.items() if other != rid and components[other] == components[rid]]
            if not references:
                continue
            ours = np.vstack([v[0] for v in references]), np.vstack([v[1] for v in references])
            if min(len(ours[0]), len(theirs[0])) < MIN_MARKS:
                continue
            fa, fb = align.Field(ours[0], ours[1], 0.15), align.Field(theirs[0], theirs[1], 0.15)
            a, b = _sample(ours[0], 1200), _sample(theirs[0], 1200)
            _, ba = fa.score(b[:, :2], align.sides(b[:, 2]), MATCH_SIGMA_M)
            _, bb = fb.score(a[:, :2], align.sides(a[:, 2]), MATCH_SIGMA_M)
            conflict = max(float(ba.mean()), float(bb.mean()))
            self.registration_conflicts[rid] = self.registration_conflicts.get(rid, 0) + 1 if conflict > 0.03 else 0
            diagnostics[rid] = {"heldout_conflict": conflict, "consecutive_conflicts": self.registration_conflicts[rid]}
            if self.registration_conflicts[rid] >= 2:
                detach.append(rid)
        return detach, diagnostics

    def _optimize(self, robots, retry=True):
        nodes = sorted(self.submaps)
        if not nodes:
            return {}, {}, {rid: rid for rid in robots}, {}
        factors = [f for f in self.factors.values() if f.kind == "odometry" or f.weight >= 0.5]
        components = self._components(robots, factors)
        roots = {}
        for key in nodes:
            comp = components[key[0]]
            if comp not in roots or (key[0] == comp and key[1] < roots[comp][1]):
                roots[comp] = key
        fixed = set(roots.values())
        varying = [k for k in nodes if k not in fixed]
        index = {k: i for i, k in enumerate(varying)}
        guesses = {k: self._initial(self.submaps[k]) for k in nodes}
        # A component's gauge is a coordinate convention, not a precision claim.
        for k in fixed:
            guesses[k] = self.submaps[k].pose.copy()
        loops = [f for f in factors if f.kind != "odometry"]
        loop_index = {id(f): i for i, f in enumerate(loops)}
        whiten = {id(f): np.linalg.inv(np.linalg.cholesky(f.covariance)) for f in factors}
        starts = {}
        if self.placement == "approximate":
            for rid in robots:
                ks = [k for k in nodes if k[0] == rid]
                if ks and ks[0] not in fixed:
                    starts[ks[0]] = self.submaps[ks[0]].pose
        prior_index = {k: i for i, k in enumerate(starts)}
        def unpack(x):
            out = dict(guesses)
            out.update({k: x[3*i:3*i+3] for k, i in index.items()})
            return out
        def residual(x):
            poses = unpack(x)
            values = []
            for f in factors:
                # Translation covariance is expressed in A's frame, so its
                # residual must remain in A (Log(Z^-1 prediction) rotates it).
                err = relative(poses[f.a], poses[f.b]) - f.measurement
                err[2] = wrap(err[2])
                r = whiten[id(f)] @ err
                if f.kind != "odometry":
                    switch = x[3 * len(varying) + loop_index[id(f)]]
                    values.extend(switch * r)
                    values.append(math.sqrt(SWITCH_PRIOR) * (1 - switch))
                else:
                    values.extend(r)
            for k, p in starts.items():
                err = relative(p, poses[k])
                switch = x[3 * len(varying) + len(loops) + prior_index[k]]
                values.extend(switch * err / np.array([0.10, 0.10, math.radians(10)]))
                values.append(math.sqrt(PLACEMENT_SWITCH_PRIOR) * (1 - switch))
            return np.asarray(values)
        prior_switches = [PLACEMENT_SWITCH_PRIOR / (PLACEMENT_SWITCH_PRIOR +
                           np.sum((relative(p, guesses[k]) / np.array([0.10, 0.10, math.radians(10)])) ** 2))
                          for k, p in starts.items()]
        x0 = np.r_[np.concatenate([guesses[k] for k in varying]) if varying else [], np.ones(len(loops)), prior_switches]
        if not len(x0):
            return guesses, {k: np.zeros((3, 3)) for k in nodes}, components, {}
        lower = np.r_[np.full(3 * len(varying), -np.inf), np.zeros(len(loops) + len(starts))]
        upper = np.r_[np.full(3 * len(varying), np.inf), np.ones(len(loops) + len(starts))]
        result = optimize.least_squares(residual, x0, bounds=(lower, upper), max_nfev=35, ftol=1e-6, xtol=1e-6, gtol=1e-6)
        if not result.success or not np.isfinite(result.x).all() or not np.isfinite(result.fun).all():
            raise DeferredSolve(str(result.message))
        poses = unpack(result.x)
        for f in loops:
            f.weight = float(result.x[3 * len(varying) + loop_index[id(f)]])
        updated_components = self._components(robots, factors)
        rejected = any(f.weight < 0.5 for f in loops)
        if retry and rejected:
            # Remove switched-off edges, recompute connected components and
            # gauges, and solve again. Otherwise a disconnected robot could
            # retain a spurious finite global covariance from the old gauge.
            for rid in list(self.registration):
                if updated_components[rid] != updated_components[min(robots)]:
                    self.registration.pop(rid, None)
            self.estimates.update(poses)
            return self._optimize(robots, retry=False)
        components = updated_components
        # Marginalize switch variables as well. Pinv is used only after gauges
        # are fixed; a rank-deficient estimate is explicitly inflated below.
        information = result.jac.T @ result.jac
        eigenvalues, vectors = np.linalg.eigh(information)
        threshold = max(1e-9, float(eigenvalues.max()) * 1e-10)
        rank = int((eigenvalues > threshold).sum())
        # A pseudoinverse maps nullspace variance to zero, which would falsely
        # advertise certainty. Use a deliberately broad variance in nullspace.
        inverse = np.where(eigenvalues > threshold, 1 / np.maximum(eigenvalues, threshold), 1e6)
        covariance = (vectors * inverse) @ vectors.T
        blocks = {k: np.zeros((3, 3)) for k in fixed}
        for k, i in index.items():
            block = covariance[3*i:3*i+3, 3*i:3*i+3]
            blocks[k] = block + np.diag([0.005 ** 2, 0.005 ** 2, math.radians(0.5) ** 2])
        latest = {rid: max((k for k in nodes if k[0] == rid), key=lambda k: self.submaps[k].ms)
                  for rid in robots if any(k[0] == rid for k in nodes)}
        self.cross_covariances = {}
        for ra, ka in latest.items():
            self.cross_covariances[ra] = {}
            for rb, kb in latest.items():
                if ra == rb or components[ra] != components[rb]:
                    continue
                cross = np.zeros((3, 3))
                if ka in index and kb in index:
                    ia, ib = 3 * index[ka], 3 * index[kb]
                    cross = covariance[ia:ia+3, ib:ib+3]
                self.cross_covariances[ra][rb] = cross.tolist()
        diagnostics = {"cost": float(result.cost), "success": bool(result.success),
                       "factors": len(factors), "nodes": len(nodes), "information_rank": rank,
                       "information_dimension": len(information),
                       "placement_switches": {k[0]: float(result.x[3 * len(varying) + len(loops) + i])
                                              for k, i in prior_index.items()},
                       "switches": [{"a": list(f.a), "b": list(f.b), "kind": f.kind, "weight": f.weight} for f in loops]}
        return poses, blocks, components, diagnostics

    def solve(self, robots):
        try:
            return self._solve(robots)
        except DeferredSolve:
            self.rejected["optimizer_deferred"] = self.rejected.get("optimizer_deferred", 0) + 1
            return {}

    def _solve(self, robots):
        fresh = self._extract(robots)
        if not fresh:
            return {}
        self._register(robots)
        self._loops(fresh)
        self._revisit_bundles(fresh)
        poses, covariance, components, diagnostics = self._optimize(robots)
        refused, validation = self._validate_temporal(robots, poses)
        self.validation.update(validation)
        if refused:
            for f in self.factors.values():
                if f.kind == "loop" and f.a[0] in refused and f.b[0] == f.a[0]:
                    f.weight = 0.0
            self.rejected["heldout_temporal"] = self.rejected.get("heldout_temporal", 0) + len(refused)
            poses, covariance, components, diagnostics = self._optimize(robots)
        detach, registration_audit = self._audit_components(robots, poses, components)
        if detach:
            for f in self.factors.values():
                if f.kind == "registration" and (f.a[0] in detach or f.b[0] in detach):
                    f.weight = 0.0
                    self.registration.pop(f.b[0], None)
                    self.registration_sizes.pop(f.b[0], None)
                    self.pending.pop(f.b[0], None)
            poses, covariance, components, diagnostics = self._optimize(robots)
            self.rejected["later_registration_conflict"] = self.rejected.get("later_registration_conflict", 0) + len(detach)
        self.estimates.update(poses)
        self.revision += 1
        result = {"version": 1, "revision": self.revision, "placement": self.placement,
                  "cross_covariances": self.cross_covariances,
                  "robots": {}, "diagnostics": {**diagnostics, "rejected": dict(self.rejected),
                                                   "registration": dict(self.pending),
                                                   "registration_audit": registration_audit,
                                                   "temporal_validation": dict(self.validation),
                                                   "covariance": "conditional Gaussian; assumed noise, not empirically calibrated"}}
        for rid, data in robots.items():
            keys = sorted((k for k in poses if k[0] == rid), key=lambda k: self.submaps[k].ms)
            knots, covs, raw_poses, graph_poses = [], [], [], []
            for k in keys:
                node = self.submaps[k]
                correction = align.then(poses[k], align.undo(node.pose))
                knots.append([node.ms, *map(float, correction)])
                covs.append(covariance[k].tolist())
                raw_poses.append(node.pose.tolist())
                graph_poses.append(poses[k].tolist())
            result["robots"][rid] = {"knots": knots, "covariances": covs,
                "raw_poses": raw_poses, "graph_poses": graph_poses, "component": components.get(rid, rid),
                "global_registered": components.get(rid, rid) == components.get(min(robots), min(robots))}
        changed, max_move, max_turn = False, 0.0, 0.0
        previous = self.laid or {"robots": {}}         # against the corrections the maps were last made by, not the last solve's
        for rid, value in result["robots"].items():
            before = previous["robots"].get(rid, {"knots": [], "component": rid})
            changed |= before["component"] != value["component"]
            old = np.asarray(before["knots"], float).reshape(-1, 4)
            new = np.asarray(value["knots"], float).reshape(-1, 4)
            if len(new):
                for knot in new:
                    prior = np.array([np.interp(knot[0], old[:, 0], np.unwrap(old[:, j]) if j == 3 else old[:, j])
                                      for j in (1, 2, 3)]) if len(old) else np.zeros(3)
                    max_move = max(max_move, float(np.linalg.norm(knot[1:3] - prior[:2])))
                    max_turn = max(max_turn, float(abs(wrap(knot[3] - prior[2]))))
        last = any(data.get("finalize", False) for data in robots.values())
        least = (1e-8, 1e-8) if last else REMAKE
        result["geometry_changed"] = bool(changed or max_move > least[0] or max_turn > least[1])
        if result["geometry_changed"]:
            self.laid = result
        result["max_position_change_m"], result["max_heading_change_rad"] = max_move, max_turn
        self.last_solution = result
        return result
