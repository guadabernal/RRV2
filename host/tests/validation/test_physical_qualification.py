"""Synthetic fixtures exercise structure only; they are not physical observations."""

import copy
import hashlib
import importlib.util
import json
import os
import socket
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[3] / "scripts/validation/qualify.py"
SPEC = importlib.util.spec_from_file_location("physical_qualify", SCRIPT)
qualify = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(qualify)
ROBOTS = ("ccac39d9b4dc", "68b639d9b4dc", "f0b239d9b4dc", "70b48b0af6e8")
SOURCE = "a" * 40
WHEN = "2026-10-20T12:00:00Z"


def fixture(tmp_path):
    root = tmp_path
    root.mkdir(exist_ok=True)
    raw = root / "synthetic.txt"
    raw.write_text("SYNTHETIC TEST FIXTURE. NO HARDWARE OBSERVATION.\n")
    ref = {"path": raw.name, "sha256": hashlib.sha256(raw.read_bytes()).hexdigest()}
    identities = {}
    for robot in ROBOTS:
        repairs = {}
        if robot in qualify.REPAIR_NEEDS:
            repairs[qualify.REPAIR_NEEDS[robot]] = ref
        identities[robot] = {
            "robot_id": robot, "source_sha": SOURCE, "firmware_image": ref,
            "build_environment": "rrv2_cam" if robot == ROBOTS[3] else "rrv2_wt901",
            "protocol_mode": "2" if robot == ROBOTS[3] else "1", "board_variant": "cam" if robot == ROBOTS[3] else "plus",
            "imu_variant": "none" if robot == ROBOTS[3] else "wt901",
            "configuration_revision": "synthetic", "configuration_canonical": "b" * 64,
            "calibration": ref, "mount": ref, "repairs": repairs, "activation": ref, "rollback_image": ref,
        }

    def record(stage, participants, predecessors):
        start = datetime(2026, 10, 20, 12, 0, tzinfo=timezone.utc) + timedelta(minutes=2 * qualify.STAGES.index(stage))
        end = start + timedelta(seconds=30)
        observed = start + timedelta(seconds=10)
        specs = dict(qualify.METRICS[stage])
        if stage == "stationary":
            if participants[0] != ROBOTS[3]:
                specs["imu_acquisition_stack_high_water"] = qualify.EXTRA_METRICS["imu_acquisition_stack_high_water"]
                specs["imu_acquisition_stack_provisioned"] = qualify.EXTRA_METRICS["imu_acquisition_stack_provisioned"]
            else:
                specs["camera_task_stack_high_water"] = qualify.EXTRA_METRICS["camera_task_stack_high_water"]
                specs["camera_task_stack_provisioned"] = qualify.EXTRA_METRICS["camera_task_stack_provisioned"]
        measurements = {}
        for name, (unit, direction) in specs.items():
            value = 10 if direction == "max" else 100
            if name == "free_heap" or name.endswith("_provisioned"):
                value = 200
            bound = 20 if direction == "max" else 80
            measurements[name] = {
                "measurement": {"value": value, "unit": unit, "uncertainty": 1,
                                "origin": "device_diagnostic" if name in qualify.DEVICE_METRICS else "physical_instrument",
                                "instrument": "synthetic", "method": "synthetic", "operator": "test",
                                "observed_utc": observed.isoformat(), "raw": ref},
                "missing_reason": None,
                "limit": {"value": bound, "unit": unit, "approved_by": "test", "source": ref},
                "limit_missing_reason": None, "unit": unit,
            }
        return {"id": f"{stage}-{len(records)}", "stage": stage, "participants": list(participants),
                "identities": {robot: copy.deepcopy(identities[robot]) for robot in participants},
                "predecessors": list(predecessors), "supervisor": "test", "stop_operator": "test",
                "started_utc": start.isoformat(), "ended_utc": end.isoformat(), "stop_observation": "synthetic",
                "command_budget_s": 45, "clear_area": True, "measurements": measurements,
                "safety_refs": {name: ref for name in qualify.STAGE_EVIDENCE[stage]},
                "reported_outcome": "pass", "supersedes": None, "repair": None}

    records = []
    stationary = {}
    one = {}
    for robot in ROBOTS:
        row = record("stationary", [robot], [])
        records.append(row)
        stationary[robot] = row["id"]
    for robot in ROBOTS:
        row = record("one_robot", [robot], [stationary[robot]])
        records.append(row)
        one[robot] = row["id"]
    records.append(record("two_robots", ROBOTS[:2], [one[robot] for robot in ROBOTS[:2]]))
    first_pair = records[-1]["id"]
    records.append(record("two_robots", ROBOTS[2:], [one[robot] for robot in ROBOTS[2:]]))
    records.append(record("four_robots", ROBOTS, [first_pair, records[-1]["id"]]))
    report = {"schema": qualify.SCHEMA, "kind": "physical", "run_id": "synthetic-fixture",
              "source_sha": SOURCE, "operator": "test", "created_utc": "2026-10-20T13:00:00Z", "stages": records}
    return report, root


