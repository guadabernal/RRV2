"""Offline physical qualification planning and evidence validation."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import stat
import sys
import uuid
from datetime import datetime
from pathlib import Path


SCHEMA = "rrv2.qualification.v1"
OUTPUT_ROOT = Path(__file__).resolve().parents[2] / "data/qualification"
MAX_JSON_BYTES = 1_048_576
MAX_DEPTH = 12
MAX_NODES = 12_000
MAX_FILES = 128
MAX_EVIDENCE_BYTES = 512 * 1024 * 1024
MAX_FILE_BYTES = 64 * 1024 * 1024
SHA = re.compile(r"[0-9a-f]{64}\Z")
SOURCE_SHA = re.compile(r"[0-9a-f]{40}\Z")
ROBOT = re.compile(r"[0-9a-f]{12}\Z")
NAME = re.compile(r"[A-Za-z0-9_.-]{1,64}\Z")
UNIT = re.compile(r"[A-Za-z][A-Za-z0-9/%._-]{0,31}\Z")
TIMESTAMP = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)\Z")
STAGES = ("stationary", "one_robot", "two_robots", "four_robots")
STAGE_COUNTS = dict(zip(STAGES, (1, 1, 2, 4)))
METRICS = {
    "stationary": {
        "supply_voltage": ("V", "min"),
        "battery_voltage": ("V", "min"),
        "loop_period": ("ms", "max"),
        "free_heap": ("bytes", "min"),
        "minimum_heap": ("bytes", "min"),
        "main_loop_stack_high_water": ("bytes", "min"),
        "main_loop_stack_provisioned": ("bytes", "min"),
        "tof_task_stack_high_water": ("bytes", "min"),
        "tof_task_stack_provisioned": ("bytes", "min"),
    },
    "one_robot": {
        "stop_time": ("ms", "max"),
        "stop_distance": ("mm", "max"),
        "cliff_remaining_distance": ("mm", "min"),
    },
    "two_robots": {
        "takeover_stop_time": ("ms", "max"),
        "radio_recovery_time": ("ms", "max"),
    },
    "four_robots": {
        "ambient_temperature": ("degC", "max"),
        "board_temperature": ("degC", "max"),
        "camera_temperature": ("degC", "max"),
        "radio_loss_percent": ("percent", "max"),
        "rssi": ("dBm", "min"),
    },
}
EXTRA_METRICS = {
    "imu_acquisition_stack_high_water": ("bytes", "min"),
    "imu_acquisition_stack_provisioned": ("bytes", "min"),
    "camera_task_stack_high_water": ("bytes", "min"),
    "camera_task_stack_provisioned": ("bytes", "min"),
}
DEVICE_METRICS = {"loop_period", "free_heap", "minimum_heap", "main_loop_stack_high_water",
                  "main_loop_stack_provisioned", "tof_task_stack_high_water", "tof_task_stack_provisioned",
                  "imu_acquisition_stack_high_water", "imu_acquisition_stack_provisioned",
                  "camera_task_stack_high_water", "camera_task_stack_provisioned",
                  "radio_loss_percent", "rssi"}
STAGE_EVIDENCE = {
    "stationary": ("stop", "actuator_isolation", "usb_access", "rollback", "mount_check",
                   "configuration_activation", "stack_word_size"),
    "one_robot": ("stop", "cliff_setup", "encoder_sign", "lease_loss"),
    "two_robots": ("stop", "takeover", "shared_frame", "interruption"),
    "four_robots": ("stop", "radio", "thermal", "task_resources", "camera",
                    "software_result", "independent_review"),
}
REPAIR_NEEDS = {
    "68b639d9b4dc": "imu_mount",
    "f0b239d9b4dc": "encoder_and_imu_mount",
    "70b48b0af6e8": "signs_counts_and_camera",
}
IDENTITY_FIELDS = ("robot_id", "source_sha", "firmware_image", "build_environment", "protocol_mode",
                   "board_variant", "imu_variant", "configuration_revision", "configuration_canonical",
                   "calibration", "mount", "repairs", "activation", "rollback_image")
BUILD_VARIANTS = {
    "rrv2": ("plus", "bno085", "1"),
    "rrv2_wt901": ("plus", "wt901", "1"),
    "rrv2_cam": ("cam", "none", "2"),
    "rrv2_cam_nocam": ("cam", "none", "2"),
}
PRIVATE_NAMES = {"robot_local.h", "fleet.local.json", ".ssh", ".gnupg", ".aws", ".azure",
                 ".kube", ".docker", ".config", ".git", ".netrc", ".npmrc", ".pypirc",
                 "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "credentials", "credentials.json"}


class Invalid(ValueError):
    pass


def reject_private_path(parts):
    if any(part.lower() in PRIVATE_NAMES or part.lower() == ".env" or part.lower().startswith(".env.")
           for part in parts):
        raise Invalid("private input or evidence path is prohibited")


def admit_bundle(path, root):
    for candidate in (path, root):
        if ".." in Path(candidate).parts:
            raise Invalid("bundle paths cannot contain traversal")
        reject_private_path(Path(candidate).parts)
    root = Path(os.path.abspath(root))
    path = Path(os.path.abspath(path))
    allowed = Path(os.path.abspath(OUTPUT_ROOT))
    if root == allowed or not root.is_relative_to(allowed):
        raise Invalid("evidence root must be a dedicated bundle under data/qualification")
    try:
        fd = directory_fd(root)
    except OSError as exc:
        raise Invalid("evidence bundle has a symlink or unavailable directory") from exc
    os.close(fd)
    if not path.is_relative_to(root) or path == root:
        raise Invalid("report must be inside its evidence bundle")
    return path, root


def pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise Invalid("duplicate JSON key")
        result[key] = value
    return result


def reject_constant(value):
    raise Invalid(f"nonfinite JSON value: {value}")


def finite_float(value):
    parsed = float(value)
    if not math.isfinite(parsed):
        raise Invalid("nonfinite JSON value")
    return parsed


def directory_fd(path, create=False):
    fd = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in path.parts[1:]:
            if create:
                try:
                    os.mkdir(part, dir_fd=fd)
                except FileExistsError:
                    pass
            next_fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = next_fd
    except BaseException:
        os.close(fd)
        raise
    return fd


def file_fd_at(parent_fd, name):
    before = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    if not stat.S_ISREG(before.st_mode):
        raise Invalid("input is a symlink or not a regular file")
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent_fd)
    after = os.fstat(fd)
    if not stat.S_ISREG(after.st_mode) or (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino):
        os.close(fd)
        raise Invalid("input changed or is not a regular file")
    return fd


def regular_fd(path):
    reject_private_path(Path(path).parts)
    path = Path(os.path.abspath(path))
    parent_fd = directory_fd(path.parent)
    try:
        return file_fd_at(parent_fd, path.name)
    finally:
        os.close(parent_fd)


def bounded_json(path):
    fd = regular_fd(path)
    with os.fdopen(fd, "rb") as source:
        if os.fstat(source.fileno()).st_size > MAX_JSON_BYTES:
            raise Invalid("JSON exceeds 1 MiB")
        raw = source.read(MAX_JSON_BYTES + 1)
    if len(raw) > MAX_JSON_BYTES:
        raise Invalid("JSON exceeds 1 MiB")
    depth = tokens = 0
    in_string = escaped = in_atom = False
    for byte in raw:
        if in_string:
            if escaped:
                escaped = False
            elif byte == 92:
                escaped = True
            elif byte == 34:
                in_string = False
            continue
        if byte in b" \t\r\n,:]}{[\"":
            in_atom = False
        elif not in_atom:
            tokens += 1
            in_atom = True
        if byte in b"[{":
            depth += 1
            tokens += 1
        elif byte in b"]}":
            depth -= 1
        elif byte == 34:
            in_string = True
            tokens += 1
        if depth > MAX_DEPTH + 1 or tokens > MAX_NODES * 2:
            raise Invalid("JSON node or depth limit exceeded")
    try:
        data = json.loads(raw, object_pairs_hook=pairs, parse_constant=reject_constant, parse_float=finite_float)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise Invalid(f"malformed JSON: {exc}") from exc
    nodes = 0

    def walk(value, depth):
        nonlocal nodes
        nodes += 1
        if nodes > MAX_NODES or depth > MAX_DEPTH:
            raise Invalid("JSON node or depth limit exceeded")
        if isinstance(value, dict):
            for key, child in value.items():
                if not isinstance(key, str) or len(key) > 128:
                    raise Invalid("invalid JSON key")
                walk(child, depth + 1)
        elif isinstance(value, list):
            for child in value:
                walk(child, depth + 1)

    walk(data, 0)
    return data


def require_dict(value, where):
    if not isinstance(value, dict):
        raise Invalid(f"{where} must be an object")
    return value


def exact_keys(value, required, optional=()):
    missing = set(required) - value.keys()
    unknown = value.keys() - set(required) - set(optional)
    if missing or unknown:
        raise Invalid("object has missing or unknown schema keys")


def require_text(value, where, pattern=None):
    if not isinstance(value, str) or not value.strip() or len(value) > 256:
        raise Invalid(f"{where} must be nonempty bounded text")
    if pattern and not pattern.fullmatch(value):
        raise Invalid(f"{where} has invalid syntax")
    return value


def utc(value, where):
    require_text(value, where, TIMESTAMP)
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise Invalid(f"{where} is not an ISO timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise Invalid(f"{where} needs a timezone")
    return parsed


def number(value, where):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Invalid(f"{where} must be numeric")
    if not (-1e12 < value < 1e12):
        raise Invalid(f"{where} is out of range")
    return value


def evidence(ref, root, seen):
    ref = require_dict(ref, "evidence reference")
    exact_keys(ref, ("path", "sha256"))
    name = require_text(ref["path"], "evidence path")
    parts = name.split("/")
    if (Path(name).is_absolute() or "\\" in name or ":" in name or
            any(part in ("", ".", "..") for part in parts) or
            any(ord(char) < 32 for char in name)):
        raise Invalid("evidence path escapes root")
    require_text(ref["sha256"], "evidence SHA", SHA)
    reject_private_path(parts)
    if name in seen:
        if seen[name][0] != ref["sha256"]:
            raise Invalid("one evidence file has conflicting hashes")
        return
    if len(seen) >= MAX_FILES:
        raise Invalid("evidence file count exceeds 128")
    remaining = MAX_EVIDENCE_BYTES - sum(seen_size for _, seen_size in seen.values())
    try:
        fd = directory_fd(Path(os.path.abspath(root)))
        try:
            for part in parts[:-1]:
                next_fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                os.close(fd)
                fd = next_fd
            file_fd = file_fd_at(fd, parts[-1])
            try:
                file_stat = os.fstat(file_fd)
                if file_stat.st_size > min(MAX_FILE_BYTES, remaining):
                    raise Invalid("evidence byte limit exceeded")
                digest = hashlib.sha256()
                size = 0
                while chunk := os.read(file_fd, 65536):
                    size += len(chunk)
                    if size > min(MAX_FILE_BYTES, remaining):
                        raise Invalid("evidence byte limit exceeded")
                    digest.update(chunk)
                final_stat = os.fstat(file_fd)
                if (file_stat.st_size, file_stat.st_mtime_ns, file_stat.st_ctime_ns) != (
                    final_stat.st_size, final_stat.st_mtime_ns, final_stat.st_ctime_ns
                ) or size != final_stat.st_size:
                    raise Invalid("evidence changed while reading")
            finally:
                os.close(file_fd)
        finally:
            os.close(fd)
    except OSError as exc:
        raise Invalid("evidence symlink or unavailable path") from exc
    if digest.hexdigest() != ref["sha256"]:
        raise Invalid(f"evidence SHA mismatch: {name}")
    seen[name] = (ref["sha256"], size)


def blank_metric(unit):
    return {"measurement": None, "missing_reason": "not measured on hardware", "limit": None,
            "limit_missing_reason": "operator limit not supplied", "unit": unit}


def plan(source_sha, robots, output):
    require_text(source_sha, "source SHA", SOURCE_SHA)
    output = Path(os.path.abspath(output))
    allowed_root = Path(os.path.abspath(OUTPUT_ROOT))
    if not output.is_relative_to(allowed_root) or output == allowed_root:
        raise Invalid("plan output must be a new directory under data/qualification")
    if not robots or len(robots) > 16 or len(set(robots)) != len(robots):
        raise Invalid("provide one to sixteen distinct robot IDs")
    for robot in robots:
        require_text(robot, "robot ID", ROBOT)
    parent_fd = directory_fd(output.parent, create=True)
    try:
        os.mkdir(output.name, dir_fd=parent_fd)
        output_fd = os.open(output.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
    finally:
        os.close(parent_fd)
    stages = []
    for stage, groups in (("stationary", [[r] for r in robots]),
                          ("one_robot", [[r] for r in robots]),
                          ("two_robots", [robots[i:i + 2] for i in range(0, len(robots) - 1, 2)]),
                          ("four_robots", [robots[i:i + 4] for i in range(0, len(robots) - 3, 4)])):
        for group in groups:
            stages.append({"id": f"{stage}-{'-'.join(group)}", "stage": stage,
                           "participants": group, "reported_outcome": "pending",
                           "required_safety_refs": list(STAGE_EVIDENCE[stage]),
                           "measurements": {name: blank_metric(unit) for name, (unit, _) in METRICS[stage].items()}})
    artifact = {"schema": SCHEMA, "kind": "plan", "status": "pending", "run_id": str(uuid.uuid4()),
                "source_sha": source_sha, "robots": robots, "identity_fields": list(IDENTITY_FIELDS), "stages": stages,
                "note": "All physical values and operator limits are pending; this is a template, not evidence."}
    path = output / "plan.json"
    try:
        fd = os.open("plan.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=output_fd)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(artifact, stream, indent=2)
            stream.write("\n")
    finally:
        os.close(output_fd)
    return path


def validate_plan(data):
    exact_keys(data, ("schema", "kind", "status", "run_id", "source_sha", "robots", "identity_fields", "stages", "note"))
    if data["status"] != "pending":
        raise Invalid("plan status must be pending")
    require_text(data["note"], "plan note")
    require_text(data["source_sha"], "source SHA", SOURCE_SHA)
    if not isinstance(data["robots"], list) or not 1 <= len(data["robots"]) <= 16:
        raise Invalid("plan robot count")
    for robot in data["robots"]:
        require_text(robot, "robot ID", ROBOT)
    if len(set(data["robots"])) != len(data["robots"]):
        raise Invalid("duplicate robot IDs")
    if data["identity_fields"] != list(IDENTITY_FIELDS):
        raise Invalid("plan identity fields changed")
    if not isinstance(data["stages"], list) or not 1 <= len(data["stages"]) <= 64:
        raise Invalid("plan stage count")
    ids = set()
    for stage in data["stages"]:
        require_dict(stage, "stage")
        exact_keys(stage, ("id", "stage", "participants", "reported_outcome", "measurements", "required_safety_refs"))
        require_text(stage["stage"], "stage")
        if stage["stage"] not in STAGES or stage["reported_outcome"] != "pending":
            raise Invalid("plan may contain pending stages only")
        if stage["required_safety_refs"] != list(STAGE_EVIDENCE[stage["stage"]]):
            raise Invalid("plan safety evidence list changed")
        stage_id = require_text(stage["id"], "stage ID")
        if stage_id in ids:
            raise Invalid("duplicate plan stage ID")
        ids.add(stage_id)
        participants = stage["participants"]
        if not isinstance(participants, list) or len(participants) != STAGE_COUNTS[stage["stage"]]:
            raise Invalid("invalid plan participants")
        for robot in participants:
            require_text(robot, "robot ID", ROBOT)
        if len(set(participants)) != len(participants):
            raise Invalid("invalid plan participants")
        if set(participants) - set(data["robots"]):
            raise Invalid("plan participant missing from robot list")
        metrics = require_dict(stage["measurements"], "plan measurements")
        if set(metrics) != set(METRICS[stage["stage"]]):
            raise Invalid("plan measurement set mismatch")
        for name, metric in metrics.items():
            require_dict(metric, "plan metric")
            exact_keys(metric, ("measurement", "missing_reason", "limit", "limit_missing_reason", "unit"))
            if metric["measurement"] is not None or metric["limit"] is not None:
                raise Invalid("plan cannot contain physical values or limits")
            if metric["unit"] != METRICS[stage["stage"]][name][0]:
                raise Invalid("plan metric unit mismatch")
            require_text(metric["missing_reason"], "plan measurement reason")
            require_text(metric["limit_missing_reason"], "plan limit reason")
    return "pending", ["plan contains no physical evidence"]


def validate_identity(identity, robot, root, seen):
    require_dict(identity, "identity")
    exact_keys(identity, IDENTITY_FIELDS)
    if identity["robot_id"] != robot:
        raise Invalid("identity robot ID mismatch")
    require_text(identity["source_sha"], "source SHA", SOURCE_SHA)
    require_text(identity["configuration_canonical"], "configuration canonical SHA-256", SHA)
    for field in ("build_environment", "protocol_mode", "board_variant", "imu_variant", "configuration_revision"):
        require_text(identity[field], field, NAME)
    variant = identity["build_environment"].removesuffix("_ota")
    if BUILD_VARIANTS.get(variant) != (identity["board_variant"], identity["imu_variant"], identity["protocol_mode"]):
        raise Invalid("incompatible production build, board, IMU or protocol mode")
    for field in ("firmware_image", "calibration", "mount", "activation", "rollback_image"):
        evidence(identity[field], root, seen)
    if not isinstance(identity["repairs"], dict) or len(identity["repairs"]) > 8:
        raise Invalid("repairs must be a bounded object")
    for key, ref in identity["repairs"].items():
        require_text(key, "repair name", NAME)
        evidence(ref, root, seen)
    if robot in REPAIR_NEEDS and REPAIR_NEEDS[robot] not in identity["repairs"]:
        raise Invalid(f"{robot} requires actual {REPAIR_NEEDS[robot]} repair evidence")


def validate_metric(metric_name, metric, expected_unit, direction, root, seen, missing):
    require_dict(metric, "metric")
    exact_keys(metric, ("measurement", "missing_reason", "limit", "limit_missing_reason", "unit"))
    if metric["unit"] != expected_unit or not UNIT.fullmatch(metric["unit"]):
        raise Invalid("metric unit mismatch")
    measurement = metric["measurement"]
    limit = metric["limit"]
    if measurement is None:
        require_text(metric["missing_reason"], "missing measurement reason")
        missing.append("measurement missing")
    else:
        if metric["missing_reason"] is not None:
            raise Invalid("measured value has missing reason")
        require_dict(measurement, "measurement")
        exact_keys(measurement, ("value", "unit", "uncertainty", "origin", "instrument", "method", "operator", "observed_utc", "raw"))
        expected_origin = "device_diagnostic" if metric_name in DEVICE_METRICS else "physical_instrument"
        if measurement["origin"] != expected_origin:
            raise Invalid(f"{metric_name} requires {expected_origin} origin")
        value = number(measurement["value"], "measurement value")
        if expected_unit not in ("dBm", "degC") and value < 0:
            raise Invalid("measurement value cannot be negative for this unit")
        uncertainty = number(measurement["uncertainty"], "measurement uncertainty")
        if uncertainty < 0 or measurement["unit"] != expected_unit:
            raise Invalid("measurement uncertainty or unit invalid")
        if expected_unit == "percent":
            if value - uncertainty > 100:
                raise Invalid(f"{metric_name} is outside the percent domain")
            if value - uncertainty < 0 or value + uncertainty > 100:
                missing.append(f"{metric_name}: uncertainty crosses percent domain")
        for field in ("instrument", "method", "operator"):
            require_text(measurement[field], field)
        utc(measurement["observed_utc"], "measurement time")
        evidence(measurement["raw"], root, seen)
    if limit is None:
        require_text(metric["limit_missing_reason"], "missing limit reason")
        missing.append("limit missing")
    else:
        if metric["limit_missing_reason"] is not None:
            raise Invalid("limit has missing reason")
        require_dict(limit, "limit")
        exact_keys(limit, ("value", "unit", "approved_by", "source"))
        bound = number(limit["value"], "limit value")
        if expected_unit not in ("dBm", "degC") and bound < 0:
            raise Invalid("limit value cannot be negative for this unit")
        if expected_unit == "percent" and bound > 100:
            raise Invalid(f"{metric_name} limit is outside the percent domain")
        if limit["unit"] != expected_unit:
            raise Invalid("limit unit mismatch")
        require_text(limit["approved_by"], "limit approver")
        evidence(limit["source"], root, seen)
        if measurement is not None:
            worst = value + uncertainty if direction == "max" else value - uncertainty
            if (direction == "max" and worst > bound) or (direction == "min" and worst < bound):
                missing.append("measured value including uncertainty violates limit")


def validate_resource_consistency(measurements, missing):
    ordered = [("minimum_heap", "free_heap")]
    ordered.extend((name, name.removesuffix("_high_water") + "_provisioned")
                   for name in measurements if name.endswith("_stack_high_water"))
    for lower, upper in ordered:
        if lower not in measurements or upper not in measurements:
            continue
        left = measurements[lower]["measurement"]
        right = measurements[upper]["measurement"]
        if left is None or right is None:
            continue
        if left["value"] - left["uncertainty"] > right["value"] + right["uncertainty"]:
            raise Invalid(f"inconsistent {lower} exceeds {upper} including uncertainty")
        if left["value"] + left["uncertainty"] > right["value"] - right["uncertainty"]:
            missing.append(f"{lower} <= {upper} is unresolved within uncertainty")


def revoke_eligibility(eligible, by_id, revoked):
    eligible.difference_update(revoked)
    for prior_id, prior in by_id.items():
        if prior_id in eligible and any(predecessor not in eligible for predecessor in prior["predecessors"]):
            eligible.remove(prior_id)


def validate_physical(data, root):
    exact_keys(data, ("schema", "kind", "run_id", "source_sha", "operator", "created_utc", "stages"))
    require_text(data["source_sha"], "source SHA", SOURCE_SHA)
    require_text(data["operator"], "report operator")
    created = utc(data["created_utc"], "report time")
    stages = data["stages"]
    if not isinstance(stages, list) or not 1 <= len(stages) <= 64:
        raise Invalid("physical stage count must be 1..64")
    seen_files = {}
    by_id = {}
    eligible = set()
    current_identities = {}
    last_end = {}
    robots_seen = set()
    unresolved = {}
    incomplete = {}
    for record in stages:
        require_dict(record, "stage record")
        exact_keys(record, ("id", "stage", "participants", "identities", "predecessors", "supervisor",
                            "stop_operator", "started_utc", "ended_utc", "stop_observation", "command_budget_s",
                            "clear_area", "measurements", "safety_refs", "reported_outcome", "supersedes", "repair"), ("study",))
        record_id = require_text(record["id"], "stage ID", NAME)
        if record_id in by_id:
            raise Invalid("duplicate stage ID")
        stage = require_text(record["stage"], "stage")
        if stage not in STAGES:
            raise Invalid("unknown stage")
        participants = record["participants"]
        if not isinstance(participants, list) or len(participants) != STAGE_COUNTS[stage]:
            raise Invalid("stage participant count")
        for robot in participants:
            require_text(robot, "robot ID", ROBOT)
        if len(set(participants)) != len(participants):
            raise Invalid("duplicate participants")
        robots_seen.update(participants)
        if len(robots_seen) > 16:
            raise Invalid("physical robot count exceeds 16")
        identities = require_dict(record["identities"], "identities")
        if set(identities) != set(participants):
            raise Invalid("stage identity set mismatch")
        for robot in participants:
            validate_identity(identities[robot], robot, root, seen_files)
            if identities[robot]["source_sha"] != data["source_sha"]:
                raise Invalid("robot source SHA mismatch")
            if robot in current_identities and current_identities[robot] != identities[robot]:
                revoke_eligibility(eligible, by_id,
                                   [prior_id for prior_id, prior in by_id.items() if robot in prior["participants"]])
            current_identities[robot] = identities[robot]
        outcome = record["reported_outcome"]
        if outcome not in ("pending", "pass", "fail"):
            raise Invalid("invalid reported outcome")
        missing = []
        if outcome == "pending":
            incomplete[record_id] = f"{record_id}: pending operator outcome"
        if not isinstance(record["predecessors"], list) or len(record["predecessors"]) > 4:
            raise Invalid("invalid predecessor list")
        for predecessor_id in record["predecessors"]:
            require_text(predecessor_id, "predecessor ID", NAME)
        if len(set(record["predecessors"])) != len(record["predecessors"]):
            raise Invalid("invalid predecessor list")
        if record["supersedes"] is not None:
            require_text(record["supersedes"], "superseded stage ID", NAME)
            failed = by_id.get(record["supersedes"])
            if (failed is None or record["supersedes"] not in unresolved or
                    failed["stage"] != stage or set(failed["participants"]) != set(participants)):
                raise Invalid("replacement must cite a matching unresolved failed stage")
            evidence(record["repair"], root, seen_files)
        elif record["repair"] is not None:
            raise Invalid("repair reference needs superseded failure")
        if outcome == "pass" and any(
            failure_id != record["supersedes"] and set(failure["participants"]) & set(participants)
            and STAGES.index(failure["stage"]) <= STAGES.index(stage)
            for failure_id, failure in unresolved.items()
        ):
            raise Invalid("unresolved unsafe result requires explicit replacement and repair")
        if stage != "stationary" and outcome == "pass":
            needed = STAGES[STAGES.index(stage) - 1]
            covered = set()
            for predecessor_id in record["predecessors"]:
                prior = by_id.get(predecessor_id)
                if prior is None or prior["stage"] != needed or predecessor_id not in eligible:
                    raise Invalid("missing or unsafe predecessor")
                for robot in set(prior["participants"]) & set(participants):
                    if prior["identities"][robot] != identities[robot]:
                        raise Invalid("image, config, calibration or mount changed since predecessor")
                    covered.add(robot)
            if covered != set(participants):
                raise Invalid("not every robot has an eligible predecessor")
        elif stage == "stationary" and record["predecessors"]:
            raise Invalid("stationary stage cannot have predecessors")
        study_duration = None
        if "study" in record:
            study = require_dict(record["study"], "study")
            exact_keys(study, ("kind", "duration_limit_s", "approved_by", "source"))
            if stage not in ("stationary", "four_robots") or study["kind"] not in ("radio", "thermal"):
                raise Invalid("extended study is limited to stationary radio or thermal observation")
            study_duration = number(study["duration_limit_s"], "study duration limit")
            if not 0 < study_duration <= 86400:
                raise Invalid("study duration limit must be at most one day")
            require_text(study["approved_by"], "study approver")
            evidence(study["source"], root, seen_files)
        if outcome == "pending":
            for field in ("supervisor", "stop_operator", "stop_observation"):
                if record[field] is not None:
                    require_text(record[field], field)
            for field in ("started_utc", "ended_utc"):
                if record[field] is not None:
                    utc(record[field], field)
            if record["command_budget_s"] is not None and not 0 < number(record["command_budget_s"], "command budget") < 60:
                raise Invalid("pending command budget is invalid")
            if record["clear_area"] is not None and not isinstance(record["clear_area"], bool):
                raise Invalid("clear area must be boolean or null")
        if outcome != "pending":
            for field in ("supervisor", "stop_operator", "stop_observation"):
                require_text(record[field], field)
            start = utc(record["started_utc"], "stage start")
            end = utc(record["ended_utc"], "stage end")
            if end <= start or end > created:
                raise Invalid("stage interval must precede report time and end after start")
            if any(robot in last_end and start < last_end[robot] for robot in participants):
                raise Invalid("stages must be ordered by each robot's trial time")
            for robot in participants:
                last_end[robot] = end
            budget = number(record["command_budget_s"], "command budget")
            if not 0 < budget < 60 or record["clear_area"] is not True:
                raise Invalid("stage command budget or clear area invalid")
            duration_limit = study_duration if study_duration is not None else budget
            if (end - start).total_seconds() > duration_limit:
                raise Invalid("stage exceeds its declared total duration limit")
            if outcome == "pass" and any(start < utc(by_id[prior_id]["ended_utc"], "predecessor end")
                                         for prior_id in record["predecessors"]):
                raise Invalid("stage must follow its predecessors")
        safety_refs = require_dict(record["safety_refs"], "safety references")
        if outcome == "pass" and set(safety_refs) != set(STAGE_EVIDENCE[stage]):
            raise Invalid("missing or unknown stage safety evidence")
        if set(safety_refs) - set(STAGE_EVIDENCE[stage]):
            raise Invalid("unknown stage safety evidence")
        for ref in safety_refs.values():
            evidence(ref, root, seen_files)
        metric_specs = dict(METRICS[stage])
        if stage == "stationary":
            if any(identities[r]["imu_variant"] != "none" for r in participants):
                metric_specs["imu_acquisition_stack_high_water"] = EXTRA_METRICS["imu_acquisition_stack_high_water"]
                metric_specs["imu_acquisition_stack_provisioned"] = EXTRA_METRICS["imu_acquisition_stack_provisioned"]
            if any(identities[r]["build_environment"].removesuffix("_ota") == "rrv2_cam" for r in participants):
                metric_specs["camera_task_stack_high_water"] = EXTRA_METRICS["camera_task_stack_high_water"]
                metric_specs["camera_task_stack_provisioned"] = EXTRA_METRICS["camera_task_stack_provisioned"]
        measurements = require_dict(record["measurements"], "measurements")
        if set(measurements) != set(metric_specs):
            raise Invalid("missing or unknown required measurement")
        for metric_name, (unit, direction) in metric_specs.items():
            validate_metric(metric_name, measurements[metric_name], unit, direction, root, seen_files, missing)
            measurement = measurements[metric_name]["measurement"]
            if outcome != "pending" and measurement is not None and not start <= utc(measurement["observed_utc"], "measurement time") <= end:
                raise Invalid("measurement time must be within stage interval")
        validate_resource_consistency(measurements, missing)
        if record["supersedes"] is not None and outcome == "pass":
            if start <= utc(failed["ended_utc"], "failed stage end"):
                raise Invalid("replacement must follow failed stage")
            for metric_name, metric in measurements.items():
                old = failed["measurements"].get(metric_name, {}).get("measurement")
                current = metric["measurement"]
                if current is None:
                    continue
                if old is not None and current["raw"]["sha256"] == old["raw"]["sha256"]:
                    raise Invalid("replacement needs new raw measurement evidence")
                if utc(current["observed_utc"], "replacement measurement time") <= utc(failed["ended_utc"], "failed stage end"):
                    raise Invalid("replacement needs new attributed measurements")
        if outcome == "pass" and missing:
            incomplete[record_id] = f"{record_id}: " + ", ".join(sorted(set(missing)))
        if outcome == "pass" and not missing:
            eligible.add(record_id)
            if record["supersedes"] is not None:
                del unresolved[record["supersedes"]]
                incomplete.pop(record["supersedes"], None)
        if outcome == "fail" or "measured value including uncertainty violates limit" in missing:
            unresolved[record_id] = record
            revoke_eligibility(eligible, by_id,
                               [prior_id for prior_id, prior in by_id.items()
                                if set(prior["participants"]) & set(participants)
                                and STAGES.index(prior["stage"]) >= STAGES.index(stage)])
            eligible.discard(record_id)
        by_id[record_id] = record
    pending = list(incomplete.values())
    for failure_id in unresolved:
        pending.append(f"{failure_id}: unresolved unsafe result")
    robot_ids = set().union(*(set(record["participants"]) for record in stages))
    for stage in STAGES[:2]:
        for robot in sorted(robot_ids):
            if not any(r["stage"] == stage and r["participants"] == [robot] and r["id"] in eligible for r in stages):
                pending.append(f"{robot}: missing passing {stage}")
    for stage in STAGES[2:]:
        covered = set().union(*(set(r["participants"]) for r in stages if r["stage"] == stage and r["id"] in eligible))
        if robot_ids - covered:
            pending.append(f"{stage}: missing eligible coverage for " + ", ".join(sorted(robot_ids - covered)))
    if not any(r["stage"] == "two_robots" and r["id"] in eligible for r in stages):
        pending.append("missing passing two_robots")
    if not any(r["stage"] == "four_robots" and r["id"] in eligible for r in stages):
        pending.append("missing passing four_robots")
    return ("incomplete", pending) if pending else ("evidence_complete_for_human_review", [])


def validate(path, root):
    path, root = admit_bundle(path, root)
    data = bounded_json(path)
    require_dict(data, "root")
    if data.get("schema") != SCHEMA or data.get("kind") not in ("plan", "physical"):
        raise Invalid("unsupported schema or kind")
    require_text(data.get("run_id"), "run ID")
    if data["kind"] == "plan":
        return validate_plan(data)
    return validate_physical(data, root)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Offline RRV2 physical qualification evidence")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("plan", help="write a pending staged plan in a new directory")
    create.add_argument("--output", type=Path, required=True)
    create.add_argument("--source-sha", required=True)
    create.add_argument("--robot", action="append", required=True, help="stable 12-hex-digit robot ID; repeat")
    check = commands.add_parser("validate", help="validate a plan or physical JSON report offline")
    check.add_argument("--input", type=Path, required=True)
    check.add_argument("--evidence-root", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "plan":
            path = plan(args.source_sha, args.robot, args.output)
            print(json.dumps({"status": "pending", "path": str(path)}))
            return 0
        status, reasons = validate(args.input, args.evidence_root)
        print(json.dumps({"status": status, "reasons": reasons[:64]}))
        return 0 if status in ("pending", "evidence_complete_for_human_review") else 2
    except (Invalid, OSError, TypeError, ValueError) as exc:
        print(json.dumps({"status": "invalid", "reason": str(exc)}))
        return 2


if __name__ == "__main__":
    sys.exit(main())
