from dataclasses import replace
import math

import numpy as np
import pytest

from rrv2.mapping.graph import (Anchor, Constraint, GTSAM, Node, Snapshot, Solution,
                                between, compose, exp, inverse, log, residual, solve)

COV = ((.0025, .001, -.0003), (.001, .01, .0005), (-.0003, .0005, .0016))
REV = b"r" * 32
TRUTH = ((.3, -.4, .9), (1.1, .7, 1.2), (1.8, .2, -.2))


def snapshot():
    nodes = tuple(Node(str(i), REV, compose(value, (.03, -.02, .01)), 1, "odom/test")
                  for i, value in enumerate(TRUTH))
    edges = tuple(Constraint(str(i), str(i), str(i + 1), REV, REV,
                              between(TRUTH[i], TRUTH[i + 1]), COV, "synthetic",
                              kind="odometry") for i in range(2))
    return Snapshot(b"s" * 32, 3, nodes, edges,
                    (Anchor("0", "world/fixture", TRUTH[0], COV, "synthetic", "synthetic"),))


class Exact:
    def solve(self, request, gauges):
        return Solution(request.digest, tuple((str(i), value) for i, value in enumerate(TRUTH)), True, 1)


@pytest.fixture(params=["fake", "gtsam"])
def backend(request):
    if request.param == "gtsam":
        pytest.importorskip("gtsam")
        return GTSAM()
    return Exact()


def test_backend_contract_known_transform(backend):
    answer = solve(snapshot(), backend)
    assert answer.status == "ok" and len(answer.poses) == 3
    for (key, frame, value), truth in zip(answer.poses, TRUTH):
        assert frame == "world/fixture"
        assert np.allclose(value, truth, atol=2e-5)
    assert max(value for _, value in answer.residuals) < 1e-6
    if isinstance(backend, GTSAM):
        assert {key for key, _ in answer.marginals} == {'0', '1', '2'}
        assert all(np.linalg.eigvalsh(matrix)[0] > 0 for _, matrix in answer.marginals)
        assert np.allclose(answer.marginals[0][1], COV, rtol=.001, atol=1e-6)


@pytest.mark.parametrize("fault", ["digest", "missing", "extra", "nan", "nonconverged",
                                  "exception", "gauge", "residual"])
def test_backend_outputs_cannot_publish_partial_or_wrong_result(backend, fault):
    class Broken:
        def solve(self, request, gauges):
            answer = backend.solve(request, gauges)
            if fault == "digest":
                return replace(answer, digest=bytes(32))
            if fault == "missing":
                return replace(answer, poses=answer.poses[:-1])
            if fault == "extra":
                return replace(answer, poses=answer.poses + (("extra", (0., 0., 0.)),))
            if fault == "nan":
                return replace(answer, poses=(("0", (math.nan, 0., 0.)),) + answer.poses[1:])
            if fault == "nonconverged":
                return replace(answer, converged=False)
            if fault == "exception":
                raise RuntimeError("backend stopped")
            if fault == "gauge":
                return replace(answer, poses=tuple((key, (v[0] + 1., v[1], v[2])) for key, v in answer.poses))
            return replace(answer, poses=answer.poses[:2] + (("2", (9., 9., 0.)),))
    result = solve(snapshot(), Broken())
    assert result.status != "ok" and result.poses == ()


@pytest.mark.parametrize("fault", ["convention", "covariance", "source_revision", "duplicate", "nan"])
def test_invalid_input_never_reaches_backend(backend, fault):
    value = snapshot()
    if fault == "convention":
        object.__setattr__(value.constraints[0], "convention", "xytheta")
    elif fault == "covariance":
        object.__setattr__(value.constraints[0], "covariance", ((1., 0., 0.), (0., -1., 0.), (0., 0., 1.)))
    elif fault == "source_revision":
        object.__setattr__(value.constraints[0], "a_revision", bytes(32))
    elif fault == "duplicate":
        object.__setattr__(value, "nodes", value.nodes + (value.nodes[0],))
    else:
        object.__setattr__(value.nodes[0], "initial", (math.nan, 0., 0.))
    called = []
    class Guard:
        def solve(self, *args):
            called.append(True)
            return backend.solve(*args)
    assert solve(value, Guard()).status == "invalid"
    assert not called


