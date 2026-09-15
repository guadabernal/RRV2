"""End-to-end smoke test for the short one-target feasibility workflow."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from serial_stub import ensure_serial
ensure_serial()

import link as linkmod
import quick_report
import runner
from synth_device import QUICK_SCENE_BY_TAG, SynthDevice

BASE = Path(__file__).resolve().parents[2]


def _run(kind: str, root: Path):
    doc = runner.load_trial(BASE / "configs" / "trials" / f"quick_{kind}.yaml")
    # Keep CI fast while exercising every pair and the transition refill path.
    doc["defaults"].update(capture_frames=3, settle_s=0.0, countdown_s=0.0)
    out = root / kind
    lk = linkmod.Link(
        transport=SynthDevice(scene_by_tag=QUICK_SCENE_BY_TAG, targets_per_zone=1),
        print_logs=False,
    )
    tr = runner.TrialRunner(lk, doc, out, f"quick_{kind}_test", autopilot=True)
    assert tr.run() == 0
    result = quick_report.generate_quick_report(out, show=False)
    return out, result


def test_quick_one_target_workflow():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        for kind in ("tape", "led"):
            out, result = _run(kind, root)
            assert result["metrics"]["detected"].all()
            assert (out / "quick_maps.png").stat().st_size > 10_000
            assert (out / "quick_bearing.png").stat().st_size > 5_000
            assert (out / "quick_summary.txt").stat().st_size > 300

            df = pd.read_csv(out / "frames.csv", low_memory=False)
            # Stock SparkFun one-target build is accepted; target-1 cells are blank.
            assert df["z0_t1_sig"].isna().all()
            assert df["led_transition"].eq(0).all()
            assert df["ranging_freq"].eq(10).all()

        assert (root / "tape" / "quick_range.png").exists()
        assert (root / "led" / "quick_blinding.png").exists()


def test_robust_noise_fallback_ignores_sparse_marker_peaks():
    # Integer-quantized background deltas can have MAD == 0.  Sparse marker
    # peaks must not be folded into a plain standard-deviation fallback.
    delta = np.zeros(64, dtype=float)
    delta[27] = 130.0
    delta[28] = 90.0
    residual, noise = quick_report._robust_residual(delta)
    assert residual[27] == 130.0
    assert noise == 1.0
