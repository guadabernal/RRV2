#!/usr/bin/env python3
"""Which of the 8 flips and rotations turns a raw ToF zone grid into the scene.

    python main/host/marker_study/orient.py rot90

The lens inverts the image and the zone numbering adds its own mapping, so raw zones
are not scene orientation. The transform is applied at plot time only; CSVs stay raw.
Every direction here means looking out from behind the sensor. Finding the transform
needed the serial capture wizard, which is in git history at b3bb93d:host/orient.py.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

import numpy as np

BASE_DIR = Path(__file__).resolve().parents[3]
DATA_DIR = BASE_DIR / "data"
ORIENTATION_JSON = DATA_DIR / "orientation.json"

VIEWPOINT = "from behind the sensor, looking out along its optical axis"

# ---------------------------------------------------------------------------
# The 8 dihedral transforms of a square grid.
# np.rot90 rotates counterclockwise; "flip-h" mirrors left<->right.
# ---------------------------------------------------------------------------
TRANSFORMS = {
    "identity":       lambda g: np.asarray(g),
    "rot90":          lambda g: np.rot90(g, 1),
    "rot180":         lambda g: np.rot90(g, 2),
    "rot270":         lambda g: np.rot90(g, 3),
    "flip-h":         lambda g: np.fliplr(g),
    "flip-v":         lambda g: np.flipud(g),
    "transpose":      lambda g: np.asarray(g).T,
    "anti-transpose": lambda g: np.flipud(np.fliplr(np.asarray(g))).T,
}
ALIASES = {"flip-both": "rot180"}  # flipping both axes == 180° rotation


def resolve_transform(name: str) -> str:
    name = ALIASES.get(name, name)
    if name not in TRANSFORMS:
        raise SystemExit(f"unknown transform {name!r} — options: "
                         f"{', '.join(TRANSFORMS)} (alias: flip-both)")
    return name


def apply_transform(grid: np.ndarray, name: str) -> np.ndarray:
    return TRANSFORMS[resolve_transform(name)](grid)


def load_orientation(default: str = "identity") -> str:
    """Read the saved transform. Other scripts (plot_grid, analyze) use this."""
    if ORIENTATION_JSON.exists():
        with open(ORIENTATION_JSON, encoding="utf-8") as f:
            return resolve_transform(json.load(f)["transform"])
    print(f"[orient] WARNING: {ORIENTATION_JSON} not found — save one with "
          f"orient.py NAME first. Falling back to '{default}'.", file=sys.stderr)
    return default


def save_orientation(name: str):
    DATA_DIR.mkdir(exist_ok=True)
    doc = {"transform": resolve_transform(name), "saved_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "viewpoint": VIEWPOINT}
    ORIENTATION_JSON.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    print(f"[orient] saved transform '{doc['transform']}' -> {ORIENTATION_JSON}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("transform", choices=[*TRANSFORMS, *ALIASES])
    save_orientation(ap.parse_args().transform)
