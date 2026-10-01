#!/usr/bin/env python3
"""Offline trial matrix and bounded numeric observation summary; no device I/O."""
import argparse
import csv
import json
import math
import random
import sys

FACTORS = {
    "camera": ("off", "on"), "uplink": ("wired", "wifi"),
    "distance": ("reference", "far"), "congestion": ("reference", "busy"),
    "supply": ("nominal", "approved_low"),
}
FIELDS = ("trial", "robot_id", "boot_id", "session_id", "elapsed_s", "rssi_dbm",
          "ack_latency_ms", "state_gap_ms", "tof_gap_ms", "disconnect_reason",
          "sdk_code", "event_loss")
MAX_ROWS = 50000
MAX_LINE = 2048


def matrix(seed=0, repeats=3):
    if not 1 <= repeats <= 20:
        raise ValueError("repeats must be 1..20")
    base = {key: values[0] for key, values in FACTORS.items()}
    conditions = [("baseline", base)] + [
        (key, dict(base, **{key: values[1]})) for key, values in FACTORS.items()]
    rows = []
    rng = random.Random(seed)
    for repeat in range(1, repeats + 1):
        block = list(conditions)
        rng.shuffle(block)
        for changed, condition in block:
            rows.append(dict(trial=len(rows)+1, repeat=repeat, changed=changed,
                             **condition, physical_outcome="unvalidated"))
    return rows


def _lines(source):
    while True:
        line = source.readline(MAX_LINE + 1)
        if not line:
            return
        if len(line) > MAX_LINE:
            raise ValueError("observation line exceeds limit")
        yield line


def _number(text, lower, upper, *, integer=False, optional=False):
    if text == "" and optional:
        return None
    try:
        value = int(text) if integer else float(text)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("invalid numeric observation") from None
    if not lower <= value <= upper or not math.isfinite(value):
        raise ValueError("numeric observation outside bounds")
    return value


def summarize(source):
    reader = csv.DictReader(_lines(source))
    if tuple(reader.fieldnames or ()) != FIELDS:
        raise ValueError("expected exact observation columns")
    groups = {}
    previous = {}
    for count, row in enumerate(reader, 1):
        if count > MAX_ROWS:
            raise ValueError("observation count exceeds limit")
        if None in row or any(value is None for value in row.values()):
            raise ValueError("invalid observation width")
        trial = _number(row["trial"], 1, 120, integer=True)
        robot = _number(row["robot_id"], 1, 2**64-1, integer=True)
        boot = _number(row["boot_id"], 1, 2**64-1, integer=True, optional=True)
        session = _number(row["session_id"], 1, 2**32-1, integer=True)
        key = (trial, robot, boot, session)
        elapsed = _number(row["elapsed_s"], 0, 86400)
        if elapsed < previous.get(key, 0):
            raise ValueError("observation time regressed within identity")
        previous[key] = elapsed
        values = {}
        for field in ("rssi_dbm", "ack_latency_ms", "state_gap_ms", "tof_gap_ms"):
            lo, hi = (-127, -1) if field == "rssi_dbm" else (0, 86400000)
            values[field] = _number(row[field], lo, hi, optional=True)
        reason = _number(row["disconnect_reason"], 0, 10, integer=True, optional=True)
        code = _number(row["sdk_code"], -(2**31), 2**31-1, integer=True, optional=True)
        loss = _number(row["event_loss"], 0, 2**64-1, integer=True, optional=True)
        if key not in groups:
            if len(groups) >= 1024:
                raise ValueError("identity group count exceeds limit")
            groups[key] = dict(trial=trial, robot_id=robot, boot_id=boot,
                               session_id=session, rows=0, event_loss=0,
                               disconnects=[], samples={k: [] for k in values})
        group = groups[key]
        group["rows"] += 1
        group["event_loss"] += loss or 0
        if reason is not None or code is not None:
            group["disconnects"].append(dict(elapsed_s=elapsed, reason=reason, sdk_code=code))
        for field, value in values.items():
            if value is not None:
                group["samples"][field].append(value)
    for group in groups.values():
        for field, samples in group["samples"].items():
            samples.sort()
            group["samples"][field] = dict(count=len(samples),
                median=samples[(len(samples)-1)//2] if samples else None,
                p95=samples[math.ceil(.95*len(samples))-1] if samples else None,
                maximum=samples[-1] if samples else None)
    return dict(physical_outcome="unvalidated", groups=list(groups.values()),
                interpretation="Observed host gaps/ACK latency are not RF loss/RTT or proof of a radio cure.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("matrix")
    plan.add_argument("--seed", type=int, default=0)
    plan.add_argument("--repeats", type=int, default=3)
    report = commands.add_parser("summarize")
    report.add_argument("observations", help="numeric CSV, never a credentials/configuration file")
    commands.add_parser("header")
    args = parser.parse_args(argv)
    try:
        if args.command == "matrix":
            rows = matrix(args.seed, args.repeats)
            writer = csv.DictWriter(sys.stdout, fieldnames=tuple(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        elif args.command == "header":
            csv.writer(sys.stdout).writerow(FIELDS)
        else:
            with open(args.observations, encoding="utf-8", newline="") as source:
                result = summarize(source)
            print(json.dumps(result, sort_keys=True, allow_nan=False))
    except (ValueError, csv.Error, OSError, UnicodeError):
        # Do not echo arbitrary file contents, filenames or driver strings.
        parser.exit(2, "invalid or unreadable experiment input\n")


if __name__ == "__main__":
    main()
