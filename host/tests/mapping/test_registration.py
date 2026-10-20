from dataclasses import replace

import numpy as np
import pytest

from rrv2.mapping.graph import inverse
from rrv2.mapping.registration import Policy, register, transform

SYSTEMATIC = ((1e-6, 0., 0.), (0., 1e-6, 0.), (0., 0., 1e-6))

def walls():
    return np.vstack((np.column_stack((np.linspace(0, 2, 128), np.zeros(128))),
                      np.column_stack((np.zeros(128), np.linspace(0, 1.5, 128)))))


@pytest.mark.parametrize("truth", [(.23, -.17, .13), (-.4, .4, -.26), (.4, -.4, .26),
                                    (-.4, -.4, .26), (.4, .4, -.26)])
def test_l_shape_covers_search_window_and_has_full_covariance(truth):
    points = walls()
    answer = register(points, transform(points, inverse(truth)), (0., 0., 0.),
                      Policy(sigma_m=.01, uncertainty="synthetic", systematic=SYSTEMATIC))
    assert answer.status == "accepted"
    assert np.allclose(answer.transform, truth, atol=.01)
    cov = np.asarray(answer.covariance)
    assert np.linalg.eigvalsh(cov)[0] > 0
    assert abs(cov[0, 1]) > 1e-7 and abs(cov[0, 2]) > 1e-7
    assert answer.hypotheses == 729


@pytest.mark.parametrize("policy", [Policy(), Policy(sigma_m=.01, uncertainty="synthetic")])
def test_unknown_noise_is_tentative(policy):
    answer = register(walls(), walls(), (0., 0., 0.), policy)
    assert answer.status == "tentative" and answer.covariance is None


def test_repeated_two_axis_structure_has_competing_modes():
    points = np.vstack((np.column_stack((np.linspace(0, .2, 100), np.zeros(100))),
                        np.column_stack((np.zeros(100), np.linspace(0, .2, 100)))))
    repeated = np.vstack((points + (-.25, 0.), points + (.25, 0.)))
    answer = register(repeated, points, (0., 0., 0.),
                      Policy(sigma_m=.01, uncertainty="synthetic", systematic=SYSTEMATIC, distance=.08))
    assert answer.status == "rejected" and answer.reason == "ambiguous"


@pytest.mark.parametrize("fixture", ["wall", "none", "corridor", "few", "contradiction"])
def test_bad_geometry_does_not_create_constraint(fixture):
    a = walls()
    b = a.copy()
    free = ()
    if fixture == "wall":
        a = b = np.column_stack((np.linspace(0, 2, 128), np.zeros(128)))
    elif fixture == "none":
        b += 9
    elif fixture == "corridor":
        a = b = np.vstack((np.column_stack((np.linspace(0, 5, 128), np.zeros(128))),
                          np.column_stack((np.linspace(0, 5, 128), np.ones(128)))))
    elif fixture == "few":
        b = b[:8]
    else:
        free = a.copy()
    result = register(a, b, (0., 0., 0.), Policy(sigma_m=.01, uncertainty="synthetic",
                      systematic=SYSTEMATIC), free=free)
    assert result.status == "rejected"


def test_deadline_and_input_bounds():
    result = register(walls(), walls(), (0., 0., 0.), Policy(deadline_s=.05))
    assert result.status == "rejected" and result.reason == "deadline"
    with pytest.raises(ValueError):
        register(np.zeros((4097, 2)), walls(), (0., 0., 0.))
    with pytest.raises(ValueError):
        replace(Policy(), steps=25)
