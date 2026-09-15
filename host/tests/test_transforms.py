#!/usr/bin/env python3
"""Properties of the orientation transforms and the two-position protocol.

Runnable standalone (`python tests/test_transforms.py`) or under pytest.
No hardware, no display needed.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))       # serial_stub
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # orient/link/protocol

import numpy as np

from serial_stub import ensure_serial
ensure_serial()

from orient import (TRANSFORMS, apply_transform, resolve_transform,
                    landing_cell, quadrant, transform_landing_table)

SIDE = 8


def _perm(name):
    return tuple(apply_transform(np.arange(SIDE * SIDE).reshape(SIDE, SIDE), name).ravel())


def _inverse(name):
    idx = np.arange(SIDE * SIDE).reshape(SIDE, SIDE)
    for cand in TRANSFORMS:
        if (apply_transform(apply_transform(idx, name), cand) == idx).all():
            return cand
    raise AssertionError(f"no inverse found for {name}")


def _simulate_peaks(t_true, scene_cells):
    """Raw peak zones that a sensor whose true correction is t_true produces
    for objects at the given scene cells (apply_transform(raw, t_true) == scene)."""
    inv = _inverse(t_true)
    zones = []
    for (r, c) in scene_cells:
        scene = np.zeros((SIDE, SIDE))
        scene[r, c] = 1.0
        raw = apply_transform(scene, inv)
        rr, cc = np.argwhere(raw == 1.0)[0]
        zones.append(int(rr) * SIDE + int(cc))
    return zones


def test_group_is_eight_distinct_permutations():
    perms = {name: _perm(name) for name in TRANSFORMS}
    assert len(perms) == 8
    assert len(set(perms.values())) == 8, "transforms are not pairwise distinct"
    for name, p in perms.items():
        assert sorted(p) == list(range(SIDE * SIDE)), f"{name} is not a permutation"


def test_flip_both_alias():
    assert resolve_transform("flip-both") == "rot180"
    g = np.arange(64).reshape(8, 8)
    assert (apply_transform(g, "rot180") == np.flipud(np.fliplr(g))).all()


def test_every_transform_has_inverse_in_group():
    for name in TRANSFORMS:
        _inverse(name)


def test_single_position_is_twofold_ambiguous():
    # The rationale for the two-position protocol: any single corner
    # observation is matched by exactly 2 of the 8 transforms (one rotation,
    # one reflection) — so one corner can silently save the wrong mapping.
    for t_true in TRANSFORMS:
        z_tr, _ = _simulate_peaks(t_true, [(0, 7), (0, 0)])
        matches = [n for n in TRANSFORMS
                   if quadrant(*landing_cell(z_tr, n, SIDE), SIDE) == "top-right"]
        assert len(matches) == 2, (t_true, matches)
        assert t_true in matches, (t_true, matches)


def test_two_positions_disambiguate_uniquely():
    # Whatever the true mapping, TOP-RIGHT + TOP-LEFT observations identify it
    # uniquely — for exact corners and for generic in-quadrant placements.
    for t_true in TRANSFORMS:
        for scene_tr, scene_tl in [((0, 7), (0, 0)),   # exact corners
                                   ((1, 5), (2, 2))]:  # generic in-quadrant cells
            z_tr, z_tl = _simulate_peaks(t_true, [scene_tr, scene_tl])
            rows = transform_landing_table(z_tr, z_tl, SIDE)
            matches = [r["transform"] for r in rows if r["match"]]
            assert matches == [t_true], (t_true, scene_tr, scene_tl, matches)


if __name__ == "__main__":
    for fname, fn in sorted(globals().items()):
        if fname.startswith("test_"):
            fn()
    print("test_transforms: OK (8 distinct dihedral elements with inverses; "
          "single-position ambiguity is exactly 2; two positions identify all "
          "8 truths uniquely)")
