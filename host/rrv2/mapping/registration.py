from dataclasses import dataclass
import math
import time

import numpy as np

from rrv2.protocol.types import identifier, require
from .graph import between, compose, covariance, exp, pose


@dataclass(frozen=True, slots=True)
class Policy:
    points: int = 256
    translation: float = .4
    rotation: float = .26
    steps: int = 9
    modes: int = 4
    iterations: int = 16
    distance: float = .15
    minimum: int = 48
    sigma_m: float | None = None
    uncertainty: str | None = None
    systematic: tuple | None = None
    deadline_s: float = 1.

    def __post_init__(self):
        require(type(self.points) is int and 64 <= self.points <= 384)
        require(type(self.steps) is int and 3 <= self.steps <= 13 and self.steps % 2 == 1)
        require(type(self.modes) is int and 2 <= self.modes <= 4)
        require(type(self.iterations) is int and 1 <= self.iterations <= 20)
        require(type(self.minimum) is int and 24 <= self.minimum <= self.points // 2)
        for value in (self.translation, self.rotation, self.distance, self.deadline_s):
            require(type(value) in (float, int) and math.isfinite(value))
        require(0 < self.translation <= 1 and 0 < self.rotation <= .5
                and .02 <= self.distance <= .25 and .05 <= self.deadline_s <= 1.5)
        require((self.sigma_m is None) == (self.uncertainty is None))
        if self.sigma_m is not None:
            require(type(self.sigma_m) in (float, int) and math.isfinite(self.sigma_m)
                    and .001 <= self.sigma_m <= .1)
            identifier(self.uncertainty)
        if self.systematic is not None:
            require(self.sigma_m is not None)
            covariance(self.systematic)


@dataclass(frozen=True, slots=True)
class Pair:
    key: str
    a: str
    b: str
    initial: tuple
    policy: Policy = Policy()

    def __post_init__(self):
        for value in (self.key, self.a, self.b):
            identifier(value)
        require(self.a != self.b)
        pose(self.initial)
        require(type(self.policy) is Policy)
        self.policy.__post_init__()


@dataclass(frozen=True, slots=True)
class Registration:
    status: str
    reason: str
    transform: tuple | None = None
    covariance: tuple | None = None
    support: int = 0
    ambiguity: float = 0.
    rms: float = 0.
    hypotheses: int = 0


def transform(points, value):
    c, s = math.cos(value[2]), math.sin(value[2])
    return points @ np.array(((c, s), (-s, c))) + value[:2]


def sample(points, maximum):
    array = np.asarray(points, dtype=float)
    require(array.ndim == 2 and array.shape[1] == 2 and len(array) <= 4096
            and np.isfinite(array).all() and np.max(np.abs(array), initial=0) <= 1e4)
    array = np.unique(array, axis=0)
    if len(array) > maximum:
        array = array[np.linspace(0, len(array) - 1, maximum, dtype=int)]
    return array


def register(reference, moving, initial, policy=Policy(), *, free=()):
    policy.__post_init__()
    pose(initial)
    deadline = time.monotonic() + policy.deadline_s
    a, b = sample(reference, policy.points), sample(moving, policy.points)
    free_points = sample(free, policy.points) if len(free) else np.empty((0, 2))
    if min(len(a), len(b)) < policy.minimum:
        return Registration("rejected", "insufficient_support")
    delta = a[:, None] - a[None, :]
    nearest = np.argsort(np.sum(delta * delta, axis=2), axis=1)[:, 1:7]
    neighborhoods = a[nearest] - a[nearest].mean(axis=1)[:, None]
    eigen, vectors = np.linalg.eigh(np.einsum("nki,nkj->nij", neighborhoods, neighborhoods))
    valid = eigen[:, 0] < .2 * np.maximum(eigen[:, 1], 1e-12)
    a, normals = a[valid], vectors[valid, :, 0]
    if len(a) < policy.minimum:
        return Registration("rejected", "low_information")
    held = np.arange(len(b)) % 4 == 0
    train = b[~held]
    validation = b[held]

    def matches(points, value):
        moved = transform(points, value)
        differences = moved[:, None] - a[None, :]
        squared = np.einsum("nki,nki->nk", differences, differences)
        indices = np.argmin(squared, axis=1)
        distances = squared[np.arange(len(points)), indices]
        return moved, indices, distances

    hypotheses = []
    used = 0
    for yaw in np.linspace(-policy.rotation, policy.rotation, policy.steps):
        for x in np.linspace(-policy.translation, policy.translation, policy.steps):
            for y in np.linspace(-policy.translation, policy.translation, policy.steps):
                if time.monotonic() >= deadline:
                    return Registration("rejected", "deadline", hypotheses=used)
                candidate = compose(initial, (x, y, yaw))
                _, _, distance = matches(train, candidate)
                score = float(np.mean(np.minimum(distance, policy.distance ** 2)))
                hypotheses.append((score, candidate))
                used += 1
    seeds = []
    for score, candidate in sorted(hypotheses):
        if all(math.hypot(candidate[0] - old[0], candidate[1] - old[1]) >= .1
               or abs(candidate[2] - old[2]) >= .08 for old in seeds):
            seeds.append(candidate)
            if len(seeds) == policy.modes:
                break
    solutions = []
    for seed in seeds:
        candidate = seed
        for _ in range(policy.iterations):
            if time.monotonic() >= deadline:
                return Registration("rejected", "deadline", hypotheses=used)
            moved, indices, distances = matches(train, candidate)
            keep = distances < policy.distance ** 2
            if np.count_nonzero(keep) < policy.minimum:
                break
            p, n = train[keep], normals[indices[keep]]
            c, s = math.cos(candidate[2]), math.sin(candidate[2])
            rotation = np.array(((c, -s), (s, c)))
            r = np.einsum("ij,ij->i", n, moved[keep] - a[indices[keep]])
            normal_local = n @ rotation
            jac = np.column_stack((normal_local, -normal_local[:, 0] * p[:, 1]
                                    + normal_local[:, 1] * p[:, 0]))
            weight = np.minimum(1., .03 / np.maximum(np.abs(r), 1e-9))
            information = jac.T @ (weight[:, None] * jac)
            eigen = np.linalg.eigvalsh(information)
            if eigen[0] < 1e-8 or eigen[-1] / eigen[0] > 1e4:
                break
            step = -np.linalg.solve(information, jac.T @ (weight * r))
            if np.linalg.norm(step[:2]) > .1 or abs(step[2]) > .1:
                step *= min(.1 / max(np.linalg.norm(step[:2]), 1e-9),
                            .1 / max(abs(step[2]), 1e-9))
            candidate = compose(candidate, exp(step))
            if np.linalg.norm(step) < 1e-6:
                break
        else:
            continue
        moved, indices, distances = matches(train, candidate)
        keep = distances < policy.distance ** 2
        count = int(np.count_nonzero(keep))
        if count < policy.minimum or count < .6 * len(train):
            continue
        n, p = normals[indices[keep]], train[keep]
        c, s = math.cos(candidate[2]), math.sin(candidate[2])
        normal_local = n @ np.array(((c, -s), (s, c)))
        jac = np.column_stack((normal_local, -normal_local[:, 0] * p[:, 1] + normal_local[:, 1] * p[:, 0]))
        information = jac.T @ jac
        eigen = np.linalg.eigvalsh(information)
        if eigen[0] < 1e-8 or eigen[-1] / eigen[0] > 1e4:
            continue
        _, _, held_distances = matches(validation, candidate)
        held_keep = held_distances < policy.distance ** 2
        if np.count_nonzero(held_keep) < max(8, .6 * len(validation)):
            continue
        score = float(np.mean(held_distances[held_keep]))
        if math.sqrt(score) > .05:
            continue
        if free_points.size:
            hits = transform(validation, candidate)
            contradictory = np.min(np.sum((hits[:, None] - free_points[None, :]) ** 2, axis=2), axis=1) < .02 ** 2
            if np.mean(contradictory) > .05:
                continue
        solutions.append((score, candidate, information, count))
    if not solutions:
        return Registration("rejected", "geometry_or_support", hypotheses=used)
    solutions.sort(key=lambda value: value[0])
    score, candidate, information, count = solutions[0]
    gap = math.inf
    for alternative in solutions[1:]:
        other = alternative[1]
        if math.hypot(candidate[0] - other[0], candidate[1] - other[1]) >= .08 or abs(candidate[2] - other[2]) >= .05:
            gap = alternative[0] - score
            if gap < max(.0004, .25 * score):
                return Registration("rejected", "ambiguous", candidate, support=count, hypotheses=used)
            break
    relative = between(initial, candidate)
    if (max(abs(relative[0]), abs(relative[1])) > policy.translation + .02
            or abs(relative[2]) > policy.rotation + .02):
        return Registration("rejected", "outside_search", hypotheses=used)
    gap = 1. if not math.isfinite(gap) else gap
    if policy.sigma_m is None or policy.systematic is None:
        return Registration("tentative", "unknown_uncertainty", candidate, support=count,
                            ambiguity=gap, rms=math.sqrt(score), hypotheses=used)
    noise = max(2 * policy.sigma_m ** 2, score)
    cov = noise * np.linalg.inv(information) + np.asarray(policy.systematic)
    if np.any(np.sqrt(np.diag(cov)) > (.1, .1, .05)):
        return Registration("rejected", "uncertainty", hypotheses=used)
    return Registration("accepted", "accepted", candidate, tuple(tuple(float(x) for x in row) for row in cov),
                        count, gap, math.sqrt(score), used)