def write(tmp_path, report):
    path = tmp_path / "report.json"
    path.write_text(json.dumps(report))
    return path


def test_pending_plan_exclusive_and_offline(tmp_path, monkeypatch, capsys):
    def forbidden(*args, **kwargs):
        raise AssertionError("network or child process attempted")

    monkeypatch.setattr(socket, "socket", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(os, "system", forbidden)
    monkeypatch.setattr(os, "posix_spawn", forbidden)
    monkeypatch.setattr(os, "fork", forbidden)
    isolated = importlib.util.module_from_spec(SPEC)
    SPEC.loader.exec_module(isolated)
    monkeypatch.setattr(isolated, "OUTPUT_ROOT", tmp_path.parent)
    output = tmp_path / "plan"
    args = ["plan", "--output", str(output), "--source-sha", SOURCE, "--robot", ROBOTS[0]]
    assert isolated.main(args) == 0
    assert isolated.main(args) == 2
    assert qualify.validate(output / "plan.json", tmp_path)[0] == "pending"
    data = json.loads((output / "plan.json").read_text())
    assert data["stages"][0]["measurements"]["free_heap"]["measurement"] is None
    assert isolated.main(["validate", "--input", str(output / "plan.json"), "--evidence-root", str(tmp_path)]) == 0
    report, root = fixture(tmp_path)
    assert isolated.main(["validate", "--input", str(write(tmp_path, report)), "--evidence-root", str(root)]) == 0
    with pytest.raises(SystemExit) as help_exit:
        isolated.main(["--help"])
    assert help_exit.value.code == 0
    assert "pending" in capsys.readouterr().out


def test_synthetic_complete_is_only_for_human_review(tmp_path):
    report, root = fixture(tmp_path)
    assert qualify.validate(write(tmp_path, report), root) == ("evidence_complete_for_human_review", [])


@pytest.mark.parametrize("change", [
    lambda x: x["stages"][4]["predecessors"].clear(),
    lambda x: x["stages"][0].update(reported_outcome="fail"),
    lambda x: x["stages"][4]["identities"][ROBOTS[0]].update(configuration_canonical="c" * 64),
    lambda x: x["stages"][0]["identities"][ROBOTS[0]]["repairs"].update(unexpected={"path": "../escape", "sha256": "a" * 64}),
    lambda x: x["stages"][0]["measurements"]["free_heap"]["measurement"].update(uncertainty=True),
    lambda x: x["stages"][0].update(participants=[ROBOTS[0], ROBOTS[0]]),
])
def test_invalid_structure_and_predecessors(tmp_path, change):
    report, root = fixture(tmp_path)
    change(report)
    with pytest.raises(qualify.Invalid):
        qualify.validate(write(tmp_path, report), root)


def test_missing_limit_and_uncertainty_violation_are_incomplete(tmp_path):
    report, root = fixture(tmp_path)
    for row in report["stages"][4:]:
        row["reported_outcome"] = "pending"
    metric = report["stages"][0]["measurements"]["free_heap"]
    metric["limit"] = None
    metric["limit_missing_reason"] = "operator has not approved one"
    assert qualify.validate(write(tmp_path, report), root)[0] == "incomplete"
    metric["limit"] = {"value": 100, "unit": "bytes", "approved_by": "test", "source": metric["measurement"]["raw"]}
    metric["limit_missing_reason"] = None
    assert qualify.validate(write(tmp_path, report), root)[0] == "incomplete"


def test_hash_path_symlink_and_json_bounds(tmp_path):
    report, root = fixture(tmp_path)
    path = write(tmp_path, report)
    (root / "synthetic.txt").write_text("altered")
    with pytest.raises(qualify.Invalid, match="SHA mismatch"):
        qualify.validate(path, root)
    report, root = fixture(tmp_path)
    (root / "synthetic.txt").rename(root / "moved.txt")
    (root / "synthetic.txt").symlink_to(root / "moved.txt")
    with pytest.raises(qualify.Invalid, match="symlink"):
        qualify.validate(write(tmp_path, report), root)
    path.write_text('{"schema":"x","schema":"y"}')
    with pytest.raises(qualify.Invalid, match="duplicate"):
        qualify.validate(path, root)
    path.write_text('{"value":NaN}')
    with pytest.raises(qualify.Invalid, match="nonfinite"):
        qualify.validate(path, root)
    path.write_text(json.dumps([[[[[[[[[[[[[0]]]]]]]]]]]]]))
    with pytest.raises(qualify.Invalid, match="depth"):
        qualify.validate(path, root)
    path.write_bytes(b" " * (qualify.MAX_JSON_BYTES + 1))
    with pytest.raises(qualify.Invalid, match="1 MiB"):
        qualify.validate(path, root)


def test_partial_duplicate_and_spoofed_physical_evidence(tmp_path):
    report, root = fixture(tmp_path)
    path = write(tmp_path, report)
    path.write_text('{"schema":')
    with pytest.raises(qualify.Invalid, match="malformed JSON"):
        qualify.validate(path, root)
    report["stages"][1]["id"] = report["stages"][0]["id"]
    with pytest.raises(qualify.Invalid, match="duplicate stage ID"):
        qualify.validate(write(tmp_path, report), root)
    report, root = fixture(tmp_path)
    report["stages"][4]["measurements"]["stop_distance"]["measurement"]["origin"] = "software_test"
    with pytest.raises(qualify.Invalid, match="requires physical_instrument"):
        qualify.validate(write(tmp_path, report), root)
    report, root = fixture(tmp_path)
    report["stages"][0]["measurements"]["free_heap"]["measurement"]["raw"]["path"] = "../software.json"
    with pytest.raises(qualify.Invalid, match="escapes root"):
        qualify.validate(write(tmp_path, report), root)
    report, root = fixture(tmp_path)
    del report["stages"][0]["safety_refs"]["stop"]
    with pytest.raises(qualify.Invalid, match="safety evidence"):
        qualify.validate(write(tmp_path, report), root)


def test_repaired_failure_needs_new_attributed_evidence(tmp_path):
    report, root = fixture(tmp_path)
    failed = report["stages"][0]
    failed["reported_outcome"] = "fail"
    replacement = copy.deepcopy(failed)
    replacement.update(id="stationary-repair", reported_outcome="pass", supersedes=failed["id"],
                       started_utc="2026-10-20T12:00:40Z", ended_utc="2026-10-20T12:01:10Z")
    fresh = root / "repair.txt"
    fresh.write_text("SYNTHETIC NEW MEASUREMENT AND REPAIR FIXTURE\n")
    fresh_ref = {"path": fresh.name, "sha256": hashlib.sha256(fresh.read_bytes()).hexdigest()}
    replacement["repair"] = fresh_ref
    for metric in replacement["measurements"].values():
        metric["measurement"]["observed_utc"] = "2026-10-20T12:00:50Z"
    report["stages"].insert(1, replacement)
    report["stages"][5]["predecessors"] = [replacement["id"]]
    with pytest.raises(qualify.Invalid, match="new raw measurement"):
        qualify.validate(write(tmp_path, report), root)
    for metric in replacement["measurements"].values():
        metric["measurement"]["raw"] = fresh_ref
        metric["measurement"]["observed_utc"] = "2026-10-20T12:00:50Z"
    assert qualify.validate(write(tmp_path, report), root) == ("evidence_complete_for_human_review", [])
    failed["reported_outcome"] = "pass"
    failed["measurements"]["supply_voltage"]["measurement"]["value"] = 1
    assert qualify.validate(write(tmp_path, report), root) == ("evidence_complete_for_human_review", [])
    replacement["reported_outcome"] = "pending"
    assert qualify.validate(write(tmp_path, {**report, "stages": report["stages"][:5]}), root)[0] == "incomplete"
    replacement["reported_outcome"] = "pass"
    replacement["identities"][ROBOTS[0]]["configuration_canonical"] = "c" * 64
    with pytest.raises(qualify.Invalid, match="predecessor"):
        qualify.validate(write(tmp_path, report), root)


def test_rejects_outside_output_and_special_evidence(tmp_path):
    with pytest.raises(qualify.Invalid, match="under data/qualification"):
        qualify.plan(SOURCE, [ROBOTS[0]], Path("/tmp/outside-qualification"))
    report, root = fixture(tmp_path)
    report["stages"][0]["identities"][ROBOTS[0]]["firmware_image"]["path"] = "./synthetic.txt"
    with pytest.raises(qualify.Invalid, match="escapes root"):
        qualify.validate(write(tmp_path, report), root)
    report, root = fixture(tmp_path)
    (root / "directory").mkdir()
    report["stages"][0]["identities"][ROBOTS[0]]["firmware_image"]["path"] = "directory"
    with pytest.raises(qualify.Invalid, match="not a regular file"):
        qualify.validate(write(tmp_path, report), root)


def test_unresolved_failure_cannot_be_bypassed_with_a_new_pass(tmp_path):
    report, root = fixture(tmp_path)
    failed = report["stages"][0]
    failed["reported_outcome"] = "fail"
    bypass = copy.deepcopy(failed)
    bypass.update(id="bypass", reported_outcome="pass")
    report["stages"].insert(1, bypass)
    report["stages"][5]["predecessors"] = ["bypass"]
    with pytest.raises(qualify.Invalid, match="unresolved unsafe"):
        qualify.validate(write(tmp_path, report), root)


def test_four_robots_require_eligible_pair_coverage_for_every_participant(tmp_path):
    report, root = fixture(tmp_path)
    report["stages"][-1]["predecessors"].pop()
    with pytest.raises(qualify.Invalid, match="not every robot"):
        qualify.validate(write(tmp_path, report), root)
    report, root = fixture(tmp_path)
    report["stages"][-2]["reported_outcome"] = "fail"
    with pytest.raises(qualify.Invalid, match="unsafe"):
        qualify.validate(write(tmp_path, report), root)


@pytest.mark.parametrize("field", ["firmware_image", "calibration", "mount"])
def test_changed_identity_revokes_previously_completed_stages(tmp_path, field):
    report, root = fixture(tmp_path)
    changed = copy.deepcopy(report["stages"][0])
    changed.update(id="changed-identity", reported_outcome="pending")
    new_file = root / "new-identity.txt"
    new_file.write_text("SYNTHETIC CHANGED IDENTITY\n")
    changed["identities"][ROBOTS[0]][field] = {
        "path": new_file.name, "sha256": hashlib.sha256(new_file.read_bytes()).hexdigest(),
    }
    report["stages"].append(changed)
    status, reasons = qualify.validate(write(tmp_path, report), root)
    assert status == "incomplete"
    assert "missing passing four_robots" in reasons


def test_later_failed_trial_revokes_old_success(tmp_path):
    report, root = fixture(tmp_path)
    failed = copy.deepcopy(report["stages"][4])
    failed.update(id="later-failure", reported_outcome="fail", started_utc="2026-10-20T12:07:00Z",
                  ended_utc="2026-10-20T12:07:30Z")
    for metric in failed["measurements"].values():
        metric["measurement"]["observed_utc"] = "2026-10-20T12:07:10Z"
    report["stages"].append(failed)
    status, reasons = qualify.validate(write(tmp_path, report), root)
    assert status == "incomplete"
    assert "later-failure: unresolved unsafe result" in reasons
    assert "missing passing four_robots" in reasons


@pytest.mark.parametrize("mutation", [
    lambda r: r.update(kind="software"),
    lambda r: r.update(schema="rrv2.qualification.v999"),
    lambda r: r["stages"][0]["identities"][ROBOTS[0]].update(imu_variant="none"),
    lambda r: r["stages"][0]["identities"][ROBOTS[0]].update(protocol_mode="0"),
    lambda r: r["stages"][0]["identities"][ROBOTS[0]].update(robot_id=ROBOTS[1]),
    lambda r: r["stages"][0].update(started_utc="2026-10-20 12:00:00"),
    lambda r: r["stages"][0]["measurements"]["free_heap"]["measurement"].update(observed_utc="2026-10-20T11:59:00Z"),
    lambda r: r["stages"][4].update(started_utc=WHEN),
    lambda r: r["stages"][0]["measurements"]["free_heap"].update(unit="kB"),
    lambda r: r["stages"][0]["measurements"]["free_heap"]["limit"].update(value=True),
    lambda r: r["stages"][0].update(command_budget_s=60),
    lambda r: r["stages"][0].update(command_budget_s=20),
    lambda r: r["stages"][4]["measurements"]["stop_distance"]["measurement"].update(value=-1),
    lambda r: r["stages"][0].update(unexpected="unknown"),
])
def test_false_complete_reports_are_invalid(tmp_path, mutation):
    report, root = fixture(tmp_path)
    mutation(report)
    with pytest.raises(qualify.Invalid):
        qualify.validate(write(tmp_path, report), root)


def test_input_and_evidence_are_bounded_regular_files(tmp_path, monkeypatch):
    report, root = fixture(tmp_path)
    path = write(tmp_path, report)
    fifo = root / "fifo"
    os.mkfifo(fifo)
    with pytest.raises(qualify.Invalid, match="regular file"):
        qualify.bounded_json(fifo)
    symlink = tmp_path / "linked-report.json"
    symlink.symlink_to(path)
    with pytest.raises(qualify.Invalid, match="symlink"):
        qualify.bounded_json(symlink)
    linked = tmp_path / "linked-root"
    linked.symlink_to(root, target_is_directory=True)
    with pytest.raises(qualify.Invalid, match="symlink"):
        qualify.validate(path, linked)
    report["stages"][0]["identities"][ROBOTS[0]]["mount"]["path"] = "fifo"
    with pytest.raises(qualify.Invalid, match="regular file"):
        qualify.validate(write(tmp_path, report), root)
    report, root = fixture(tmp_path)
    monkeypatch.setattr(qualify, "MAX_FILE_BYTES", 8)
    with pytest.raises(qualify.Invalid, match="byte limit"):
        qualify.validate(write(tmp_path, report), root)
    monkeypatch.setattr(qualify, "MAX_FILE_BYTES", 1024)
    monkeypatch.setattr(qualify, "MAX_EVIDENCE_BYTES", 8)
    with pytest.raises(qualify.Invalid, match="byte limit"):
        qualify.validate(write(tmp_path, report), root)


def test_file_count_and_nested_symlink_escape(tmp_path, monkeypatch):
    report, root = fixture(tmp_path)
    second = root / "second.txt"
    second.write_text("SYNTHETIC SECOND FILE\n")
    ref = {"path": second.name, "sha256": hashlib.sha256(second.read_bytes()).hexdigest()}
    report["stages"][0]["safety_refs"]["stop"] = ref
    monkeypatch.setattr(qualify, "MAX_FILES", 1)
    with pytest.raises(qualify.Invalid, match="file count"):
        qualify.validate(write(tmp_path, report), root)
    monkeypatch.setattr(qualify, "MAX_FILES", 128)
    (root / "nested").symlink_to(root, target_is_directory=True)
    ref["path"] = "nested/second.txt"
    with pytest.raises(qualify.Invalid, match="symlink"):
        qualify.validate(write(tmp_path, report), root)
    with pytest.raises(qualify.Invalid, match="symlink"):
        qualify.validate(write(tmp_path, report), root / "nested")


def test_partial_write_is_preserved_and_retry_is_exclusive(tmp_path, monkeypatch):
    monkeypatch.setattr(qualify, "OUTPUT_ROOT", tmp_path)
    output = tmp_path / "partial"

    def fail_write(data, stream, **kwargs):
        stream.write('{"schema":')
        raise OSError("synthetic disk full")

    monkeypatch.setattr(qualify.json, "dump", fail_write)
    args = ["plan", "--output", str(output), "--source-sha", SOURCE, "--robot", ROBOTS[0]]
    assert qualify.main(args) == 2
    partial = (output / "plan.json").read_bytes()
    assert partial == b'{"schema":'
    assert qualify.main(args) == 2
    assert (output / "plan.json").read_bytes() == partial


def test_json_admission_bounds_and_private_names(tmp_path):
    path = tmp_path / "input.json"
    path.write_text("[" * 5000 + "0" + "]" * 5000)
    with pytest.raises(qualify.Invalid, match="depth"):
        qualify.bounded_json(path)
    path.write_text("[" + ",".join("0" for _ in range(qualify.MAX_NODES + 1)) + "]")
    with pytest.raises(qualify.Invalid, match="node"):
        qualify.bounded_json(path)
    path.write_text('{"value":Infinity}')
    with pytest.raises(qualify.Invalid, match="nonfinite"):
        qualify.bounded_json(path)
    path.write_text('{"value":1e9999}')
    with pytest.raises(qualify.Invalid, match="nonfinite"):
        qualify.bounded_json(path)
    with pytest.raises(qualify.Invalid, match="private"):
        qualify.bounded_json(tmp_path / "robot_local.h")
    with pytest.raises(qualify.Invalid, match="private"):
        qualify.evidence({"path": "fleet.local.json", "sha256": "a" * 64}, tmp_path, {})


def test_extended_study_needs_explicit_duration_and_attributed_authorization(tmp_path):
    report, root = fixture(tmp_path)
    stage = report["stages"][-1]
    stage["ended_utc"] = "2026-10-20T12:16:00Z"
    with pytest.raises(qualify.Invalid, match="duration"):
        qualify.validate(write(tmp_path, report), root)
    stage["study"] = {"kind": "thermal", "duration_limit_s": 600, "approved_by": "test",
                      "source": stage["safety_refs"]["thermal"]}
    assert qualify.validate(write(tmp_path, report), root)[0] == "evidence_complete_for_human_review"
    stage["study"]["duration_limit_s"] = 599
    with pytest.raises(qualify.Invalid, match="duration"):
        qualify.validate(write(tmp_path, report), root)


def test_plan_rejects_symlink_parent_and_keeps_source_evidence(tmp_path, monkeypatch):
    monkeypatch.setattr(qualify, "OUTPUT_ROOT", tmp_path.parent)
    outside = tmp_path / "outside"
    outside.mkdir()
    (tmp_path / "linked").symlink_to(outside, target_is_directory=True)
    with pytest.raises(OSError):
        qualify.plan(SOURCE, [ROBOTS[0]], tmp_path / "linked/run")
    assert not (outside / "run").exists()
    report, root = fixture(tmp_path)
    before = (root / "synthetic.txt").read_bytes()
    qualify.validate(write(tmp_path, report), root)
    assert (root / "synthetic.txt").read_bytes() == before


@pytest.mark.parametrize("mode", ["identity", "failure"])
def test_revocation_follows_exact_predecessor_edges_across_overlapping_groups(tmp_path, mode):
    report, root = fixture(tmp_path)
    templates = {row["stage"]: row for row in report["stages"]}
    stationary_templates = {row["participants"][0]: row for row in report["stages"] if row["stage"] == "stationary"}
    robots = list(ROBOTS) + [f"{i:012x}" for i in range(5, 9)]
    identities = {row["participants"][0]: row["identities"][row["participants"][0]]
                  for row in report["stages"] if row["stage"] == "stationary"}
    for robot in robots[4:]:
        identities[robot] = {**copy.deepcopy(identities[ROBOTS[0]]), "robot_id": robot}
    report["stages"] = []

    def add(stage, participants, predecessors):
        template = templates[stage]
        if stage == "stationary":
            template = stationary_templates.get(participants[0], stationary_templates[ROBOTS[0]])
        row = copy.deepcopy(template)
        start = datetime(2026, 10, 20, 12, tzinfo=timezone.utc) + timedelta(minutes=len(report["stages"]))
        row.update(id=f"{stage}-{len(report['stages'])}", participants=list(participants),
                   predecessors=list(predecessors), identities={r: copy.deepcopy(identities[r]) for r in participants},
                   started_utc=start.isoformat(), ended_utc=(start + timedelta(seconds=30)).isoformat())
        for metric in row["measurements"].values():
            metric["measurement"]["observed_utc"] = (start + timedelta(seconds=10)).isoformat()
        report["stages"].append(row)
        return row

    stationary = {r: add("stationary", [r], [])["id"] for r in robots}
    single = {r: add("one_robot", [r], [stationary[r]])["id"] for r in robots}
    pairs = [add("two_robots", robots[i:i + 2], [single[r] for r in robots[i:i + 2]])["id"]
             for i in range(0, 8, 2)]
    add("four_robots", robots[::2], pairs)
    add("four_robots", robots[1::2], pairs)
    assert qualify.validate(write(tmp_path, report), root)[0] == "evidence_complete_for_human_review"
    fresh = root / "replacement.txt"
    fresh.write_text("SYNTHETIC REPLACEMENT AND REPAIR\n")
    ref = {"path": fresh.name, "sha256": hashlib.sha256(fresh.read_bytes()).hexdigest()}
    if mode == "identity":
        identities[robots[0]]["firmware_image"] = ref
        replacement = add("stationary", robots[:1], [])
    else:
        failed = add("stationary", robots[:1], [])
        failed["reported_outcome"] = "fail"
        replacement = add("stationary", robots[:1], [])
        replacement.update(supersedes=failed["id"], repair=ref)
        for metric in replacement["measurements"].values():
            metric["measurement"]["raw"] = ref
    single[robots[0]] = add("one_robot", robots[:1], [replacement["id"]])["id"]
    pairs[0] = add("two_robots", robots[:2], [single[r] for r in robots[:2]])["id"]
    add("four_robots", robots[::2], pairs)
    status, reasons = qualify.validate(write(tmp_path, report), root)
    assert status == "incomplete"
    assert any("four_robots: missing eligible coverage" in reason for reason in reasons)
    add("four_robots", robots[1::2], pairs)
    assert qualify.validate(write(tmp_path, report), root)[0] == "evidence_complete_for_human_review"


@pytest.mark.parametrize("left,right", [
    ("main_loop_stack_high_water", "main_loop_stack_provisioned"),
    ("tof_task_stack_high_water", "tof_task_stack_provisioned"),
    ("imu_acquisition_stack_high_water", "imu_acquisition_stack_provisioned"),
    ("camera_task_stack_high_water", "camera_task_stack_provisioned"),
    ("minimum_heap", "free_heap"),
])
def test_impossible_resource_relationships_and_uncertainty(tmp_path, left, right):
    report, root = fixture(tmp_path)
    metrics = report["stages"][3 if left.startswith("camera_") else 0]["measurements"]
    for name, value in [(left, 200), (right, 100)]:
        metrics[name]["measurement"].update(value=value, uncertainty=1)
    with pytest.raises(qualify.Invalid, match="inconsistent"):
        qualify.validate(write(tmp_path, report), root)
    metrics[left]["measurement"].update(value=100)
    assert qualify.validate(write(tmp_path, {**report, "stages": report["stages"][:4]}), root)[0] == "incomplete"
    metrics[left]["measurement"].update(value=102)
    assert qualify.validate(write(tmp_path, {**report, "stages": report["stages"][:4]}), root)[0] == "incomplete"
    metrics[left]["measurement"].update(value=98)
    assert qualify.validate(write(tmp_path, report), root)[0] == "evidence_complete_for_human_review"
    metrics[left]["measurement"].update(value=100)
    metrics[left]["measurement"]["uncertainty"] = 0
    metrics[right]["measurement"]["uncertainty"] = 0
    assert qualify.validate(write(tmp_path, report), root)[0] == "evidence_complete_for_human_review"


def test_loss_percentage_domain_and_uncertainty(tmp_path):
    report, root = fixture(tmp_path)
    metric = report["stages"][-1]["measurements"]["radio_loss_percent"]
    metric["measurement"].update(value=150)
    metric["limit"]["value"] = 100
    with pytest.raises(qualify.Invalid, match="percent"):
        qualify.validate(write(tmp_path, report), root)
    metric["measurement"].update(value=100)
    assert qualify.validate(write(tmp_path, report), root)[0] == "incomplete"
    metric["measurement"]["uncertainty"] = 0
    assert qualify.validate(write(tmp_path, report), root)[0] == "evidence_complete_for_human_review"
    metric["measurement"].update(value=0, uncertainty=1)
    assert qualify.validate(write(tmp_path, report), root)[0] == "incomplete"
    metric["measurement"]["uncertainty"] = 0
    assert qualify.validate(write(tmp_path, report), root)[0] == "evidence_complete_for_human_review"
    metric["limit"]["value"] = 101
    with pytest.raises(qualify.Invalid, match="percent domain"):
        qualify.validate(write(tmp_path, report), root)


@pytest.mark.parametrize("root", [Path("/"), Path.home(), SCRIPT.parents[2], qualify.OUTPUT_ROOT])
def test_broad_evidence_roots_reject_before_any_file_open(tmp_path, monkeypatch, root):
    def forbidden(*args, **kwargs):
        raise AssertionError("file opened before bundle admission")

    monkeypatch.setattr(qualify.os, "open", forbidden)
    with pytest.raises(qualify.Invalid, match="dedicated bundle"):
        qualify.validate(tmp_path / "report.json", root)


@pytest.mark.parametrize("private", ["synthetic-home/.ssh/id_ed25519", "nested/fleet.local.json",
                                    "nested/robot_local.h", ".aws/config", "nested/.env.production",
                                    "nested/credentials.json", ".gnupg/key", "nested/ID_RSA"])
def test_private_paths_reject_before_open(tmp_path, monkeypatch, private):
    def forbidden(*args, **kwargs):
        raise AssertionError("private path opened")

    monkeypatch.setattr(qualify.os, "open", forbidden)
    with pytest.raises(qualify.Invalid, match="private"):
        qualify.validate(tmp_path / private, tmp_path)
    with pytest.raises(qualify.Invalid, match="private"):
        qualify.evidence({"path": private, "sha256": "a" * 64}, tmp_path, {})


def test_report_containment_and_traversal_before_read(tmp_path, monkeypatch):
    root = tmp_path / "bundle"
    root.mkdir()

    def forbidden(*args, **kwargs):
        raise AssertionError("report read before admission")

    monkeypatch.setattr(qualify, "bounded_json", forbidden)
    with pytest.raises(qualify.Invalid, match="inside its evidence bundle"):
        qualify.validate(tmp_path / "report.json", root)
    with pytest.raises(qualify.Invalid, match="traversal"):
        qualify.validate(root / "../report.json", root)


def test_missing_resource_measurement_stays_incomplete(tmp_path):
    report, root = fixture(tmp_path)
    metric = report["stages"][0]["measurements"]["minimum_heap"]
    metric.update(measurement=None, missing_reason="not measured")
    status, reasons = qualify.validate(write(tmp_path, {**report, "stages": report["stages"][:4]}), root)
    assert status == "incomplete"
    assert any("measurement missing" in reason for reason in reasons)
