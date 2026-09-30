#!/usr/bin/env python3
"""Offline completeness check for deliberately hand-redacted inventory records.

Never connects to robots or reads private headers/profiles. Diagnostics contain
field paths only, never supplied values. This validates shape, not truth/secrecy.
"""
import argparse
import json
from pathlib import Path
import re

FIELDS = {"identity", "recorded_build", "build_revision", "board", "build_environment",
          "calibration_revision", "calibration_status", "tof", "imu", "camera"}


def validate(document):
    errors, unknown = [], []
    if not isinstance(document, dict) or set(document) != {"schema_version", "evidence", "robots"}:
        return ["document: unexpected or missing fields"], []
    if type(document["schema_version"]) is not int or document["schema_version"] != 1:
        errors.append("schema_version: expected 1")
    if document["evidence"] != "recorded_only":
        errors.append("evidence: expected recorded_only")
    robots = document["robots"]
    if not isinstance(robots, list) or not robots:
        return errors + ["robots: expected nonempty list"], []
    labels, identities = set(), set()
    for index, robot in enumerate(robots):
        prefix = f"robots[{index}]"
        if not isinstance(robot, dict) or set(robot) != FIELDS | {"label"}:
            errors.append(f"{prefix}: unexpected or missing fields")
            continue
        label = robot["label"]
        if not isinstance(label, str) or not label.strip() or label in labels:
            errors.append(f"{prefix}.label: expected unique nonempty string")
        else:
            labels.add(label)
        for field in sorted(FIELDS):
            fact, path = robot[field], f"{prefix}.{field}"
            if not isinstance(fact, dict) or set(fact) not in ({"value", "source"}, {"value", "source", "unknown_reason"}):
                errors.append(f"{path}: unexpected or missing fact fields")
                continue
            if not isinstance(fact["source"], str) or not fact["source"].strip():
                errors.append(f"{path}.source: missing evidence reference")
            value = fact["value"]
            if value is None:
                reason = fact.get("unknown_reason")
                if not isinstance(reason, str) or not reason.strip():
                    errors.append(f"{path}: unknown needs a reason")
                unknown.append(path)
            elif not isinstance(value, str) or not value.strip() or "unknown_reason" in fact:
                errors.append(f"{path}: expected nonempty known value or explicit null")
            elif field == "identity":
                if not re.fullmatch(r"[0-9a-f]{12,16}", value) or int(value, 16) == 0 or value in identities:
                    errors.append(f"{path}: expected unique nonzero factory hex identity")
                identities.add(value)
    return errors, unknown


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("--require-known", action="store_true", help="fail if any value remains unknown")
    args = parser.parse_args()
    try:
        document = json.loads(args.inventory.read_text())
    except (OSError, ValueError):
        print("FAIL: inventory could not be read as JSON")
        return 1
    errors, unknown = validate(document)
    for error in errors:
        print(f"ERROR {error}")
    for path in unknown:
        print(f"UNKNOWN {path}")
    if errors or (args.require_known and unknown):
        print(f"FAIL: {len(errors)} structural errors; {len(unknown)} unknown values")
        return 1
    print(f"PASS: recorded inventory is structurally complete; {len(unknown)} unknown values; physical verification pending")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