def test_false_loop_and_rejected_edges_are_excluded(backend):
    value = snapshot()
    false = Constraint("false", "0", "2", REV, REV, (4., -3., 1.), COV, "synthetic",
                       support=96, ambiguity=1.)
    excluded = replace(false, key="declined", accepted=False, reason="ambiguous")
    result = solve(replace(value, constraints=value.constraints + (false, excluded)), backend)
    assert result.status == "ok"
    assert result.rejected == (("declined", "ambiguous"), ("false", "inconsistent_cycle"))
    assert np.allclose(result.poses[-1][2], TRUTH[-1], atol=2e-5)


def test_disconnected_components_use_named_relative_gauges():
    pytest.importorskip("gtsam")
    value = snapshot()
    nodes = value.nodes + (Node("x", REV, (8., 9., 1.), 2, "odom/other"),
                           Node("y", REV, (9., 9., 1.), 2, "odom/other"))
    edge = Constraint("xy", "x", "y", REV, REV, (1., 0., .2), COV, "synthetic", kind="odometry")
    result = solve(replace(value, nodes=nodes, constraints=value.constraints + (edge,)), GTSAM())
    assert result.status == "ok"
    poses = {key: (frame, p) for key, frame, p in result.poses}
    assert poses["x"][0].startswith("relative/") and poses["x"][0] == poses["y"][0]
    assert np.allclose(poses["x"][1], (0., 0., 0.), atol=1e-5)
    assert np.allclose(poses["y"][1], (1., 0., .2), atol=1e-5)


def test_correlated_covariance_matches_independent_scipy_log_residual():
    pytest.importorskip("gtsam")
    scipy = pytest.importorskip("scipy.optimize")
    value = snapshot()
    loop = Constraint("loop", "0", "2", REV, REV,
        compose(between(TRUTH[0], TRUTH[2]), (.015, -.02, .025)), COV, "synthetic",
        support=96, ambiguity=1.)
    value = replace(value, constraints=value.constraints + (loop,))
    answer = solve(value, GTSAM())
    assert answer.status == "ok"
    whiten = np.linalg.inv(np.linalg.cholesky(np.asarray(COV)))
    def errors(flat):
        poses = flat.reshape(-1, 3)
        rows = [whiten @ residual(e.measurement, poses[int(e.a)], poses[int(e.b)]) for e in value.constraints]
        rows.append(whiten @ log(between(TRUTH[0], poses[0])))
        return np.concatenate(rows)
    independent = scipy.least_squares(errors, np.array(TRUTH).ravel(), xtol=1e-12, ftol=1e-12, gtol=1e-12)
    assert independent.success
    assert np.allclose(np.array([v for _, _, v in answer.poses]).ravel(), independent.x, atol=3e-5)
    diagonal = tuple(tuple(float(COV[i][j]) if i == j else 0. for j in range(3)) for i in range(3))
    wrong = replace(value, constraints=tuple(replace(e, covariance=diagonal) for e in value.constraints),
                    anchors=tuple(replace(a, covariance=diagonal) for a in value.anchors))
    wrong_answer = solve(wrong, GTSAM())
    assert wrong_answer.status == "ok"
    assert np.linalg.norm(np.array([v for _, _, v in wrong_answer.poses]).ravel() - independent.x) > .001


def test_log_exp_and_inverse_at_rotated_pose():
    for delta in ((.4, -.3, .8), (.1, .2, 1e-10), (-.2, .1, -2.1)):
        assert np.allclose(log(exp(delta)), delta, atol=1e-12)
    assert np.allclose(compose(TRUTH[0], inverse(TRUTH[0])), (0., 0., 0.), atol=1e-12)
