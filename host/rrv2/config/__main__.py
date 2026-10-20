"""Offline provisioning and explicit loopback configuration transactions."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import sqlite3

from .build_manifest import export_build
from .provision import CandidateStore, directory, publish_file
from .schema import ConfigValidationError, canonical_bytes


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    manifest = sub.add_parser("manifest", help="verify linked build artifacts")
    for name in ("elf", "image", "partitions", "esptool", "out"):
        manifest.add_argument("--" + name, required=True, type=Path)
    candidate = sub.add_parser("candidate", help="retain an immutable draft or admissible candidate")
    for name in ("hardware", "robot", "experiment", "build", "store"):
        candidate.add_argument("--" + name, required=True, type=Path)
    inspect = sub.add_parser("inspect", help="verify every retained candidate file")
    inspect.add_argument("--bundle", required=True, type=Path)
    apply = sub.add_parser("apply", help="apply through the persistent loopback API")
    apply.add_argument("--bundle", required=True, type=Path)
    apply.add_argument("--robot", required=True)
    apply.add_argument("--wait-seconds", type=float, default=30)
    reconcile = sub.add_parser("reconcile", help="read current active revision without retrying")
    reconcile.add_argument("--attempt", required=True, type=Path)
    for command in (apply, reconcile):
        command.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    try:
        code = 0
        if args.command == "manifest":
            value = export_build(args.elf, args.image, args.partitions, args.esptool)
            directory(args.out.absolute().parent)
            publish_file(args.out, canonical_bytes(value))
            result = dict(manifest=str(args.out.absolute()), artifacts=value["artifacts"])
        elif args.command == "candidate":
            bundle = CandidateStore(args.store).create(args.hardware, args.robot, args.experiment, args.build)
            result = bundle.summary()
            code = 0 if result["disposition"] == "admissible" else 2
        elif args.command == "inspect":
            result = CandidateStore.read(args.bundle).summary()
        else:
            from .transactions import apply_candidate, reconcile_candidate
            credential = os.environ.get("RRV2_CLIENT_TOKEN", "")
            if not credential:
                raise ConfigValidationError("API: RRV2_CLIENT_TOKEN required")
            if args.command == "apply":
                result = asyncio.run(apply_candidate(args.bundle, args.robot, port=args.port,
                                     credential=credential, wait_seconds=args.wait_seconds))
                code = 0 if result["state"] == "activated" else 3 if result["state"] == "unknown" else 2
            else:
                result = asyncio.run(reconcile_candidate(args.attempt, port=args.port, credential=credential))
        print(json.dumps(result, sort_keys=True))
        return code
    except (OSError, sqlite3.Error):
        print(json.dumps(dict(error="local storage or build tool failure")))
        return 1
    except (ValueError, KeyError, TypeError):
        # Schema errors contain paths only. Unexpected input shapes must not echo source values.
        import sys
        error = sys.exception()
        print(json.dumps(dict(error=str(error) if isinstance(error, ConfigValidationError)
                              else "invalid provisioning input")))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
