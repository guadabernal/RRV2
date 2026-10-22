from dataclasses import asdict, dataclass, replace
import hashlib
import math
from typing import Protocol

import numpy as np

from rrv2.protocol.types import identifier, require, uint
from rrv2.storage.codec import encode

CONVENTION = "log(Z^-1*A^-1*B):right-target:xytheta:1"
GRAPH_BYTES = 512 * 1024


class GraphRejected(ValueError):
    pass


def pose(value):
    require(type(value) is tuple and len(value) == 3)
    require(all(type(v) in (float, int) and math.isfinite(v) for v in value))
    require(max(abs(value[0]), abs(value[1])) <= 1e6 and abs(value[2]) <= math.pi)


def covariance(value):
    require(type(value) is tuple and len(value) == 3
            and all(type(row) is tuple and len(row) == 3 for row in value))
    a = np.asarray(value, dtype=float)
    require(np.isfinite(a).all() and np.allclose(a, a.T, rtol=0, atol=1e-12))
    eigen = np.linalg.eigvalsh(a)
    require(eigen[0] >= 1e-12 and eigen[-1] <= 1e6 and eigen[-1] / eigen[0] <= 1e10)
    return a


def wrap(theta):
    return math.atan2(math.sin(theta), math.cos(theta))


def compose(a, b):
    c, s = math.cos(a[2]), math.sin(a[2])
    return (float(a[0] + c * b[0] - s * b[1]), float(a[1] + s * b[0] + c * b[1]), wrap(a[2] + b[2]))


def inverse(a):
    c, s = math.cos(a[2]), math.sin(a[2])
    return (-c * a[0] - s * a[1], s * a[0] - c * a[1], -a[2])


def between(a, b):
    return compose(inverse(a), b)


def log(a):
    theta = wrap(a[2])
    half = theta / 2
    scale = 1 - theta * theta / 12 if abs(theta) < 1e-7 else half / math.tan(half)
    return np.array((scale * a[0] + half * a[1], -half * a[0] + scale * a[1], theta))


def exp(delta):
    x, y, theta = delta
    a = 1 - theta * theta / 6 if abs(theta) < 1e-7 else math.sin(theta) / theta
    b = theta / 2 if abs(theta) < 1e-7 else (1 - math.cos(theta)) / theta
    return (a * x - b * y, b * x + a * y, wrap(theta))


def adjoint(a):
    c, s = math.cos(a[2]), math.sin(a[2])
    return np.array(((c, -s, a[1]), (s, c, -a[0]), (0., 0., 1.)))


def residual(measurement, a, b):
    return log(between(measurement, between(a, b)))


@dataclass(frozen=True, slots=True)
class Node:
    key: str
    revision: bytes
    initial: tuple
    robot: int
    source_frame: str

    def __post_init__(self):
        identifier(self.key)
        require(type(self.revision) is bytes and len(self.revision) == 32)
        pose(self.initial)
        uint(self.robot, 64)
        require(self.robot > 0)
        identifier(self.source_frame)


@dataclass(frozen=True, slots=True)
class Constraint:
    key: str
    a: str
    b: str
    a_revision: bytes
    b_revision: bytes
    measurement: tuple
    covariance: tuple
    uncertainty: str
    kind: str = "registration"
    accepted: bool = True
    reason: str = "accepted"
    support: int = 0
    ambiguity: float = 0.
    convention: str = CONVENTION

    def __post_init__(self):
        for value in (self.key, self.a, self.b, self.uncertainty, self.reason):
            identifier(value)
        require(self.a != self.b)
        require(all(type(v) is bytes and len(v) == 32 for v in (self.a_revision, self.b_revision)))
        pose(self.measurement)
        covariance(self.covariance)
        require(self.convention == CONVENTION)
        require(self.kind in ("odometry", "registration"))
        require(type(self.accepted) is bool)
        uint(self.support, 32)
        require(type(self.ambiguity) in (float, int) and math.isfinite(self.ambiguity)
                and self.ambiguity >= 0)
        require(not self.accepted or self.kind == "odometry"
                or self.support >= 24 and self.ambiguity >= .0004)


@dataclass(frozen=True, slots=True)
class Anchor:
    node: str
    frame: str
    pose: tuple
    covariance: tuple
    authority: str
    uncertainty: str

    def __post_init__(self):
        for value in (self.node, self.frame, self.authority, self.uncertainty):
            identifier(value)
        pose(self.pose)
        covariance(self.covariance)


