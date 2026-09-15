#!/usr/bin/env python3
"""End-to-end offline trial: runner.py drives the synthetic device through
tests/fixtures/mini_trial.yaml in autopilot, then the output is checked for
shape and content (M4 extends this by feeding the result to plot_grid.py and
analyze.py). Runnable standalone or under pytest.
"""

import csv
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from serial_stub import ensure_serial
ensure_serial()

import link as linkmod
import runner as runnermod
from synth_device import SynthDevice

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "mini_trial.yaml"

from synth_device import DEMO_SCENE_BY_TAG  # noqa: E402  (single source with runner --synth)

SCENE_BY_TAG = DEMO_SCENE_BY_TAG


def run_mini_trial(tmp: Path):
    doc = runnermod.load_trial(FIXTURE)
    doc["force"] = False
    lk = linkmod.Link(transport=SynthDevice(scene_by_tag=SCENE_BY_TAG),
                      print_logs=False)
    tr = runnermod.TrialRunner(lk, doc, tmp / "mini", "mini_trial_test",
                               autopilot=True)
    code = tr.run()
    assert code == 0, f"runner exit code {code}"
    return tmp / "mini"


def _load_rows(out_dir: Path):
    with open(out_dir / "frames.csv", newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        header = next(reader)
        rows = list(reader)
    return header, rows


def _col(header, rows, name, phase=None):
    i = header.index(name)
    p = header.index("phase_name")
    return [r[i] for r in rows if phase is None or r[p] == phase]


def test_runner_end_to_end():
    with tempfile.TemporaryDirectory() as td:
        out_dir = run_mini_trial(Path(td))

        header, rows = _load_rows(out_dir)

        # exact schema: 23 metadata cols + 64*3 zone cols + 64*2*5 target cols
        assert header == runnermod.CSV_COLS
        assert len(header) == 23 + 64 * 3 + 64 * 2 * 5 == 855

        # drift 2*4 + phases 6+6+6 + sweep 2*6 + led 6 + led_off 4
        assert len(rows) == 48, len(rows)

        assert set(_col(header, rows, "scene_state")) == {"S0", "S2", "S3", "DRIFT"}
        assert set(_col(header, rows, "drift_flag")) == {"0"}

        # config columns are silicon truth: the sweep really changed sharpener,
        # and the restore really put it back for the following led phase
        assert set(_col(header, rows, "sharpener", phase="s3_sweep[sh0]")) == {"0"}
        assert set(_col(header, rows, "sharpener", phase="s3_sweep[sh20]")) == {"20"}
        # restore sends SHARP 5; the silicon (and synth_device) read it back as 4
        # (5*255//100 = 12 -> 12*100//255 = 4), which is what the CSV records
        assert set(_col(header, rows, "sharpener", phase="s3_led_check")) == {"4"}

        # tape marker visible in raw zone columns once "s3" tags select the scene
        s0_sig = [int(v) for v in _col(header, rows, "z27_t0_sig", phase="s0_room")]
        s3_sig = [int(v) for v in _col(header, rows, "z27_t0_sig", phase="s3_tape")]
        assert max(s0_sig) < 5000 and min(s3_sig) > 100000

        # LED phase: device LED on -> ambient bump + degraded status in LED zones
        led_amb = [int(v) for v in _col(header, rows, "z35_amb", phase="s3_led_check")]
        dark_amb = [int(v) for v in _col(header, rows, "z35_amb", phase="s3_tape")]
        assert min(led_amb) > max(dark_amb) + 50
        assert set(_col(header, rows, "z35_t0_status", phase="s3_led_check")) == {"3"}
        assert set(_col(header, rows, "led_state", phase="s3_led_check")) == {"1"}
        led_tr = _col(header, rows, "led_transition", phase="s3_led_check")
        assert set(led_tr) == {"0"}  # known-contaminated transition row was discarded/refilled
        meta_now = json.loads((out_dir / "meta.json").read_text())
        assert meta_now["integrity"]["transition_frames_discarded"] >= 1

        # per-frame host timestamps present and monotonic-ish
        ts = [float(v) for v in _col(header, rows, "host_ts")]
        assert all(b >= a for a, b in zip(ts, ts[1:]))

        # tags rode the frames in-band
        assert set(_col(header, rows, "tag", phase="s3_sweep[sh0]")) == {"s3sw-sh0"}

        # sidecar
        meta = json.loads((out_dir / "meta.json").read_text(encoding="utf-8"))
        assert meta["status"] == "completed"
        assert meta["rows_written"] == 48
        assert meta["banner"]["nb_target_per_zone"] == "2"
        assert meta["drift"]["evaluated"] and not meta["drift"]["flagged"]
        assert meta["protocol_version"] == 1
        assert len(meta["phase_summaries"]) == 9  # 2 brackets + 7 captures
        assert meta["trial"]["marker_type"] == "tape"


def test_plot_and_analyze_consume_trial():
    """M4: plot_grid.py and analyze.py run purely from the CSVs the runner
    produced — no hardware, Agg backend, explicit transform for determinism."""
    import analyze as analyzemod
    import plot_grid as plotmod

    with tempfile.TemporaryDirectory() as td:
        out_dir = run_mini_trial(Path(td))

        plotmod.make_grids(out_dir, transform="identity", show=False)
        grid, diff = out_dir / "grid.png", out_dir / "diff_grid.png"
        assert grid.exists() and grid.stat().st_size > 20_000
        assert diff.exists() and diff.stat().st_size > 10_000

        metrics = analyzemod.analyze_trial(out_dir, transform="identity")
        m = {x["metric"]: x["value"] for x in metrics}
        assert m["marker_type"] == "tape"
        assert m["marker_zones"] == "27 28"
        assert float(m["contrast_ratio"]) > 50
        assert abs(float(m["bearing"])) < 3.0          # marker is near-centred
        assert abs(float(m["distance_error_mean"])) < 30  # synth tape at 1000 mm
        assert m["ambient_leak_check"] == "PASS"       # synth leak is 0
        assert m["drift_flagged"] == 0
        assert (out_dir / "metrics.csv").exists()

        # the leak detector actually detects: rerun analysis on a leaky scene
        scenes = dict(SCENE_BY_TAG)
        scenes[r"s3"] = dict(SCENE_BY_TAG[r"s3"], ambient_leak_kcps=25)
        doc = runnermod.load_trial(FIXTURE)
        doc["force"] = False
        lk = linkmod.Link(transport=SynthDevice(scene_by_tag=scenes),
                          print_logs=False)
        leaky_dir = Path(td) / "leaky"
        assert runnermod.TrialRunner(lk, doc, leaky_dir, "leaky_test",
                                     autopilot=True).run() == 0
        metrics = analyzemod.analyze_trial(leaky_dir, transform="identity")
        m = {x["metric"]: x["value"] for x in metrics}
        assert m["ambient_leak_check"] == "FAIL"
        assert float(m["ambient_leak_d_median"]) > 10


def test_synth_cli_flag_runs_full_tape_pilot():
    """`runner.py --synth --autopilot` rehearses the real tape_pilot.yaml end
    to end: 12 captures x 30 frames + 2 drift brackets x 10 = 380 rows."""
    trial_id = "synth_cli_selftest"
    out = runnermod.DATA_DIR / trial_id
    yaml_path = runnermod.BASE_DIR / "configs" / "trials" / "tape_pilot.yaml"
    argv_before = sys.argv
    try:
        sys.argv = ["runner.py", str(yaml_path), "--synth", "--autopilot",
                    "--trial-id", trial_id]
        try:
            runnermod.main()
            raise AssertionError("main() should sys.exit")
        except SystemExit as e:
            assert e.code == 0, e.code
        header, rows = _load_rows(out)
        assert len(header) == 855
        assert len(rows) == 380, len(rows)
        meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
        assert meta["status"] == "completed"
    finally:
        sys.argv = argv_before
        shutil.rmtree(out, ignore_errors=True)


def test_resolution_change_mid_trial_survives():
    """A RES 16 set_config phase must not crash the change assertion or the
    drift comparison — the baseline resets at the new resolution instead."""
    import yaml
    trial = {
        "trial": {"marker_type": "none", "distance_m": 1.0, "bearing_deg": 0.0,
                  "yaw_deg": 0.0, "lighting": "synthetic"},
        "defaults": {"capture_frames": 3, "settle_s": 0.0, "countdown_s": 0},
        "drift": {"frames": 3, "sig_threshold_kcps": 250, "amb_threshold_kcps": 15},
        "assert": {"sig_floor_kcps": 250, "amb_floor_kcps": 10},
        "phases": [
            {"name": "p64", "type": "manual", "scene_state": "S0", "tag": "p64",
             "prompt": "synthetic"},
            {"name": "p16", "type": "set_config", "scene_state": "S1", "tag": "p16",
             "commands": ["RES 16"]},
            {"name": "p64b", "type": "set_config", "scene_state": "S2", "tag": "p64b",
             "commands": ["RES 64"]},
        ],
    }
    with tempfile.TemporaryDirectory() as td:
        ypath = Path(td) / "res_change.yaml"
        ypath.write_text(yaml.safe_dump(trial), encoding="utf-8")
        doc = runnermod.load_trial(ypath)
        doc["force"] = False
        lk = linkmod.Link(transport=SynthDevice(), print_logs=False)
        out = Path(td) / "res_change"
        assert runnermod.TrialRunner(lk, doc, out, "res_change_test",
                                     autopilot=True).run() == 0
        header, rows = _load_rows(out)
        assert len(rows) == 3 * 3 + 2 * 3  # 3 phases + 2 drift brackets
        # 4x4 rows leave zones 16..63 empty
        p16_z60 = _col(header, rows, "z60_amb", phase="p16")
        assert set(p16_z60) == {""}
        meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
        assert meta["status"] == "completed"
        assert meta["drift"]["evaluated"]  # both brackets at 64 zones -> comparable


def test_drift_flags_every_row():
    # the room "changes" between the pre and post brackets: the post-bracket
    # tag switches the synth scene to a brighter ambient
    scenes = dict(SCENE_BY_TAG)
    scenes[r"drift_post"] = {"ambient_kcps": 60}
    with tempfile.TemporaryDirectory() as td:
        doc = runnermod.load_trial(FIXTURE)
        doc["force"] = False
        lk = linkmod.Link(transport=SynthDevice(scene_by_tag=scenes),
                          print_logs=False)
        tr = runnermod.TrialRunner(lk, doc, Path(td) / "drifty",
                                   "drift_test", autopilot=True)
        assert tr.run() == 0
        header, rows = _load_rows(Path(td) / "drifty")
        # flagged on EVERY row (never discarded), and recorded in the sidecar
        assert set(_col(header, rows, "drift_flag")) == {"1"}
        assert len(rows) == 48
        meta = json.loads((Path(td) / "drifty" / "meta.json").read_text(encoding="utf-8"))
        assert meta["drift"]["flagged"] is True


if __name__ == "__main__":
    test_runner_end_to_end()
    test_plot_and_analyze_consume_trial()
    test_synth_cli_flag_runs_full_tape_pilot()
    test_resolution_change_mid_trial_survives()
    test_drift_flags_every_row()
    print("test_runner_offline: OK (48 rows, 855-column schema, silicon-truth "
          "config columns, marker visible in raw zones, LED transition rule, "
          "sidecar complete)")
