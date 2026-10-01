"""Radio experiment tooling is offline; native driver scenarios follow provider acceptance."""
import csv
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts/radio/experiment.py"
spec = importlib.util.spec_from_file_location("radio_experiment", SCRIPT)
experiment = importlib.util.module_from_spec(spec)
spec.loader.exec_module(experiment)


def csv_input(rows):
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=experiment.FIELDS)
    writer.writeheader()
    for overrides in rows:
        row = dict.fromkeys(experiment.FIELDS, "")
        row.update(trial=1, robot_id=5, session_id=6, elapsed_s=0)
        row.update(overrides)
        writer.writerow(row)
    output.seek(0)
    return output


def test_matrix_is_reproducible_blocked_and_changes_one_factor():
    rows = experiment.matrix(41, 4)
    assert rows == experiment.matrix(41, 4)
    assert rows != experiment.matrix(42, 4)
    assert len(rows) == 24
    for repeat in range(1, 5):
        block = [r for r in rows if r["repeat"] == repeat]
        assert {r["changed"] for r in block} == {"baseline", *experiment.FACTORS}
        for row in block:
            assert row["physical_outcome"] == "unvalidated"
            changed = [key for key, levels in experiment.FACTORS.items() if row[key] != levels[0]]
            assert changed == ([] if row["changed"] == "baseline" else [row["changed"]])


@pytest.mark.parametrize("repeats", [0, 21, -1])
def test_matrix_bounds(repeats):
    with pytest.raises(ValueError):
        experiment.matrix(repeats=repeats)


def test_numeric_summary_retains_identity_unknowns_and_incremental_loss():
    result = experiment.summarize(csv_input([
        dict(ack_latency_ms=20, event_loss=2),
        dict(elapsed_s=1, ack_latency_ms=30, disconnect_reason=3, sdk_code=-1),
        dict(elapsed_s=2, boot_id=9, event_loss=1),
        dict(elapsed_s=3, boot_id=9, session_id=7, rssi_dbm=-60),
    ]))
    assert result["physical_outcome"] == "unvalidated"
    a, b, c = result["groups"]
    assert a["boot_id"] is None and a["rows"] == 2
    assert a["event_loss"] == 2 and b["event_loss"] == 1
    assert a["samples"]["ack_latency_ms"] == dict(count=2, median=20, p95=30, maximum=30)
    assert a["samples"]["state_gap_ms"]["median"] is None
    assert a["disconnects"] == [dict(elapsed_s=1, reason=3, sdk_code=-1)]
    assert c["samples"]["rssi_dbm"]["median"] == -60


@pytest.mark.parametrize("bad", [dict(ack_latency_ms="nan"), dict(rssi_dbm=0),
    dict(elapsed_s=-1), dict(boot_id=0), dict(session_id=2**32),
    dict(robot_id=2**64), dict(disconnect_reason=11), dict(sdk_code=2**31),
    dict(event_loss=-1), dict(trial=121), dict(tof_gap_ms="SECRET_CANARY"),
    dict(robot_id="9"*1900)])
def test_invalid_observation_rejected(bad):
    with pytest.raises(ValueError):
        experiment.summarize(csv_input([bad]))


def test_time_regression_is_per_identity():
    with pytest.raises(ValueError, match="regressed"):
        experiment.summarize(csv_input([dict(elapsed_s=10), dict(elapsed_s=9)]))
    assert len(experiment.summarize(csv_input([
        dict(elapsed_s=10), dict(elapsed_s=0, session_id=8)]))["groups"]) == 2


def test_line_row_and_group_limits(monkeypatch):
    with pytest.raises(ValueError, match="line exceeds"):
        experiment.summarize(io.StringIO("x" * (experiment.MAX_LINE+1)))
    monkeypatch.setattr(experiment, "MAX_ROWS", 1)
    with pytest.raises(ValueError, match="count exceeds"):
        experiment.summarize(csv_input([{}, {}]))
    monkeypatch.setattr(experiment, "MAX_ROWS", 50000)
    with pytest.raises(ValueError, match="group count"):
        experiment.summarize(csv_input([dict(session_id=n+1) for n in range(1025)]))


@pytest.mark.parametrize("data", ["wrong,headers\n", ",".join(experiment.FIELDS)+"\n1,2\n",
    ",".join(experiment.FIELDS)+"\n"+",".join(["1"]*13)+"\n"])
def test_closed_columns(data):
    with pytest.raises(ValueError):
        experiment.summarize(io.StringIO(data))


def test_cli_offline_roundtrip_and_redacted_errors(tmp_path):
    header = subprocess.run([sys.executable, str(SCRIPT), "header"], capture_output=True, text=True, check=True)
    assert header.stdout.strip() == ",".join(experiment.FIELDS)
    data = tmp_path / "observations.csv"
    data.write_text(csv_input([dict(ack_latency_ms=5)]).getvalue())
    result = subprocess.run([sys.executable, str(SCRIPT), "summarize", str(data)], capture_output=True, text=True, check=True)
    assert json.loads(result.stdout)["groups"][0]["samples"]["ack_latency_ms"]["count"] == 1
    data.write_text("SECRET_CANARY\n")
    bad = subprocess.run([sys.executable, str(SCRIPT), "summarize", str(data)], capture_output=True, text=True)
    assert bad.returncode == 2 and "SECRET_CANARY" not in bad.stdout+bad.stderr
    assert str(data) not in bad.stderr