@dataclass(frozen=True, slots=True)
class Snapshot:
    source: bytes
    generation: int
    nodes: tuple[Node, ...]
    constraints: tuple[Constraint, ...] = ()
    anchors: tuple[Anchor, ...] = ()
    convention: str = CONVENTION
    iterations: int = 30

    def __post_init__(self):
        require(type(self.source) is bytes and len(self.source) == 32)
        uint(self.generation, 64)
        require(self.convention == CONVENTION)
        require(type(self.iterations) is int and 1 <= self.iterations <= 60)
        for values, cls, maximum in ((self.nodes, Node, 256),
                                     (self.constraints, Constraint, 512), (self.anchors, Anchor, 64)):
            require(type(values) is tuple and len(values) <= maximum)
            for value in values:
                require(type(value) is cls)
                value.__post_init__()
        require(0 < len(self.nodes) and len({n.key for n in self.nodes}) == len(self.nodes))
        require(len({e.key for e in self.constraints}) == len(self.constraints))
        require(len({a.node for a in self.anchors}) == len(self.anchors))
        nodes = {n.key: n for n in self.nodes}
        for e in self.constraints:
            require(e.a in nodes and e.b in nodes)
            require(e.a_revision == nodes[e.a].revision and e.b_revision == nodes[e.b].revision)
        require(all(a.node in nodes for a in self.anchors))
        encode(asdict(self), GRAPH_BYTES, 32768)

    @property
    def digest(self):
        return hashlib.sha256(encode(asdict(self), GRAPH_BYTES, 32768)).digest()


def read_snapshot(value):
    return Snapshot(**{**value, "nodes": tuple(Node(**v) for v in value["nodes"]),
                       "constraints": tuple(Constraint(**v) for v in value["constraints"]),
                       "anchors": tuple(Anchor(**v) for v in value["anchors"])})


@dataclass(frozen=True, slots=True)
class Solution:
    digest: bytes
    poses: tuple
    converged: bool
    iterations: int
    marginals: tuple = ()


@dataclass(frozen=True, slots=True)
class Result:
    digest: bytes
    status: str
    poses: tuple = ()
    rejected: tuple = ()
    residuals: tuple = ()
    iterations: int = 0
    marginals: tuple = ()


class Backend(Protocol):
    def solve(self, snapshot: Snapshot, gauges: tuple[Anchor, ...]) -> Solution: ...


def gate(snapshot):
    adjacency = {node.key: [] for node in snapshot.nodes}
    accepted, rejected = [], []
    for edge in sorted(snapshot.constraints, key=lambda e: (e.kind != "odometry", e.key)):
        if not edge.accepted:
            rejected.append((edge.key, edge.reason))
            continue
        queue = [(edge.a, (0., 0., 0.), np.zeros((3, 3)))]
        visited = {edge.a}
        prediction = None
        for key, transform, cov in queue:
            if key == edge.b:
                prediction = transform, cov
                break
            for other, measured, noise in adjacency[key]:
                if other not in visited:
                    visited.add(other)
                    j = adjoint(inverse(measured))
                    queue.append((other, compose(transform, measured), j @ cov @ j.T + noise))
        if prediction is not None:
            error = between(edge.measurement, prediction[0])
            j = adjoint(inverse(error))
            cov = prediction[1] + j @ np.asarray(edge.covariance) @ j.T
            r = log(error)
            if float(r @ np.linalg.solve(cov, r)) > 16.27:
                rejected.append((edge.key, "inconsistent_cycle"))
                continue
        accepted.append(edge)
        cov = np.asarray(edge.covariance)
        j = adjoint(edge.measurement)
        adjacency[edge.a].append((edge.b, edge.measurement, cov))
        adjacency[edge.b].append((edge.a, inverse(edge.measurement), j @ cov @ j.T))
    return tuple(accepted), tuple(rejected), adjacency


def gauges_for(snapshot, adjacency):
    pending = set(adjacency)
    gauges, frames = [], {}
    while pending:
        root = min(pending)
        component = {root}
        queue = [root]
        for key in queue:
            for other, _, _ in adjacency[key]:
                if other not in component:
                    component.add(other)
                    queue.append(other)
        pending -= component
        anchors = [a for a in snapshot.anchors if a.node in component]
        if anchors:
            require(len({a.frame for a in anchors}) == 1)
            gauges.extend(anchors)
            frame = anchors[0].frame
        else:
            frame = "relative/" + hashlib.sha256(encode(tuple(sorted(component)))).hexdigest()[:24]
            gauges.append(Anchor(root, frame, (0., 0., 0.),
                ((1e-10, 0., 0.), (0., 1e-10, 0.), (0., 0., 1e-10)), "numeric_gauge", "numeric_gauge"))
        frames.update((key, frame) for key in component)
    return tuple(gauges), frames


def solve(snapshot, backend):
    digest = b""
    try:
        require(type(snapshot) is Snapshot)
        snapshot.__post_init__()
        digest = snapshot.digest
        edges, rejected, adjacency = gate(snapshot)
        gauges, frames = gauges_for(snapshot, adjacency)
        admitted = replace(snapshot, constraints=edges)
        solution = backend.solve(admitted, gauges)
        require(type(solution) is Solution and solution.digest == admitted.digest)
        require(type(solution.converged) is bool and type(solution.iterations) is int
                and 0 <= solution.iterations <= snapshot.iterations)
        if not solution.converged:
            return Result(digest, "nonconverged", rejected=rejected)
        require(type(solution.poses) is tuple and len(solution.poses) == len(snapshot.nodes))
        values = {}
        for key, value in solution.poses:
            require(key in frames and key not in values)
            pose(value)
            values[key] = value
        diagnostics = []
        for edge in edges:
            r = residual(edge.measurement, values[edge.a], values[edge.b])
            chi = float(r @ np.linalg.solve(np.asarray(edge.covariance), r))
            require(math.isfinite(chi) and chi <= 25.)
            diagnostics.append((edge.key, chi))
        for anchor in gauges:
            r = log(between(anchor.pose, values[anchor.node]))
            require(float(r @ np.linalg.solve(np.asarray(anchor.covariance), r)) <= 25.)
        require(type(solution.marginals) is tuple)
        if solution.marginals:
            require(len(solution.marginals) == len(values))
            pending = set(values)
            for key, matrix in solution.marginals:
                require(key in pending)
                pending.remove(key)
                covariance(matrix)
        return Result(digest, "ok", tuple((key, frames[key], values[key]) for key in sorted(values)),
                      rejected, tuple(diagnostics), solution.iterations, solution.marginals)
    except (ValueError, TypeError, KeyError, OverflowError, np.linalg.LinAlgError):
        return Result(digest, "invalid")
    except Exception:
        return Result(digest, "failed")


class GTSAM:
    def solve(self, snapshot, gauges):
        import gtsam
        from importlib.metadata import version

        require(version("gtsam") == "4.3.0")
        graph, initial = gtsam.NonlinearFactorGraph(), gtsam.Values()
        indices = {node.key: i for i, node in enumerate(snapshot.nodes)}
        for node in snapshot.nodes:
            initial.insert(indices[node.key], gtsam.Pose2(*node.initial))

        def factor(keys, measured, noise):
            def error(_, values, jacobians):
                poses = [values.atPose2(key) for key in keys]
                def evaluate(arguments):
                    tuples = [(p.x(), p.y(), p.theta()) for p in arguments]
                    return (log(between(measured, tuples[0])) if len(keys) == 1
                            else residual(measured, *tuples))
                if jacobians is not None:
                    for index in range(len(keys)):
                        matrix = np.empty((3, 3), order="F")
                        for axis in range(3):
                            delta = np.zeros(3)
                            delta[axis] = 1e-6
                            plus, minus = list(poses), list(poses)
                            plus[index] = poses[index].retract(delta)
                            minus[index] = poses[index].retract(-delta)
                            matrix[:, axis] = (evaluate(plus) - evaluate(minus)) / 2e-6
                        jacobians[index] = matrix
                return evaluate(poses)
            return gtsam.CustomFactor(gtsam.noiseModel.Gaussian.Covariance(np.asarray(noise)), keys, error)

        for edge in snapshot.constraints:
            graph.add(factor([indices[edge.a], indices[edge.b]], edge.measurement, edge.covariance))
        for anchor in gauges:
            graph.add(factor([indices[anchor.node]], anchor.pose, anchor.covariance))
        params = gtsam.LevenbergMarquardtParams()
        params.setMaxIterations(snapshot.iterations)
        optimizer = gtsam.LevenbergMarquardtOptimizer(graph, initial, params)
        error = optimizer.error()
        converged = error <= 1e-12
        used = 0
        while not converged and used < snapshot.iterations:
            optimizer.iterate()
            used += 1
            current = optimizer.error()
            require(math.isfinite(current) and current <= error + 1e-9)
            converged = current <= 1e-12 or 0 <= error - current <= 1e-8 * max(1., error)
            error = current
        result = optimizer.values()
        poses = []
        for node in snapshot.nodes:
            value = result.atPose2(indices[node.key])
            poses.append((node.key, (value.x(), value.y(), value.theta())))
        marginals = ()
        if converged:
            try:
                posterior = gtsam.Marginals(graph, result)
                marginals = tuple((node.key, tuple(tuple(float(v) for v in row)
                    for row in posterior.marginalCovariance(indices[node.key]))) for node in snapshot.nodes)
                for _, matrix in marginals:
                    covariance(matrix)
            except (RuntimeError, ValueError, np.linalg.LinAlgError):
                marginals = ()
        return Solution(snapshot.digest, tuple(poses), converged, used, marginals)
